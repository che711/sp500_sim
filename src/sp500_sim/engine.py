"""Главный цикл: идёт по дням, спрашивает стратегию, отдаёт приказы брокеру."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np
import pandas as pd

from .broker import Broker
from .config import Position
from .errors import SimError
from .metrics import Metrics, compute_metrics
from .portfolio import Portfolio
from .strategies import Strategy

log = logging.getLogger(__name__)

TRADE_COLUMNS = ["date", "ticker", "side", "qty", "price", "fee"]


class EngineError(SimError):
    """Стратегия вернула недопустимое значение."""


@dataclass
class RunResult:
    name: str
    equity: pd.Series  # стоимость портфеля по закрытиям
    trades: pd.DataFrame  # колонки TRADE_COLUMNS
    start_cash: float
    exposure: pd.Series | None = None  # доля капитала в бумагах по закрытиям
    risk_free: pd.Series | None = None  # дневная доходность денег
    benchmark: pd.Series | None = None  # дневная доходность эталонной бумаги (для беты)
    interest: float = 0.0  # всего начислено процентов на деньги
    saved_metrics: dict[str, Any] | None = None  # метрики, прочитанные из базы

    @cached_property
    def metrics(self) -> Metrics:
        if self.saved_metrics is not None:
            return self.saved_metrics
        return compute_metrics(
            self.equity,
            self.start_cash,
            self.trades,
            risk_free=self.risk_free,
            benchmark=self.benchmark,
            exposure=self.exposure,
            interest=self.interest,
        )


def cash_returns(index: pd.DatetimeIndex, rates: pd.Series | None) -> pd.Series | None:
    """Дневная доходность денег по годовой ставке rates (доля, по тем же датам, что index).

    Проценты за день i начисляются по ставке, известной на закрытии дня i-1, за все
    календарные дни между ними (выходные тоже). Первый день - без процентов."""
    if rates is None:
        return None
    days = index.to_series().diff().dt.days.fillna(0).to_numpy()
    previous = rates.shift(1).fillna(0.0).to_numpy(dtype=float)
    return pd.Series((1 + previous) ** (days / 365) - 1, index=index, name="risk_free")


def _check_target(value: object, name: str, day: pd.Timestamp) -> float:
    try:
        weight = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise EngineError(f"{name}, {day.date()}: стратегия вернула не число: {value!r}") from None
    if math.isnan(weight) or not 0.0 <= weight <= 1.0:
        raise EngineError(f"{name}, {day.date()}: доля акций {weight} вне диапазона 0..1")
    return weight


CAUSALITY_CHECKS = 4  # сколько обрезанных историй проверяется у стратегии с targets()


def _check_targets(values: object, index: pd.Index, name: str) -> np.ndarray:
    """Доли от targets(): по одной на каждый день index, числа от 0 до 1."""
    try:
        weights = np.asarray(values, dtype=float).reshape(-1)
    except (TypeError, ValueError):
        raise EngineError(f"{name}: targets() вернула не числа") from None
    if len(weights) != len(index):
        raise EngineError(
            f"{name}: targets() вернула {len(weights)} значений, а дней в истории {len(index)}"
        )
    bad = np.flatnonzero(np.isnan(weights) | (weights < 0.0) | (weights > 1.0))
    if bad.size:
        i = bad[0]
        raise EngineError(f"{name}, {index[i].date()}: доля акций {weights[i]} вне диапазона 0..1")
    return weights


def _all_targets(strategy: Strategy, view: pd.DataFrame, name: str) -> np.ndarray | None:
    """Доли акций сразу на все дни, если у стратегии есть быстрый метод targets(); иначе None.

    Значение дня i должно зависеть только от цен до дня i включительно. Это проверяется: на
    нескольких обрезанных историях targets() должна дать те же значения, что и на полной, а её
    последнее значение - совпасть с обычным target() на той же истории."""
    targets = getattr(strategy, "targets", None)
    if targets is None:
        return None
    full = _check_targets(targets(view), view.index, name)
    n = len(view)
    cuts = sorted({max(1, n * j // (CAUSALITY_CHECKS + 1)) for j in range(1, CAUSALITY_CHECKS + 1)})
    for k in cuts:
        part = view.iloc[:k]
        try:
            head = np.asarray(targets(part), dtype=float).reshape(-1)
        except (TypeError, ValueError):
            raise EngineError(f"{name}: targets() вернула не числа") from None
        differs = np.flatnonzero(~np.isclose(head, full[:k], rtol=0.0, atol=1e-9))
        if len(head) != k or differs.size:
            day = view.index[differs[0] if differs.size else k - 1]
            raise EngineError(
                f"{name}, {day.date()}: targets() заглядывает в будущее: с историей до "
                f"{view.index[k - 1].date()} доля другая, чем с полной историей"
            )
        single = _check_target(strategy.target(part), name, view.index[k - 1])
        if abs(single - full[k - 1]) > 1e-9:
            raise EngineError(
                f"{name}, {view.index[k - 1].date()}: target() даёт долю {single}, "
                f"а targets() {full[k - 1]}; они должны совпадать"
            )
    return full


def basket_frame(frames: Mapping[str, pd.DataFrame], weights: Mapping[str, float]) -> pd.DataFrame:
    """Цены портфеля как одной «бумаги»: так стратегия видит набор тикеров.

    Это индекс набора с постоянными весами (старт = 100). Каждая строка считается только по
    данным этого дня и предыдущего, будущего в ней нет. У портфеля из одной бумаги
    возвращаются её собственные цены."""
    tickers = list(weights)
    if len(tickers) == 1:
        return frames[tickers[0]]
    w = pd.Series(weights)[tickers]
    close = pd.DataFrame({t: frames[t]["Close"] for t in tickers})
    open_ = pd.DataFrame({t: frames[t]["Open"] for t in tickers})
    prev = close.shift(1)
    index_close = 100 * (1 + ((close / prev - 1) * w).sum(axis=1)).cumprod()
    index_open = index_close.shift(1) * (1 + ((open_ / prev - 1) * w).sum(axis=1))
    index_open.iloc[0] = 100.0
    return pd.DataFrame(
        {
            "Open": index_open,
            "High": np.maximum(index_open, index_close),
            "Low": np.minimum(index_open, index_close),
            "Close": index_close,
            "Volume": sum(frames[t]["Volume"] for t in tickers),
        }
    )


def _rebalance_due(mode: str, previous: pd.Timestamp, day: pd.Timestamp) -> bool:
    """Наступил ли новый месяц, квартал или год по сравнению с прошлым торговым днём."""
    if mode == "monthly":
        return (previous.year, previous.month) != (day.year, day.month)
    if mode == "quarterly":
        return (previous.year, previous.quarter) != (day.year, day.quarter)
    if mode == "yearly":
        return previous.year != day.year
    return False


def run_portfolio(
    assets: Mapping[str, pd.DataFrame],
    weights: Mapping[str, float],
    strategy: Strategy,
    name: str,
    start_cash: float,
    broker: Broker,
    rebalance: str = "never",
    *,
    risk_free: pd.Series | None = None,
    benchmark: pd.Series | None = None,
) -> RunResult:
    """Решение принимается по закрытию дня i, исполняется по открытию дня i+1.
    Стратегия получает только историю до дня i включительно, будущее ей недоступно.
    Если у стратегии есть targets(), доли считаются одним вызовом на всю историю (быстро), а
    то, что будущее в них не попало, проверяется (см. _all_targets).

    weights - доли бумаг в портфеле (в сумме 1). Стратегия отдаёт одно число от 0 до 1:
    какая часть денег сейчас в портфеле. Когда оно меняется, все бумаги приводятся к
    своим долям. Иначе веса остаются как есть и подтягиваются к целевым только по
    расписанию rebalance (never, monthly, quarterly, yearly).

    risk_free - дневная доходность денег (см. cash_returns): на свободные деньги каждое утро
    до торговли начисляются проценты. benchmark - дневная доходность эталона, только для
    метрик (бета, альфа)."""
    tickers = list(weights)
    frames = {t: assets[t] for t in tickers}
    index = frames[tickers[0]].index
    opens = {t: frames[t]["Open"].to_numpy(dtype=float) for t in tickers}
    closes = {t: frames[t]["Close"].to_numpy(dtype=float) for t in tickers}
    view = basket_frame(frames, weights)

    planned = _all_targets(strategy, view, name)
    growth = None if risk_free is None else (1 + risk_free.reindex(index).fillna(0.0)).to_numpy()

    pf = Portfolio(start_cash)
    equity: list[float] = []
    exposure: list[float] = []
    wanted: float | None = None
    applied: float | None = None

    for i, day in enumerate(index):
        if growth is not None:
            pf.accrue(growth[i])
        if wanted is not None:
            due = (
                applied is None or wanted != applied or _rebalance_due(rebalance, index[i - 1], day)
            )
            if due:
                targets = {t: wanted * weights[t] for t in tickers}
                broker.rebalance(pf, day, targets, {t: opens[t][i] for t in tickers})
                applied = wanted
        prices = {t: closes[t][i] for t in tickers}
        total = pf.value(prices)
        equity.append(total)
        exposure.append((total - pf.cash) / total if total > 0 else 0.0)
        if planned is not None:
            wanted = float(planned[i])
        else:
            wanted = _check_target(strategy.target(view.iloc[: i + 1]), name, day)

    trades = pd.DataFrame(
        [(t.date, t.ticker, t.side, t.qty, t.price, t.fee) for t in pf.trades],
        columns=TRADE_COLUMNS,
    )
    log.info("%s: сделок %d, итог %.2f", name, len(trades), equity[-1])
    return RunResult(
        name=name,
        equity=pd.Series(equity, index=index, name="equity"),
        trades=trades,
        start_cash=start_cash,
        exposure=pd.Series(exposure, index=index, name="exposure"),
        risk_free=risk_free,
        benchmark=benchmark,
        interest=pf.interest,
    )


def run_strategy(
    df: pd.DataFrame, strategy: Strategy, name: str, start_cash: float, broker: Broker
) -> RunResult:
    """Одна бумага целиком (ticker в сделках пустой)."""
    return run_portfolio({"": df}, {"": 1.0}, strategy, name, start_cash, broker)


def run_holdings(
    frames: Mapping[str, pd.DataFrame],
    positions: list[Position],
    name: str,
    *,
    risk_free: pd.Series | None = None,
    benchmark: pd.Series | None = None,
) -> RunResult:
    """Как менялась бы стоимость ваших нынешних акций в прошлом: количество на цену.

    Сделок нет: количество акций считается неизменным. Цены берутся из данных, курсы валют не
    учитываются. Результат не ваша фактическая доходность: раньше эти акции могли быть не у вас.
    Средняя цена покупки на кривую не влияет, она нужна для вложенной суммы и прибыли."""
    index = next(iter(frames.values())).index
    total = pd.Series(0.0, index=index)
    for position in positions:
        total = total + position.qty * frames[position.ticker]["Close"]
    log.info("%s: стоимость сейчас %.2f", name, total.iloc[-1])
    return RunResult(
        name=name,
        equity=total.rename("equity"),
        trades=pd.DataFrame(columns=TRADE_COLUMNS),
        start_cash=float(total.iloc[0]),
        exposure=pd.Series(1.0, index=index, name="exposure"),  # денег нет, всё в акциях
        risk_free=risk_free,
        benchmark=benchmark,
    )
