"""Run the full planning cycle and write the results to data/output/.

    python -m planning.run_all
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from .capacity import run_capacity
from .common import DATA, Inputs, dim_week, load_inputs
from .forecast import run_forecast
from .mps import run_mps
from .mrp import run_mrp

SEVERITY_RANK = {"High": 1, "Medium": 2, "Low": 3}


def run(data_dir: Path = DATA) -> dict[str, pd.DataFrame]:
    inp: Inputs = load_inputs(data_dir)
    out = run_forecast(inp)
    mps = run_mps(inp, out["fact_weekly_forecast"])
    mrp = run_mrp(inp, mps["planned_fg"])
    planned = pd.concat([mps["planned_fg"], mrp["planned_mrp"]], ignore_index=True)
    cap = run_capacity(inp, planned)

    items = inp.items.set_index("item_code")
    planned["release_week_clamped"] = planned.release_week.clip(lower=1)
    planned["value"] = (planned.qty * planned.item_code.map(items.std_cost)).round(2)

    exc = pd.concat([mps["exceptions_mps"], mrp["exceptions_mrp"], cap["exceptions_capacity"]], ignore_index=True)
    exc["ref"] = exc.get("ref")
    std = exc.item_code.map(items.std_cost)
    exc["value"] = (exc.qty * std).round(2)
    exc["item_type"] = exc.item_code.map(items.item_type).fillna("Work centre")
    exc["severity_rank"] = exc.severity.map(SEVERITY_RANK)
    exc = exc.sort_values(["severity_rank", "week", "item_code"]).reset_index(drop=True)
    exc.insert(0, "exception_id", [f"EX-{i + 1:04d}" for i in range(len(exc))])
    wc_names = inp.work_centres.set_index("work_centre").work_centre_name
    exc["object_name"] = exc.item_code.map(items.item_name).fillna(exc.item_code.map(wc_names))

    peg = mrp["fact_pegging"]
    peg["fg_item_name"] = peg.fg_item.map(items.item_name)

    months = pd.period_range("2024-01", "2027-07", freq="M")
    dim_month = pd.DataFrame(dict(
        month=[p.to_timestamp().date() for p in months],
        month_label=[p.strftime("%b-%Y") for p in months],
        month_sort=[p.year * 100 + p.month for p in months],
        year=[p.year for p in months],
        phase=["History" if p <= pd.Period("2026-12", "M") else "Plan" for p in months]))

    out.update(dict(
        fact_mps=mps["fact_mps"],
        fact_mrp=mrp["fact_mrp"],
        fact_planned_orders=planned,
        fact_pegging=peg,
        fact_po_actions=mrp["fact_po_actions"],
        fact_rccp=cap["fact_rccp"],
        fact_capacity_load=cap["fact_capacity_load"],
        fact_exceptions=exc,
        dim_week=dim_week(),
        dim_month=dim_month,
    ))
    return out


def main() -> None:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA
    out = run(data_dir)
    target = data_dir / "output"
    target.mkdir(exist_ok=True)
    for name, df in out.items():
        df.round(4).to_csv(target / f"{name}.csv", index=False)
    exc = out["fact_exceptions"]
    print("Planning run complete ->", target)
    print(f"  planned orders: {len(out['fact_planned_orders'])}   exceptions: {len(exc)}")
    print(exc.groupby(["exception_type", "severity"]).size().to_string())


if __name__ == "__main__":
    main()
