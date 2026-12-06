import numpy as np
import pandas as pd
import pytest

from sp500_sim.metrics import compute_metrics, format_metrics, yearly_returns


def _series(values, start="2020-01-01"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="D"))


def test_max_drawdown():
    m = compute_metrics(_series([100, 120, 60, 90]), 100)
    assert m["max_drawdown"] == pytest.approx(-0.5)
    assert m["total_return"] == pytest.approx(-0.1)


def test_cagr_of_doubling_in_one_year():
    equity = pd.Series([100.0, 200.0], index=pd.to_datetime(["2020-01-01", "2021-01-01"]))
    assert compute_metrics(equity, 100)["cagr"] == pytest.approx(1.0, abs=0.01)


def test_flat_equity_has_zero_sharpe():
    assert compute_metrics(_series([100] * 10), 100)["sharpe"] == 0.0


def test_yearly_returns():
    equity = pd.Series(
        [100.0, 110.0, 99.0],
        index=pd.to_datetime(["2020-06-01", "2020-12-31", "2021-12-31"]),
    )
    yearly = yearly_returns(equity, 100)
    assert yearly[2020] == pytest.approx(0.10)
    assert yearly[2021] == pytest.approx(-0.10)


def _bdays(values, start="2020-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_sharpe_is_measured_above_cash_rate():
    # Капитал растёт ровно как деньги под процент: сверх ставки ничего не заработано
    rf = _bdays([0.0] + [0.0002] * 99)
    equity = 100 * (1 + rf).cumprod()
    m = compute_metrics(equity, 100, risk_free=rf)
    assert m["sharpe"] == pytest.approx(0.0, abs=1e-6)


def test_cash_rate_lowers_sharpe_by_excess_return():
    rng = np.random.default_rng(2)
    rf = _bdays([0.0] + [0.0002] * 299)
    daily = rf + _bdays([0.0] + list(rng.normal(0.0003, 0.01, 299)))
    equity = 100 * (1 + daily).cumprod()
    excess = (daily - rf).iloc[1:]
    expected = excess.mean() / excess.std() * np.sqrt(252)
    assert compute_metrics(equity, 100, risk_free=rf)["sharpe"] == pytest.approx(expected)
    assert compute_metrics(equity, 100)["sharpe"] > expected


def test_beta_and_alpha_against_itself():
    rng = np.random.default_rng(3)
    daily = _bdays(rng.normal(0.0005, 0.01, 300))
    equity = 100 * (1 + daily).cumprod()
    m = compute_metrics(equity, 100, benchmark=equity.pct_change())
    assert m["beta"] == pytest.approx(1.0)
    assert m["alpha"] == pytest.approx(0.0, abs=1e-9)


def test_half_invested_has_half_beta():
    rng = np.random.default_rng(4)
    bench = _bdays(rng.normal(0.0005, 0.01, 300))
    equity = 100 * (1 + bench / 2).cumprod()
    assert compute_metrics(equity, 100, benchmark=bench)["beta"] == pytest.approx(0.5, abs=0.01)


def test_sortino_volatility_and_calmar():
    equity = _bdays([100, 110, 99, 108.9, 98.01])
    m = compute_metrics(equity, 100)
    daily = equity.pct_change().dropna()
    assert m["volatility"] == pytest.approx(daily.std() * np.sqrt(252))
    downside = np.sqrt((daily.clip(upper=0) ** 2).mean())
    assert m["sortino"] == pytest.approx(daily.mean() / downside * np.sqrt(252))
    assert m["calmar"] == pytest.approx(m["cagr"] / -m["max_drawdown"])


def test_exposure_turnover_and_fees():
    equity = pd.Series([100.0, 100.0], index=pd.to_datetime(["2020-01-01", "2021-01-01"]))
    trades = pd.DataFrame(
        {"qty": [1.0, 1.0], "price": [100.0, 100.0], "fee": [0.1, 0.2]},
    )
    exposure = pd.Series([1.0, 0.5], index=equity.index)
    m = compute_metrics(equity, 100, trades, exposure=exposure)
    assert m["exposure"] == pytest.approx(0.75)
    assert m["turnover"] == pytest.approx(1.0, rel=0.01)  # купили и продали весь капитал за год
    assert m["fees"] == pytest.approx(0.3)
    assert m["n_trades"] == 2


def test_missing_inputs_give_empty_metrics():
    m = compute_metrics(_series([100, 101, 102]), 100)
    assert m["beta"] is None and m["alpha"] is None and m["exposure"] is None
    assert format_metrics(m)["Бета"] == "—"
