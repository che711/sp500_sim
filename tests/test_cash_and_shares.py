"""Доходность денег (cash_rate), целые акции (whole_shares) и новые метрики от начала до конца."""

import json
import re
import sqlite3

import numpy as np
import pandas as pd
import pytest

from sp500_sim import data, storage
from sp500_sim.broker import Broker
from sp500_sim.compare import config_diff
from sp500_sim.config import ConfigError, DataConfig, default_config, load_config, parse_config
from sp500_sim.data import DataError, cache_file, rates_on, validate_rates
from sp500_sim.engine import cash_returns, run_strategy
from sp500_sim.portfolio import Portfolio
from sp500_sim.runner import execute
from sp500_sim.strategies import BuyAndHold
from sp500_sim.web.forms import FormValues, parse_form

FREE = Broker(commission=0, slippage=0, min_change=0.01)
STRATEGIES = {"strategies": [{"name": "bh", "type": "buy_and_hold"}]}
DAY = pd.Timestamp("2024-01-02")


class Idle:
    def target(self, hist):
        return 0.0


# ------------------------------------------------------------------ брокер


def test_whole_shares_rounds_purchase_down():
    pf = Portfolio(1000)
    Broker(0, 0, 0.01, whole_shares=True).rebalance(pf, DAY, {"A": 1.0}, {"A": 300.0})
    assert pf.positions["A"] == 3
    assert pf.cash == pytest.approx(100)


def test_whole_shares_buys_nothing_when_one_share_is_too_expensive():
    pf = Portfolio(100)
    Broker(0, 0, 0.01, whole_shares=True).rebalance(pf, DAY, {"A": 1.0}, {"A": 300.0})
    assert pf.trades == [] and pf.cash == 100


def test_whole_shares_with_costs_never_overspends():
    pf = Portfolio(1000)
    broker = Broker(0.01, 0.01, 0, whole_shares=True)
    broker.rebalance(pf, DAY, {"A": 0.5, "B": 0.5}, {"A": 49.0, "B": 7.0})
    assert pf.cash >= 0
    assert all(float(q).is_integer() for q in pf.positions.values())


def test_whole_shares_exit_sells_everything():
    pf = Portfolio(0)
    pf.positions["A"] = 7
    Broker(0, 0, 0.01, whole_shares=True).rebalance(pf, DAY, {"A": 0.0}, {"A": 10.0})
    assert pf.positions["A"] == 0 and pf.cash == pytest.approx(70)


# ------------------------------------------------------------------ движок


def test_cash_returns_use_calendar_days_and_previous_rate():
    index = pd.to_datetime(["2024-01-05", "2024-01-08", "2024-01-09"])  # пятница, понедельник
    rates = pd.Series([0.05, 0.10, 0.10], index=index)
    rf = cash_returns(index, rates)
    assert rf.iloc[0] == 0
    assert rf.iloc[1] == pytest.approx(1.05 ** (3 / 365) - 1)  # за выходные, по ставке пятницы
    assert rf.iloc[2] == pytest.approx(1.10 ** (1 / 365) - 1)


def test_idle_cash_earns_interest(prices):
    rf = cash_returns(prices.index, pd.Series(0.04, index=prices.index))
    result = run_strategy_with_rate(prices, Idle(), rf)
    years = (prices.index[-1] - prices.index[0]).days / 365
    assert result.equity.iloc[-1] == pytest.approx(10_000 * 1.04**years)
    assert result.interest == pytest.approx(result.equity.iloc[-1] - 10_000)
    assert result.metrics["exposure"] == 0
    assert result.metrics["sharpe"] == pytest.approx(0, abs=1e-6)  # ровно ставка, сверх неё 0


def test_fully_invested_earns_almost_no_interest(prices):
    rf = cash_returns(prices.index, pd.Series(0.04, index=prices.index))
    result = run_strategy_with_rate(prices, BuyAndHold(), rf)
    plain = run_strategy(prices, BuyAndHold(), "bh", 10_000, FREE)
    # Проценты только за первый день, пока деньги ещё не вложены
    assert result.interest < 10
    assert result.equity.iloc[-1] == pytest.approx(plain.equity.iloc[-1], rel=1e-3)
    assert result.metrics["exposure"] > 0.99


def run_strategy_with_rate(prices, strategy, rf):
    from sp500_sim.engine import run_portfolio

    return run_portfolio({"": prices}, {"": 1.0}, strategy, "x", 10_000, FREE, risk_free=rf)


# ---------------------------------------------------------------- настройки


def test_cash_rate_and_whole_shares_are_read():
    config = parse_config(
        {
            **STRATEGIES,
            "run": {"cash_rate": "tbill"},
            "broker": {"whole_shares": True},
        }
    )
    assert config.run.cash_rate == "tbill"
    assert config.broker.whole_shares is True


@pytest.mark.parametrize("rate", [-0.01, 0.5, "TBILL", "3%", True])
def test_bad_cash_rate(rate):
    with pytest.raises(ConfigError, match="cash_rate"):
        parse_config({**STRATEGIES, "run": {"cash_rate": rate}})


def test_bad_whole_shares():
    with pytest.raises(ConfigError, match="whole_shares"):
        parse_config({**STRATEGIES, "broker": {"whole_shares": "yes"}})


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", 0.0), ("3", 0.03), ("2,5", 0.025), ("tbill", "tbill"), ("T-Bills", "tbill")],
)
def test_form_cash_rate(text, expected):
    values = FormValues.from_config(default_config())
    values.cash_rate_mode = ""  # старая форма без переключателя: режим по тексту
    values.cash_rate = text
    config, errors = parse_form(values, cache_dir="data", output_dir="results")
    assert errors == {}
    assert config.run.cash_rate == pytest.approx(expected) if expected != "tbill" else "tbill"


@pytest.mark.parametrize("text", ["abc", "80"])
def test_form_bad_cash_rate(text):
    values = FormValues.from_config(default_config())
    values.cash_rate_mode = "fixed"
    values.cash_rate = text
    config, errors = parse_form(values, cache_dir="data", output_dir="results")
    assert config is None and "cash_rate" in errors


def test_form_roundtrip_keeps_new_settings():
    config = parse_config(
        {**STRATEGIES, "run": {"cash_rate": 0.03}, "broker": {"whole_shares": True}}
    )
    values = FormValues.from_config(config)
    assert (values.cash_rate_mode, values.cash_rate, values.whole_shares) == ("fixed", "3", True)
    parsed, errors = parse_form(values, cache_dir="data", output_dir="results")
    assert errors == {} and parsed.run == config.run and parsed.broker == config.broker


# ------------------------------------------------------------------- ставка


def _irx(index, values):
    return pd.DataFrame(
        {"Open": values, "High": values, "Low": values, "Close": values, "Volume": 0}, index=index
    )


def test_rates_may_be_zero_or_negative():
    validate_rates(_irx(pd.bdate_range("2020-01-01", periods=3), [0.0, -0.1, 0.05]))


def test_absurd_rate_is_rejected():
    with pytest.raises(DataError):
        validate_rates(_irx(pd.bdate_range("2020-01-01", periods=3), [1.0, 2.0, 500.0]))


def test_rates_on_fills_missing_bond_market_days():
    trading = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"])
    irx = _irx(pd.to_datetime(["2020-01-03", "2020-01-07"]), [2.0, 3.0])
    rate = rates_on(trading, irx)
    # 2 января ставки ещё нет - берётся первая; 6 января рынок облигаций закрыт - прошлая
    assert rate.tolist() == pytest.approx([0.02, 0.02, 0.02, 0.03])


# --------------------------------------------------------- прогон целиком


def _with_tbill(project, prices, rate=4.0):
    text = (project / "config.toml").read_text(encoding="utf-8")
    text = text.replace("cash = 10000", 'cash = 10000\ncash_rate = "tbill"')
    (project / "config.toml").write_text(text, encoding="utf-8")
    cfg = DataConfig(ticker=data.RATE_TICKER, start="2020-01-01", end="2022-01-01")
    _irx(prices.index, np.full(len(prices), rate)).to_csv(cache_file(cfg), index_label="Date")


def test_tbill_run_uses_cached_rates_and_changes_fingerprint(project, prices):
    plain_meta, plain, _ = execute(load_config("config.toml"))
    _with_tbill(project, prices)
    meta, results, _ = execute(load_config("config.toml"))
    assert meta.data_hash != plain_meta.data_hash  # ставка входит в отпечаток данных
    assert meta.ticker == plain_meta.ticker  # но не в список бумаг
    sma = results[1]
    assert sma.interest > 0  # SMA часть времени в деньгах и получает проценты
    assert sma.equity.iloc[-1] > plain[1].equity.iloc[-1]
    assert sma.metrics["sharpe"] < plain[1].metrics["sharpe"] + 0.5
    assert results[0].metrics["beta"] == pytest.approx(1.0, abs=0.02)  # купить и держать TEST


def test_metrics_survive_saving(project, prices):
    _with_tbill(project, prices)
    meta, results, _ = execute(load_config("config.toml"))
    config = load_config("config.toml").to_dict()
    with storage.connect("results/results.db") as conn:
        run_id = storage.save_run(conn, meta, config, results)
        run = storage.load_run(conn, run_id)
        table = storage.metrics_table(conn, [run_id])
        api = storage.load_results(conn, run_id)
    for original, restored in zip(results, run.results, strict=True):
        assert restored.metrics == pytest.approx(original.metrics, nan_ok=True)
    assert table["beta"].iloc[0] == pytest.approx(results[0].metrics["beta"])
    assert api[1]["exposure"] == pytest.approx(results[1].metrics["exposure"])


def test_version_4_database_gets_metrics_column(tmp_path):
    path = tmp_path / "v4.db"
    with storage.connect(path) as conn:
        conn.execute("ALTER TABLE results DROP COLUMN metrics_json")
        conn.execute("PRAGMA user_version = 4")
        config = parse_config({"strategies": [{"name": "bh", "type": "buy_and_hold"}]}).to_dict()
        conn.execute(
            "INSERT INTO runs (id, created_at, ticker, config_json, data_start, data_end)"
            " VALUES (1, 'x', 'SPY', ?, '2020-01-01', '2020-01-03')",
            (json.dumps(config),),
        )
        conn.execute("INSERT INTO results VALUES (1, 'bh', 11000, 0.1, 0.1, -0.05, 1.2, 1)")
        conn.commit()
    conn = storage.connect(path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == storage.SCHEMA_VERSION
        row = storage.metrics_table(conn, [1]).iloc[0]
        assert row["sharpe"] == 1.2
        assert row["beta"] is None or np.isnan(row["beta"])  # у старого прогона беты нет
    finally:
        conn.close()
    assert sqlite3.connect(path).execute("SELECT metrics_json FROM results").fetchone() == (None,)


def test_old_runs_do_not_differ_by_new_default_settings():
    new = parse_config({"strategies": [{"name": "bh", "type": "buy_and_hold"}]}).to_dict()
    old = json.loads(json.dumps(new))
    del old["run"]["cash_rate"], old["broker"]["whole_shares"]
    meta = {"git_commit": "abc", "data_hash": "cafe"}
    assert config_diff({1: (meta, old), 2: (meta, new)}) == {}
    new["run"]["cash_rate"] = "tbill"
    assert set(config_diff({1: (meta, old), 2: (meta, new)})) == {"run.cash_rate"}


@pytest.mark.parametrize(
    ("mode", "text", "expected"),
    [("none", "7", 0.0), ("tbill", "", "tbill"), ("fixed", "2.5", 0.025)],
)
def test_form_cash_rate_switch(mode, text, expected):
    values = FormValues.from_config(default_config())
    values.cash_rate_mode, values.cash_rate = mode, text
    config, errors = parse_form(values, cache_dir="data", output_dir="results")
    assert errors == {}
    assert config.run.cash_rate == expected


def test_form_shows_cash_rate_switch(web):
    page = web.get("/").text
    radios = re.findall(
        r'<input type="radio" name="cash_rate_mode" value="(\w+)"\s*(checked)?', page
    )
    assert radios == [("none", "checked"), ("tbill", ""), ("fixed", "")]  # в config.toml ставки нет
    assert re.search(r'id="cash-rate-box"[^>]*hidden', page)  # поле ставки скрыто
    response = web.post(
        "/runs",
        data={
            "ticker": "TEST",
            "start": "2020-01-01",
            "end": "2022-01-01",
            "cash": "10000",
            "commission": "0.05",
            "slippage": "0.05",
            "min_change": "1",
            "cash_rate_mode": "fixed",
            "cash_rate": "4",
            "whole_shares": "on",
            "strategy_type": "buy_and_hold",
            "strategy_name": "bh",
        },
    )
    assert response.status_code == 303
    info = web.get("/api/runs/1").json()
    assert info["config"]["run"]["cash_rate"] == pytest.approx(0.04)
    assert info["config"]["broker"]["whole_shares"] is True
