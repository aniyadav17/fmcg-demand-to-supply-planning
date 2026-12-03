"""Build excel/MRP_Walkthrough.xlsx: one finished good followed down three BOM levels with
live Excel formulas, so the MPS and MRP arithmetic can be checked cell by cell.

    python -m planning.run_all            # first, so data/output exists
    python excel/build_mrp_workbook.py

Chain shown:  FG-HO-COC-200  ->  BLK-HO-COC (bulk)  ->  RM-FRG-COCONUT (imported fragrance)
              FG-HO-COC-200  ->  PKG-CAP-FLIP-24 (cap shared by 8 finished goods)

Inputs that come from the rest of the plan (forecast, firm orders, demand from the other
finished goods that share a component, open POs) are typed values in blue. Everything else
is a formula. The last two rows of each block compare the formula result with the Python
engine; the difference row should be 0 everywhere.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "output"
MASTER = ROOT / "data" / "master"
INPUT = ROOT / "data" / "input"
TARGET = ROOT / "excel" / "MRP_Walkthrough.xlsx"

FG, BULK, RM, CAP = "FG-HO-COC-200", "BLK-HO-COC", "RM-FRG-COCONUT", "PKG-CAP-FLIP-24"
H = 26
FIRST_COL = 3                      # column C = week 1

NAVY = "1F3864"
BLUE_INPUT = Font(color="1F4E9E")
BOLD = Font(bold=True)
TITLE = Font(bold=True, size=13, color="FFFFFF")
HDR_FILL = PatternFill("solid", fgColor="D9E1F2")
TITLE_FILL = PatternFill("solid", fgColor=NAVY)
KEY_FILL = PatternFill("solid", fgColor="FFF2CC")
CHECK_FILL = PatternFill("solid", fgColor="F2F2F2")
RED_FILL = PatternFill("solid", fgColor="F8CBAD")
GREEN_FILL = PatternFill("solid", fgColor="C6EFCE")
THIN = Side(style="thin", color="BFBFBF")


def col(w: int) -> str:
    return get_column_letter(FIRST_COL + w - 1)


LAST = col(H)


class Sheet:
    def __init__(self, ws):
        self.ws = ws
        self.r = 1

    def title(self, text, sub=None):
        ws = self.ws
        ws.cell(self.r, 1, text).font = TITLE
        for c in range(1, FIRST_COL + H):
            ws.cell(self.r, c).fill = TITLE_FILL
        self.r += 1
        if sub:
            ws.cell(self.r, 1, sub).font = Font(italic=True, color="595959")
            self.r += 1

    def param(self, label, value, fmt="#,##0"):
        self.ws.cell(self.r, 1, label)
        c = self.ws.cell(self.r, 2, value)
        c.font = BLUE_INPUT
        c.number_format = fmt
        ref = f"$B${self.r}"
        self.r += 1
        return ref

    def week_header(self):
        ws = self.ws
        ws.cell(self.r, 1, "Week").font = BOLD
        ws.cell(self.r, 2, "Past due").font = BOLD
        for w in range(1, H + 1):
            c = ws.cell(self.r, FIRST_COL + w - 1, w)
            c.font = BOLD
            c.alignment = Alignment(horizontal="center")
        for c in range(1, FIRST_COL + H):
            ws.cell(self.r, c).fill = HDR_FILL
        self.hdr = self.r
        self.r += 1
        return self.hdr

    def values(self, label, series, fmt="#,##0"):
        ws = self.ws
        ws.cell(self.r, 1, label)
        for w in range(1, H + 1):
            c = ws.cell(self.r, FIRST_COL + w - 1, float(series.get(w, 0.0)))
            c.font = BLUE_INPUT
            c.number_format = fmt
        row = self.r
        self.r += 1
        return row

    def formulas(self, label, fn, fmt="#,##0", key=False, past_due=None):
        """fn(w) returns the formula text for week w (column letter via col(w))."""
        ws = self.ws
        ws.cell(self.r, 1, label).font = BOLD if key else Font()
        if past_due:
            c = ws.cell(self.r, 2, past_due)
            c.number_format = fmt
        for w in range(1, H + 1):
            c = ws.cell(self.r, FIRST_COL + w - 1, fn(w))
            c.number_format = fmt
            if key:
                c.fill = KEY_FILL
        row = self.r
        self.r += 1
        return row

    def check(self, label, engine_series, formula_row, fmt="#,##0"):
        eng = self.values(f"Engine result - {label}", engine_series, fmt)
        diff = self.formulas("Difference (should be 0)", lambda w: f"=ROUND({col(w)}{formula_row}-{col(w)}{eng},2)", "0.00")
        for r in (eng, diff):
            for c in range(1, FIRST_COL + H):
                self.ws.cell(r, c).fill = CHECK_FILL
        self.ws.conditional_formatting.add(f"C{diff}:{LAST}{diff}",
                                           CellIsRule(operator="notEqual", formula=["0"], fill=RED_FILL))
        return diff

    def red_if_negative(self, row):
        self.ws.conditional_formatting.add(f"C{row}:{LAST}{row}",
                                           CellIsRule(operator="lessThan", formula=["0"], fill=RED_FILL))

    def green_if_positive(self, row):
        self.ws.conditional_formatting.add(f"C{row}:{LAST}{row}",
                                           CellIsRule(operator="greaterThan", formula=["0"], fill=GREEN_FILL))

    def gap(self, n=1):
        self.r += n


def series(df, item, colname):
    d = df[df.item_code == item].set_index("week")[colname]
    return d.to_dict()


def main():
    items = pd.read_csv(MASTER / "items.csv").set_index("item_code")
    bom = pd.read_csv(MASTER / "bom.csv")
    stock = pd.read_csv(INPUT / "stock_on_hand.csv").set_index("item_code").on_hand_qty
    pos = pd.read_csv(INPUT / "open_purchase_orders.csv")
    mps = pd.read_csv(OUT / "fact_mps.csv")
    mrp = pd.read_csv(OUT / "fact_mrp.csv")
    planned = pd.read_csv(OUT / "fact_planned_orders.csv")
    exc = pd.read_csv(OUT / "fact_exceptions.csv")

    def line(parent, child):
        return bom[(bom.parent_item == parent) & (bom.child_item == child)].iloc[0]

    fg_mps = mps[mps.item_code == FG].set_index("week")
    fg_release = {w: 0.0 for w in range(1, H + 1)}
    for o in planned[planned.item_code == FG].itertuples():
        fg_release[max(1, o.release_week)] += o.qty

    wb = Workbook()
    ws = wb.active
    ws.title = "MRP walkthrough"
    s = Sheet(ws)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 12
    for w in range(1, H + 1):
        ws.column_dimensions[col(w)].width = 10.5
    ws.freeze_panes = "C1"

    # ------------------------------------------------------------ level 0: MPS
    fg = items.loc[FG]
    s.title(f"LEVEL 0 - MPS   {FG}  {fg.item_name}",
            "Demand = MAX(forecast, orders) in weeks 1-4. No new MPS in the frozen fence (weeks 1-2). "
            "MPS adds whole filling runs to get back to safety stock. Lead time 1 week.")
    oh = s.param("On hand at 04-Jan-2027 (pcs)", float(stock[FG]))
    ss = s.param("Safety stock (pcs)", float(fg_mps.safety_stock.iloc[0]))
    lot = s.param("Filling run multiple (pcs)", float(fg.lot_qty))
    s.param("Production lead time (weeks)", int(fg.lead_time_weeks), "0")
    hdr = s.week_header()
    f_fc = s.values("Forecast (consensus, weekly)", fg_mps.forecast_qty.to_dict())
    f_co = s.values("Customer orders booked", fg_mps.customer_orders.to_dict())
    f_dem = s.formulas("Demand used", lambda w: f"=IF({col(w)}${hdr}<=4,MAX({col(w)}{f_fc},{col(w)}{f_co}),{col(w)}{f_fc})")
    f_sr = s.values("Scheduled receipts (firm production orders)", fg_mps.scheduled_receipt.to_dict())
    r_before = s.r
    end_row = r_before + 2
    s.formulas("Projected before MPS", lambda w: (f"={oh}" if w == 1 else f"={col(w - 1)}{end_row}")
               + f"+{col(w)}{f_sr}-{col(w)}{f_dem}")
    f_mps = s.formulas("MPS receipt", lambda w: f"=IF(AND({col(w)}${hdr}>2,{col(w)}{r_before}<{ss}),"
                       f"CEILING({ss}-{col(w)}{r_before},{lot}),0)", key=True)
    f_end = s.formulas("Projected available", lambda w: f"={col(w)}{r_before}+{col(w)}{f_mps}", key=True)
    assert f_end == end_row
    s.red_if_negative(f_end)
    s.green_if_positive(f_mps)
    f_rel = s.formulas("MPS release (receipt moved back 1 week)",
                       lambda w: f"={col(w + 1)}{f_mps}" if w < H else "=0", key=True, past_due=f"=C{f_mps}")
    s.check("projected available", fg_mps.projected_available.to_dict(), f_end)
    s.gap()

    # ------------------------------------------------------------ level 1: bulk
    b = items.loc[BULK]
    bl = line(FG, BULK)
    g_bulk = series(mrp, BULK, "gross_requirement")
    own = {w: fg_release[w] * bl.qty_per * (1 + bl.scrap_pct) for w in range(1, H + 1)}
    other = {w: g_bulk.get(w, 0) - own[w] for w in range(1, H + 1)}
    s.title(f"LEVEL 1 - BULK   {BULK}  {b.item_name}",
            "Made in-house in vessel MV-1 the same week it is filled (3 days, planned as lead time 0). "
            "Lot size = whole 2,000 kg batches.")
    b_oh = s.param("On hand (kg)", float(stock[BULK]), "#,##0.0")
    b_ss = s.param("Safety stock (kg)", float(b.safety_stock_qty), "#,##0.0")
    b_lot = s.param("Batch size (kg)", float(b.lot_qty))
    b_qp = s.param("kg of bulk per bottle (200 ml x 0.92)", float(bl.qty_per), "0.00000")
    b_sc = s.param("Filling loss (scrap %)", float(bl.scrap_pct), "0.0%")
    b_hdr = s.week_header()
    g1 = s.formulas(f"Gross req. from {FG} = MPS release x kg x (1+scrap)",
                    lambda w: f"={col(w)}{f_rel}*{b_qp}*(1+{b_sc})", "#,##0.0")
    g2 = s.values("Gross req. from the 100 ml and 500 ml packs", other, "#,##0.0")
    gt = s.formulas("Total gross requirement", lambda w: f"={col(w)}{g1}+{col(w)}{g2}", "#,##0.0")
    sr = s.values("Scheduled receipts", {w: 0 for w in range(1, H + 1)})
    bb = s.r
    b_end = bb + 2
    s.formulas("Projected before order", lambda w: (f"={b_oh}" if w == 1 else f"={col(w - 1)}{b_end}")
               + f"+{col(w)}{sr}-{col(w)}{gt}", "#,##0.0")
    b_pr = s.formulas("Planned receipt (batches)", lambda w: f"=IF({col(w)}{bb}<{b_ss},CEILING({b_ss}-{col(w)}{bb},{b_lot}),0)",
                      key=True)
    s.formulas("Projected balance", lambda w: f"={col(w)}{bb}+{col(w)}{b_pr}", "#,##0.0", key=True)
    s.green_if_positive(b_pr)
    b_rel = s.formulas("Planned release (lead time 0)", lambda w: f"={col(w)}{b_pr}", key=True)
    s.check("projected balance", series(mrp, BULK, "projected_balance"), b_end, "#,##0.0")
    s.gap()

    # ------------------------------------------------------------ level 2: raw material
    def bought_block(code, level_text, note, gross_rows_fn, fmt):
        it = items.loc[code]
        s.title(f"{level_text}   {code}  {it.item_name}", note)
        p_oh = s.param(f"On hand ({it.uom})", float(stock[code]), fmt)
        p_ss = s.param(f"Safety stock ({it.uom})", float(it.safety_stock_qty), fmt)
        p_moq = s.param("Minimum order quantity (MOQ)", float(it.moq))
        p_mult = s.param("Order multiple", float(it.order_multiple))
        lt = int(it.lead_time_weeks)
        s.param("Purchase lead time (weeks)", lt, "0")
        params = gross_rows_fn()
        s.week_header()
        gt_row = params()
        cur = {w: 0.0 for w in range(1, H + 1)}
        for p in pos[pos.item_code == code].itertuples():
            cur[int(p.due_week)] += p.qty
        po_cur = s.values("Open PO - current supplier date", cur, fmt)
        asis = s.r
        s.formulas("Projected stock as-is (no action)", lambda w: (f"={p_oh}" if w == 1 else f"={col(w - 1)}{asis}")
                   + f"+{col(w)}{po_cur}-{col(w)}{gt_row}", fmt)
        s.red_if_negative(asis)
        po_new = s.values("Open PO - after the expedite / defer message", series(mrp, code, "scheduled_receipt"), fmt)
        bb = s.r
        end = bb + 2
        s.formulas("Projected before order", lambda w: (f"={p_oh}" if w == 1 else f"={col(w - 1)}{end}")
                   + f"+{col(w)}{po_new}-{col(w)}{gt_row}", fmt)
        pr = s.formulas("Planned receipt = MAX(MOQ, CEILING(need, multiple))",
                        lambda w: f"=IF({col(w)}{bb}<{p_ss},MAX({p_moq},CEILING({p_ss}-{col(w)}{bb},{p_mult})),0)",
                        key=True)
        s.formulas("Projected balance", lambda w: f"={col(w)}{bb}+{col(w)}{pr}", fmt, key=True)
        s.green_if_positive(pr)
        past = f"=SUM(C{pr}:{col(lt)}{pr})" if lt >= 1 else None
        rel = s.formulas(f"Planned release (receipt moved back {lt} weeks)",
                         lambda w: f"={col(w + lt)}{pr}" if w + lt <= H else "=0", key=True, past_due=past)
        ws.cell(rel, 2).fill = RED_FILL
        s.check("projected balance", series(mrp, code, "projected_balance"), end, fmt)
        s.gap()

    rl = line(BULK, RM)

    def rm_gross():
        rq = s.param("kg fragrance per kg bulk", float(rl.qty_per), "0.0000")
        yl = s.param("Bulk yield", float(b.yield_pct), "0%")
        return lambda: s.formulas("Gross requirement = bulk release x kg / yield",
                                  lambda w: f"={col(w)}{b_rel}*{rq}/{yl}", "#,##0.0")

    bought_block(RM, "LEVEL 2 - RAW MATERIAL",
                 "Imported, 10-week lead time. The supplier moved the open PO from week 5 to week 8.",
                 rm_gross, "#,##0.0")

    cl = line(FG, CAP)
    g_cap = series(mrp, CAP, "gross_requirement")
    cap_own = {w: fg_release[w] * cl.qty_per * (1 + cl.scrap_pct) for w in range(1, H + 1)}
    cap_other = {w: g_cap.get(w, 0) - cap_own[w] for w in range(1, H + 1)}

    def cap_gross():
        cq = s.param("Caps per bottle", float(cl.qty_per), "0")
        csc = s.param("Capping loss (scrap %)", float(cl.scrap_pct), "0.0%")

        def rows():
            a = s.formulas(f"Gross req. from {FG}", lambda w: f"={col(w)}{f_rel}*{cq}*(1+{csc})")
            o = s.values("Gross req. from the other 7 finished goods", cap_other)
            return s.formulas("Total gross requirement", lambda w: f"={col(w)}{a}+{col(w)}{o}")
        return rows

    bought_block(CAP, "LEVEL 1 - PACKAGING",
                 "One cap shared by 8 finished goods: a shortage here stops all of them (see Pegging in Power BI).",
                 cap_gross, "#,##0")

    # ------------------------------------------------------------ exceptions + read me
    ex = wb.create_sheet("Exceptions")
    sub = exc[exc.item_code.isin([FG, BULK, RM, CAP])][["exception_id", "item_code", "week", "exception_type",
                                                          "severity", "qty", "message"]]
    for j, h in enumerate(sub.columns, 1):
        c = ex.cell(1, j, h)
        c.font = BOLD
        c.fill = HDR_FILL
    for i, row in enumerate(sub.itertuples(index=False), 2):
        for j, v in enumerate(row, 1):
            ex.cell(i, j, v)
    for j, w in enumerate([12, 20, 7, 26, 10, 12, 110], 1):
        ex.column_dimensions[get_column_letter(j)].width = w

    rd = wb.create_sheet("Read me", 0)
    notes = [
        ("MRP walkthrough - Kestrel Consumer Products (fictional)", TITLE),
        ("", None),
        ("What this workbook shows", BOLD),
        ("One finished good, Coconut Hair Oil 200 ml, followed down its bill of materials with Excel formulas:", None),
        ("   Level 0  FG-HO-COC-200   master production schedule (MPS)", None),
        ("   Level 1  BLK-HO-COC      coconut oil bulk, made in 2,000 kg batches", None),
        ("   Level 2  RM-FRG-COCONUT  imported fragrance, 10-week lead time, PO delayed by the supplier", None),
        ("   Level 1  PKG-CAP-FLIP-24 flip-top cap shared by 8 finished goods", None),
        ("", None),
        ("How to read it", BOLD),
        ("Blue numbers are inputs: forecast, firm orders, open POs, and the demand that other finished goods put on a", None),
        ("shared component. Every other number is a formula - click any cell to see it.", None),
        ("Yellow rows are the plan: MPS receipts, planned receipts and planned releases.", None),
        ("Red cells: stock below zero (as-is) or a release that is already past due.", None),
        ("The grey 'Difference' rows compare the formulas with the Python planning engine; they should all be 0.", None),
        ("", None),
        ("The MRP steps in each block", BOLD),
        ("1. Gross requirement = parent's planned release x quantity per x (1 + scrap) / yield", None),
        ("2. Projected before order = last week's balance + scheduled receipts - gross requirement", None),
        ("3. If that is below safety stock, plan a receipt sized by the lot rule (batch, or MOQ and multiple)", None),
        ("4. Release the order 'lead time' weeks before the receipt; a release before week 1 is past due", None),
        ("", None),
        ("All data is invented for a portfolio project. Plan run date: Monday 04-Jan-2027, 26 weekly buckets.", Font(italic=True)),
    ]
    rd.column_dimensions["A"].width = 120
    for i, (t, f) in enumerate(notes, 1):
        c = rd.cell(i, 1, t)
        if f is TITLE:
            c.font = TITLE
            c.fill = TITLE_FILL
        elif f:
            c.font = f

    TARGET.parent.mkdir(exist_ok=True)
    wb.save(TARGET)
    print("written", TARGET)


if __name__ == "__main__":
    main()
