import re

from sp500_sim.broker import Broker
from sp500_sim.colors import lighten
from sp500_sim.config import parse_config
from sp500_sim.engine import run_strategy
from sp500_sim.report import build_body, build_html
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


def _build(prices, name="Купить и держать"):
    broker = Broker(0.0005, 0.0005, 0.01)
    results = [
        run_strategy(prices, BuyAndHold(), name, 10_000, broker),
        run_strategy(prices, SmaTrend(50), "SMA", 10_000, broker),
    ]
    config = parse_config(
        {
            "strategies": [
                {"name": name, "type": "buy_and_hold"},
                {"name": "SMA", "type": "sma_trend", "n": 50},
            ]
        }
    ).to_dict()
    return build_html(results, META, config, run_id=7), results


def test_report_has_all_sections(prices):
    page, _ = _build(prices)
    assert "Прогон №7" in page
    assert page.count('class="chart-light"') == 2  # запасные картинки двух графиков
    for heading in ("Итоги", "Капитал", "Просадка", "Доходность по годам", "Сделки"):
        assert heading in page


def test_report_lists_trades(prices):
    page, results = _build(prices)
    assert "Покупка" in page
    assert f"сделок: {len(results[1].trades)}" in page


def test_report_escapes_html_in_names(prices):
    page, _ = _build(prices, name="<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_report_without_run_id(prices):
    broker = Broker(0, 0, 0.01)
    results = [run_strategy(prices, BuyAndHold(), "bh", 10_000, broker)]
    config = parse_config({"strategies": [{"name": "bh", "type": "buy_and_hold"}]}).to_dict()
    assert "не сохранён" in build_html(results, META, config)


def test_report_has_kpi_cards_theme_toggle_and_both_chart_themes(prices):
    page, _ = _build(prices)
    assert page.count('<div class="kpi tile-') == 2
    assert 'id="theme-toggle"' in page
    assert page.count('class="chart-light"') == 2
    assert page.count('class="chart-dark"') == 2


def test_report_is_self_contained(prices):
    page, _ = _build(prices)
    for external in ('src="http', 'href="http', "@import", "url(http"):
        assert external not in page


def test_best_value_is_marked_only_when_there_is_one_leader(prices):
    page, _ = _build(prices)
    assert 'class="num best"' in page  # у разных стратегий итоги разные

    broker = Broker(0.0005, 0.0005, 0.01)
    twins = [
        run_strategy(prices, BuyAndHold(), "первая", 10_000, broker),
        run_strategy(prices, BuyAndHold(), "вторая", 10_000, broker),
    ]
    config = parse_config(
        {
            "strategies": [
                {"name": "первая", "type": "buy_and_hold"},
                {"name": "вторая", "type": "buy_and_hold"},
            ]
        }
    ).to_dict()
    assert 'class="num best"' not in build_body(twins, META, config)


def _with_colors(prices, colors):
    broker = Broker(0.0005, 0.0005, 0.01)
    results = [
        run_strategy(prices, BuyAndHold(), "первая", 10_000, broker),
        run_strategy(prices, SmaTrend(50), "вторая", 10_000, broker),
    ]
    strategies = [
        {"name": "первая", "type": "buy_and_hold", **({"color": colors[0]} if colors[0] else {})},
        {
            "name": "вторая",
            "type": "sma_trend",
            "n": 50,
            **({"color": colors[1]} if colors[1] else {}),
        },
    ]
    config = parse_config({"strategies": strategies}).to_dict()
    return build_body(results, META, config)


def test_custom_color_is_used_for_tile_and_chart_lines(prices):
    body = _with_colors(prices, ["#ff0000", None])
    assert "linear-gradient(135deg,#ff0000" in body  # плитка
    assert body.count("#ff0000") >= 3  # плитка и линии на графиках
    assert '<div class="kpi tile-1"' in body  # у второй стратегии цвета нет: палитра


def test_dark_theme_lightens_custom_color(prices):
    body = _with_colors(prices, ["#800000", None])
    assert "#800000" in body  # светлая тема: как выбрано
    assert lighten("#800000", 0.3) in body  # тёмная тема: светлее


def test_light_custom_color_gets_dark_text(prices):
    assert 'class="kpi on-light"' in _with_colors(prices, ["#ffff00", None])
    assert "on-light" not in _with_colors(prices, ["#7d6fe0", None])


def test_metric_groups_cover_every_metric_once():
    from sp500_sim.metrics import LABELS, METRIC_GROUPS

    keys = [key for _, _, group in METRIC_GROUPS for key in group]
    assert sorted(keys) == sorted(LABELS)


def test_totals_are_grouped_and_years_are_a_heatmap(prices):
    results = [run_strategy(prices, BuyAndHold(), "bh", 10_000, Broker(0, 0, 0.01))]
    config = parse_config({"strategies": [{"name": "bh", "type": "buy_and_hold"}]}).to_dict()
    body = build_body(results, META, config)
    assert body.count('<tr class="group ') == 4
    assert re.search(r'<td class="num heat (pos|neg)" style="--heat:[01]\.\d\d">', body)
