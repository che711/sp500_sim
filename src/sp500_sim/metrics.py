"""Метрики результата."""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252
# Разброс доходности меньше этого считается нулевым: иначе ошибки округления дают
# случайный Sharpe у кривой, которая растёт ровно как деньги под процент
TINY = 1e-12

LABELS = {
    "final_value": "Итог, $",
    "total_return": "Доходность",
    "cagr": "В год (CAGR)",
    "volatility": "Волатильность",
    "max_drawdown": "Макс. просадка",
    "sharpe": "Sharpe",
    "sortino": "Sortino",
    "calmar": "Calmar",
    "beta": "Бета",
    "alpha": "Альфа",
    "exposure": "В рынке",
    "turnover": "Оборот в год",
    "fees": "Комиссии, $",
    "interest": "Проценты, $",
    "n_trades": "Сделок",
}

Metrics = dict[str, float | None]

# Группы метрик в таблице итогов отчёта: (заголовок, css-класс цвета, ключи)
METRIC_GROUPS = [
    ("Доходность", "g-ret", ["final_value", "total_return", "cagr"]),
    ("Риск", "g-risk", ["volatility", "max_drawdown", "sharpe", "sortino", "calmar"]),
    ("Относительно рынка", "g-market", ["beta", "alpha", "exposure"]),
    ("Торговля", "g-trade", ["turnover", "fees", "interest", "n_trades"]),
]

# Столбцы таблицы сравнения прогонов (сайт и командная строка): главное, коротко
COMPARE_COLUMNS = [
    ("final_value", "Итог, $"),
    ("total_return", "Доходность"),
    ("cagr", "В год"),
    ("volatility", "Волатильность"),
    ("max_drawdown", "Просадка"),
    ("sharpe", "Sharpe"),
    ("sortino", "Sortino"),
    ("beta", "Бета"),
    ("exposure", "В рынке"),
    ("n_trades", "Сделок"),
]


def _daily_excess(daily: pd.Series, risk_free: pd.Series | None) -> pd.Series:
    """Дневная доходность сверх доходности денег (безрисковой ставки)."""
    if risk_free is None:
        return daily
    return daily - risk_free.reindex(daily.index).fillna(0.0)


def _beta_alpha(
    excess: pd.Series, benchmark: pd.Series | None, risk_free: pd.Series | None
) -> tuple[float | None, float | None]:
    """Бета и годовая альфа (Йенсена) к эталонной бумаге, обе по доходности сверх денег."""
    if benchmark is None:
        return None, None
    bench = _daily_excess(benchmark.dropna(), risk_free)
    both = pd.concat([excess, bench], axis=1, join="inner").dropna()
    if len(both) < 2:
        return None, None
    s, b = both.iloc[:, 0], both.iloc[:, 1]
    var = float(b.var())
    if var <= 0:
        return None, None
    beta = float(s.cov(b)) / var
    alpha = (float(s.mean()) - beta * float(b.mean())) * TRADING_DAYS
    return beta, alpha


def compute_metrics(
    equity: pd.Series,
    start_cash: float,
    trades: pd.DataFrame | None = None,
    *,
    risk_free: pd.Series | None = None,
    benchmark: pd.Series | None = None,
    exposure: pd.Series | None = None,
    interest: float = 0.0,
) -> Metrics:
    """Метрики кривой капитала.

    risk_free - дневная доходность денег (по тем же датам, что equity): Sharpe, Sortino и
    альфа считаются сверх неё. benchmark - дневная доходность эталонной бумаги для беты и
    альфы. exposure - доля капитала в бумагах по дням. Без них соответствующие метрики
    считаются от нуля (Sharpe, Sortino) или пусты (None: бета, альфа, «в рынке»)."""
    final = float(equity.iloc[-1])
    years = (equity.index[-1] - equity.index[0]).days / 365.25
    if years <= 0:
        cagr = 0.0
    elif final <= 0:
        cagr = -1.0
    else:
        cagr = (final / start_cash) ** (1 / years) - 1

    daily = equity.pct_change().dropna()
    excess = _daily_excess(daily, risk_free)
    enough = len(daily) > 1
    std = float(excess.std()) if enough else 0.0
    sharpe = float(excess.mean() / std * np.sqrt(TRADING_DAYS)) if enough and std > TINY else 0.0
    downside = float(np.sqrt((excess.clip(upper=0) ** 2).mean())) if enough else 0.0
    sortino = 0.0
    if enough and downside > TINY:
        sortino = float(excess.mean() / downside * np.sqrt(TRADING_DAYS))
    volatility = float(daily.std() * np.sqrt(TRADING_DAYS)) if enough else 0.0
    max_drawdown = float((equity / equity.cummax() - 1).min())
    calmar = float(cagr / -max_drawdown) if max_drawdown < 0 else 0.0
    beta, alpha = _beta_alpha(excess, benchmark, risk_free)

    if trades is None or trades.empty:
        n_trades, traded, fees = 0, 0.0, 0.0
    else:
        n_trades = len(trades)
        traded = float((trades["qty"] * trades["price"]).abs().sum())
        fees = float(trades["fee"].sum())
    # Оборот: какая часть капитала в среднем перекладывается за год (покупка и продажа
    # считаются вместе как одна перекладка, поэтому пополам)
    mean_equity = float(equity.mean())
    turnover = traded / 2 / mean_equity / years if years > 0 and mean_equity > 0 else 0.0

    return {
        "final_value": final,
        "total_return": final / start_cash - 1,
        "cagr": float(cagr),
        "volatility": volatility,
        "max_drawdown": max_drawdown,
        "sharpe": sharpe,
        "sortino": sortino,
        "calmar": calmar,
        "beta": beta,
        "alpha": alpha,
        "exposure": float(exposure.mean()) if exposure is not None and len(exposure) else None,
        "turnover": float(turnover),
        "fees": fees,
        "interest": float(interest),
        "n_trades": int(n_trades),
    }


def yearly_returns(equity: pd.Series, start_cash: float) -> pd.Series:
    """Доходность по календарным годам. Первый год считается от стартовых денег."""
    last = equity.groupby(equity.index.year).last()
    prev = last.shift(1)
    prev.iloc[0] = start_cash
    return last / prev - 1


def fmt_money(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ")


def fmt_pct(value: float) -> str:
    percent = round(value * 100, 1)
    return f"{percent + 0.0:.1f}%"  # + 0.0 убирает «-0.0%»


def _ratio(value: float) -> str:
    return f"{value + 0.0:.2f}"


FORMATTERS = {
    "final_value": fmt_money,
    "total_return": fmt_pct,
    "cagr": fmt_pct,
    "volatility": fmt_pct,
    "max_drawdown": fmt_pct,
    "sharpe": _ratio,
    "sortino": _ratio,
    "calmar": _ratio,
    "beta": _ratio,
    "alpha": fmt_pct,
    "exposure": fmt_pct,
    "turnover": lambda v: f"{v + 0.0:.2f}×",
    "fees": fmt_money,
    "interest": fmt_money,
    "n_trades": lambda v: str(int(v)),
}


def format_metric(key: str, value: float | None) -> str:
    """Одна метрика в виде строки для показа; пустая (None, нет в старом прогоне) - «—»."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "—"
    return FORMATTERS[key](value)


def format_metrics(m: Metrics) -> dict[str, str]:
    """Метрики в виде готовых для показа строк, в порядке LABELS."""
    return {label: format_metric(key, m.get(key)) for key, label in LABELS.items()}
