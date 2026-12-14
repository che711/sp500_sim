import pandas as pd
import pytest

from sp500_sim.broker import Broker
from sp500_sim.engine import EngineError, run_strategy
from sp500_sim.strategies import BuyAndHold, SmaTrend

FREE = Broker(commission=0, slippage=0, min_change=0.01)


class Idle:
    def target(self, hist):
        return 0.0


def test_buy_and_hold_without_costs_equals_price_growth(prices):
    # Покупка по открытию 2-го дня, оценка по последнему закрытию
    result = run_strategy(prices, BuyAndHold(), "bh", 10_000, FREE)
    expected = 10_000 * prices["Close"].iloc[-1] / prices["Open"].iloc[1]
    assert result.equity.iloc[-1] == pytest.approx(expected, rel=1e-9)
    assert len(result.trades) == 1


def test_idle_strategy_keeps_cash(prices):
    result = run_strategy(prices, Idle(), "idle", 10_000, FREE)
    assert (result.equity == 10_000).all()
    assert result.trades.empty


def test_costs_reduce_result(prices):
    costly = Broker(commission=0.001, slippage=0.001, min_change=0.01)
    free = run_strategy(prices, SmaTrend(50), "s", 10_000, FREE).equity.iloc[-1]
    paid = run_strategy(prices, SmaTrend(50), "s", 10_000, costly).equity.iloc[-1]
    assert paid < free


def test_order_executes_next_day_at_open(prices):
    result = run_strategy(prices, BuyAndHold(), "bh", 10_000, FREE)
    first = result.trades.iloc[0]
    assert first["date"] == prices.index[1]
    assert first["price"] == pytest.approx(prices["Open"].iloc[1])


def test_strategy_sees_only_past_and_present(prices):
    seen = []

    class Spy:
        def target(self, hist):
            seen.append(hist.index[-1])
            return 0.0

    run_strategy(prices, Spy(), "spy", 10_000, FREE)
    # На шаге i стратегия видит данные ровно до дня i, ни днём позже
    assert seen == list(prices.index)


def test_run_is_reproducible(prices):
    a = run_strategy(prices, SmaTrend(50), "s", 10_000, FREE)
    b = run_strategy(prices, SmaTrend(50), "s", 10_000, FREE)
    assert a.equity.equals(b.equity)
    assert a.trades.equals(b.trades)


@pytest.mark.parametrize("bad", [1.5, -0.1, float("nan"), "много"])
def test_invalid_target_is_rejected(prices, bad):
    class Bad:
        def target(self, hist):
            return bad

    with pytest.raises(EngineError):
        run_strategy(prices, Bad(), "bad", 10_000, FREE)


class Slow:
    """Обёртка без targets(): движок спрашивает target() каждый день."""

    def __init__(self, strategy):
        self.target = strategy.target


@pytest.mark.parametrize("strategy", [BuyAndHold(), SmaTrend(2), SmaTrend(50), SmaTrend(200)])
def test_fast_targets_match_daily_target(prices, strategy):
    fast = strategy.targets(prices).to_numpy()
    daily = [strategy.target(prices.iloc[: i + 1]) for i in range(len(prices))]
    assert list(fast) == daily


def test_fast_and_slow_runs_are_identical(prices):
    costly = Broker(commission=0.001, slippage=0.001, min_change=0.01)
    fast = run_strategy(prices, SmaTrend(50), "s", 10_000, costly)
    slow = run_strategy(prices, Slow(SmaTrend(50)), "s", 10_000, costly)
    assert fast.equity.equals(slow.equity)
    assert fast.trades.equals(slow.trades)


class Fast:
    """Стратегия с targets(), которая считает доли функцией fn(close)."""

    def __init__(self, fn):
        self.fn = fn

    def targets(self, hist):
        return self.fn(hist["Close"])

    def target(self, hist):
        return float(self.targets(hist).iloc[-1])


def test_targets_peeking_into_future_is_rejected(prices):
    # Завтрашняя цена выше сегодняшней: покупаем. Это подглядывание
    tomorrow = Fast(lambda close: (close.shift(-1) > close).astype(float))
    with pytest.raises(EngineError, match="заглядывает в будущее"):
        run_strategy(prices, tomorrow, "t", 10_000, FREE)


def test_targets_using_whole_history_is_rejected(prices):
    # Выше средней за весь период, включая будущее
    whole = Fast(lambda close: (close > close.mean()).astype(float))
    with pytest.raises(EngineError, match="заглядывает в будущее"):
        run_strategy(prices, whole, "w", 10_000, FREE)


def test_targets_must_agree_with_target(prices):
    class Disagree:
        def targets(self, hist):
            return pd.Series(1.0, index=hist.index)

        def target(self, hist):
            return 0.0

    with pytest.raises(EngineError, match="должны совпадать"):
        run_strategy(prices, Disagree(), "d", 10_000, FREE)


@pytest.mark.parametrize(
    "fn, message",
    [
        (lambda close: close * 0 + 1.5, "вне диапазона"),
        (lambda close: close.iloc[1:] * 0, "значений"),
        (lambda close: ["много"] * len(close), "не числа"),
    ],
)
def test_invalid_targets_are_rejected(prices, fn, message):
    with pytest.raises(EngineError, match=message):
        run_strategy(prices, Fast(fn), "bad", 10_000, FREE)
