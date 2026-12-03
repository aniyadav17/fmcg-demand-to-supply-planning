"""Master production schedule for finished goods (weekly buckets).

For every finished good and week:
    demand            = max(forecast, customer orders) inside the demand fence (weeks 1-4),
                        forecast after it
    projected before  = projected last week + scheduled receipts - demand
    MPS receipt       = only from week 3 (outside the frozen fence): when projected before
                        falls below safety stock, add whole filling runs (lot_qty) to get back to it
    projected         = projected before + MPS receipt
    MPS release       = MPS receipt moved back by the production lead time (1 week)

Safety stock = safety-stock weeks (by ABC class) x average weekly forecast over the horizon.
Available-to-promise (ATP) is the discrete, no-look-ahead version.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .common import (DEMAND_FENCE_WEEKS, FROZEN_WEEKS, HORIZON, WEEKS, Inputs, fence, round_up, week_start)


def run_mps(inp: Inputs, weekly_forecast: pd.DataFrame) -> dict[str, pd.DataFrame]:
    items = inp.items.set_index("item_code")
    fgs = items[items.item_type == "Finished good"]
    fc = weekly_forecast.pivot(index="item_code", columns="week", values="forecast_qty")
    orders = inp.customer_orders.pivot_table(index="item_code", columns="week", values="qty", aggfunc="sum")
    onhand = inp.stock.set_index("item_code").on_hand_qty
    sched = inp.open_prod.pivot_table(index="item_code", columns="due_week", values="qty", aggfunc="sum")

    rows, planned, exc = [], [], []
    n = 1
    for code, it in fgs.iterrows():
        f = np.array([fc.loc[code].get(w, 0.0) for w in WEEKS], dtype=float)
        o = np.array([orders.loc[code].get(w, 0.0) if code in orders.index else 0.0 for w in WEEKS])
        o = np.nan_to_num(o)
        s = np.array([sched.loc[code].get(w, 0.0) if code in sched.index else 0.0 for w in WEEKS])
        s = np.nan_to_num(s)
        ss = round(it.safety_stock_weeks * f.mean()) if f.mean() > 0 else 0
        lot = float(it.lot_qty)
        lt = int(it.lead_time_weeks)

        proj = float(onhand.get(code, 0))
        receipts = np.zeros(HORIZON)
        recs = []
        for i, w in enumerate(WEEKS):
            demand = max(f[i], o[i]) if w <= DEMAND_FENCE_WEEKS else f[i]
            before = proj + s[i] - demand
            mps = 0.0
            if w > FROZEN_WEEKS and before < ss:
                mps = round_up(ss - before, lot)
            proj = before + mps
            receipts[i] = mps
            recs.append(dict(item_code=code, week=w, week_start=week_start(w), fence=fence(w),
                             forecast_qty=f[i], customer_orders=o[i], demand_qty=demand,
                             scheduled_receipt=s[i], projected_before_mps=before, mps_receipt=mps,
                             projected_available=proj, safety_stock=ss,
                             below_safety_stock=proj < ss, stock_out=proj < 0))
            if mps > 0:
                planned.append(dict(order_id=f"PL-FG-{n:04d}", item_code=code, order_type="MPS production",
                                    supplier_code=None, work_centre=it.work_centre, qty=mps,
                                    release_week=w - lt, due_week=w, past_due_release=(w - lt) < 1))
                n += 1
            # exceptions inside the frozen fence (MPS cannot change there)
            if w <= FROZEN_WEEKS and proj < 0:
                exc.append(dict(item_code=code, week=w, exception_type="Frozen fence stock-out", severity="High",
                                qty=-proj, message=f"Projected stock-out of {-proj:,.0f} pcs in week {w}, inside "
                                f"the frozen fence. Firm orders cannot cover demand; needs a schedule change "
                                f"or allocation of customer orders."))
            elif w <= FROZEN_WEEKS and proj < ss:
                exc.append(dict(item_code=code, week=w, exception_type="Frozen fence below safety stock",
                                severity="Medium", qty=ss - proj,
                                message=f"Projected stock {proj:,.0f} below safety stock {ss:,.0f} in week {w} "
                                        f"(frozen fence)."))
            if w <= DEMAND_FENCE_WEEKS and f[i] > 0 and o[i] > 1.10 * f[i]:
                exc.append(dict(item_code=code, week=w, exception_type="Orders exceed forecast", severity="Medium",
                                qty=o[i] - f[i], message=f"Booked orders {o[i]:,.0f} are {o[i] / f[i] - 1:.0%} above "
                                f"forecast {f[i]:,.0f} in week {w}; demand plan may be too low."))

        # releases and ATP
        for i, r in enumerate(recs):
            nxt = i + lt
            r["mps_release"] = receipts[nxt] if nxt < HORIZON else 0.0
        _atp(recs, float(onhand.get(code, 0)))
        rows.extend(recs)

    mps = pd.DataFrame(rows)
    mps["mps_value"] = mps.mps_receipt * mps.item_code.map(items.std_cost)
    return dict(fact_mps=mps, planned_fg=pd.DataFrame(planned), exceptions_mps=pd.DataFrame(exc))


def _atp(recs: list[dict], onhand: float) -> None:
    """Discrete ATP: each receipt week covers customer orders until the next receipt week."""
    supply_weeks = [0] + [i for i, r in enumerate(recs) if i > 0 and (r["scheduled_receipt"] + r["mps_receipt"]) > 0]
    atp = {}
    for k, start in enumerate(supply_weeks):
        end = supply_weeks[k + 1] if k + 1 < len(supply_weeks) else len(recs)
        supply = recs[start]["scheduled_receipt"] + recs[start]["mps_receipt"] + (onhand if start == 0 else 0)
        committed = sum(recs[j]["customer_orders"] for j in range(start, end))
        atp[start] = supply - committed
    # a negative ATP borrows from the earlier supply week
    keys = sorted(atp)
    for idx in range(len(keys) - 1, 0, -1):
        if atp[keys[idx]] < 0:
            atp[keys[idx - 1]] += atp[keys[idx]]
            atp[keys[idx]] = 0
    for i, r in enumerate(recs):
        r["atp"] = atp.get(i, np.nan) if i in atp else np.nan
