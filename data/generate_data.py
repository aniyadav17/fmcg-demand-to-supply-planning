"""Generate the synthetic data for the Demand-to-Supply Planning project.

Everything here is invented: the company (Kestrel Consumer Products), its items,
bills of material, suppliers, lead times and volumes. The script is deterministic
(seed 42), so every run writes exactly the same CSV files.

Output
    data/master/  item, BOM, supplier, work-centre, routing, region and capacity tables
    data/input/   sales history, stock on hand, open orders, customer orders,
                  forecast overrides - the "ERP extract" the planning engine reads

Usage
    python data/generate_data.py            # writes into data/
    python data/generate_data.py OUT_DIR    # writes into another folder (used by tests)
"""
from __future__ import annotations

import calendar
import math
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
RUN_DATE = date(2027, 1, 4)          # Monday - the planning run date
HORIZON_WEEKS = 26
HIST_MONTHS = pd.period_range("2024-01", "2026-12", freq="M")
PLAN_MONTHS = pd.period_range("2027-01", "2027-07", freq="M")
REGIONS = ["North", "South", "East", "West"]

# --------------------------------------------------------------------------------------
# Categories, finished goods
# --------------------------------------------------------------------------------------
CATEGORIES = {
    # code: name, density (kg per litre), annual growth, bulk vessel, filling line
    "HO": dict(name="Hair Oil", density=0.92, growth=0.06, vessel="MV-1", line="F1"),
    "SH": dict(name="Shampoo", density=1.02, growth=0.08, vessel="MV-2", line="F2"),
    "TP": dict(name="Toothpaste", density=1.00, growth=0.07, vessel="PM-1", line="F3"),
    "HW": dict(name="Handwash", density=1.01, growth=0.09, vessel="MV-2", line="F2"),
}
VARIANTS = {
    "HO": {"COC": "Coconut", "ALM": "Almond", "LNS": "Light Non-Sticky"},
    "SH": {"SMS": "Smooth & Shine", "AND": "Anti-Dandruff"},
    "TP": {"MNT": "Mint Fresh", "CLV": "Clove Care", "CHR": "Charcoal"},
    "HW": {"LEM": "Lemon", "ALO": "Aloe"},
}
# (category, variant, pack size, monthly units in 2024, distributor price in INR)
FG_SPECS = [
    ("HO", "COC", 100, 60000, 62), ("HO", "COC", 200, 90000, 115), ("HO", "COC", 500, 35000, 255),
    ("HO", "ALM", 100, 40000, 85), ("HO", "ALM", 200, 55000, 160), ("HO", "ALM", 500, 15000, 360),
    ("HO", "LNS", 100, 30000, 75), ("HO", "LNS", 200, 45000, 140), ("HO", "LNS", 500, 12000, 310),
    ("SH", "SMS", 180, 50000, 145), ("SH", "SMS", 340, 25000, 255),
    ("SH", "AND", 180, 35000, 165), ("SH", "AND", 340, 20000, 290),
    ("TP", "MNT", 100, 120000, 55), ("TP", "MNT", 150, 80000, 78),
    ("TP", "CLV", 100, 70000, 58), ("TP", "CLV", 150, 45000, 82),
    ("TP", "CHR", 100, 40000, 75), ("TP", "CHR", 150, 25000, 105),
    ("HW", "LEM", 200, 45000, 99), ("HW", "LEM", 750, 20000, 199),
    ("HW", "ALO", 200, 30000, 105), ("HW", "ALO", 750, 15000, 210),
]
UNITS_PER_SHIPPER = {("HO", 100): 48, ("HO", 200): 24, ("HO", 500): 12, ("SH", 180): 24, ("SH", 340): 12,
                     ("TP", 100): 72, ("TP", 150): 48, ("HW", 200): 24, ("HW", 750): 12}
CHARCOAL_LAUNCH = pd.Period("2025-07", "M")
ALOE_200_LAST_MONTH = pd.Period("2026-09", "M")      # discontinued after September 2026

# --------------------------------------------------------------------------------------
# Suppliers (all fictional)
# --------------------------------------------------------------------------------------
SUPPLIERS = [
    # code, name, city, country, lead time weeks, on-time %, in-full %
    ("SUP01", "Coastline Oil Mills", "Kochi", "India", 3, 0.93, 0.97),
    ("SUP02", "Westgate Petro Specialities", "Vapi", "India", 2, 0.95, 0.98),
    ("SUP03", "Fernhill Aromatics BV", "Rotterdam", "Netherlands", 10, 0.74, 0.95),
    ("SUP04", "Sunvale Flavours & Fragrances", "Mumbai", "India", 4, 0.90, 0.96),
    ("SUP05", "Kaveri Surfactants", "Ankleshwar", "India", 3, 0.91, 0.97),
    ("SUP06", "Deccan Minerals", "Hyderabad", "India", 2, 0.96, 0.99),
    ("SUP07", "Polestar Chem Additives", "Thane", "India", 3, 0.89, 0.96),
    ("SUP08", "Bluecrest Plastics", "Daman", "India", 4, 0.88, 0.97),
    ("SUP09", "Tristar Closures", "Silvassa", "India", 3, 0.84, 0.95),
    ("SUP10", "Inkline Labels & Print", "Pune", "India", 3, 0.92, 0.98),
    ("SUP11", "Laminex Tubes & Pouches", "Baddi", "India", 5, 0.87, 0.96),
    ("SUP12", "Corrugo Board Mills", "Nashik", "India", 2, 0.95, 0.99),
]

# --------------------------------------------------------------------------------------
# Raw materials: code, name, supplier, cost per kg, MOQ kg, order multiple kg
# --------------------------------------------------------------------------------------
RAW_MATERIALS = [
    ("RM-OIL-COCONUT", "Refined coconut oil", "SUP01", 185, 2000, 1000),
    ("RM-OIL-ALMOND", "Sweet almond oil", "SUP01", 1450, 200, 50),
    ("RM-OIL-LLP", "Light liquid paraffin", "SUP02", 115, 2000, 1000),
    ("RM-FRG-COCONUT", "Coconut fragrance (imported)", "SUP03", 3400, 500, 50),
    ("RM-FRG-ALMOND", "Almond fragrance (imported)", "SUP03", 3800, 200, 50),
    ("RM-FRG-FLORAL", "Floral fragrance", "SUP04", 2100, 100, 25),
    ("RM-FRG-MENTHOL", "Menthol-cool fragrance", "SUP04", 2300, 100, 25),
    ("RM-FRG-LEMON", "Lemon fragrance", "SUP04", 1900, 100, 25),
    ("RM-FRG-ALOE", "Aloe fragrance", "SUP04", 2000, 100, 25),
    ("RM-FLV-MINT", "Mint flavour", "SUP04", 2250, 100, 25),
    ("RM-FLV-CLOVE", "Clove flavour", "SUP04", 2650, 100, 25),
    ("RM-SLES", "Sodium laureth sulphate 70%", "SUP05", 125, 1000, 200),
    ("RM-CAPB", "Cocamidopropyl betaine", "SUP05", 140, 400, 200),
    ("RM-SLS", "Sodium lauryl sulphate powder", "SUP05", 180, 250, 25),
    ("RM-GLYCERIN", "Glycerin IP", "SUP05", 110, 500, 250),
    ("RM-SALT", "Sodium chloride (refined)", "SUP06", 9, 1000, 50),
    ("RM-CACO3", "Calcium carbonate (dental grade)", "SUP06", 18, 5000, 1000),
    ("RM-SILICA", "Precipitated silica", "SUP06", 160, 1000, 250),
    ("RM-CHARCOAL", "Activated charcoal powder", "SUP06", 450, 100, 25),
    ("RM-SORBITOL", "Sorbitol 70% solution", "SUP07", 72, 2000, 250),
    ("RM-CMC", "Carboxymethyl cellulose", "SUP07", 350, 100, 25),
    ("RM-SACCHARIN", "Sodium saccharin", "SUP07", 620, 25, 25),
    ("RM-PRES-01", "Preservative blend P1", "SUP07", 720, 50, 25),
    ("RM-ANTIOX", "Antioxidant (tocopherol)", "SUP07", 900, 25, 5),
    ("RM-SILICONE", "Silicone emulsion", "SUP07", 610, 100, 50),
    ("RM-POLYQUAT", "Polyquaternium conditioner", "SUP07", 920, 50, 25),
    ("RM-ZPT", "Zinc pyrithione 48%", "SUP07", 2550, 50, 25),
    ("RM-ALOE-EXT", "Aloe vera extract", "SUP07", 1500, 25, 5),
    ("RM-COLOUR-YEL", "Colour - yellow", "SUP07", 1250, 5, 1),
    ("RM-COLOUR-GRN", "Colour - green", "SUP07", 1250, 5, 1),
]

# Bulk recipes: kg of raw material per 1 kg of bulk (the rest of a shampoo or handwash is water)
RECIPES = {
    "BLK-HO-COC": {"RM-OIL-COCONUT": 0.990, "RM-FRG-COCONUT": 0.0070, "RM-ANTIOX": 0.0020},
    "BLK-HO-ALM": {"RM-OIL-LLP": 0.835, "RM-OIL-ALMOND": 0.150, "RM-FRG-ALMOND": 0.0120,
                   "RM-ANTIOX": 0.0020, "RM-COLOUR-YEL": 0.0005},
    "BLK-HO-LNS": {"RM-OIL-LLP": 0.735, "RM-OIL-COCONUT": 0.250, "RM-FRG-FLORAL": 0.0120,
                   "RM-ANTIOX": 0.0020},
    "BLK-SH-SMS": {"RM-SLES": 0.120, "RM-CAPB": 0.040, "RM-SALT": 0.015, "RM-SILICONE": 0.010,
                   "RM-POLYQUAT": 0.003, "RM-FRG-FLORAL": 0.008, "RM-PRES-01": 0.003},
    "BLK-SH-AND": {"RM-SLES": 0.120, "RM-CAPB": 0.040, "RM-SALT": 0.015, "RM-ZPT": 0.010,
                   "RM-FRG-MENTHOL": 0.008, "RM-PRES-01": 0.003},
    "BLK-TP-MNT": {"RM-CACO3": 0.400, "RM-SORBITOL": 0.250, "RM-SILICA": 0.050, "RM-SLS": 0.015,
                   "RM-CMC": 0.010, "RM-FLV-MINT": 0.010, "RM-SACCHARIN": 0.002, "RM-PRES-01": 0.002},
    "BLK-TP-CLV": {"RM-CACO3": 0.400, "RM-SORBITOL": 0.250, "RM-SILICA": 0.050, "RM-SLS": 0.015,
                   "RM-CMC": 0.010, "RM-FLV-CLOVE": 0.010, "RM-SACCHARIN": 0.002, "RM-PRES-01": 0.002},
    "BLK-TP-CHR": {"RM-SILICA": 0.150, "RM-SORBITOL": 0.350, "RM-CHARCOAL": 0.020, "RM-SLS": 0.015,
                   "RM-CMC": 0.012, "RM-FLV-MINT": 0.012, "RM-SACCHARIN": 0.002, "RM-PRES-01": 0.002},
    "BLK-HW-LEM": {"RM-SLES": 0.100, "RM-CAPB": 0.030, "RM-GLYCERIN": 0.020, "RM-SALT": 0.010,
                   "RM-FRG-LEMON": 0.006, "RM-PRES-01": 0.003, "RM-COLOUR-YEL": 0.0003},
    "BLK-HW-ALO": {"RM-SLES": 0.100, "RM-CAPB": 0.030, "RM-GLYCERIN": 0.020, "RM-ALOE-EXT": 0.005,
                   "RM-FRG-ALOE": 0.006, "RM-PRES-01": 0.003, "RM-COLOUR-GRN": 0.0003},
}

# --------------------------------------------------------------------------------------
# Work centres. Filling lines: nominal speed (units/min) and OEE. Vessels: batch size and
# hours per batch. Every work centre runs 2 shifts x 8 h x 6 days = 96 h a week.
# --------------------------------------------------------------------------------------
WORK_CENTRES = [
    # code, name, type, nominal units/min, OEE, batch kg, hours per batch, setup h per order
    ("MV-1", "Oil blending vessel", "Vessel", None, None, 2000, 5.0, 0.0),
    ("MV-2", "Liquid mixing vessel", "Vessel", None, None, 3000, 7.0, 0.0),
    ("PM-1", "Paste mixer", "Vessel", None, None, 1500, 7.0, 0.0),
    ("F1", "Bottle filling line - oils", "Line", 60, 0.70, None, None, 1.5),
    ("F2", "Bottle filling line - liquids (semi-auto)", "Line", 26, 0.65, None, None, 2.0),
    ("F3", "Tube filling line", "Line", 45, 0.72, None, None, 1.5),
]
HOURS_PER_WEEK = 96.0
# Larger packs run slower on the same line
SIZE_SPEED_FACTOR = {100: 1.0, 150: 0.9, 180: 1.0, 200: 0.95, 340: 0.75, 500: 0.65, 750: 0.6}
# Capacity events inside the horizon (week number -> hours) per work centre
CAPACITY_EVENTS = {
    ("F2", 13): (48.0, "Planned maintenance - filler overhaul"),
}
HOLI_WEEK = 12      # week starting 22-Mar-2027: one day closed at all work centres

# Category seasonality (index by calendar month 1..12, normalised to average 1)
SEASONALITY = {
    "HO": [1.25, 1.15, 0.95, 0.85, 0.80, 0.80, 0.85, 0.90, 0.95, 1.10, 1.20, 1.20],
    "SH": [0.90, 0.90, 1.00, 1.15, 1.28, 1.22, 1.00, 0.95, 0.90, 1.00, 0.90, 0.85],
    "TP": [1.00, 0.97, 1.00, 1.00, 1.02, 0.98, 0.97, 0.99, 1.00, 1.06, 1.03, 0.98],
    "HW": [0.90, 0.85, 0.90, 0.95, 1.00, 1.10, 1.25, 1.25, 1.15, 1.00, 0.85, 0.80],
}
DIWALI_MONTH = {2024: 11, 2025: 10, 2026: 11}
PROMOTIONS = [  # FG, month, uplift (the following month dips)
    ("FG-SH-SMS-180", "2024-05", 0.30), ("FG-TP-MNT-150", "2025-03", 0.25),
    ("FG-HW-LEM-750", "2025-08", 0.30), ("FG-HO-ALM-200", "2026-02", 0.25),
    ("FG-SH-AND-340", "2026-06", 0.25),
    # monsoon hygiene campaign (three months)
    ("FG-HW-LEM-200", "2026-07", 0.14), ("FG-HW-LEM-200", "2026-08", 0.14), ("FG-HW-LEM-200", "2026-09", 0.12),
]
CHARCOAL_LISTINGS_FROM = pd.Period("2026-07", "M")   # new modern-trade chains: faster growth from here
REGION_SHARE = {
    "HO-COC": [0.20, 0.45, 0.15, 0.20], "HO-ALM": [0.40, 0.15, 0.15, 0.30],
    "HO-LNS": [0.30, 0.20, 0.20, 0.30], "SH-SMS": [0.30, 0.20, 0.20, 0.30],
    "SH-AND": [0.32, 0.18, 0.20, 0.30], "TP-MNT": [0.28, 0.25, 0.20, 0.27],
    "TP-CLV": [0.22, 0.35, 0.18, 0.25], "TP-CHR": [0.30, 0.20, 0.12, 0.38],
    "HW-LEM": [0.30, 0.20, 0.15, 0.35], "HW-ALO": [0.28, 0.22, 0.15, 0.35],
}


# --------------------------------------------------------------------------------------
def week_start(w: int) -> date:
    return RUN_DATE + timedelta(days=7 * (w - 1))


def round_up(qty: float, multiple: float) -> float:
    return math.ceil(qty / multiple - 1e-9) * multiple if qty > 0 else 0.0


def split_month_to_weeks(monthly: dict[pd.Period, float]) -> np.ndarray:
    """Spread monthly quantities over the 26 planning weeks by calendar days."""
    out = np.zeros(HORIZON_WEEKS + 1)
    for w in range(1, HORIZON_WEEKS + 1):
        for d in range(7):
            day = week_start(w) + timedelta(days=d)
            p = pd.Period(day, "M")
            out[w] += monthly.get(p, 0.0) / calendar.monthrange(day.year, day.month)[1]
    return out


def fg_code(cat: str, var: str, size: int) -> str:
    return f"FG-{cat}-{var}-{size}"


def build_items_and_bom():
    items, bom = [], []

    def add_item(**kw):
        base = dict(item_code=None, item_name=None, item_type=None, category=None, sub_type=None,
                    uom=None, make_buy=None, supplier_code=None, work_centre=None, lead_time_weeks=0,
                    lot_rule=None, lot_qty=None, moq=None, order_multiple=None, poq_weeks=None,
                    safety_stock_weeks=None, safety_stock_qty=0.0, yield_pct=1.0, std_cost=None,
                    unit_price=None, status="Active", launch_month=None, units_per_shipper=None,
                    pack_size=None, pack_uom=None)
        base.update(kw)
        items.append(base)

    def add_bom(parent, child, qty_per, scrap):
        bom.append(dict(parent_item=parent, child_item=child, qty_per=qty_per, scrap_pct=scrap))

    sup_lt = {s[0]: s[4] for s in SUPPLIERS}
    pkg_seen: dict[str, dict] = {}

    def pkg(code, name, sub, supplier, cost, moq, mult, rule="MOQ_MULT", poq=None):
        if code not in pkg_seen:
            pkg_seen[code] = dict(item_code=code, item_name=name, item_type="Packaging", sub_type=sub,
                                  uom="pcs", make_buy="Buy", supplier_code=supplier,
                                  lead_time_weeks=sup_lt[supplier], lot_rule=rule, moq=moq,
                                  order_multiple=mult, poq_weeks=poq, std_cost=cost)
        return code

    # Bulk items
    for cat, variants in VARIANTS.items():
        for var, vname in variants.items():
            vessel = CATEGORIES[cat]["vessel"]
            batch = next(w[5] for w in WORK_CENTRES if w[0] == vessel)
            add_item(item_code=f"BLK-{cat}-{var}", item_name=f"{vname} {CATEGORIES[cat]['name'].lower()} bulk",
                     item_type="Bulk", category=CATEGORIES[cat]["name"], sub_type="Bulk", uom="kg",
                     make_buy="Make", work_centre=vessel, lead_time_weeks=0, lot_rule="BATCH",
                     lot_qty=batch, yield_pct={"HO": 0.99, "SH": 0.98, "TP": 0.97, "HW": 0.98}[cat])
            for rm, q in RECIPES[f"BLK-{cat}-{var}"].items():
                add_bom(f"BLK-{cat}-{var}", rm, q, 0.0)

    # Finished goods and their packaging
    for cat, var, size, base, price in FG_SPECS:
        code = fg_code(cat, var, size)
        unit = "g" if cat == "TP" else "ml"
        pack_word = "refill pouch" if (cat == "HW" and size == 750) else ""
        name = f"{VARIANTS[cat][var]} {CATEGORIES[cat]['name']} {size} {unit}" + (f" {pack_word}" if pack_word else "")
        status = "Active"
        if code.startswith("FG-TP-CHR"):
            status = "New launch"
        if code == "FG-HW-ALO-200":
            status = "Discontinued"
        ups = UNITS_PER_SHIPPER[(cat, size)]
        add_item(item_code=code, item_name=name, item_type="Finished good", category=CATEGORIES[cat]["name"],
                 sub_type=VARIANTS[cat][var], uom="pcs", make_buy="Make", work_centre=CATEGORIES[cat]["line"],
                 lead_time_weeks=1, lot_rule="BATCH", unit_price=price, status=status,
                 launch_month=str(CHARCOAL_LAUNCH) if var == "CHR" else None, units_per_shipper=ups,
                 pack_size=size, pack_uom=unit)
        kg = size / 1000 * CATEGORIES[cat]["density"]
        add_bom(code, f"BLK-{cat}-{var}", round(kg, 5), 0.015)

        # primary container
        if cat == "HO":
            add_bom(code, pkg(f"PKG-BTL-HO-{size}", f"PET bottle {size} ml (oil)", "Bottle", "SUP08",
                              {100: 3.2, 200: 4.6, 500: 7.8}[size], None, 2000, "POQ", 4), 1, 0.01)
        elif cat == "SH":
            add_bom(code, pkg(f"PKG-BTL-SH-{size}", f"HDPE bottle {size} ml (shampoo)", "Bottle", "SUP08",
                              {180: 4.9, 340: 6.9}[size], None, 2000, "POQ", 4), 1, 0.01)
        elif cat == "TP":
            add_bom(code, pkg(f"PKG-TUB-{var}-{size}", f"Printed lami tube {VARIANTS[cat][var]} {size} g", "Tube",
                              "SUP11", {100: 3.6, 150: 4.3}[size], 25000, 5000), 1, 0.015)
        elif cat == "HW" and size == 200:
            add_bom(code, pkg("PKG-BTL-HW-200", "PET bottle 200 ml (handwash)", "Bottle", "SUP08", 5.2,
                              None, 2000, "POQ", 4), 1, 0.01)
        else:
            add_bom(code, pkg(f"PKG-PCH-HW-{var}-750", f"Printed spout pouch {VARIANTS[cat][var]} 750 ml", "Pouch",
                              "SUP11", 6.4, 20000, 5000), 1, 0.015)

        # closure
        if (cat == "HO" and size in (100, 200)) or (cat == "SH" and size == 180):
            add_bom(code, pkg("PKG-CAP-FLIP-24", "Flip-top cap 24 mm (common)", "Cap", "SUP09", 1.1,
                              50000, 10000), 1, 0.01)
        elif cat == "HO":
            add_bom(code, pkg("PKG-CAP-SCRW-28", "Screw cap 28 mm", "Cap", "SUP09", 1.4, 20000, 5000), 1, 0.01)
        elif cat == "SH":
            add_bom(code, pkg("PKG-CAP-FLIP-28", "Flip-top cap 28 mm", "Cap", "SUP09", 1.5, 20000, 5000), 1, 0.01)
        elif cat == "TP":
            add_bom(code, pkg("PKG-CAP-TUBE-STD", "Tube cap standard", "Cap", "SUP09", 0.6, 50000, 10000), 1, 0.01)
        elif size == 200:
            add_bom(code, pkg("PKG-PUMP-24", "Lotion pump 24 mm", "Pump", "SUP09", 4.8, 20000, 5000), 1, 0.01)

        # label (tubes and pouches are printed, so no label)
        if cat in ("HO", "SH") or (cat == "HW" and size == 200):
            add_bom(code, pkg(f"PKG-LBL-{cat}-{var}-{size}", f"Label {name}", "Label", "SUP10", 0.45,
                              20000, 5000), 1, 0.02)
        # unit carton for toothpaste
        if cat == "TP":
            moq = 100000 if (var == "CHR" and size == 150) else 20000
            add_bom(code, pkg(f"PKG-CTN-TP-{var}-{size}", f"Printed carton {VARIANTS[cat][var]} {size} g", "Carton",
                              "SUP12", 1.3, moq, 5000), 1, 0.015)
        # shipper
        add_bom(code, pkg(f"PKG-SHP-{ups}", f"Corrugated shipper - {ups} units", "Shipper", "SUP12",
                          {72: 38, 48: 34, 24: 29, 12: 24}[ups], None, 500, "POQ", 2), round(1 / ups, 6), 0.005)

    for p in pkg_seen.values():
        add_item(**p, category="Packaging")

    for code, name, sup, cost, moq, mult in RAW_MATERIALS:
        imported = sup == "SUP03"
        add_item(item_code=code, item_name=name, item_type="Raw material", category="Raw material",
                 sub_type=code.split("-")[1].title(), uom="kg", make_buy="Buy", supplier_code=sup,
                 lead_time_weeks=sup_lt[sup], lot_rule="MOQ_MULT", moq=moq, order_multiple=mult,
                 std_cost=cost, safety_stock_weeks=3.0 if imported else 1.5)

    items_df = pd.DataFrame(items)
    bom_df = pd.DataFrame(bom)
    return items_df, bom_df


def low_level_codes(items: pd.DataFrame, bom: pd.DataFrame) -> dict[str, int]:
    llc = {c: 0 for c in items.item_code}
    changed = True
    while changed:
        changed = False
        for r in bom.itertuples():
            if llc[r.child_item] < llc[r.parent_item] + 1:
                llc[r.child_item] = llc[r.parent_item] + 1
                changed = True
    return llc


def generate_history(rng) -> pd.DataFrame:
    rows = []
    promo = {(f, pd.Period(m, "M")): u for f, m, u in PROMOTIONS}
    for cat, var, size, base, price in FG_SPECS:
        code = fg_code(cat, var, size)
        growth = CATEGORIES[cat]["growth"]
        for i, p in enumerate(HIST_MONTHS):
            season = SEASONALITY[cat][p.month - 1] / np.mean(SEASONALITY[cat])
            qty = base * (1 + growth) ** (i / 12) * season
            if DIWALI_MONTH.get(p.year) == p.month:
                qty *= 1.12
                if size == 500:
                    qty *= 1.30          # gift-pack promotion on the large oil pack
            if (code, p) in promo:
                qty *= 1 + promo[(code, p)]
            if (code, p - 1) in promo and (code, p) not in promo:
                qty *= 0.88              # post-promotion dip
            if var == "CHR":
                k = (p - CHARCOAL_LAUNCH).n
                if k < 0:
                    qty = 0
                else:
                    ramp = [0.25, 0.45, 0.60, 0.75, 0.88, 1.0][min(k, 5)]
                    qty = base * ramp * (1.022 ** max(0, k - 5)) * season
                    extra = (p - CHARCOAL_LISTINGS_FROM).n + 1
                    if extra > 0:
                        qty *= 1.035 ** extra
            if code == "FG-HW-ALO-200":
                k = (p - ALOE_200_LAST_MONTH).n
                if k > 0:
                    qty = 0
                elif k >= -2:
                    qty *= [0.8, 0.6, 0.35][k + 2]     # Jul, Aug, Sep 2026 run-down
            qty *= rng.lognormal(0, 0.06)
            share = np.array(REGION_SHARE[f"{cat}-{var}"]) * rng.lognormal(0, 0.05, 4)
            share /= share.sum()
            for r, s in zip(REGIONS, share):
                q = int(round(qty * s))
                rows.append(dict(month=p.to_timestamp().date(), item_code=code, region=r, qty=q,
                                 net_value=round(q * price, 2)))
    return pd.DataFrame(rows)


def proxy_plan_demand(hist: pd.DataFrame) -> dict[str, np.ndarray]:
    """Rough weekly demand for the horizon, used only to size stock and open orders."""
    nat = hist.groupby(["item_code", "month"]).qty.sum()
    out = {}
    for cat, var, size, base, price in FG_SPECS:
        code = fg_code(cat, var, size)
        series = nat.loc[code]
        monthly = {}
        for p in PLAN_MONTHS:
            if code == "FG-HW-ALO-200":
                monthly[p] = 0.0
            elif var == "CHR":
                last3 = series.iloc[-3:].mean()
                monthly[p] = last3 * 1.03 ** ((p - pd.Period("2026-11", "M")).n)
            else:
                ly = series.loc[(p - 12).to_timestamp().date()]
                monthly[p] = ly * (1 + CATEGORIES[cat]["growth"])
        out[code] = split_month_to_weeks(monthly)
    return out


def explode_usage(items, bom, fg_weekly_avg: dict[str, float]) -> dict[str, float]:
    """Average weekly usage of every component, exploded from average FG demand."""
    llc = low_level_codes(items, bom)
    yld = items.set_index("item_code").yield_pct.to_dict()
    usage = {c: 0.0 for c in items.item_code}
    usage.update(fg_weekly_avg)
    for lvl in range(0, max(llc.values()) + 1):
        for r in bom.itertuples():
            if llc[r.parent_item] == lvl:
                usage[r.child_item] += usage[r.parent_item] * r.qty_per * (1 + r.scrap_pct) / yld[r.parent_item]
    return usage


def main(out_dir: Path) -> None:
    rng = np.random.default_rng(SEED)
    master, inp = out_dir / "master", out_dir / "input"
    master.mkdir(parents=True, exist_ok=True)
    inp.mkdir(parents=True, exist_ok=True)

    items, bom = build_items_and_bom()
    hist = generate_history(rng)
    proxy = proxy_plan_demand(hist)
    fg_avg = {k: v[1:].mean() for k, v in proxy.items()}
    usage = explode_usage(items, bom, fg_avg)
    items["avg_weekly_usage_est"] = items.item_code.map(usage).round(2)

    # ABC class on 2026 revenue (finished goods)
    rev = hist[hist.month >= date(2026, 1, 1)].groupby("item_code").net_value.sum().sort_values(ascending=False)
    cum = rev.cumsum() / rev.sum()
    abc = {c: ("A" if s <= 0.70 else "B" if s <= 0.90 else "C") for c, s in cum.items()}
    items["abc_class"] = items.item_code.map(abc)
    fg = items.item_type == "Finished good"
    items.loc[fg, "safety_stock_weeks"] = items.loc[fg, "abc_class"].map({"A": 1.0, "B": 1.5, "C": 2.0})
    # FG filling run multiple: about half a week of demand, rounded to whole shippers, min 3,000
    for i in items[fg].index:
        code = items.at[i, "item_code"]
        ups = items.at[i, "units_per_shipper"]
        run = max(3000, round_up(fg_avg[code] * 0.5, 1000))
        items.at[i, "lot_qty"] = round_up(run, ups * 10)
        if code == "FG-HW-ALO-200":
            items.at[i, "lot_qty"] = 2400

    # Safety stock quantity for bought items
    buy = items.make_buy == "Buy"
    items.loc[buy & items.safety_stock_weeks.isna(), "safety_stock_weeks"] = 1.5
    items.loc[buy, "safety_stock_qty"] = [
        round_up(usage[c] * w, 10 if u == "pcs" else 1) for c, w, u in
        zip(items.loc[buy, "item_code"], items.loc[buy, "safety_stock_weeks"], items.loc[buy, "uom"])]
    items.loc[items.item_code == "PKG-LBL-HW-ALO-200", "safety_stock_qty"] = 0

    # Standard costs: bulk = recipe cost / yield, FG = bulk + packaging
    cost = items.set_index("item_code").std_cost.to_dict()
    yld = items.set_index("item_code").yield_pct.to_dict()
    for b in [c for c in items.item_code if c.startswith("BLK-")]:
        lines = bom[bom.parent_item == b]
        cost[b] = round(sum(cost[r.child_item] * r.qty_per for r in lines.itertuples()) / yld[b] + 4.0, 2)
    for f in items[fg].item_code:
        lines = bom[bom.parent_item == f]
        cost[f] = round(sum(cost[r.child_item] * r.qty_per * (1 + r.scrap_pct) for r in lines.itertuples()) + 1.8, 2)
    items["std_cost"] = items.item_code.map(cost)
    llc = low_level_codes(items, bom)
    items["low_level_code"] = items.item_code.map(llc)

    # ---------------- stock on hand at the run date ----------------
    onhand, cover = {}, {}
    for r in items.itertuples():
        u = usage[r.item_code]
        if r.item_type == "Finished good":
            q = u * (r.safety_stock_weeks + rng.uniform(0.4, 1.3))
            if r.item_code.startswith("FG-TP-CHR"):
                q = u * 0.6
            if r.item_code == "FG-HW-ALO-200":
                q = 6000
            onhand[r.item_code] = round(q)
        elif r.item_type == "Bulk":
            onhand[r.item_code] = round(u * rng.uniform(0.1, 0.4))
        else:   # safety stock plus 1.2 - 2.8 weeks of use
            cover[r.item_code] = rng.uniform(1.2, 2.8)
            onhand[r.item_code] = round(u * (r.safety_stock_weeks + cover[r.item_code]), 0 if r.uom == "pcs" else 1)
    # planted situations
    onhand["RM-FRG-COCONUT"] = round(usage["RM-FRG-COCONUT"] * 4.8, 1)
    onhand["PKG-CAP-FLIP-24"] = round(usage["PKG-CAP-FLIP-24"] * 0.4)
    onhand["PKG-LBL-HW-ALO-200"] = 18000
    onhand["PKG-BTL-HO-500"] = round(usage["PKG-BTL-HO-500"] * 9)
    onhand["PKG-BTL-HW-200"] = round(usage["PKG-BTL-HW-200"] * 3.0)
    stock = pd.DataFrame([dict(snapshot_date=RUN_DATE, item_code=k, on_hand_qty=v,
                               stock_value=round(v * cost[k], 2)) for k, v in onhand.items()])

    # ---------------- open purchase orders ----------------
    pos = []
    po_no = 1

    def add_po(item, qty, due, original_due=None, note=""):
        nonlocal po_no
        it = items.set_index("item_code").loc[item]
        lt = int(it.lead_time_weeks)
        order_date = week_start(original_due or due) - timedelta(days=7 * lt + 3)
        pos.append(dict(po_number=f"PO-27{po_no:04d}", item_code=item, supplier_code=it.supplier_code,
                        order_date=order_date, qty=qty, original_due_week=original_due or due,
                        due_week=due, due_date=week_start(due), status="Open", note=note))
        po_no += 1

    planted = {"RM-FRG-COCONUT", "PKG-CAP-FLIP-24", "PKG-LBL-HW-ALO-200", "PKG-BTL-HO-500"}
    for r in items[items.make_buy == "Buy"].itertuples():
        if r.item_code in planted or usage[r.item_code] <= 0:
            continue
        # one open PO that covers the lead time; about 1 in 7 arrives later than the stock lasts
        lt = int(r.lead_time_weeks)
        due = max(1, min(lt, int(cover[r.item_code]) + 1))
        if rng.random() < 0.15:
            due = min(lt + 1, due + 2)
        qty = round_up(usage[r.item_code] * (lt + rng.uniform(1.5, 3.0)), r.order_multiple)
        if r.moq and not math.isnan(r.moq):
            qty = max(qty, r.moq)
        add_po(r.item_code, qty, due)
    u = usage["RM-FRG-COCONUT"]
    add_po("RM-FRG-COCONUT", round_up(max(500, u * 6), 50), 8, original_due=5,
           note="Supplier advised vessel delay - ETA moved from week 5 to week 8")
    add_po("PKG-CAP-FLIP-24", round_up(max(50000, usage["PKG-CAP-FLIP-24"] * 3), 10000), 3)
    add_po("PKG-LBL-HW-ALO-200", 20000, 3, note="Placed before the phase-out decision")
    add_po("PKG-BTL-HO-500", round_up(usage["PKG-BTL-HO-500"] * 4, 2000), 2)
    open_po = pd.DataFrame(pos)

    # ---------------- open (firm) production orders: frozen weeks 1-2 ----------------
    prod = []
    pno = 1
    for r in items[fg].itertuples():
        wk = proxy[r.item_code]
        for w in (1, 2):
            if wk[w] <= 0 or rng.random() > (0.85 if w == 1 else 0.75):
                continue
            q = round_up(wk[w] * rng.uniform(0.7, 1.25), r.lot_qty)
            prod.append(dict(prod_order=f"MO-27{pno:04d}", item_code=r.item_code, work_centre=r.work_centre,
                             qty=q, due_week=w, due_date=week_start(w), status="Released"))
            pno += 1
    open_prod = pd.DataFrame(prod)

    # ---------------- customer orders already booked (weeks 1-4) ----------------
    co = []
    book = [0.92, 0.75, 0.50, 0.25]
    for r in items[fg].itertuples():
        wk = proxy[r.item_code]
        for w in range(1, 5):
            f = book[w - 1] * rng.uniform(0.85, 1.12)
            if r.item_code.startswith("FG-TP-CHR"):
                f = [1.45, 1.40, 1.00, 0.55][w - 1]
            q = round(wk[w] * f)
            if q > 0:
                co.append(dict(item_code=r.item_code, week=w, week_start=week_start(w), qty=q))
    cust = pd.DataFrame(co)

    # ---------------- forecast overrides from the S&OP demand review ----------------
    ov = []

    def add_ov(item, months, pct, reason, owner, comment):
        for m in months:
            ov.append(dict(item_code=item, month=pd.Period(m, "M").to_timestamp().date(), override_pct=pct,
                           reason_code=reason, owner=owner, comment=comment))
    hold = [str(p) for p in pd.period_range("2026-07", "2026-12", freq="M")]
    plan = [str(p) for p in PLAN_MONTHS]
    # past overrides - used to measure forecast value add
    add_ov("FG-TP-CHR-100", hold, 0.15, "DIST_EXPANSION", "Sales - Modern Trade", "New chain listings")
    add_ov("FG-TP-CHR-150", hold, 0.15, "DIST_EXPANSION", "Sales - Modern Trade", "New chain listings")
    add_ov("FG-HO-ALM-200", hold, 0.20, "SALES_OPTIMISM", "Sales - North", "Expected repeat of Feb promo")
    add_ov("FG-SH-AND-180", hold, -0.10, "COMPETITOR", "Marketing", "Competitor price cut")
    add_ov("FG-HW-LEM-200", hold[:3], 0.12, "PROMO", "Marketing", "Monsoon hygiene campaign")
    # current overrides on the plan horizon
    add_ov("FG-TP-CHR-100", plan, 0.18, "DIST_EXPANSION", "Sales - Modern Trade", "Two more chains from Feb")
    add_ov("FG-TP-CHR-150", plan, 0.18, "DIST_EXPANSION", "Sales - Modern Trade", "Two more chains from Feb")
    add_ov("FG-SH-SMS-340", ["2027-04", "2027-05"], 0.25, "PROMO", "Marketing", "Summer value-pack promotion")
    add_ov("FG-HO-COC-500", ["2027-01"], -0.10, "CHANNEL_DESTOCK", "Sales - South", "Distributors carrying Diwali stock")
    add_ov("FG-HW-LEM-750", ["2027-03", "2027-04", "2027-05", "2027-06"], 0.08, "NEW_DISTRIBUTOR", "Sales - West",
           "New distributor in Gujarat")
    overrides = pd.DataFrame(ov)

    # ---------------- master tables ----------------
    suppliers = pd.DataFrame(SUPPLIERS, columns=["supplier_code", "supplier_name", "city", "country",
                                                 "lead_time_weeks", "on_time_pct", "in_full_pct"])
    suppliers["import_flag"] = suppliers.country != "India"
    wcs = pd.DataFrame(WORK_CENTRES, columns=["work_centre", "work_centre_name", "wc_type", "nominal_units_per_min",
                                              "oee", "batch_size_kg", "hours_per_batch", "setup_hours_per_order"])
    wcs["hours_per_week"] = HOURS_PER_WEEK
    routing = []
    for r in items[items.make_buy == "Make"].itertuples():
        w = next(x for x in WORK_CENTRES if x[0] == r.work_centre)
        if w[2] == "Line":
            rate = w[3] * 60 * w[4] * SIZE_SPEED_FACTOR[r.pack_size]
            routing.append(dict(item_code=r.item_code, work_centre=r.work_centre, run_rate_per_hour=round(rate),
                                hours_per_batch=None, batch_size=None, setup_hours=w[7]))
        else:
            routing.append(dict(item_code=r.item_code, work_centre=r.work_centre, run_rate_per_hour=None,
                                hours_per_batch=w[6], batch_size=w[5], setup_hours=w[7]))
    routing = pd.DataFrame(routing)

    cap = []
    for w in WORK_CENTRES:
        for wk in range(1, HORIZON_WEEKS + 1):
            hrs, note = HOURS_PER_WEEK, ""
            if wk == HOLI_WEEK:
                hrs, note = HOURS_PER_WEEK - 16, "Holi - plant closed one day"
            if (w[0], wk) in CAPACITY_EVENTS:
                hrs, note = CAPACITY_EVENTS[(w[0], wk)]
            cap.append(dict(work_centre=w[0], week=wk, week_start=week_start(wk), available_hours=hrs, note=note))
    capacity = pd.DataFrame(cap)
    regions = pd.DataFrame({"region": REGIONS})

    col_order = ["item_code", "item_name", "item_type", "category", "sub_type", "status", "uom", "make_buy",
                 "supplier_code", "work_centre", "low_level_code", "abc_class", "lead_time_weeks", "lot_rule",
                 "lot_qty", "moq", "order_multiple", "poq_weeks", "safety_stock_weeks", "safety_stock_qty",
                 "yield_pct", "std_cost", "unit_price", "pack_size", "pack_uom", "units_per_shipper",
                 "launch_month", "avg_weekly_usage_est"]
    items = items[col_order]

    items.to_csv(master / "items.csv", index=False)
    bom.to_csv(master / "bom.csv", index=False)
    suppliers.to_csv(master / "suppliers.csv", index=False)
    wcs.to_csv(master / "work_centres.csv", index=False)
    routing.to_csv(master / "routing.csv", index=False)
    capacity.to_csv(master / "capacity_calendar.csv", index=False)
    regions.to_csv(master / "regions.csv", index=False)
    hist.to_csv(inp / "sales_history.csv", index=False)
    stock.to_csv(inp / "stock_on_hand.csv", index=False)
    open_po.to_csv(inp / "open_purchase_orders.csv", index=False)
    open_prod.to_csv(inp / "open_production_orders.csv", index=False)
    cust.to_csv(inp / "customer_orders.csv", index=False)
    overrides.to_csv(inp / "forecast_overrides.csv", index=False)

    print(f"items {len(items)} (FG {fg.sum()}, bulk {(items.item_type == 'Bulk').sum()}, "
          f"packaging {(items.item_type == 'Packaging').sum()}, raw {(items.item_type == 'Raw material').sum()})")
    print(f"BOM lines {len(bom)} | history rows {len(hist)} | open POs {len(open_po)} | "
          f"open MOs {len(open_prod)} | customer orders {len(cust)} | overrides {len(overrides)}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    main(target)
