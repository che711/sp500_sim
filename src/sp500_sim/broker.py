"""Брокер: решает, по каким ценам и сколько реально купить или продать."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping

import pandas as pd

from .portfolio import Portfolio

log = logging.getLogger(__name__)


class Broker:
    def __init__(
        self, commission: float, slippage: float, min_change: float, whole_shares: bool = False
    ):
        self.commission = commission
        self.slippage = slippage
        self.min_change = min_change
        self.whole_shares = whole_shares  # покупать и продавать только целые акции

    def _shares(self, qty: float) -> float:
        """Количество, которое реально можно купить или продать: с целыми акциями - вниз до целого.
        Небольшой допуск убирает ошибку округления (2.9999999 -> 3)."""
        return math.floor(qty + 1e-9) if self.whole_shares else qty

    def rebalance(
        self,
        pf: Portfolio,
        date: pd.Timestamp,
        targets: Mapping[str, float],
        opens: Mapping[str, float],
    ) -> None:
        """Приводит доли бумаг в портфеле к целевым (доля от всего портфеля, остальное деньги).
        Исполнение по ценам открытия. Сначала продажи, потом покупки на вырученные деньги.

        Порог min_change касается только подстройки уже открытой позиции. Открыть новую
        позицию (даже с маленькой долей) и закрыть позицию целиком можно всегда, иначе мелкие
        бумаги портфеля не покупались бы вовсе, а при выходе в деньги оставались бы висеть."""
        total = pf.value(opens)
        sells: dict[str, float] = {}
        buys: dict[str, float] = {}
        for ticker, target in targets.items():
            held = pf.positions.get(ticker, 0.0)
            adjusting = held > 0 and target > 0
            if adjusting and abs(target - pf.weight(ticker, opens)) <= self.min_change:
                continue  # слишком мелкое изменение, не торгуем
            delta = target * total / opens[ticker] - held
            if delta > 0:
                buys[ticker] = delta
            else:
                sells[ticker] = -delta

        for ticker, qty in sells.items():
            held = pf.positions.get(ticker, 0.0)
            # Закрываем позицию целиком, а при частичной продаже с целыми акциями - вниз до целого
            qty = held if targets[ticker] == 0 else min(self._shares(qty), held)
            if qty <= 0:
                continue
            price = opens[ticker] * (1 - self.slippage)
            pf.sell(date, ticker, qty, price, qty * price * self.commission)
            log.debug("%s SELL %s %.4f по %.4f", date.date(), ticker, qty, price)

        # Если денег не хватает (комиссии и проскальзывание), все покупки уменьшаются поровну
        cost = {t: opens[t] * (1 + self.slippage) * (1 + self.commission) for t in buys}
        need = sum(qty * cost[t] for t, qty in buys.items())
        scale = min(1.0, pf.cash / need) if need > 0 else 1.0
        for ticker, qty in buys.items():
            qty = self._shares(qty * scale)  # округление вниз только уменьшает расход денег
            if qty <= 0:
                continue
            price = opens[ticker] * (1 + self.slippage)
            pf.buy(date, ticker, qty, price, qty * price * self.commission)
            log.debug("%s BUY %s %.4f по %.4f", date.date(), ticker, qty, price)
