"""Checks on the data and the planning logic.

    python -m pytest -q
"""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from planning.common import FROZEN_WEEKS, HORIZON, load_inputs
from planning.run_all import run

ROOT = Path(__file__).resolve().parents[1]
TOL = 1e-6


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory) -> Path:
    """Generate a fresh copy of the data in a temp folder so the tests never touch data/."""
    spec = importlib.util.spec_from_file_location("gen", ROOT / "data" / "generate_data.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    d = tmp_path_factory.mktemp("data")
    gen.main(d)
    return d


@pytest.fixture(scope="session")
def inp(data_dir):
    return load_inputs(data_dir)


@pytest.fixture(scope="session")
def out(data_dir):
    return run(data_dir)


# ------------------------------------------------------------------ master data
def test_generator_is_deterministic(data_dir, tmp_path):
    spec = importlib.util.spec_from_file_location("gen2", ROOT / "data" / "generate_data.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.main(tmp_path)
    for f in ["master/items.csv", "master/bom.csv", "input/sales_history.csv", "input/open_purchase_orders.csv"]:
        a = hashlib.md5((data_dir / f).read_bytes()).hexdigest()
        b = hashlib.md5((tmp_path / f).read_bytes()).hexdigest()
        assert a == b, f"{f} differs between two runs"


def test_bom_children_exist_and_no_cycles(inp):
    codes = set(inp.items.item_code)
    assert set(inp.bom.parent_item) <= codes and set(inp.bom.child_item) <= codes
    llc = inp.items.set_index("item_code").low_level_code
    for r in inp.bom.itertuples():
        assert llc[r.child_item] > llc[r.parent_item], f"{r.parent_item} -> {r.child_item}"


def test_every_finished_good_has_bulk_container_and_shipper(inp):
    for fg in inp.items[inp.items.item_type == "Finished good"].item_code:
        kids = set(inp.bom[inp.bom.parent_item == fg].child_item)
        assert any(k.startswith("BLK-") for k in kids)
        assert any(k.startswith(("PKG-BTL", "PKG-TUB", "PKG-PCH")) for k in kids)
        assert any(k.startswith("PKG-SHP") for k in kids)


def test_shared_flip_cap_used_by_eight_skus(inp):
    assert inp.bom[inp.bom.child_item == "PKG-CAP-FLIP-24"].parent_item.nunique() == 8


# ------------------------------------------------------------------ forecast
def test_forecast_non_negative_and_discontinued_is_zero(out, inp):
    cons = out["fact_consensus_forecast"]
    assert (cons.consensus_forecast >= 0).all()
    disc = inp.items[inp.items.status == "Discontinued"].item_code
    assert cons[cons.item_code.isin(disc)].consensus_forecast.sum() == 0
    assert cons.groupby("item_code").size().eq(7).all()          # Jan-Jul 2027


def test_one_selected_method_per_item(out):
    acc = out["fact_forecast_accuracy"]
    assert acc[acc.selected].groupby("item_code").size().eq(1).all()


def test_weekly_split_keeps_monthly_volume(out):
    wk = out["fact_weekly_forecast"]
    cons = out["fact_consensus_forecast"]
    # weeks 1-26 cover 4-Jan to 4-Jul-2027: Feb-Jun are fully inside the horizon
    for code in wk.item_code.unique()[:5]:
        months = cons[cons.item_code == code].set_index("month").consensus_forecast
        inside = sum(months[m] for m in months.index if str(m)[:7] in
                     ("2027-02", "2027-03", "2027-04", "2027-05", "2027-06"))
        assert wk[(wk.item_code == code) & (wk.week.between(5, 26))].forecast_qty.sum() >= inside * 0.97


# ------------------------------------------------------------------ MPS
def test_no_new_mps_inside_frozen_fence(out):
    mps = out["fact_mps"]
    assert mps[mps.week <= FROZEN_WEEKS].mps_receipt.sum() == 0


def test_mps_keeps_safety_stock_outside_frozen_fence(out):
    mps = out["fact_mps"]
    after = mps[mps.week > FROZEN_WEEKS]
    assert (after.projected_available >= after.safety_stock - TOL).all()


def test_mps_receipts_are_whole_runs(out, inp):
    lot = inp.items.set_index("item_code").lot_qty
    mps = out["fact_mps"]
    r = mps[mps.mps_receipt > 0]
    assert np.allclose(r.mps_receipt % r.item_code.map(lot), 0)


def test_mps_balance(out, inp):
    oh = inp.stock.set_index("item_code").on_hand_qty
    for code, g in out["fact_mps"].groupby("item_code"):
        g = g.sort_values("week")
        end = oh[code] + g.scheduled_receipt.sum() + g.mps_receipt.sum() - g.demand_qty.sum()
        assert abs(end - g.projected_available.iloc[-1]) < 1e-3


# ------------------------------------------------------------------ MRP
def test_mrp_balance_and_safety_stock(out, inp):
    oh = inp.stock.set_index("item_code").on_hand_qty
    for code, g in out["fact_mrp"].groupby("item_code"):
        g = g.sort_values("week")
        bal = oh.get(code, 0) + np.cumsum(g.scheduled_receipt + g.planned_receipt - g.gross_requirement).values
        assert np.allclose(bal, g.projected_balance.values, atol=1e-3), code
        assert (g.projected_balance >= g.safety_stock - 1e-3).all(), code


def test_gross_requirements_match_parent_orders(out, inp):
    """Every component's gross requirement equals the explosion of its parents' planned orders."""
    items = inp.items.set_index("item_code")
    po = out["fact_planned_orders"]
    expected = {}
    for r in inp.bom.itertuples():
        par = po[po.item_code == r.parent_item]
        for o in par.itertuples():
            wk = max(1, int(o.release_week))
            req = o.qty * r.qty_per * (1 + r.scrap_pct) / items.at[r.parent_item, "yield_pct"]
            expected[(r.child_item, wk)] = expected.get((r.child_item, wk), 0) + req
    grid = out["fact_mrp"].set_index(["item_code", "week"]).gross_requirement
    for key, val in grid.items():
        assert abs(val - expected.get(key, 0)) < 1e-3, key


def test_pegging_adds_up_to_gross_requirement(out):
    peg = out["fact_pegging"].groupby(["component", "req_week"]).req_qty.sum()
    grid = out["fact_mrp"].set_index(["item_code", "week"]).gross_requirement
    for (item, wk), val in grid[grid > 0].items():
        assert abs(peg.get((item, wk), 0) - val) < 1e-3 * max(1, val), (item, wk)


def test_purchase_orders_respect_moq_and_multiple(out, inp):
    items = inp.items.set_index("item_code")
    po = out["fact_planned_orders"]
    for o in po[po.order_type == "Purchase"].itertuples():
        it = items.loc[o.item_code]
        if not pd.isna(it.moq):
            assert o.qty >= it.moq - TOL
        assert abs(o.qty / it.order_multiple - round(o.qty / it.order_multiple)) < 1e-6


def test_release_is_due_minus_lead_time(out, inp):
    lt = inp.items.set_index("item_code").lead_time_weeks
    po = out["fact_planned_orders"]
    assert (po.due_week - po.release_week == po.item_code.map(lt)).all()


# ------------------------------------------------------------------ planted scenarios
def _has(exc, item, kind):
    return not exc[(exc.item_code == item) & (exc.exception_type == kind)].empty


def test_planted_scenarios_are_detected(out):
    exc = out["fact_exceptions"]
    assert _has(exc, "RM-FRG-COCONUT", "Expedite")                  # 1 delayed import
    assert _has(exc, "RM-FRG-COCONUT", "Shortage inside lead time")
    assert _has(exc, "PKG-CAP-FLIP-24", "Shortage inside lead time")  # 2 common cap
    f2 = out["fact_rccp"].query("work_centre == 'F2' and status == 'Overload'")
    assert len(f2) >= 5 and (f2.week >= 13).all()                    # 3 summer peak on F2
    assert _has(exc, "PKG-LBL-HW-ALO-200", "Cancel")                 # 4 phase-out leftovers
    assert _has(exc, "PKG-LBL-HW-ALO-200", "No demand in horizon")
    assert _has(exc, "PKG-CTN-TP-CHR-150", "Lot-size excess")        # 5 MOQ excess
    assert _has(exc, "FG-TP-CHR-100", "Orders exceed forecast")      # 6 charcoal under-forecast


def test_flip_cap_shortage_reaches_eight_finished_goods(out):
    peg = out["fact_pegging"]
    assert peg[peg.component == "PKG-CAP-FLIP-24"].fg_item.nunique() == 8
    assert peg[peg.component == "RM-FRG-COCONUT"].fg_item.nunique() == 3


def test_horizon_and_ids(out):
    assert out["fact_mrp"].week.between(1, HORIZON).all()
    assert out["fact_planned_orders"].order_id.is_unique
    assert out["fact_exceptions"].exception_id.is_unique
