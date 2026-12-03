"""Material requirements planning: bulk, packaging and raw materials (weekly buckets).

Steps, level by level in low-level-code order (FG = 0, bulk and packaging = 1, raw = 2):

1. Gross requirements = planned order releases of every parent x quantity per x (1 + scrap)
   / parent yield, in the parent's release week. Open (released) FG production orders already
   have their materials issued, so they create no new requirement.
2. Open purchase orders are checked first: each one gets the week it is really needed in.
   Needed earlier -> EXPEDITE, needed 3+ weeks later -> DEFER, not needed -> CANCEL.
   The plan assumes these messages are accepted.
3. Netting: when the projected balance falls below safety stock, a planned order is created
   and sized by the item's lot-sizing rule (BATCH, LFL, MOQ_MULT, POQ), then offset by the
   lead time. A release date before week 1 is a PAST-DUE release.
4. Exceptions and pegging (every requirement traced back to the finished good and its
   MPS week).

A second "as-is" projection uses only stock and open POs at their current dates, with no
new orders - this is what the shortage report shows.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import pandas as pd

from .common import HORIZON, WEEKS, Inputs, is_blank, round_up, week_start

EXCESS_WEEKS = 8          # ending stock above safety stock + 8 weeks of use = excess
LOT_EXCESS_WEEKS = 6      # an order more than 6 weeks of use above the need = lot-size excess


def lot_size(it, shortfall: float, future_gross: np.ndarray) -> float:
    rule = it.lot_rule
    if rule == "BATCH":
        return round_up(shortfall, it.lot_qty)
    if rule == "LFL":
        return round(shortfall, 3)
    if rule == "POQ":
        q = round_up(shortfall + future_gross[: int(it.poq_weeks) - 1].sum(), it.order_multiple)
        return max(q, 0 if is_blank(it.moq) else it.moq)
    if rule == "MOQ_MULT":
        return max(round_up(shortfall, it.order_multiple), it.moq)
    raise ValueError(f"unknown lot rule {rule}")


def run_mrp(inp: Inputs, planned_fg: pd.DataFrame) -> dict[str, pd.DataFrame]:
    items = inp.items.set_index("item_code")
    bom = inp.bom
    children = {p: g for p, g in bom.groupby("parent_item")}
    onhand = inp.stock.set_index("item_code").on_hand_qty.to_dict()
    po_by_item = {k: g.to_dict("records") for k, g in inp.open_po.groupby("item_code")}

    gross = defaultdict(lambda: np.zeros(HORIZON + 1))
    pegs = defaultdict(list)            # (component, week) -> [(fg, fg_due_week, qty, parent, parent_order)]
    peg_rows = []

    def explode(parent: str, order_id: str, release_week: int, qty: float, fg_shares):
        """Add the requirements of one parent order to its children. fg_shares = [(fg, due, share)]."""
        if parent not in children:
            return
        wk = max(1, release_week)
        par = items.loc[parent]
        for r in children[parent].itertuples():
            req = qty * r.qty_per * (1 + r.scrap_pct) / par.yield_pct
            gross[r.child_item][wk] += req
            for fg, due, share in fg_shares:
                pegs[(r.child_item, wk)].append((fg, due, req * share))
                peg_rows.append(dict(component=r.child_item, component_type=items.at[r.child_item, "item_type"],
                                     req_week=wk, req_qty=req * share, parent_item=parent, parent_order_id=order_id,
                                     fg_item=fg, fg_due_week=due))

    for o in planned_fg.itertuples():
        explode(o.item_code, o.order_id, o.release_week, o.qty, [(o.item_code, o.due_week, 1.0)])

    planned, grid, exc, po_actions = [], [], [], []
    counters = defaultdict(int)
    max_level = int(items.low_level_code.max())
    for level in range(1, max_level + 1):
        for code, it in items[items.low_level_code == level].sort_index().iterrows():
            g = gross[code]
            ss = float(it.safety_stock_qty or 0)
            oh = float(onhand.get(code, 0))
            lt = int(it.lead_time_weeks)
            cum = np.cumsum(g)

            # ---- 1. reschedule open purchase orders
            sched = np.zeros(HORIZON + 1)
            sched_orig = np.zeros(HORIZON + 1)
            avail = oh
            for po in sorted(po_by_item.get(code, []), key=lambda p: (p["due_week"], p["po_number"])):
                due = int(po["due_week"])
                sched_orig[due] += po["qty"]
                need = next((t for t in WEEKS if avail - cum[t] < ss - 1e-6), None)
                if need is None:
                    action, new = "Cancel", None
                elif need < due:
                    action, new = "Expedite", need
                elif need > due + 2:
                    action, new = "Defer", need
                else:
                    action, new = "None", due
                if new is not None:
                    sched[new] += po["qty"]
                    avail += po["qty"]
                po_actions.append(dict(po_number=po["po_number"], item_code=code, supplier_code=po["supplier_code"],
                                       qty=po["qty"], original_due_week=po["original_due_week"], current_due_week=due,
                                       suggested_week=new, action=action, note=po.get("note")))

            # ---- 2. as-is projection (no new orders, POs at current dates)
            as_is = oh + np.cumsum(sched_orig) - cum

            # ---- 3. netting and lot sizing
            bal = oh
            prec = np.zeros(HORIZON + 1)
            prel = np.zeros(HORIZON + 1)
            past_due_rel = 0.0
            bal_end = np.zeros(HORIZON + 1)
            net = np.zeros(HORIZON + 1)
            avg_use = g[1:].mean()
            for t in WEEKS:
                before = bal + sched[t] - g[t]
                if before < ss - 1e-6:
                    short = ss - before
                    net[t] = short
                    qty = lot_size(it, short, g[t + 1:])
                    prec[t] += qty
                    rel = t - lt
                    counters[it.item_type] += 1
                    prefix = {"Bulk": "PL-BLK", "Packaging": "PL-PKG", "Raw material": "PL-RM"}[it.item_type]
                    oid = f"{prefix}-{counters[it.item_type]:04d}"
                    planned.append(dict(order_id=oid, item_code=code,
                                        order_type="Production" if it.make_buy == "Make" else "Purchase",
                                        supplier_code=it.supplier_code, work_centre=it.work_centre, qty=qty,
                                        release_week=rel, due_week=t, past_due_release=rel < 1))
                    if rel < 1:
                        past_due_rel += qty
                        exc.append(dict(item_code=code, week=t, exception_type="Past-due release", severity="High",
                                        qty=qty, ref=oid,
                                        message=f"{qty:,.0f} {it.uom} needed in week {t} but lead time is {lt} weeks: "
                                                f"the order should have been released {1 - rel} week(s) ago."))
                    else:
                        prel[rel] += qty
                    first_lot_flag = not any(e["item_code"] == code and e["exception_type"] == "Lot-size excess"
                                             for e in exc)
                    if (first_lot_flag and it.lot_rule != "POQ" and avg_use > 0
                            and qty - short > LOT_EXCESS_WEEKS * avg_use):
                        exc.append(dict(item_code=code, week=t, exception_type="Lot-size excess", severity="Low",
                                        qty=qty - short, ref=oid,
                                        message=f"Order of {qty:,.0f} {it.uom} (MOQ {it.moq:,.0f}) is "
                                                f"{(qty - short) / avg_use:.1f} weeks of use above the need of "
                                                f"{short:,.0f}. Ask the supplier for a lower MOQ."))
                    if it.make_buy == "Make":
                        own = pegs[(code, t)]
                        tot = sum(p[2] for p in own) or 1.0
                        shares = [(fg, due, q / tot) for fg, due, q in own]
                        explode(code, oid, rel, qty, shares)
                    before += qty
                bal = before
                bal_end[t] = bal

            # ---- 4. item-level exceptions
            # a shortage only counts inside the lead time: later ones a new order placed today still covers
            short_weeks = [t for t in WEEKS if as_is[t] < -1e-6 and t <= max(lt, 1)]
            if short_weeks:
                t0 = short_weeks[0]
                exc.append(dict(item_code=code, week=t0, exception_type="Shortage inside lead time", severity="High",
                                qty=-as_is[short_weeks].min(), ref=None,
                                message=f"Stock runs out in week {t0} on current stock and PO dates; a new order "
                                        f"(lead time {lt} wk) cannot arrive in time. Worst gap "
                                        f"{-as_is[short_weeks].min():,.0f} {it.uom}."))
            for a in [p for p in po_actions if p["item_code"] == code and p["action"] != "None"]:
                sev = {"Expedite": "High" if short_weeks and short_weeks[0] <= a["current_due_week"] else "Medium",
                       "Defer": "Low", "Cancel": "Medium"}[a["action"]]
                where = f"to week {a['suggested_week']}" if a["suggested_week"] else ""
                exc.append(dict(item_code=code, week=a["suggested_week"] or a["current_due_week"],
                                exception_type=a["action"], severity=sev, qty=a["qty"], ref=a["po_number"],
                                message=f"{a['action']} {a['po_number']} ({a['qty']:,.0f} {it.uom}) from week "
                                        f"{a['current_due_week']} {where}".strip() + "."))
            if g.sum() == 0 and oh > 0:
                exc.append(dict(item_code=code, week=1, exception_type="No demand in horizon", severity="Medium",
                                qty=oh, ref=None, message=f"{oh:,.0f} {it.uom} in stock with no requirement in "
                                                         f"26 weeks - candidate for write-off or alternative use."))
            elif avg_use > 0 and bal_end[HORIZON] > ss + EXCESS_WEEKS * avg_use:
                exc.append(dict(item_code=code, week=HORIZON, exception_type="Excess stock", severity="Low",
                                qty=bal_end[HORIZON] - ss - EXCESS_WEEKS * avg_use, ref=None,
                                message=f"Ending stock {bal_end[HORIZON]:,.0f} {it.uom} is "
                                        f"{(bal_end[HORIZON] - ss) / avg_use:.1f} weeks of use above safety stock."))

            for t in WEEKS:
                grid.append(dict(item_code=code, week=t, week_start=week_start(t), gross_requirement=g[t],
                                 scheduled_receipt=sched[t], scheduled_receipt_original=sched_orig[t],
                                 net_requirement=net[t], planned_receipt=prec[t], planned_release=prel[t],
                                 past_due_release=past_due_rel if t == 1 else 0.0,
                                 projected_balance=bal_end[t], projected_as_is=as_is[t], safety_stock=ss,
                                 on_hand_start=oh if t == 1 else 0.0))

    planned_df = pd.DataFrame(planned)
    exc_df = pd.DataFrame(exc)
    peg = pd.DataFrame(peg_rows)
    peg = peg.groupby(["component", "component_type", "req_week", "parent_item", "parent_order_id", "fg_item",
                       "fg_due_week"], as_index=False).req_qty.sum()
    return dict(fact_mrp=pd.DataFrame(grid), planned_mrp=planned_df, exceptions_mrp=exc_df,
                fact_pegging=peg, fact_po_actions=pd.DataFrame(po_actions))
