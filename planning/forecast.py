"""Statistical forecast, accuracy on a holdout, consensus forecast and weekly split.

Methods (all written out by hand so the logic is easy to read):
    SNAIVE  seasonal naive - same month last year
    MA3     average of the last three months
    HOLT    Holt's linear trend (damped), for short histories such as a new launch
    HW      Holt-Winters multiplicative seasonality (damped trend), needs 24+ months

For every finished good the method with the lowest WAPE on a six-month holdout
(Jul-Dec 2026) is selected, refitted on the full history and used for Jan-Jul 2027.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from .common import Inputs, split_month_to_weeks, WEEKS

HOLDOUT_START = pd.Period("2026-07", "M")
HIST_END = pd.Period("2026-12", "M")
FORECAST_MONTHS = pd.period_range("2027-01", "2027-07", freq="M")
SEASON = 12


# ---------------------------------------------------------------- methods
def snaive(y: np.ndarray, h: int) -> np.ndarray | None:
    if len(y) < SEASON:
        return None
    return np.array([y[len(y) - SEASON + (i % SEASON)] for i in range(h)])


def ma3(y: np.ndarray, h: int) -> np.ndarray:
    return np.full(h, y[-3:].mean())


def _holt_run(y, a, b, phi):
    level, trend = y[0], (y[min(3, len(y) - 1)] - y[0]) / min(3, len(y) - 1)
    sse = 0.0
    for t in range(1, len(y)):
        f = level + phi * trend
        sse += (y[t] - f) ** 2
        new_level = a * y[t] + (1 - a) * (level + phi * trend)
        trend = b * (new_level - level) + (1 - b) * phi * trend
        level = new_level
    return sse, level, trend


def holt(y: np.ndarray, h: int) -> np.ndarray:
    best = None
    for a, b, phi in itertools.product([0.2, 0.4, 0.6, 0.8], [0.05, 0.1, 0.2], [0.9, 0.95]):
        sse, level, trend = _holt_run(y, a, b, phi)
        if best is None or sse < best[0]:
            best = (sse, level, trend, phi)
    _, level, trend, phi = best
    return np.array([level + sum(phi ** k for k in range(1, i + 2)) * trend for i in range(h)])


def _hw_run(y, a, b, g, phi):
    m = SEASON
    level = y[:m].mean()
    trend = (y[m:2 * m].mean() - y[:m].mean()) / m
    season = list(y[:m] / level)
    sse = 0.0
    for t in range(m, len(y)):
        s = season[t - m]
        f = (level + phi * trend) * s
        sse += (y[t] - f) ** 2
        new_level = a * y[t] / s + (1 - a) * (level + phi * trend)
        trend = b * (new_level - level) + (1 - b) * phi * trend
        season.append(g * y[t] / new_level + (1 - g) * s)
        level = new_level
    return sse, level, trend, season


def holt_winters(y: np.ndarray, h: int) -> np.ndarray | None:
    if len(y) < 2 * SEASON:
        return None
    best = None
    for a, b, g, phi in itertools.product([0.1, 0.2, 0.3, 0.5], [0.01, 0.05], [0.1, 0.3], [0.9, 0.98]):
        sse, level, trend, season = _hw_run(y, a, b, g, phi)
        if best is None or sse < best[0]:
            best = (sse, level, trend, season, phi)
    _, level, trend, season, phi = best
    n = len(y)
    return np.array([(level + sum(phi ** k for k in range(1, i + 2)) * trend) * season[n - SEASON + (i % SEASON)]
                     for i in range(h)])


METHODS = {"SNAIVE": snaive, "MA3": ma3, "HOLT": holt, "HW": holt_winters}


def wape(actual, fc):
    return float(np.abs(actual - fc).sum() / actual.sum()) if actual.sum() else np.nan


def mape(actual, fc):
    mask = actual > 0
    return float(np.mean(np.abs(actual[mask] - fc[mask]) / actual[mask])) if mask.any() else np.nan


def bias(actual, fc):
    """Forecast minus actual, as % of actual. Negative = under-forecast."""
    return float((fc - actual).sum() / actual.sum()) if actual.sum() else np.nan


# ---------------------------------------------------------------- main
def run_forecast(inp: Inputs) -> dict[str, pd.DataFrame]:
    items = inp.items.set_index("item_code")
    fgs = items[items.item_type == "Finished good"]
    nat = (inp.history.assign(p=inp.history.month.dt.to_period("M"))
           .groupby(["item_code", "p"]).qty.sum())
    ov = inp.overrides.assign(p=inp.overrides.month.dt.to_period("M")).set_index(["item_code", "p"])

    fc_rows, acc_rows, cons_rows, fva_rows, wk_rows = [], [], [], [], []
    for code, it in fgs.iterrows():
        s = nat.loc[code]
        s = s[s.index <= HIST_END]
        first = s[s > 0].index.min()
        s = s[s.index >= first]                       # trim months before launch
        discontinued = it.status == "Discontinued"

        train = s[s.index < HOLDOUT_START].values.astype(float)
        actual = s[s.index >= HOLDOUT_START].values.astype(float)
        hold_months = s[s.index >= HOLDOUT_START].index
        results = {}
        if not discontinued:
            for name, fn in METHODS.items():
                f = fn(train, len(actual))
                if f is None:
                    continue
                f = np.maximum(f, 0)
                results[name] = f
                acc_rows.append(dict(item_code=code, method=name, wape=wape(actual, f), mape=mape(actual, f),
                                     bias_pct=bias(actual, f), holdout_actual=actual.sum(), holdout_forecast=f.sum()))
                for p, a, v in zip(hold_months, actual, f):
                    fc_rows.append(dict(item_code=code, month=p.to_timestamp().date(), method=name,
                                        forecast_qty=round(v), actual_qty=a, phase="Holdout"))
            best = min(results, key=lambda k: wape(actual, results[k]))
            for r in acc_rows + fc_rows:
                if r["item_code"] == code:
                    r["selected"] = r["method"] == best

            # forecast value add of the past overrides (holdout period)
            stat = results[best]
            pct = np.array([ov.override_pct.get((code, p), 0.0) for p in hold_months])
            if np.any(pct != 0):
                cons = stat * (1 + pct)
                fva_rows.append(dict(item_code=code, stat_method=best, stat_wape=wape(actual, stat),
                                     consensus_wape=wape(actual, cons), fva_pts=wape(actual, stat) - wape(actual, cons),
                                     stat_bias_pct=bias(actual, stat), consensus_bias_pct=bias(actual, cons),
                                     reason_code=ov.loc[(code, hold_months[pct != 0][0])].reason_code))
            future = np.maximum(METHODS[best](s.values.astype(float), len(FORECAST_MONTHS)), 0)
        else:
            best = "PHASED_OUT"
            future = np.zeros(len(FORECAST_MONTHS))

        monthly = {}
        for p, v in zip(FORECAST_MONTHS, future):
            pct = ov.override_pct.get((code, p), 0.0)
            reason = ov.reason_code.get((code, p), None) if pct else None
            consensus = v * (1 + pct)
            monthly[p] = consensus
            fc_rows.append(dict(item_code=code, month=p.to_timestamp().date(), method=best, forecast_qty=round(v),
                                actual_qty=np.nan, phase="Future", selected=True))
            cons_rows.append(dict(item_code=code, month=p.to_timestamp().date(), stat_method=best,
                                  stat_forecast=round(v), override_pct=pct, reason_code=reason,
                                  consensus_forecast=round(consensus),
                                  consensus_value=round(consensus * it.unit_price, 2)))
        weekly = split_month_to_weeks(monthly)
        for w in WEEKS:
            wk_rows.append(dict(item_code=code, week=w, forecast_qty=round(weekly[w])))

    return dict(
        fact_forecast=pd.DataFrame(fc_rows),
        fact_forecast_accuracy=pd.DataFrame(acc_rows),
        fact_consensus_forecast=pd.DataFrame(cons_rows),
        fact_forecast_value_add=pd.DataFrame(fva_rows),
        fact_weekly_forecast=pd.DataFrame(wk_rows),
    )
