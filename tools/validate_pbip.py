#!/usr/bin/env python3
"""
validate_pbip.py - checks powerbi/Supply Planning before it is opened in Power BI Desktop:

  1. every column declared in the model exists in the CSV file it is loaded from
  2. every field used by a report visual or page filter exists in the semantic model
  3. every [reference] inside a DAX measure resolves to a measure or column
  4. relationships point at columns that exist, and join keys have no orphan values
     on the many side (except work-centre codes in Exceptions, which have no Item row)

Usage:  python tools/validate_pbip.py
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PBI = ROOT / "powerbi"
DATA = ROOT / "data"
PROJECT = "Supply Planning"

RE_TABLE = re.compile(r"^table ('(?P<q>[^']+)'|(?P<p>\S+))", re.M)
RE_COL = re.compile(r"^\tcolumn ('(?P<q>[^']+)'|(?P<p>\S+))", re.M)
RE_MEAS = re.compile(r"^\tmeasure ('(?P<q>[^']+)'|(?P<p>[^=\s]+)) =", re.M)
RE_FILE = re.compile(r'DataFolder & "([^"]+)"')
RE_REF = re.compile(r"\[([^\[\]]+)\]")


def name(m):
    return m.group("q") or m.group("p")


def read_model(model_dir: Path):
    tables = {}
    for f in sorted((model_dir / "definition" / "tables").glob("*.tmdl")):
        text = f.read_text(encoding="utf-8")
        t = name(RE_TABLE.search(text))
        fm = RE_FILE.search(text)
        tables[t] = {"columns": {name(m) for m in RE_COL.finditer(text)},
                     "measures": {name(m) for m in RE_MEAS.finditer(text)},
                     "file": fm.group(1) if fm else None, "dax": text}
    rels = []
    for block in (model_dir / "definition" / "relationships.tmdl").read_text(encoding="utf-8").split("relationship ")[1:]:
        cols = re.findall(r"(?:from|to)Column: ('([^']+)'|[^.\s]+)\.('([^']+)'|\S+)", block)
        rels.append([(c[1] or c[0], c[3] or c[2]) for c in cols])
    return tables, rels


def csv_path(fname: str) -> Path:
    return DATA / fname.replace("\\", "/")


def main() -> int:
    errors = []
    model, report = PBI / f"{PROJECT}.SemanticModel", PBI / f"{PROJECT}.Report"
    tables, rels = read_model(model)

    # a TMDL value that starts with a quote must be one fully quoted string ("" inside for a literal quote)
    for tname, t in tables.items():
        for value in re.findall(r"^\t+formatString: (.*)$", t["dax"], re.M):
            if value.startswith('"') and not re.fullmatch(r'"(?:[^"]|"")*"', value):
                errors.append(f"[tmdl]   {tname}: formatString {value} starts with a quote but is not one escaped string")

    for tname, t in tables.items():
        if not t["file"]:
            continue
        with open(csv_path(t["file"]), encoding="utf-8", newline="") as fh:
            header = [c.replace("_", " ") for c in next(csv.reader(fh))]
        for col in sorted(t["columns"] - set(header)):
            errors.append(f"[data]   {tname}[{col}] is not a column of {t['file']}")

    fields = {f"{tn}.{c}" for tn, t in tables.items() for c in t["columns"] | t["measures"]}
    pages = report / "definition" / "pages"
    for f in sorted(pages.rglob("*.json")):
        if f.name == "pages.json":
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        text = json.dumps(data)
        for ref in re.findall(r'"queryRef": "([^"]+)"', text):
            if ref not in fields:
                errors.append(f"[report] {f.relative_to(pages)}: unknown field {ref}")
        for ent, prop in re.findall(r'"Entity": "([^"]+)"[^{}]*?\}\}, "Property": "([^"]+)"', text):
            if f"{ent}.{prop}" not in fields:
                errors.append(f"[report] {f.relative_to(pages)}: unknown field {ent}.{prop}")

    measures = {m for t in tables.values() for m in t["measures"]}
    columns = {c for t in tables.values() for c in t["columns"]}
    for tname, t in tables.items():
        for block in re.split(r"^\tmeasure ", t["dax"], flags=re.M)[1:]:
            mname = name(re.match(r"('(?P<q>[^']+)'|(?P<p>[^=\s]+)) =", block))
            body = block.split("\n\t\t")[0]
            for ref in RE_REF.findall(body):
                if ref not in measures and ref not in columns:
                    errors.append(f"[dax]    {tname}[{mname}] references [{ref}] which does not exist")

    for pair in rels:
        (ft, fc), (tt, tc) = pair
        for tn, cn in pair:
            if tn not in tables or cn not in tables[tn]["columns"]:
                errors.append(f"[model]  relationship column {tn}[{cn}] does not exist")
        if tables.get(ft, {}).get("file") and tables.get(tt, {}).get("file"):
            many = pd.read_csv(csv_path(tables[ft]["file"]))[fc.replace(" ", "_")].dropna().astype(str)
            one = pd.read_csv(csv_path(tables[tt]["file"]))[tc.replace(" ", "_")].astype(str)
            if not one.is_unique:
                errors.append(f"[model]  {tt}[{tc}] is not unique - cannot be the one side")
            orphans = set(many) - set(one)
            if ft == "Exceptions" and tt == "Item":
                orphans = {o for o in orphans if not re.match(r"^(F\d|MV-\d|PM-\d)$", o)}
            if orphans:
                errors.append(f"[model]  {ft}[{fc}] has values missing from {tt}: {sorted(orphans)[:5]}")

    n_pages = len(list(pages.glob("*/page.json")))
    n_vis = len(list(pages.rglob("visual.json")))
    print(f"{PROJECT}: {len(tables)} tables, {sum(len(t['measures']) for t in tables.values())} measures, "
          f"{len(rels)} relationships, {n_pages} pages, {n_vis} visuals")
    for e in errors:
        print("   " + e)
    print("All checks passed." if not errors else f"{len(errors)} problem(s) found.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
