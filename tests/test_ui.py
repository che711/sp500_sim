import json
import re

import numpy as np
import pandas as pd
import pytest

from sp500_sim.broker import Broker
from sp500_sim.config import Position, parse_config
from sp500_sim.engine import run_holdings, run_strategy
from sp500_sim.report import _chart_data, _sparkline, _thin, build_body, build_html
from sp500_sim.strategies import BuyAndHold, SmaTrend

META = {
    "created_at": "2026-01-01T00:00:00+00:00",
    "git_commit": None,
    "ticker": "TEST",
    "data_start": "2020-01-01",
    "data_end": "2021-11-12",
    "data_rows": 500,
    "data_hash": "deadbeef",
    "data_fetched_at": "2026-01-01T00:00:00+00:00",
}


def build(prices, name="Купить и держать"):
    broker = Broker(0.0005, 0.0005, 0.01)
    results = [
        run_strategy(prices, BuyAndHold(), name, 10_000, broker),
        run_strategy(prices, SmaTrend(50), "Тренд SMA-50", 10_000, broker),
    ]
    config = parse_config(
        {
            "strategies": [
                {"name": name, "type": "buy_and_hold", "color": "#ff8800"},
                {"name": "Тренд SMA-50", "type": "sma_trend", "n": 50},
            ]
        }
    ).to_dict()
    return results, config


def chart_data(body):
    match = re.search(
        r'<script type="application/json" class="chart-data">(.*?)</script>', body, re.S
    )
    assert match, "данные графиков не найдены"
    return json.loads(match.group(1))


# ------------------------------------------------------------- данные графиков


def test_chart_data_has_dates_as_days_and_values_for_every_series(prices):
    results, config = build(prices)
    data = chart_data(build_body(results, META, config))
    assert len(data["series"]) == 2
    days = data["dates"]
    assert days == sorted(days) and len(days) == len(prices)
    assert days[0] == (prices.index[0] - pd.Timestamp("1970-01-01")).days
    for series, result in zip(data["series"], results, strict=True):
        assert len(series["values"]) == len(days)
        assert series["values"][-1] == pytest.approx(result.equity.iloc[-1], abs=0.01)
        assert series["name"] == result.name


def test_chart_data_carries_both_theme_colors(prices):
    results, config = build(prices)
    first, second = chart_data(build_body(results, META, config))["series"]
    assert first["light"] == "#ff8800"  # свой цвет как выбран
    assert first["dark"] != first["light"]  # в тёмной теме светлее
    assert second["light"] != second["dark"]  # цвет из палитры


def test_cost_is_only_on_the_portfolio_series(stocks):
    positions = [Position("AAA", 10, 100), Position("BBB", 20, 50)]
    mine = run_holdings({t: stocks[t] for t in ("AAA", "BBB")}, positions, "Мой портфель")
    config = parse_config(
        {
            "my_portfolio": {
                "positions": [
                    {"ticker": "AAA", "qty": 10, "avg_price": 100},
                    {"ticker": "BBB", "qty": 20, "avg_price": 50},
                ]
            }
        }
    ).to_dict()
    data = chart_data(build_body([mine], {**META, "ticker": "AAA, BBB"}, config))
    assert data["series"][0]["cost"] == pytest.approx(10 * 100 + 20 * 50)


def test_no_cost_without_my_portfolio(prices):
    results, config = build(prices)
    assert all(s["cost"] is None for s in chart_data(build_body(results, META, config))["series"])


def test_a_name_cannot_close_the_data_script(prices):
    results, config = build(prices, name="</script><b>x</b>")
    body = build_body(results, META, config)
    assert body.count("<script") == 1 and body.count("</script>") == 1
    assert (
        chart_data(body)["series"][0]["name"] == "</script><b>x</b>"
    )  # после чтения JSON исходное


def test_chart_data_is_small_enough_for_a_page(prices):
    results, config = build(prices)
    payload = _chart_data(results, [None, None], None)
    assert len(payload) < 40 * len(prices) * len(results)


# --------------------------------------------------------- контейнеры и запас


def test_charts_have_live_container_and_static_fallback(prices):
    results, config = build(prices)
    body = build_body(results, META, config)
    for kind in ("equity", "drawdown"):
        assert f'<div class="chart" data-chart="{kind}"><div class="chart-live"></div>' in body
    assert body.count('class="chart-fallback"') == 2
    assert body.count('class="chart-light"') == 2 and body.count('class="chart-dark"') == 2


def test_standalone_report_embeds_the_script_and_stays_self_contained(prices):
    results, config = build(prices)
    page = build_html(results, META, config, run_id=1)
    assert "SimCharts" in page
    for external in ('src="http', 'href="http', "@import", "url(http"):
        assert external not in page


# -------------------------------------------------------------- прореживание


def test_thin_keeps_everything_when_there_are_few_points():
    assert list(_thin(np.array([1.0, 2.0, 3.0]), limit=700)) == [0, 1, 2]


def test_thin_keeps_extremes_and_ends():
    y = np.sin(np.arange(20_000) / 40.0)
    y[5000], y[12_345] = 7.0, -7.0
    keep = _thin(y, limit=500)
    assert len(keep) <= 2 * 500 + 2
    assert 5000 in keep and 12_345 in keep and keep[0] == 0 and keep[-1] == len(y) - 1
    assert list(keep) == sorted(set(keep))


def test_fallback_charts_are_much_lighter_for_long_history(prices):
    long_index = pd.bdate_range("2000-01-03", periods=6000)
    rng = np.random.default_rng(3)
    close = 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, 6000))
    frame = pd.DataFrame(
        {"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1.0},
        index=long_index,
    )
    broker = Broker(0.0005, 0.0005, 0.01)
    results = [run_strategy(frame, BuyAndHold(), "a", 10_000, broker)]
    config = parse_config({"strategies": [{"name": "a", "type": "buy_and_hold"}]}).to_dict()
    body = build_body(results, {**META, "data_start": "2000-01-03"}, config)
    assert len(body) < 900_000  # раньше четыре картинки по всем точкам весили заметно больше


# --------------------------------------------------------------- мини-графики


def test_every_tile_has_a_sparkline(prices):
    results, config = build(prices)
    body = build_body(results, META, config)
    assert body.count('class="spark"') == 2
    points = re.search(r'<polyline points="([^"]+)"', body).group(1).split()
    assert len(points) == 48
    ys = [float(p.split(",")[1]) for p in points]
    assert all(0 <= y <= 30 for y in ys)


def test_sparkline_follows_the_curve_and_handles_tiny_input():
    rising = _sparkline(pd.Series(np.arange(1.0, 101.0)))
    ys = [float(p.split(",")[1]) for p in re.search(r'points="([^"]+)"', rising).group(1).split()]
    assert ys[0] > ys[-1]  # растёт: конец выше начала (в SVG y вниз)
    assert _sparkline(pd.Series([1.0])) == ""
    flat = _sparkline(pd.Series([5.0] * 10))
    assert "nan" not in flat.lower()


# ------------------------------------------------------------------- меню


def test_section_menu_links_point_to_existing_sections(prices):
    results, config = build(prices)
    body = build_body(results, META, config)
    hrefs = re.findall(r'<nav class="section-nav".*?</nav>', body, re.S)
    assert len(hrefs) == 1
    targets = re.findall(r'href="#([\w-]+)"', hrefs[0])
    assert targets == [
        "sec-overview",
        "sec-totals",
        "sec-equity",
        "sec-drawdown",
        "sec-years",
        "sec-trades",
        "sec-params",
    ]
    for target in targets:
        assert f'<section id="{target}">' in body


def test_menu_has_positions_only_with_my_portfolio(stocks):
    positions = [Position("AAA", 10, 100)]
    mine = run_holdings({"AAA": stocks["AAA"]}, positions, "Мой портфель")
    config = parse_config(
        {"my_portfolio": {"positions": [{"ticker": "AAA", "qty": 10, "avg_price": 100}]}}
    ).to_dict()
    body = build_body([mine], {**META, "ticker": "AAA"}, config)
    assert 'href="#sec-positions"' in body and '<section id="sec-positions">' in body


def test_headings_keep_their_plain_form(prices):
    results, config = build(prices)
    body = build_body(results, META, config)
    for heading in (
        "Итоги",
        "Капитал",
        "Просадка",
        "Доходность по годам",
        "Сделки",
        "Параметры прогона",
    ):
        assert f"<h2>{heading}</h2>" in body
