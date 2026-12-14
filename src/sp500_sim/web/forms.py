"""Разбор форм и JSON с сайта: введённые строки -> проверенные настройки.

Сайт не даёт пользователю выбирать пути (папку кэша и папку результатов):
их задаёт сервер. Стратегии можно выбирать только из списка REGISTRY, свой код
сайт не принимает."""

from __future__ import annotations

import inspect
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Any

from ..config import MAX_PORTFOLIO_ASSETS, TBILL, Config, collect_config, parse_config
from ..report import PALETTES
from ..strategies import REGISTRY, default_name, defaults, title

MAX_STRATEGIES = 6
MAX_PARAMS_LENGTH = 200

# Комиссию и проскальзывание в форме вводят в процентах, в настройках они долями
PERCENT_LIMITS = {"commission": 10, "slippage": 10, "min_change": 100}


def default_color(index: int) -> str:
    """Цвет строки стратегии по умолчанию: тот же, что в палитре отчёта."""
    palette = PALETTES["light"]
    return palette[index % len(palette)]


@dataclass
class StrategyRow:
    type: str = ""
    name: str = ""
    params: str = ""
    color: str = ""
    portfolio: str = ""  # «AAPL 40, MSFT 60»; пусто - бумага из раздела «Данные»
    rebalance: str = ""  # пусто - как в настройках по умолчанию (never)


@dataclass
class HoldingRow:
    """Строка «Моего портфеля»: тикер, сколько акций и средняя цена покупки одной акции."""

    ticker: str = ""
    qty: str = ""
    price: str = ""


def _plain(number: float) -> str:
    """Число без экспоненты и лишних нулей: 1900.0 -> '1900', 0.5 -> '0.5'."""
    return f"{number:.6f}".rstrip("0").rstrip(".")


@dataclass
class FormValues:
    ticker: str = ""
    start: str = ""
    end: str = ""
    cash: str = ""
    commission: str = ""
    slippage: str = ""
    min_change: str = ""
    # Доходность денег: none, tbill или fixed (тогда ставка в cash_rate, в процентах).
    # Пустой режим (старые формы) - режим угадывается по тексту cash_rate.
    cash_rate_mode: str = ""
    cash_rate: str = ""
    whole_shares: bool = False
    refresh: bool = False
    strategies: list[StrategyRow] = field(default_factory=list)
    holdings: list[HoldingRow] = field(default_factory=list)
    portfolio_color: str = ""

    @classmethod
    def from_config(cls, config: Config) -> FormValues:
        return cls(
            ticker=config.data.ticker,
            start=config.data.start,
            end=config.data.end or "",
            cash=_plain(config.run.cash),
            commission=_percent(config.broker.commission),
            slippage=_percent(config.broker.slippage),
            min_change=_percent(config.broker.min_change),
            cash_rate_mode=_cash_rate_mode(config.run.cash_rate),
            cash_rate="" if config.run.cash_rate in (TBILL, 0) else _percent(config.run.cash_rate),
            whole_shares=config.broker.whole_shares,
            strategies=[
                StrategyRow(
                    type=s.type,
                    name=s.name,
                    params=format_params(s.params),
                    color=s.color or default_color(i),
                    portfolio=format_portfolio(s.portfolio),
                    rebalance=s.rebalance,
                )
                for i, s in enumerate(config.strategies)
            ],
            holdings=[
                HoldingRow(p.ticker, _plain(p.qty), _plain(p.avg_price))
                for p in (config.my_portfolio.positions if config.my_portfolio else [])
            ],
            portfolio_color=(config.my_portfolio.color if config.my_portfolio else None) or "",
        )

    @classmethod
    def from_form(cls, form: Any) -> FormValues:
        def text(key: str) -> str:
            return str(form.get(key, "")).strip()

        rows = zip_longest(
            form.getlist("strategy_type"),
            form.getlist("strategy_name"),
            form.getlist("strategy_params"),
            form.getlist("strategy_color"),
            form.getlist("strategy_portfolio"),
            form.getlist("strategy_rebalance"),
            fillvalue="",
        )
        holdings = zip_longest(
            form.getlist("holding_ticker"),
            form.getlist("holding_qty"),
            form.getlist("holding_price"),
            fillvalue="",
        )
        return cls(
            ticker=text("ticker"),
            start=text("start"),
            end=text("end"),
            cash=text("cash"),
            commission=text("commission"),
            slippage=text("slippage"),
            min_change=text("min_change"),
            cash_rate_mode=text("cash_rate_mode"),
            cash_rate=text("cash_rate"),
            whole_shares=form.get("whole_shares") is not None,
            refresh=form.get("refresh") is not None,
            strategies=[StrategyRow(*(str(x).strip() for x in row)) for row in rows],
            holdings=[HoldingRow(*(str(x).strip() for x in row)) for row in holdings],
            portfolio_color=text("portfolio_color"),
        )


def _percent(fraction: float) -> str:
    return f"{fraction * 100:.6g}"


def _cash_rate_mode(rate: float | str) -> str:
    if rate == TBILL:
        return TBILL
    return "fixed" if rate else "none"


def _parse_cash_rate(values: FormValues, errors: dict[str, str]) -> float | str | None:
    """Доходность денег из формы. Своя ставка вводится в процентах годовых (3 или 3,5)."""
    mode, text = values.cash_rate_mode, values.cash_rate.strip()
    if mode == "none":
        return 0.0
    if mode == TBILL:
        return TBILL
    if not mode:  # старая форма без переключателя: текст или пусто
        word = text.lower().replace("-", "").replace(" ", "")
        if word in (TBILL, "tbills"):
            return TBILL
        if not word:
            return 0.0
    elif mode != "fixed":
        errors["cash_rate"] = "выберите: нет, T-bills или своя ставка"
        return None
    percent = _number(text, "cash_rate", {})
    if percent is None:
        errors["cash_rate"] = "нужно число в процентах, например 3"
        return None
    return percent / 100


def format_params(params: Mapping[str, Any]) -> str:
    return ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in params.items())


def parse_params(text: str) -> dict[str, Any]:
    """'n=200, k=0.5' -> {'n': 200, 'k': 0.5}. Значения читаются как JSON, иначе строкой."""
    text = text.strip()
    if len(text) > MAX_PARAMS_LENGTH:
        raise ValueError("слишком длинная строка")
    params: dict[str, Any] = {}
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        key, sep, value = (x.strip() for x in part.partition("="))
        if not sep or not key.isidentifier() or not value:
            raise ValueError("параметры пишутся так: n=200, k=0.5")
        if key in ("type", "name"):
            raise ValueError(f"{key} задаётся в отдельном поле")
        if key in params:
            raise ValueError(f"параметр {key} указан дважды")
        try:
            params[key] = json.loads(value)
        except json.JSONDecodeError:
            params[key] = value
    return params


def format_portfolio(portfolio: Mapping[str, float] | None) -> str:
    return ", ".join(f"{t} {w:.6g}" for t, w in portfolio.items()) if portfolio else ""


_PORTFOLIO_ITEM = re.compile(r"([A-Za-z0-9.^=_-]+)(?:\s*[:\s]\s*(\d+(?:[.,]\d+)?)\s*%?)?")


def parse_portfolio(text: str) -> dict[str, float]:
    """'AAPL 40, MSFT 60' -> {'AAPL': 40.0, 'MSFT': 60.0}. Без весов ('AAPL, MSFT') все бумаги
    получают поровну. Тикеры отделяются запятой, точкой с запятой или переводом строки."""
    parts = [p.strip() for p in re.split(r"[,;\n]+", text) if p.strip()]
    if not parts:
        return {}
    if len(parts) > MAX_PORTFOLIO_ASSETS:
        raise ValueError(f"в портфеле не больше {MAX_PORTFOLIO_ASSETS} бумаг")
    items: list[tuple[str, str | None]] = []
    for part in parts:
        if re.fullmatch(r"\d+(\.\d+)?%?", part):
            raise ValueError("дробный вес пишется через точку (33.5), а бумаги разделяются запятой")
        match = _PORTFOLIO_ITEM.fullmatch(part)
        if not match:
            raise ValueError("пишите так: AAPL 40, MSFT 30, SPY 30 или просто AAPL, MSFT")
        items.append((match.group(1).upper(), match.group(2)))
    tickers = [t for t, _ in items]
    if len(set(tickers)) != len(tickers):
        raise ValueError("тикер указан дважды")
    given = [w for _, w in items if w is not None]
    if not given:
        return {t: 100 / len(tickers) for t in tickers}  # поровну
    if len(given) != len(items):
        raise ValueError("вес нужно указать у всех бумаг или ни у одной (тогда поровну)")
    return {t: float(w.replace(",", ".")) for t, w in items}  # type: ignore[union-attr]


def _number(text: str, name: str, errors: dict[str, str]) -> float | None:
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        errors[name] = "нужно число"
        return None
    return value


def parse_form(
    values: FormValues, *, cache_dir: str, output_dir: str
) -> tuple[Config | None, dict[str, str]]:
    """Возвращает (настройки, ошибки). Ошибки - словарь «имя поля -> текст», показывается под полем.
    Ключ strategy.N - строка стратегии с номером N, ключ form - общая ошибка."""
    errors: dict[str, str] = {}
    data: dict[str, Any] = {"ticker": values.ticker, "start": values.start, "cache_dir": cache_dir}
    if values.end:
        data["end"] = values.end
    raw: dict[str, Any] = {
        "data": data,
        "broker": {},
        "run": {},
        "output": {"dir": output_dir},
        "strategies": [],
    }

    cash = _number(values.cash, "cash", errors)
    if cash is not None:
        raw["run"]["cash"] = cash
    for name in PERCENT_LIMITS:
        percent = _number(getattr(values, name), name, errors)
        if percent is not None:
            raw["broker"][name] = percent / 100
    raw["broker"]["whole_shares"] = values.whole_shares
    cash_rate = _parse_cash_rate(values, errors)
    if cash_rate is not None:
        raw["run"]["cash_rate"] = cash_rate

    filled = [
        h for h in values.holdings if h.ticker or h.qty or h.price
    ]  # пустые строки пропускаем
    positions: list[dict[str, Any]] = []
    for i, row in enumerate(filled):
        item: dict[str, Any] = {"ticker": row.ticker}
        for key, label in (("qty", "количество"), ("price", "стоимость позиции")):
            number = _number(getattr(row, key), "_tmp", {})
            if number is None:
                errors.setdefault(f"holding.{i}", f"{label}: нужно число")
            else:
                item["avg_price" if key == "price" else key] = number
        positions.append(item)
    if positions:
        raw["my_portfolio"] = {"positions": positions}
        if values.portfolio_color:
            raw["my_portfolio"]["color"] = values.portfolio_color

    if not values.strategies and not positions:
        errors["form"] = "Добавьте хотя бы одну стратегию или позицию портфеля"
    elif len(values.strategies) > MAX_STRATEGIES:
        errors["form"] = f"Стратегий не больше {MAX_STRATEGIES}"
    for i, row in enumerate(values.strategies[:MAX_STRATEGIES]):
        item: dict[str, Any] = {"type": row.type}
        if row.name:
            item["name"] = row.name
        if row.color:
            item["color"] = row.color
        try:
            item.update(parse_params(row.params))
        except ValueError as exc:
            errors[f"strategy.{i}"] = str(exc)
        try:
            portfolio = parse_portfolio(row.portfolio)
        except ValueError as exc:
            errors.setdefault(f"strategy.{i}", f"портфель: {exc}")
        else:
            if portfolio:
                item["portfolio"] = portfolio
        if row.rebalance:
            item["rebalance"] = row.rebalance
        raw["strategies"].append(item)

    config, config_errors = collect_config(raw)
    for exc in config_errors:
        where = exc.field or ""
        if where == "my_portfolio.color":
            key = "portfolio_color"
        elif where.startswith("my_portfolio."):
            key = "holding." + where.split(".")[1]
        elif where.startswith("strategies."):
            key = "strategy." + where.split(".")[1]
        elif where.startswith(("data.", "broker.", "run.")):
            key = where.split(".", 1)[1]
        else:
            key = "form"
        detail = exc.detail
        if key in PERCENT_LIMITS:
            detail = f"нужно число не меньше 0 и меньше {PERCENT_LIMITS[key]} %"
        elif key == "cash_rate":
            detail = "нужно число от 0 до 50 % годовых"
        errors.setdefault(key, detail)

    if errors or config is None:
        return None, errors
    return config, {}


def config_from_api(
    raw: Any, *, cache_dir: str, output_dir: str
) -> tuple[Config | None, list[str]]:
    """Настройки из JSON. Те же разделы, что в config.toml, но без output и data.cache_dir."""
    if not isinstance(raw, dict):
        return None, ["Ожидается JSON-объект с настройками"]
    errors = []
    data = raw.get("data", {})
    if not isinstance(data, dict):
        return None, ["[data] должна быть объектом"]
    if "output" in raw:
        errors.append("раздел output задаётся на сервере")
    if "cache_dir" in data:
        errors.append("data.cache_dir задаётся на сервере")
    if errors:
        return None, errors

    full = {**raw, "data": {**data, "cache_dir": cache_dir}, "output": {"dir": output_dir}}
    config, config_errors = collect_config(full)
    if config is None:
        return None, [str(e) for e in config_errors]
    if len(config.strategies) > MAX_STRATEGIES:
        return None, [f"Стратегий не больше {MAX_STRATEGIES}"]
    return config, []


def config_from_stored(stored: dict[str, Any]) -> Config:
    """Настройки из сохранённого прогона (для кнопки «повторить с этими настройками»).
    В базе параметры стратегии лежат во вложенном поле params, а при чтении они плоские."""
    strategies = []
    for s in stored["strategies"]:
        item = {"name": s["name"], "type": s["type"], **s["params"]}
        if s.get("color"):  # в прогонах, сохранённых раньше, цвета нет
            item["color"] = s["color"]
        if s.get("portfolio"):  # и портфеля тоже
            item["portfolio"] = s["portfolio"]
            item["rebalance"] = s.get("rebalance", "never")
        strategies.append(item)
    raw = {**stored, "strategies": strategies}
    if not raw.get("my_portfolio"):
        raw.pop("my_portfolio", None)
    return parse_config(raw)


def strategy_catalog() -> list[dict[str, str]]:
    """Список доступных стратегий для формы: тип, название для людей, описание, имя по умолчанию
    и параметры со значениями по умолчанию."""
    catalog = []
    for type_ in sorted(REGISTRY, key=title):
        doc = (inspect.getdoc(REGISTRY[type_]) or "").splitlines()
        params = [f"{k}={json.dumps(v)}" for k, v in defaults(type_).items()]
        catalog.append(
            {
                "type": type_,
                "title": title(type_),
                "doc": doc[0] if doc else "",
                "name": default_name(type_),
                "params": ", ".join(params) or "без параметров",
            }
        )
    return catalog
