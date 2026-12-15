"""Один прогон целиком: данные -> стратегии -> результаты."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .broker import Broker
from .config import TBILL, Config, StrategyConfig, needed_tickers
from .data import (
    RATE_TICKER,
    DataError,
    PriceData,
    align,
    fingerprint_many,
    load_many,
    load_prices,
    load_rates,
    rates_on,
)
from .engine import RunResult, cash_returns, run_holdings, run_portfolio
from .market import REFERENCES, Market
from .storage import RunMeta
from .strategies import REGISTRY

log = logging.getLogger(__name__)


PACKAGE_DIR = Path(__file__).resolve().parent
# Индексы, которые показываются в каждом прогоне рядом с эталоном рынка
REFERENCE_TICKERS: tuple[str, ...] = tuple(REFERENCES)


def git_commit(repo_dir: str | Path = PACKAGE_DIR) -> str | None:
    """Короткий хеш коммита кода симулятора; с '+dirty', если есть незакоммиченные изменения.

    git запускается в папке пакета, а не в текущей: иначе при запуске из другого каталога
    записался бы коммит чужого репозитория. Вне git-репозитория возвращает None."""
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return sha + ("+dirty" if dirty else "")


def strategy_weights(sc: StrategyConfig, config: Config) -> dict[str, float]:
    """Доли бумаг стратегии (в сумме 1). Без своего портфеля - бумага из раздела [data]."""
    if not sc.portfolio:
        return {config.data.ticker: 1.0}
    total = sum(sc.portfolio.values())
    return {ticker: weight / total for ticker, weight in sc.portfolio.items()}


def _cash_rates(
    config: Config, index: pd.DatetimeIndex, refresh: bool
) -> tuple[pd.Series | None, PriceData | None]:
    """Годовая ставка на деньги по дням и, для T-bills, загруженный ряд ставки."""
    rate = config.run.cash_rate
    if rate == TBILL:
        loaded = load_rates(config.data, refresh=refresh)
        return rates_on(index, loaded.df), loaded
    if rate:
        return pd.Series(float(rate), index=index, name="cash_rate"), None
    return None, None


def _outside(
    config: Config, ticker: str, index: pd.DatetimeIndex, refresh: bool
) -> PriceData | None:
    """Цены бумаги, которую не торгует ни одна стратегия (эталон рынка, Nasdaq-100).

    Её дни подгоняются к дням прогона (пропуск - последняя известная цена), чтобы она не
    сжимала период стратегий. Если цен нет или они начинаются позже прогона, её не будет:
    прогон из-за этого не останавливается."""
    try:
        loaded = load_prices(replace(config.data, ticker=ticker), refresh=refresh)
    except (DataError, OSError) as exc:
        log.warning("%s не загружен, раздел «Рынок» будет без него: %s", ticker, exc)
        return None
    df = loaded.df.reindex(index.union(loaded.df.index)).ffill().reindex(index)
    if df["Close"].isna().any():
        log.warning("У %s нет цен с начала периода %s, его не будет", ticker, index[0].date())
        return None
    return PriceData(df=df, fetched_at=loaded.fetched_at, source=loaded.source)


def _benchmark(
    config: Config, frames: dict[str, pd.DataFrame], index: pd.DatetimeIndex, refresh: bool
) -> PriceData | None:
    """Бумага из [data] как эталон рынка, если её не торгует ни одна стратегия."""
    bench = config.data.ticker
    return None if bench in frames else _outside(config, bench, index, refresh)


def _references(
    config: Config, frames: dict[str, pd.DataFrame], index: pd.DatetimeIndex, refresh: bool
) -> dict[str, pd.Series]:
    """Цены закрытия индексов для сравнения (Nasdaq-100) по дням прогона.

    Они только показываются в разделе «Рынок» и на графиках: на результаты стратегий не
    влияют, поэтому в отпечаток данных не входят."""
    out = {}
    for ticker in REFERENCE_TICKERS:
        if ticker == config.data.ticker:
            continue  # эталон уже есть
        if ticker in frames:
            out[ticker] = frames[ticker]["Close"].rename(ticker)
        elif (loaded := _outside(config, ticker, index, refresh)) is not None:
            out[ticker] = loaded.df["Close"].rename(ticker)
    return out


def execute(config: Config, refresh: bool = False) -> tuple[RunMeta, list[RunResult], Market]:
    """Прогон целиком. Возвращает описание прогона, результаты (сначала «Мой портфель», потом
    стратегии) и цены закрытия бумаг: первой идёт эталон рынка из [data], если он есть."""
    mine = config.my_portfolio
    positions = mine.positions if mine else []
    tickers = needed_tickers(config.data, config.strategies, positions)
    loaded = load_many(config.data, tickers, refresh=refresh)
    # Все стратегии считаются на одном и том же периоде, иначе их нельзя сравнивать
    frames = align({t: p.df for t, p in loaded.items()})
    index = frames[tickers[0]].index
    rates, rate_data = _cash_rates(config, index, refresh)
    risk_free = cash_returns(index, rates)
    bench = config.data.ticker
    extra = _benchmark(config, frames, index, refresh)
    # Ставка и эталон тоже входят в отпечаток данных: от них зависят проценты, бета и альфа
    printed = dict(frames)
    if extra is not None:
        printed[bench] = extra.df
    if rate_data is not None:
        printed[RATE_TICKER] = rate_data.df
    fp = fingerprint_many(printed)
    market: Market = {t: df["Close"].rename(t) for t, df in frames.items()}
    if extra is not None:
        market[bench] = extra.df["Close"].rename(bench)
    references = _references(config, frames, index, refresh)
    # Порядок: эталон, индексы для сравнения, остальные бумаги прогона
    first = {t: market[t] for t in [bench] if t in market} | references
    market = first | {t: c for t, c in market.items() if t not in first}
    # Бета и альфа считаются к бумаге из [data]
    benchmark = market[bench].pct_change() if bench in market else None
    broker = Broker(
        commission=config.broker.commission,
        slippage=config.broker.slippage,
        min_change=config.broker.min_change,
        whole_shares=config.broker.whole_shares,
    )

    results = []
    if mine:
        results.append(
            run_holdings(
                frames, mine.positions, mine.name, risk_free=risk_free, benchmark=benchmark
            )
        )
    for sc in config.strategies:
        weights = strategy_weights(sc, config)
        strategy = REGISTRY[sc.type](**sc.params)
        results.append(
            run_portfolio(
                {t: frames[t] for t in weights},
                weights,
                strategy,
                sc.name,
                config.run.cash,
                broker,
                sc.rebalance,
                risk_free=risk_free,
                benchmark=benchmark,
            )
        )

    meta = RunMeta(
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        git_commit=git_commit(),
        ticker=", ".join(tickers),
        data_start=str(fp["start"]),
        data_end=str(fp["end"]),
        data_rows=int(fp["rows"]),
        data_hash=str(fp["hash"]),
        data_fetched_at=min(
            p.fetched_at for p in [*loaded.values(), *(x for x in (rate_data, extra) if x)]
        ),
        last_prices={t: float(frames[t]["Close"].iloc[-1]) for t in tickers},
    )
    return meta, results, market
