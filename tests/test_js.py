"""Тесты скрипта графиков (tests/js). Нужны node и jsdom: `cd tests/js && npm install`.
Без них эти тесты пропускаются."""

import shutil
import subprocess
from pathlib import Path

import pytest

from sp500_sim.broker import Broker
from sp500_sim.config import parse_config
from sp500_sim.engine import run_strategy
from sp500_sim.report import build_html
from sp500_sim.strategies import BuyAndHold, SmaTrend

JS = Path(__file__).parent / "js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    NODE is None or not (JS / "node_modules" / "jsdom").exists(),
    reason="нужны node и jsdom (cd tests/js && npm install)",
)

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


def run_node(*args):
    return subprocess.run([NODE, *args], capture_output=True, text=True, timeout=120, cwd=JS)


def test_chart_script_unit_tests():
    result = run_node("--test")
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-1000:]


def test_real_report_becomes_interactive(prices, tmp_path):
    broker = Broker(0.0005, 0.0005, 0.01)
    results = [
        run_strategy(prices, BuyAndHold(), "Купить и держать", 10_000, broker),
        run_strategy(prices, SmaTrend(50), "Тренд SMA-50", 10_000, broker),
    ]
    config = parse_config(
        {
            "strategies": [
                {"name": "Купить и держать", "type": "buy_and_hold"},
                {"name": "Тренд SMA-50", "type": "sma_trend", "n": 50},
            ]
        }
    ).to_dict()
    page = tmp_path / "report.html"
    page.write_text(build_html(results, META, config, run_id=1), encoding="utf-8")
    result = run_node("contract.js", str(page))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK 2" in result.stdout


def test_real_report_with_my_portfolio_has_the_cost_line(stocks, tmp_path):
    from sp500_sim.config import Position
    from sp500_sim.engine import run_holdings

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
    meta = {**META, "ticker": "AAA, BBB", "last_prices": {"AAA": 200.0, "BBB": 60.0}}
    page = tmp_path / "report.html"
    page.write_text(build_html([mine], meta, config), encoding="utf-8")
    result = run_node("contract.js", str(page))
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_stored_script_breaker_in_a_name_does_not_break_the_page(prices, tmp_path):
    broker = Broker(0.0005, 0.0005, 0.01)
    name = "</script><img src=x onerror=alert(1)>"
    results = [run_strategy(prices, BuyAndHold(), name, 10_000, broker)]
    config = parse_config({"strategies": [{"name": name, "type": "buy_and_hold"}]}).to_dict()
    page = tmp_path / "report.html"
    page.write_text(build_html(results, META, config, run_id=1), encoding="utf-8")
    result = run_node("contract.js", str(page))
    assert result.returncode == 0, result.stdout + result.stderr
