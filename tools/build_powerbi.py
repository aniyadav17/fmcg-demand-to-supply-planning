#!/usr/bin/env python3
"""
build_powerbi.py
================
Builds powerbi/Supply Planning.pbip from the CSV files the planning engine writes:
a TMDL semantic model (tables, relationships, DAX measures) and 8 PBIR report pages.

Column names and data types are read from the CSV headers, so the model always matches
the data. Run the planning engine first.

Usage:  python tools/build_powerbi.py [--data-folder "C:\\path\\to\\data\\"]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from pbip_lib import (BODY_H, BODY_Y, GAP, MG, TITLE_H, TITLE_Y, W, C, Col, M, Measure, Table, chart, column_ref,
                      kpi_row, measure_ref, scaffold, slicer, table_visual, textbox, write_model, write_report)

ROOT = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent
PBI = ROOT / "powerbi"
DATA = ROOT / "data"
PROJECT = "Supply Planning"

NUM, NUM1, PCT, PCT0 = "#,##0", "#,##0.0", "0.0%", "0%"
# TMDL reads a value that starts with a quote as one quoted string, so the format starts with the symbol
LAKH = '\u20b9#,##0.0" L"'
SUB = "Kestrel Consumer Products (fictional)  |  Plan run 04-Jan-2027  |  26 weekly buckets  |  values in \u20b9 lakh"

DATE_COLS = {"week_start", "week_end", "month", "snapshot_date", "due_date", "order_date"}


def auto_table(name: str, file: str, desc: str, hidden=(), fmt: dict | None = None, sort: dict | None = None,
               no_sum=(), drop=()) -> Table:
    """Build a Table whose columns follow the CSV header and pandas' reading of the types."""
    df = pd.read_csv(DATA / file.replace("\\", "/"))
    fmt, sort = fmt or {}, sort or {}
    cols = []
    for c, t in df.dtypes.items():
        if c in drop:
            continue
        disp = c.replace("_", " ")
        if c in DATE_COLS:
            dtype = "dateTime"
        elif pd.api.types.is_bool_dtype(t):
            dtype = "boolean"
        elif pd.api.types.is_integer_dtype(t):
            dtype = "int64"
        elif pd.api.types.is_float_dtype(t):
            dtype = "double"
        else:
            dtype = "string"
        summarize = None
        if dtype in ("int64", "double") and (c in no_sum or "week" in c or c.endswith("_pct") or c in
                                             ("low_level_code", "lead_time_weeks", "year", "month_sort", "severity_rank")):
            summarize = "none"
        f = fmt.get(c) or ("dd-MMM-yyyy" if dtype == "dateTime" else NUM if dtype == "int64" and summarize is None
                           else NUM1 if dtype == "double" and summarize is None else None)
        cols.append(Col(disp, dtype, fmt=f, hidden=c in hidden, summarize=summarize,
                        sort_by=sort.get(c, "").replace("_", " ") or None,
                        blank_to_null=dtype != "string" and bool(df[c].isna().any())))
    return Table(name, file, cols, desc=desc)


def model():
    item = auto_table("Item", "master\\items.csv", "Item master: finished goods, bulk, packaging and raw materials.",
                      fmt={"yield_pct": PCT0, "std_cost": "#,##0.00", "unit_price": "#,##0.00"},
                      no_sum=("lot_qty", "moq", "order_multiple", "poq_weeks", "safety_stock_weeks", "safety_stock_qty",
                              "yield_pct", "std_cost", "unit_price", "pack_size", "units_per_shipper",
                              "avg_weekly_usage_est"))
    sup = auto_table("Supplier", "master\\suppliers.csv", "Suppliers with lead time and delivery reliability.",
                     fmt={"on_time_pct": PCT0, "in_full_pct": PCT0})
    wc = auto_table("Work Centre", "master\\work_centres.csv", "Mixing vessels and filling lines.",
                    no_sum=("nominal_units_per_min", "oee", "batch_size_kg", "hours_per_batch", "setup_hours_per_order",
                            "hours_per_week"), fmt={"oee": PCT0})
    # Week links to Month on month label, so a month slicer also filters the weekly MPS, MRP and capacity pages
    week = auto_table("Week", "output\\dim_week.csv", "The 26 planning weeks (Monday start) with time fence and month.",
                      sort={"week_label": "week"}, hidden=("month",))
    month = auto_table("Month", "output\\dim_month.csv", "Months Jan-2024 to Jul-2027 (history and plan).",
                       sort={"month_label": "month_sort"}, hidden=("month_sort",))
    hist = auto_table("Sales History", "input\\sales_history.csv", "Monthly sales by finished good and region, 2024-2026.",
                      hidden=("item_code", "month"))
    cons = auto_table("Consensus Forecast", "output\\fact_consensus_forecast.csv",
                      "Statistical forecast, S&OP override and consensus forecast by month (Jan-Jul 2027).",
                      hidden=("item_code", "month"), fmt={"override_pct": PCT0})
    fc = auto_table("Forecast Holdout", "output\\fact_forecast.csv",
                    "Every method's forecast for the Jul-Dec 2026 holdout and the future months.",
                    hidden=("item_code", "month"))
    acc = auto_table("Forecast Accuracy", "output\\fact_forecast_accuracy.csv",
                     "WAPE, MAPE and bias of each method on the six-month holdout.", hidden=("item_code",),
                     fmt={"wape": PCT, "mape": PCT, "bias_pct": PCT})
    fva = auto_table("Forecast Value Add", "output\\fact_forecast_value_add.csv",
                     "Did the S&OP override make the forecast better or worse? (holdout)", hidden=("item_code",),
                     fmt={"stat_wape": PCT, "consensus_wape": PCT, "fva_pts": PCT, "stat_bias_pct": PCT,
                          "consensus_bias_pct": PCT}, no_sum=("stat_wape", "consensus_wape", "fva_pts"))
    mps = auto_table("MPS", "output\\fact_mps.csv", "Master production schedule: finished good x week.",
                     hidden=("item_code", "week", "week_start"), no_sum=("safety_stock",))
    mrp = auto_table("MRP", "output\\fact_mrp.csv", "MRP grid: bulk, packaging and raw material x week.",
                     hidden=("item_code", "week", "week_start"))
    po = auto_table("Planned Orders", "output\\fact_planned_orders.csv",
                    "Planned production and purchase orders from MPS and MRP.",
                    hidden=("item_code", "supplier_code", "due_week"), fmt={"value": NUM})
    exc = auto_table("Exceptions", "output\\fact_exceptions.csv", "Action messages from MPS, MRP and capacity check.",
                     hidden=("item_code", "week", "severity_rank"), sort={"severity": "severity_rank"},
                     fmt={"value": NUM})
    peg = auto_table("Pegging", "output\\fact_pegging.csv",
                     "Each component requirement traced to the finished good and MPS week behind it.",
                     hidden=("component", "req_week"))
    rccp = auto_table("Capacity", "output\\fact_rccp.csv", "Rough-cut capacity: load vs available hours.",
                      hidden=("work_centre", "week", "week_start"), fmt={"load_pct": PCT0})
    act = auto_table("PO Actions", "output\\fact_po_actions.csv", "Reschedule message for every open purchase order.",
                     hidden=("item_code", "supplier_code"))

    PO = "'Planned Orders'"
    FA = "'Forecast Accuracy'"
    F, S, P, R, X, K = "1. Forecast", "2. MPS", "3. MRP", "4. Capacity", "5. Exceptions", "6. Supply"
    m = [
        # forecast
        Measure("Sales Qty", "SUM('Sales History'[qty])", NUM, F, "Units sold (history)."),
        Measure("Consensus Forecast Qty", "SUM('Consensus Forecast'[consensus forecast])", NUM, F),
        Measure("Statistical Forecast Qty", "SUM('Consensus Forecast'[stat forecast])", NUM, F),
        Measure("Override Impact %", "DIVIDE([Consensus Forecast Qty] - [Statistical Forecast Qty], [Statistical Forecast Qty])",
                PCT, F, "How much the S&OP overrides moved the statistical forecast."),
        Measure("Consensus Forecast H1 (L)",
                "DIVIDE(CALCULATE(SUM('Consensus Forecast'[consensus value]), 'Consensus Forecast'[month] < DATE(2027, 7, 1)), 100000)",
                LAKH, F, "Jan-Jun 2027 consensus forecast at distributor price."),
        Measure("History + Forecast Qty", "IF(MAX('Month'[phase]) = \"History\", [Sales Qty], [Consensus Forecast Qty])",
                NUM, F, "Actual sales for past months, consensus forecast for plan months."),
        Measure("Holdout WAPE", f"DIVIDE(SUMX(FILTER({FA}, {FA}[selected]), {FA}[wape] * {FA}[holdout actual]), "
                f"SUMX(FILTER({FA}, {FA}[selected]), {FA}[holdout actual]))", PCT, F,
                "Volume-weighted WAPE of the selected method on the Jul-Dec 2026 holdout."),
        Measure("Forecast Accuracy %", "1 - [Holdout WAPE]", PCT, F),
        Measure("Holdout Bias %", f"DIVIDE(SUMX(FILTER({FA}, {FA}[selected]), {FA}[holdout forecast] - {FA}[holdout actual]), "
                f"SUMX(FILTER({FA}, {FA}[selected]), {FA}[holdout actual]))", PCT, F, "Forecast minus actual; negative = under-forecast."),
        Measure("Method WAPE", f"DIVIDE(SUMX({FA}, {FA}[wape] * {FA}[holdout actual]), SUM({FA}[holdout actual]))", PCT, F,
                "Volume-weighted WAPE of whichever methods are in context."),
        Measure("Selected Method", f"CALCULATE(MAX({FA}[method]), {FA}[selected] = TRUE())", None, F),
        Measure("Selected WAPE", f"CALCULATE(MAX({FA}[wape]), {FA}[selected] = TRUE())", PCT, F),
        Measure("Selected MAPE", f"CALCULATE(MAX({FA}[mape]), {FA}[selected] = TRUE())", PCT, F),
        Measure("Selected Bias %", f"CALCULATE(MAX({FA}[bias pct]), {FA}[selected] = TRUE())", PCT, F),
        Measure("Holdout Forecast Qty", "CALCULATE(SUM('Forecast Holdout'[forecast qty]), 'Forecast Holdout'[selected] = TRUE(), "
                "'Forecast Holdout'[phase] = \"Holdout\")", NUM, F, "Forecast of the selected method for Jul-Dec 2026."),
        Measure("Overrides That Helped", "COUNTROWS(FILTER('Forecast Value Add', 'Forecast Value Add'[fva pts] > 0))", NUM, F),
        Measure("Overrides That Hurt", "COUNTROWS(FILTER('Forecast Value Add', 'Forecast Value Add'[fva pts] < 0))", NUM, F),
        # MPS
        Measure("Weekly Forecast", "SUM(MPS[forecast qty])", NUM, S),
        Measure("Customer Orders", "SUM(MPS[customer orders])", NUM, S),
        Measure("Demand Used", "SUM(MPS[demand qty])", NUM, S),
        Measure("Firm Receipts", "SUM(MPS[scheduled receipt])", NUM, S),
        Measure("MPS Receipts", "SUM(MPS[mps receipt])", NUM, S),
        Measure("MPS Value (L)", "DIVIDE(SUM(MPS[mps value]), 100000)", LAKH, S, "MPS receipts at standard cost."),
        Measure("Projected Available", "SUM(MPS[projected available])", NUM, S),
        Measure("FG Safety Stock", "SUM(MPS[safety stock])", NUM, S),
        Measure("ATP", "SUM(MPS[atp])", NUM, S, "Available to promise."),
        Measure("FG Weeks Below Safety Stock", "COUNTROWS(FILTER(MPS, MPS[below safety stock]))", NUM, S),
        Measure("MPS Orders", f"COUNTROWS(FILTER({PO}, {PO}[order type] = \"MPS production\"))", NUM, S),
        # MRP
        Measure("Gross Requirement", "SUM(MRP[gross requirement])", NUM, P),
        Measure("Scheduled Receipts", "SUM(MRP[scheduled receipt])", NUM, P),
        Measure("Planned Receipts", "SUM(MRP[planned receipt])", NUM, P),
        Measure("Planned Releases", "SUM(MRP[planned release]) + SUM(MRP[past due release])", NUM, P),
        Measure("Projected Balance", "SUM(MRP[projected balance])", NUM, P, "After the plan is carried out."),
        Measure("Projected As-Is", "SUM(MRP[projected as is])", NUM, P, "Stock + open POs at current dates, no new orders."),
        Measure("Material Safety Stock", "SUM(MRP[safety stock])", NUM, P),
        Measure("Planned Purchase Orders", f"COUNTROWS(FILTER({PO}, {PO}[order type] = \"Purchase\"))", NUM, P),
        Measure("Planned Purchase Value (L)",
                f"DIVIDE(CALCULATE(SUM({PO}[value]), {PO}[order type] = \"Purchase\"), 100000)", LAKH, P),
        Measure("Planned Order Qty", f"SUM({PO}[qty])", NUM, P),
        Measure("Planned Order Value (L)", f"DIVIDE(SUM({PO}[value]), 100000)", LAKH, P),
        Measure("Past-due Releases", f"COUNTROWS(FILTER({PO}, {PO}[past due release]))", NUM, P),
        Measure("Pegged Qty", "SUM(Pegging[req qty])", NUM, P),
        Measure("Finished Goods Affected", "DISTINCTCOUNT(Pegging[fg item])", NUM, P),
        # capacity
        Measure("Load Hours", "SUM(Capacity[load hours])", NUM1, R),
        Measure("Available Hours", "SUM(Capacity[available hours])", NUM1, R),
        Measure("Load %", "DIVIDE([Load Hours], [Available Hours])", PCT0, R),
        Measure("Peak Load %", "MAXX(Capacity, Capacity[load pct])", PCT0, R),
        Measure("Overloaded Weeks", "COUNTROWS(FILTER(Capacity, Capacity[status] = \"Overload\"))", NUM, R,
                "Work-centre weeks above 100% load."),
        Measure("Hours Over Capacity", "SUMX(Capacity, MAX(0, Capacity[load hours] - Capacity[available hours]))", NUM1, R),
        # exceptions
        Measure("Exceptions", "COUNTROWS(Exceptions)", NUM, X),
        Measure("High Severity", "CALCULATE([Exceptions], Exceptions[severity] = \"High\")", NUM, X),
        Measure("Shortages in Lead Time", "CALCULATE([Exceptions], Exceptions[exception type] = \"Shortage inside lead time\")", NUM, X),
        Measure("Expedites", "CALCULATE([Exceptions], Exceptions[exception type] = \"Expedite\")", NUM, X),
        Measure("Defer or Cancel", "CALCULATE([Exceptions], Exceptions[exception type] IN {\"Defer\", \"Cancel\"})", NUM, X),
        Measure("Exception Value (L)", "DIVIDE(SUM(Exceptions[value]), 100000)", LAKH, X),
        # supply
        Measure("Open PO Qty", "SUM('PO Actions'[qty])", NUM, K),
        Measure("Open POs", "COUNTROWS('PO Actions')", NUM, K),
        Measure("POs to Reschedule", "COUNTROWS(FILTER('PO Actions', 'PO Actions'[action] <> \"None\"))", NUM, K),
        Measure("Suppliers in Plan", f"CALCULATE(DISTINCTCOUNT({PO}[supplier code]), {PO}[order type] = \"Purchase\")", NUM, K),
    ]
    kpi = Table("KPI", desc="All report measures (the table itself holds no data).", dax='ROW("KPI", BLANK())',
                columns=[Col("KPI", "string", hidden=True)], measures=m)

    tables = [item, sup, wc, week, month, hist, cons, fc, acc, fva, mps, mrp, po, exc, peg, rccp, act, kpi]
    rels = [
        ("Sales History", "item code", "Item", "item code"), ("Sales History", "month", "Month", "month"),
        ("Consensus Forecast", "item code", "Item", "item code"), ("Consensus Forecast", "month", "Month", "month"),
        ("Forecast Holdout", "item code", "Item", "item code"), ("Forecast Holdout", "month", "Month", "month"),
        ("Forecast Accuracy", "item code", "Item", "item code"),
        ("Forecast Value Add", "item code", "Item", "item code"),
        ("MPS", "item code", "Item", "item code"), ("MPS", "week", "Week", "week"),
        ("MRP", "item code", "Item", "item code"), ("MRP", "week", "Week", "week"),
        ("Planned Orders", "item code", "Item", "item code"), ("Planned Orders", "due week", "Week", "week"),
        ("Planned Orders", "supplier code", "Supplier", "supplier code"),
        ("Exceptions", "item code", "Item", "item code"), ("Exceptions", "week", "Week", "week"),
        ("Pegging", "component", "Item", "item code"), ("Pegging", "req week", "Week", "week"),
        ("Capacity", "work centre", "Work Centre", "work centre"), ("Capacity", "week", "Week", "week"),
        ("Week", "month label", "Month", "month label"),
        ("PO Actions", "item code", "Item", "item code"), ("PO Actions", "supplier code", "Supplier", "supplier code"),
    ]
    return tables, rels


# ===================================================================================== report
def title(text, sub, width=W - 2 * MG):
    return textbox("title", MG, TITLE_Y, width, TITLE_H, 1000, text, f"{SUB}  |  {sub}")


def report():
    pages = []
    half = (W - 2 * MG - GAP) // 2
    third = (W - 2 * MG - 2 * GAP) // 3
    top_h = 360
    bot_y = BODY_Y + top_h + GAP
    bot_h = BODY_H - top_h - GAP
    sw = 300                       # slicer width
    week_sort = column_ref("Week", "week")
    fg_only = [("Item", "item type", "'Finished good'")]

    # ---- 1. S&OP summary ----
    v = [title("S&OP Summary", "Demand, supply and capacity on one page")]
    v += kpi_row([("Consensus Forecast H1 (L)", "Forecast Jan-Jun"), ("Forecast Accuracy %", "Forecast accuracy"),
                  ("MPS Value (L)", "MPS at cost"), ("Planned Purchase Value (L)", "Planned purchases"),
                  ("High Severity", "High-severity actions"), ("Overloaded Weeks", "Overloaded line-weeks")])
    v.append(chart("chart_fc", MG, BODY_Y, half, top_h, 5000, "Sales history and consensus forecast by category (units)",
                   "columnChart", category=C("Month", "month label"), series=C("Item", "category"),
                   values=[M("History + Forecast Qty", "Units")], sort_field=column_ref("Month", "month sort"),
                   descending=False))
    v.append(chart("chart_load", MG + half + GAP, BODY_Y, half, top_h, 5100, "Line and vessel load % by week",
                   "lineChart", category=C("Week", "week label"), series=C("Work Centre", "work centre"),
                   values=[M("Load %")], sort_field=week_sort, descending=False))
    v.append(chart("chart_exc", MG, bot_y, third, bot_h, 5200, "Action messages by type", "clusteredBarChart",
                   category=C("Exceptions", "exception type", "Type"), values=[M("Exceptions")],
                   sort_field=measure_ref("Exceptions"), data_labels=True))
    v.append(table_visual("tbl_high", MG + third + GAP, bot_y, W - 2 * MG - third - GAP, bot_h, 5300,
                          "Action list - highest severity first",
                          [C("Exceptions", "exception id", "ID"), C("Exceptions", "severity", "Severity"),
                           C("Exceptions", "object name", "Item / line"), C("Week", "week label", "Week"),
                           C("Exceptions", "exception type", "Type"), C("Exceptions", "message", "What to do")],
                          column_ref("Exceptions", "exception id"), descending=False, totals=False))
    pages.append(("p1_sop", "S&OP Summary", v))

    # ---- 2. forecast accuracy ----
    v = [title("Forecast Accuracy", "Six-month holdout Jul-Dec 2026; best method per SKU", W - 2 * MG - sw - GAP),
         slicer("slc_cat", W - MG - sw, TITLE_Y, sw, TITLE_H, 1010, C("Item", "category"), "Category")]
    v += kpi_row([("Forecast Accuracy %", "Accuracy (1 - WAPE)"), ("Holdout WAPE", "WAPE"),
                  ("Holdout Bias %", "Bias (F - A)"), ("Override Impact %", "Override impact 2027"),
                  ("Overrides That Helped", "Overrides that helped"), ("Overrides That Hurt", "Overrides that hurt")])
    v.append(chart("chart_hist", MG, BODY_Y, half + 200, top_h, 5000, "Actual sales vs consensus forecast (units)",
                   "lineChart", category=C("Month", "month label"),
                   values=[M("Sales Qty", "Actual"), M("Holdout Forecast Qty", "Holdout forecast"),
                           M("Consensus Forecast Qty", "Consensus forecast")],
                   sort_field=column_ref("Month", "month sort"), descending=False))
    v.append(chart("chart_method", MG + half + 200 + GAP, BODY_Y, W - 2 * MG - half - 200 - GAP, top_h, 5100,
                   "WAPE by method (all SKUs, holdout)", "clusteredBarChart",
                   category=C("Forecast Accuracy", "method", "Method"), values=[M("Method WAPE", "WAPE")],
                   sort_field=measure_ref("Method WAPE"), descending=False, data_labels=True))
    v.append(table_visual("tbl_acc", MG, bot_y, half + 200, bot_h, 5200, "Selected method per SKU",
                          [C("Item", "item name", "SKU"), M("Selected Method", "Method"),
                           M("Selected WAPE", "WAPE"), M("Selected MAPE", "MAPE"), M("Selected Bias %", "Bias")],
                          measure_ref("Selected WAPE"), totals=False))
    v.append(table_visual("tbl_fva", MG + half + 200 + GAP, bot_y, W - 2 * MG - half - 200 - GAP, bot_h, 5300,
                          "Forecast value add of S&OP overrides",
                          [C("Item", "item name", "SKU"), C("Forecast Value Add", "reason code", "Reason"),
                           C("Forecast Value Add", "stat wape", "Stat WAPE"),
                           C("Forecast Value Add", "consensus wape", "Consensus WAPE"),
                           C("Forecast Value Add", "fva pts", "FVA")], column_ref("Forecast Value Add", "fva pts"),
                          totals=False))
    pages.append(("p2_forecast", "Forecast Accuracy", v))

    # ---- 3. MPS planner ----
    v = [title("MPS Planner", "Pick one finished good; frozen weeks 1-2, demand fence weeks 1-4", W - 2 * MG - sw - GAP),
         slicer("slc_fg", W - MG - sw, TITLE_Y, sw, TITLE_H, 1010, C("Item", "item name"), "Finished good")]
    v += kpi_row([("Weekly Forecast", "Forecast (26 wk)"), ("Customer Orders", "Booked orders"),
                  ("MPS Receipts", "MPS receipts"), ("MPS Value (L)", "MPS at cost"),
                  ("MPS Orders", "Filling runs"), ("FG Weeks Below Safety Stock", "Weeks below safety stock")])
    v.append(chart("chart_mps", MG, BODY_Y, W - 2 * MG, top_h, 5000,
                   "MPS receipts (columns) against projected stock and safety stock (lines)",
                   "lineClusteredColumnComboChart", category=C("Week", "week label"),
                   values=[M("MPS Receipts"), M("Firm Receipts", "Firm orders")],
                   y2=[M("Projected Available"), M("FG Safety Stock", "Safety stock"), M("Demand Used", "Demand")],
                   sort_field=week_sort, descending=False))
    v.append(table_visual("tbl_mps", MG, bot_y, W - 2 * MG, bot_h, 5100, "MPS record",
                          [C("Week", "week label", "Week"), C("Week", "week start", "Starts"), C("Week", "fence", "Fence"),
                           M("Weekly Forecast", "Forecast"), M("Customer Orders", "Orders"), M("Demand Used", "Demand"),
                           M("Firm Receipts", "Firm orders"), M("MPS Receipts", "MPS receipt"),
                           M("Projected Available", "Projected"), M("FG Safety Stock", "Safety stock"), M("ATP")],
                          week_sort, descending=False))
    pages.append(("p3_mps", "MPS Planner", v, fg_only))

    # ---- 4. capacity ----
    v = [title("Capacity Check (RCCP)", "Filling lines from MPS orders, vessels from bulk orders; 96 h a week",
               W - 2 * MG - sw - GAP),
         slicer("slc_wc", W - MG - sw, TITLE_Y, sw, TITLE_H, 1010, C("Work Centre", "work centre name"), "Work centre")]
    v += kpi_row([("Load Hours", "Load hours"), ("Available Hours", "Available hours"), ("Load %", "Average load"),
                  ("Peak Load %", "Peak week"), ("Overloaded Weeks", "Overloaded weeks"),
                  ("Hours Over Capacity", "Hours over capacity")])
    v.append(chart("chart_cap", MG, BODY_Y, W - 2 * MG, top_h, 5000, "Load vs available hours by week",
                   "lineClusteredColumnComboChart", category=C("Week", "week label"), values=[M("Load Hours")],
                   y2=[M("Available Hours")], sort_field=week_sort, descending=False))
    v.append(table_visual("tbl_cap", MG, bot_y, half, bot_h, 5100, "Work centre summary",
                          [C("Work Centre", "work centre name", "Work centre"), C("Work Centre", "wc type", "Type"),
                           M("Load Hours"), M("Available Hours"), M("Load %"), M("Peak Load %"),
                           M("Overloaded Weeks")], measure_ref("Peak Load %")))
    v.append(table_visual("tbl_over", MG + half + GAP, bot_y, half, bot_h, 5200, "Weeks over or near capacity",
                          [C("Work Centre", "work centre", "WC"), C("Week", "week label", "Week"),
                           C("Capacity", "load hours", "Load h"), C("Capacity", "available hours", "Avail h"),
                           C("Capacity", "load pct", "Load %"), C("Capacity", "status", "Status"),
                           C("Capacity", "capacity note", "Note")], column_ref("Capacity", "load pct"), totals=False))
    pages.append(("p4_capacity", "Capacity (RCCP)", v))

    # ---- 5. MRP shortages ----
    v = [title("MRP - Material Plan & Shortages", "Pick a material; as-is = stock + open POs at today's dates, no new orders",
               W - 2 * MG - 2 * (sw + GAP)),
         slicer("slc_type", W - MG - 2 * sw - GAP, TITLE_Y, sw, TITLE_H, 1010, C("Item", "item type"), "Item type"),
         slicer("slc_item", W - MG - sw, TITLE_Y, sw, TITLE_H, 1020, C("Item", "item name"), "Material")]
    v += kpi_row([("Shortages in Lead Time", "Shortages in lead time"), ("Past-due Releases", "Past-due releases"),
                  ("Expedites", "Expedite messages"), ("Planned Purchase Orders", "Planned purchase orders"),
                  ("Planned Purchase Value (L)", "Planned purchases"), ("Gross Requirement", "Gross requirement")])
    v.append(chart("chart_mrp", MG, BODY_Y, W - 2 * MG, top_h, 5000,
                   "Requirements and receipts (columns) against projected stock (lines)",
                   "lineClusteredColumnComboChart", category=C("Week", "week label"),
                   values=[M("Gross Requirement"), M("Scheduled Receipts"), M("Planned Receipts")],
                   y2=[M("Projected Balance", "Projected (planned)"), M("Projected As-Is", "Projected (as-is)"),
                       M("Material Safety Stock", "Safety stock")], sort_field=week_sort, descending=False))
    v.append(table_visual("tbl_mrp", MG, bot_y, half + 120, bot_h, 5100, "MRP record",
                          [C("Week", "week label", "Week"), M("Gross Requirement", "Gross"),
                           M("Scheduled Receipts", "Open POs"), M("Planned Receipts", "Planned receipt"),
                           M("Planned Releases", "Planned release"), M("Projected Balance", "Projected"),
                           M("Projected As-Is", "As-is"), M("Material Safety Stock", "Safety stock")],
                          week_sort, descending=False))
    v.append(table_visual("tbl_short", MG + half + 120 + GAP, bot_y, W - 2 * MG - half - 120 - GAP, bot_h, 5200,
                          "Material action messages",
                          [C("Exceptions", "object name", "Material"), C("Week", "week label", "Week"),
                           C("Exceptions", "exception type", "Type"), C("Exceptions", "severity", "Severity"),
                           C("Exceptions", "message", "Message")], column_ref("Exceptions", "severity"),
                          descending=False, totals=False))
    pages.append(("p5_mrp", "MRP Shortages", v))

    # ---- 6. exceptions ----
    v = [title("Action Messages", "Everything the planner should act on this week, highest severity first",
               W - 2 * MG - 2 * (sw + GAP)),
         slicer("slc_sev", W - MG - 2 * sw - GAP, TITLE_Y, sw, TITLE_H, 1010, C("Exceptions", "severity"), "Severity"),
         slicer("slc_etype", W - MG - sw, TITLE_Y, sw, TITLE_H, 1020, C("Exceptions", "exception type"), "Type")]
    v += kpi_row([("Exceptions", "Action messages"), ("High Severity", "High severity"),
                  ("Shortages in Lead Time", "Shortages"), ("Expedites", "Expedite"), ("Defer or Cancel", "Defer / cancel"),
                  ("Exception Value (L)", "Value at cost")])
    v.append(chart("chart_sev", MG, BODY_Y, half, top_h, 5000, "Messages by type and severity", "barChart",
                   category=C("Exceptions", "exception type", "Type"), series=C("Exceptions", "severity"),
                   values=[M("Exceptions")], sort_field=measure_ref("Exceptions")))
    v.append(chart("chart_week", MG + half + GAP, BODY_Y, half, top_h, 5100, "Messages by week", "columnChart",
                   category=C("Week", "week label"), series=C("Exceptions", "severity"), values=[M("Exceptions")],
                   sort_field=week_sort, descending=False))
    v.append(table_visual("tbl_exc", MG, bot_y, W - 2 * MG, bot_h, 5200, "Action list",
                          [C("Exceptions", "exception id", "ID"), C("Exceptions", "severity", "Severity"),
                           C("Exceptions", "exception type", "Type"), C("Exceptions", "item type", "Kind"),
                           C("Exceptions", "object name", "Item / line"), C("Week", "week label", "Week"),
                           C("Exceptions", "ref", "Order"), C("Exceptions", "message", "Message")],
                          column_ref("Exceptions", "exception id"), descending=False, totals=False))
    pages.append(("p6_exceptions", "Action Messages", v))

    # ---- 7. pegging ----
    v = [title("Pegging - Where Is It Used?", "Pick a component to see which finished goods and MPS weeks it feeds",
               W - 2 * MG - 2 * (sw + GAP)),
         slicer("slc_ptype", W - MG - 2 * sw - GAP, TITLE_Y, sw, TITLE_H, 1010, C("Item", "item type"), "Item type"),
         slicer("slc_comp", W - MG - sw, TITLE_Y, sw, TITLE_H, 1020, C("Item", "item name"), "Component")]
    v += kpi_row([("Pegged Qty", "Required qty"), ("Finished Goods Affected", "Finished goods fed"),
                  ("Shortages in Lead Time", "Shortages"), ("Expedites", "Expedites"),
                  ("Planned Receipts", "Planned receipts"), ("Past-due Releases", "Past-due releases")])
    v.append(chart("chart_peg", MG, BODY_Y, half, top_h, 5000, "Requirement by finished good", "clusteredBarChart",
                   category=C("Pegging", "fg item name", "Finished good"), values=[M("Pegged Qty", "Qty")],
                   sort_field=measure_ref("Pegged Qty"), data_labels=True))
    v.append(chart("chart_peg_wk", MG + half + GAP, BODY_Y, half, top_h, 5100, "Requirement by week and finished good",
                   "columnChart", category=C("Week", "week label"), series=C("Pegging", "fg item name"),
                   values=[M("Pegged Qty", "Qty")], sort_field=week_sort, descending=False))
    v.append(table_visual("tbl_peg", MG, bot_y, W - 2 * MG, bot_h, 5200, "Pegging detail",
                          [C("Week", "week label", "Needed in"), C("Pegging", "parent item", "Parent"),
                           C("Pegging", "parent order id", "Parent order"), C("Pegging", "fg item name", "Finished good"),
                           C("Pegging", "fg due week", "FG MPS week"), M("Pegged Qty", "Qty")],
                          week_sort, descending=False))
    pages.append(("p7_pegging", "Pegging", v))

    # ---- 8. supplier PO plan ----
    v = [title("Supplier PO Plan", "Planned purchase orders to release and open POs to reschedule",
               W - 2 * MG - sw - GAP),
         slicer("slc_sup", W - MG - sw, TITLE_Y, sw, TITLE_H, 1010, C("Supplier", "supplier name"), "Supplier")]
    v += kpi_row([("Planned Purchase Orders", "Planned POs"), ("Planned Purchase Value (L)", "Planned value"),
                  ("Suppliers in Plan", "Suppliers"), ("Open POs", "Open POs"), ("POs to Reschedule", "POs to reschedule"),
                  ("Past-due Releases", "Past-due releases")])
    v.append(chart("chart_sup", MG, BODY_Y, half + 200, top_h, 5000, "Planned purchase value by receipt week (\u20b9 lakh)",
                   "columnChart", category=C("Week", "week label"), series=C("Supplier", "supplier name"),
                   values=[M("Planned Order Value (L)", "Value")], sort_field=week_sort, descending=False))
    v.append(table_visual("tbl_supsum", MG + half + 200 + GAP, BODY_Y, W - 2 * MG - half - 200 - GAP, top_h, 5100,
                          "By supplier",
                          [C("Supplier", "supplier name", "Supplier"), C("Supplier", "country", "Country"),
                           C("Supplier", "lead time weeks", "LT wk"), C("Supplier", "on time pct", "On time"),
                           M("Planned Order Value (L)", "Planned")], measure_ref("Planned Order Value (L)")))
    v.append(table_visual("tbl_po", MG, bot_y, half + 200, bot_h, 5200, "Planned purchase orders",
                          [C("Planned Orders", "order id", "Order"), C("Item", "item name", "Item"),
                           C("Supplier", "supplier name", "Supplier"), C("Planned Orders", "release week", "Release wk"),
                           C("Week", "week label", "Due"), C("Planned Orders", "qty", "Qty"),
                           C("Planned Orders", "value", "Value"), C("Planned Orders", "past due release", "Past due")],
                          column_ref("Planned Orders", "release week"), descending=False))
    v.append(table_visual("tbl_act", MG + half + 200 + GAP, bot_y, W - 2 * MG - half - 200 - GAP, bot_h, 5300,
                          "Open PO reschedule messages",
                          [C("PO Actions", "po number", "PO"), C("Item", "item name", "Item"),
                           C("PO Actions", "current due week", "Due wk"), C("PO Actions", "suggested week", "New wk"),
                           C("PO Actions", "action", "Action")], column_ref("PO Actions", "action"), totals=False))
    pages.append(("p8_supplier", "Supplier PO Plan", v, [("Planned Orders", "order type", "'Purchase'")]))
    return pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-folder", default="C:\\fmcg-demand-to-supply-planning\\data\\",
                    help="folder holding master\\, input\\ and output\\ (set per machine in Power BI: "
                         "Transform data > Edit parameters)")
    args = ap.parse_args()
    PBI.mkdir(parents=True, exist_ok=True)
    rep, mod = scaffold(PBI, PROJECT, TOOLS / "template")
    tables, rels = model()
    write_model(mod, tables, rels, args.data_folder)
    pages = report()
    write_report(rep, pages)
    print(f"{PROJECT}: {len(tables)} tables | {len(rels)} relationships | "
          f"{sum(len(t.measures) for t in tables)} measures | {len(pages)} pages | "
          f"{sum(len(p[2]) for p in pages)} visuals")
    print(f"Data folder parameter: {args.data_folder}")


if __name__ == "__main__":
    main()
