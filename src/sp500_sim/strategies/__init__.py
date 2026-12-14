"""Стратегии. Чтобы добавить свою: напишите класс с методом target(hist)
и внесите его в REGISTRY, тогда её можно указывать в config.toml по имени type.

У класса можно задать title (название для людей, его видно в форме сайта) и name_template
(имя стратегии в отчёте, если name не указан; в фигурных скобках - параметры, например
"Тренд SMA-{n}")."""

import inspect
from typing import Any

from .base import Strategy
from .buy_and_hold import BuyAndHold
from .sma_trend import SmaTrend

REGISTRY: dict[str, type] = {
    "buy_and_hold": BuyAndHold,
    "sma_trend": SmaTrend,
}


def defaults(type_: str) -> dict[str, Any]:
    """Параметры стратегии со значениями по умолчанию."""
    return {
        p.name: p.default
        for p in inspect.signature(REGISTRY[type_].__init__).parameters.values()
        if p.name != "self" and p.default is not inspect.Parameter.empty
    }


def title(type_: str) -> str:
    """Название стратегии для людей: «Купить и держать» вместо buy_and_hold."""
    return getattr(REGISTRY[type_], "title", type_)


def default_name(type_: str, params: dict[str, Any] | None = None) -> str:
    """Имя стратегии в отчёте, если пользователь его не задал."""
    template = getattr(REGISTRY[type_], "name_template", None)
    if template is None:
        return title(type_)
    try:
        return template.format(**{**defaults(type_), **(params or {})})
    except (KeyError, IndexError, ValueError):
        return title(type_)


__all__ = ["REGISTRY", "BuyAndHold", "SmaTrend", "Strategy", "default_name", "defaults", "title"]
