import json
import re
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sp500_sim import data, service, storage
from sp500_sim.config import load_config
from sp500_sim.data import DataError
from sp500_sim.market import as_equity, drawdown_dates, ticker_stats
from sp500_sim.report import build_body

DB = "results/results.db"


def series(values, start="2020-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def edit_config(old, new):
    path = Path("config.toml")
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


# ----------------------------------------------------------------- расчёты


def test_drawdown_has_peak_trough_and_recovery():
    close = series([100, 120, 90, 60, 80, 125, 110])
    dd = drawdown_dates(close)
    assert dd["depth"] == pytest.approx(-0.5)
    assert (dd["peak"], dd["trough"], dd["recovered"]) == (
        close.index[1],
        close.index[3],
        close.index[5],
    )


def test_drawdown_without_recovery():
    close = series([100, 120, 90, 60, 80])
    assert drawdown_dates(close)["recovered"] is None


def test_ticker_stats_growth_and_years():
    close = pd.Series(
        [100.0, 150.0, 120.0, 132.0],
        index=pd.to_datetime(["2020-01-02", "2020-12-31", "2021-12-31", "2022-12-30"]),
    )
    stats = ticker_stats(close)
    assert (stats["first"], stats["last"]) == (100.0, 132.0)
    assert stats["total_return"] == pytest.approx(0.32)
    assert stats["best_year"] == (2020, pytest.approx(0.5))
    assert stats["worst_year"] == (2021, pytest.approx(-0.2))


def test_market_curve_starts_from_cash():
    curve = as_equity(series([50, 55, 60]), 10_000)
    assert list(curve) == pytest.approx([10_000, 11_000, 12_000])


# ----------------------------------------------------------------- прогон и хранение


def test_run_keeps_prices_of_every_ticker_benchmark_first(portfolio_project, prices):
    outcome = service.run_and_save(load_config("config.toml"), DB)
    assert list(outcome.market) == ["TEST", "AAA", "BBB"]
    for close in outcome.market.values():
        assert close.index.equals(outcome.results[0].equity.index)
    with closing(storage.connect(DB)) as conn:
        stored = storage.load_run(conn, outcome.run_id)
    assert list(stored.market) == ["TEST", "AAA", "BBB"]
    for ticker, close in outcome.market.items():
        assert stored.market[ticker].to_numpy() == pytest.approx(close.to_numpy())


def test_benchmark_is_loaded_even_if_no_strategy_trades_it(portfolio_project):
    edit_config('[[strategies]]\nname = "Только TEST"\ntype = "buy_and_hold"\n', "")
    outcome = service.run_and_save(load_config("config.toml"), DB)
    assert outcome.meta.ticker == "AAA, BBB"  # стратегии торгуют только свои бумаги
    assert list(outcome.market) == ["TEST", "AAA", "BBB"]
    assert outcome.results[0].metrics["beta"] is not None  # бета к рынку теперь есть


def test_missing_benchmark_does_not_stop_the_run(portfolio_project, monkeypatch):
    edit_config('[[strategies]]\nname = "Только TEST"\ntype = "buy_and_hold"\n', "")
    edit_config('ticker = "TEST"', 'ticker = "NOPE"')

    def offline(cfg):
        raise DataError(f"Для {cfg.ticker} нет данных за этот период")

    monkeypatch.setattr(data, "_download", offline)
    outcome = service.run_and_save(load_config("config.toml"), DB)
    assert list(outcome.market) == ["AAA", "BBB"]
    assert outcome.results[0].metrics["beta"] is None


def test_benchmark_younger_than_run_is_skipped(portfolio_project):
    edit_config('[[strategies]]\nname = "Только TEST"\ntype = "buy_and_hold"\n', "")
    edit_config('ticker = "TEST"', 'ticker = "CCC"')  # CCC появилась на 200 дней позже
    outcome = service.run_and_save(load_config("config.toml"), DB)
    assert list(outcome.market) == ["AAA", "BBB"]


# ----------------------------------------------------------------- отчёт


def chart_data(body):
    found = re.search(r'<script type="application/json" class="chart-data">(.*?)</script>', body)
    return json.loads(found.group(1))


def stored_body(outcome):
    with closing(storage.connect(DB)) as conn:
        stored = storage.load_run(conn, outcome.run_id)
    return build_body(stored.results, stored.meta, stored.config, stored.market)


def test_report_shows_market_everywhere(portfolio_project):
    outcome = service.run_and_save(load_config("config.toml"), DB)
    body = stored_body(outcome)
    # 1. Раздел «Рынок»: строка на каждую бумагу, эталон помечен
    section = body[body.index('<section id="sec-market">') :]
    section = section[: section.index("</section>")]
    assert '<th class="num">TEST · эталон</th>' in section
    assert '<th class="num">AAA</th>' in section and '<th class="num">BBB</th>' in section
    assert "Вернулась к пику" in section
    # 2. Линия рынка на графиках: последняя, пунктиром, от стартовых денег
    series = chart_data(body)["series"]
    assert series[-1]["name"] == "TEST (рынок)" and series[-1]["market"] is True
    assert series[-1]["values"][0] == 10_000
    assert len(series[-1]["values"]) == len(series[0]["values"])
    # 3. Столбец рынка в доходности по годам
    years = body[body.index('<section id="sec-years">') :]
    assert '<th class="num">TEST (рынок)</th>' in years[: years.index("</section>")]
    # 4. Плитка рынка в обзоре
    assert body.count('<div class="kpi tile-market">') == 1
    assert "TEST · рынок" in body


def test_market_tile_shows_growth_of_benchmark(portfolio_project, prices):
    outcome = service.run_and_save(load_config("config.toml"), DB)
    body = stored_body(outcome)
    growth = prices["Close"].iloc[-1] / prices["Close"].iloc[0] - 1
    tile = body[body.index('<div class="kpi tile-market">') :]
    assert f"{growth * 100:+.1f}" in tile[: tile.index('<div class="kpi-rows">')]


def test_old_run_without_prices_has_no_market(portfolio_project):
    outcome = service.run_and_save(load_config("config.toml"), DB)
    with closing(storage.connect(DB)) as conn:
        conn.execute("DELETE FROM prices")  # так выглядит прогон, сохранённый до версии 6
        conn.commit()
    body = stored_body(outcome)
    assert "sec-market" not in body
    assert "tile-market" not in body
    assert "(рынок)" not in body


# ----------------------------------------------------------------- Nasdaq-100


@pytest.fixture
def with_nasdaq(portfolio_project, prices, monkeypatch):
    """Включает индекс для сравнения QQQ и кладёт в кэш его цены (растёт быстрее TEST)."""
    from sp500_sim import runner
    from sp500_sim.config import DataConfig

    monkeypatch.setattr(runner, "REFERENCE_TICKERS", ("QQQ",))
    frame = prices.copy()
    frame[["Open", "High", "Low", "Close"]] *= np.linspace(1, 1.5, len(frame))[:, None]
    cache = data.cache_file(DataConfig(ticker="QQQ", start="2020-01-01", end="2022-01-01"))
    frame.to_csv(cache, index_label="Date")
    return frame


def test_nasdaq_goes_right_after_benchmark_and_is_saved(with_nasdaq):
    outcome = service.run_and_save(load_config("config.toml"), DB)
    assert list(outcome.market) == ["TEST", "QQQ", "AAA", "BBB"]
    assert outcome.market["QQQ"].index.equals(outcome.results[0].equity.index)
    assert "QQQ" not in outcome.meta.ticker  # стратегии его не торгуют
    with closing(storage.connect(DB)) as conn:
        assert list(storage.load_run(conn, outcome.run_id).market) == list(outcome.market)


def test_nasdaq_does_not_change_results(with_nasdaq, monkeypatch):
    from sp500_sim import runner

    with_qqq = service.run_and_save(load_config("config.toml"), DB)
    monkeypatch.setattr(runner, "REFERENCE_TICKERS", ())
    without = service.run_and_save(load_config("config.toml"), DB)
    assert with_qqq.meta.data_hash == without.meta.data_hash
    for a, b in zip(with_qqq.results, without.results, strict=True):
        assert a.metrics == b.metrics


def test_report_shows_nasdaq_everywhere(with_nasdaq):
    body = stored_body(service.run_and_save(load_config("config.toml"), DB))
    section = body[body.index('<section id="sec-market">') :]
    section = section[: section.index("</section>")]
    assert '<th class="num">QQQ · Nasdaq-100</th>' in section
    assert "QQQ (Nasdaq-100) — для сравнения" in section
    names = [s["name"] for s in chart_data(body)["series"]]
    assert names[-2:] == ["TEST (рынок)", "QQQ (Nasdaq-100)"]
    qqq = chart_data(body)["series"][-1]
    assert qqq["market"] is True and qqq["values"][0] == 10_000
    years = body[body.index('<section id="sec-years">') :]
    assert '<th class="num">QQQ (Nasdaq-100)</th>' in years[: years.index("</section>")]
    assert body.count('<div class="kpi tile-reference">') == 1
    assert "QQQ · Nasdaq-100" in body
    assert body.count('<div class="kpi tile-market">') == 1  # эталон на месте


def test_missing_nasdaq_does_not_stop_the_run(portfolio_project, monkeypatch):
    from sp500_sim import runner

    def offline(cfg):
        raise DataError(f"Для {cfg.ticker} нет данных за этот период")

    monkeypatch.setattr(runner, "REFERENCE_TICKERS", ("QQQ",))
    monkeypatch.setattr(data, "_download", offline)
    outcome = service.run_and_save(load_config("config.toml"), DB)
    assert list(outcome.market) == ["TEST", "AAA", "BBB"]
    assert "Nasdaq-100" not in stored_body(outcome)


def test_nasdaq_as_benchmark_is_shown_once(with_nasdaq):
    edit_config('ticker = "TEST"', 'ticker = "QQQ"')
    body = stored_body(service.run_and_save(load_config("config.toml"), DB))
    assert "QQQ · эталон" in body
    assert "tile-reference" not in body  # QQQ уже эталон, второй плитки нет
    assert [s["name"] for s in chart_data(body)["series"] if s.get("market")] == ["QQQ (рынок)"]
