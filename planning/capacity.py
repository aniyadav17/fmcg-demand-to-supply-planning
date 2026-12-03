"""Rough-cut capacity check per work centre and week.

Filling lines: hours = order qty / run rate + set-up hours, for MPS planned orders (in their
release week) and for open production orders due in week 2 (filled in week 1).
Vessels: hours = number of batches x hours per batch, for bulk planned orders.
"""
from __future__ import annotations

import math

import pandas as pd

from .common import WEEKS, Inputs, week_start


def run_capacity(inp: Inputs, planned_orders: pd.DataFrame) -> dict[str, pd.DataFrame]:
    routing = inp.routing.set_index("item_code")
    load = []
    orders = planned_orders[planned_orders.order_type.isin(["MPS production", "Production"])]
    for o in orders.itertuples():
        r = routing.loc[o.item_code]
        wk = max(1, int(o.release_week))
        if pd.notna(r.run_rate_per_hour):
            hrs = o.qty / r.run_rate_per_hour + r.setup_hours
        else:
            hrs = math.ceil(o.qty / r.batch_size - 1e-9) * r.hours_per_batch
        load.append(dict(work_centre=r.work_centre, week=wk, item_code=o.item_code, order_id=o.order_id,
                         source="Planned", qty=o.qty, load_hours=hrs))
    bulk_of = inp.bom[inp.bom.child_item.str.startswith("BLK-")].set_index("parent_item")
    for o in inp.open_prod.itertuples():
        wk = int(o.due_week) - 1
        if wk < 1:
            continue
        r = routing.loc[o.item_code]
        load.append(dict(work_centre=r.work_centre, week=wk, item_code=o.item_code, order_id=o.prod_order,
                         source="Released", qty=o.qty, load_hours=o.qty / r.run_rate_per_hour + r.setup_hours))
        # the bulk for a released order is mixed in the same week it is filled
        b = bulk_of.loc[o.item_code]
        kg = o.qty * b.qty_per * (1 + b.scrap_pct)
        rb = routing.loc[b.child_item]
        load.append(dict(work_centre=rb.work_centre, week=wk, item_code=b.child_item, order_id=o.prod_order,
                         source="Released", qty=kg, load_hours=kg / rb.batch_size * rb.hours_per_batch))
    load_df = pd.DataFrame(load)

    cap = inp.capacity.set_index(["work_centre", "week"])
    rows, exc = [], []
    # Week 26 is left out: its load would come from MPS receipts in week 27, outside the horizon.
    for wc in inp.work_centres.work_centre:
        for w in list(WEEKS)[:-1]:
            hrs = load_df[(load_df.work_centre == wc) & (load_df.week == w)].load_hours.sum()
            avail = cap.loc[(wc, w), "available_hours"]
            pct = hrs / avail if avail else 0
            status = "Overload" if pct > 1.0 else "Tight" if pct >= 0.9 else "OK"
            rows.append(dict(work_centre=wc, week=w, week_start=week_start(w), load_hours=round(hrs, 2),
                             available_hours=avail, load_pct=round(pct, 4), status=status,
                             capacity_note=cap.loc[(wc, w), "note"] if isinstance(cap.loc[(wc, w), "note"], str) else None))
            if status == "Overload":
                exc.append(dict(item_code=wc, week=w, exception_type="Capacity overload", severity="High",
                                qty=round(hrs - avail, 1), ref=wc,
                                message=f"{wc} needs {hrs:,.1f} h against {avail:,.0f} h available in week {w} "
                                        f"({pct:.0%}). Pre-build in an earlier week or add a shift."))
    return dict(fact_rccp=pd.DataFrame(rows), fact_capacity_load=load_df, exceptions_capacity=pd.DataFrame(exc))
