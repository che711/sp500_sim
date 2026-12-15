"""Как вели себя сами бумаги прогона, без стратегий: рост, просадка, лучший и худший год.

Цены здесь - цены закрытия из данных. У фондов вроде SPY они скорректированы на дивиденды,
поэтому рост включает дивиденды; у индекса ^GSPC дивидендов нет."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .metrics import compute_metrics, yearly_returns

# Цены закрытия бумаг прогона по тем же дням, что и кривые стратегий. Первой идёт бумага из
# раздела [data] (эталон рынка), если она есть.
Market = dict[str, pd.Series]

# Индексы для сравнения: они есть в каждом прогоне, даже если их не торгует ни одна стратегия.
# QQQ - фонд на Nasdaq-100 (как SPY на S&P 500, цены с дивидендами).
REFERENCES = {"QQQ": "Nasdaq-100"}

# Какой индекс повторяет бумага: для подписей в отчёте
INDEX_NAMES = {
    "SPY": "S&P 500",
    "VOO": "S&P 500",
    "IVV": "S&P 500",
    "^GSPC": "S&P 500",
    "QQQ": "Nasdaq-100",
    "QQQM": "Nasdaq-100",
    "^NDX": "Nasdaq-100",
}


def as_equity(close: pd.Series, start_cash: float) -> pd.Series:
    """Сколько стоили бы start_cash, вложенные в бумагу в первый день, без комиссий."""
    return close / close.iloc[0] * start_cash


def drawdown_dates(close: pd.Series) -> dict[str, Any]:
    """Самая глубокая просадка: глубина, день пика перед ней, день дна и день, когда цена снова
    дошла до пика (None, если не дошла до конца данных)."""
    peaks = close.cummax()
    depth = close / peaks - 1
    trough = depth.idxmin()
    peak = close.loc[:trough].idxmax()
    after = close.loc[trough:]
    back = after[after >= close.loc[peak]]
    return {
        "depth": float(depth.min()),
        "peak": peak,
        "trough": trough,
        "recovered": back.index[0] if len(back) else None,
    }


def ticker_stats(close: pd.Series) -> dict[str, Any]:
    """Сводка по одной бумаге за период."""
    m = compute_metrics(close, float(close.iloc[0]))
    years = yearly_returns(close, float(close.iloc[0]))
    return {
        "first": float(close.iloc[0]),
        "last": float(close.iloc[-1]),
        "total_return": m["total_return"],
        "cagr": m["cagr"],
        "volatility": m["volatility"],
        "drawdown": drawdown_dates(close),
        "best_year": (int(years.idxmax()), float(years.max())),
        "worst_year": (int(years.idxmin()), float(years.min())),
    }
