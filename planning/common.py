"""Shared constants and helpers for the planning engine."""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

RUN_DATE = date(2027, 1, 4)
HORIZON = 26                 # weekly buckets
FROZEN_WEEKS = 2             # MPS frozen time fence
SLUSHY_WEEKS = 8             # MPS slushy fence (weeks 3-8); liquid from week 9
DEMAND_FENCE_WEEKS = 4       # inside this fence, demand = max(forecast, customer orders)
WEEKS = range(1, HORIZON + 1)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def week_start(w: int) -> date:
    return RUN_DATE + timedelta(days=7 * (w - 1))


def fence(w: int) -> str:
    return "Frozen" if w <= FROZEN_WEEKS else "Slushy" if w <= SLUSHY_WEEKS else "Liquid"


def round_up(qty: float, multiple: float | None) -> float:
    """Round qty up to a whole multiple (no rounding if multiple is empty)."""
    if qty <= 0:
        return 0.0
    if multiple is None or (isinstance(multiple, float) and math.isnan(multiple)) or multiple <= 0:
        return float(qty)
    return math.ceil(qty / multiple - 1e-9) * multiple


def is_blank(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def split_month_to_weeks(monthly: dict[pd.Period, float]) -> np.ndarray:
    """Spread monthly quantities over weekly buckets by calendar days. Index 0 is unused."""
    out = np.zeros(HORIZON + 1)
    for w in WEEKS:
        for d in range(7):
            day = week_start(w) + timedelta(days=d)
            p = pd.Period(day, "M")
            out[w] += monthly.get(p, 0.0) / calendar.monthrange(day.year, day.month)[1]
    return out


@dataclass
class Inputs:
    items: pd.DataFrame
    bom: pd.DataFrame
    suppliers: pd.DataFrame
    work_centres: pd.DataFrame
    routing: pd.DataFrame
    capacity: pd.DataFrame
    history: pd.DataFrame
    stock: pd.DataFrame
    open_po: pd.DataFrame
    open_prod: pd.DataFrame
    customer_orders: pd.DataFrame
    overrides: pd.DataFrame


def load_inputs(data_dir: Path = DATA) -> Inputs:
    m, i = data_dir / "master", data_dir / "input"
    return Inputs(
        items=pd.read_csv(m / "items.csv"),
        bom=pd.read_csv(m / "bom.csv"),
        suppliers=pd.read_csv(m / "suppliers.csv"),
        work_centres=pd.read_csv(m / "work_centres.csv"),
        routing=pd.read_csv(m / "routing.csv"),
        capacity=pd.read_csv(m / "capacity_calendar.csv"),
        history=pd.read_csv(i / "sales_history.csv", parse_dates=["month"]),
        stock=pd.read_csv(i / "stock_on_hand.csv"),
        open_po=pd.read_csv(i / "open_purchase_orders.csv"),
        open_prod=pd.read_csv(i / "open_production_orders.csv"),
        customer_orders=pd.read_csv(i / "customer_orders.csv"),
        overrides=pd.read_csv(i / "forecast_overrides.csv", parse_dates=["month"]),
    )


def dim_week() -> pd.DataFrame:
    rows = []
    for w in WEEKS:
        ws = week_start(w)
        fy = ws.year if ws.month >= 4 else ws.year - 1
        rows.append(dict(week=w, week_label=f"W{w:02d}", week_start=ws, week_end=ws + timedelta(days=6),
                         month=ws.replace(day=1), month_label=ws.strftime("%b-%Y"),
                         fiscal_year=f"FY {fy}-{str(fy + 1)[-2:]}", fence=fence(w)))
    return pd.DataFrame(rows)
