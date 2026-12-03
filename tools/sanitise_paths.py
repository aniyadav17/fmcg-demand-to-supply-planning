#!/usr/bin/env python3
"""
sanitise_paths.py
=================
Resets the `DataFolder` parameter of the Power BI project to a neutral placeholder, and checks that no
file about to be committed carries a local path (a Windows user folder, OneDrive, /Users/...).

Power BI Desktop writes the folder you are actually using into the semantic model when it saves, so
run this before every commit:

    python tools/sanitise_paths.py          # reset the parameter, then check
    python tools/sanitise_paths.py --check  # check only; exit code 1 if a local path is found

After running it, Power BI will ask for the data folder again the next time you refresh:
Home > Transform data > Edit parameters.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACEHOLDER = r"C:\fmcg-demand-to-supply-planning\data" + "\\"
RE_PARAM = re.compile(r'(expression DataFolder = ")([^"]*)(")')
RE_LOCAL = re.compile(r"[A-Za-z]:\\(?:Users|Documents and Settings)\\|OneDrive[\\/ ]-|/Users/", re.I)
SKIP_DIRS = {".git", ".pbi", "__pycache__", ".pytest_cache"}
TEXT_SUFFIXES = {".tmdl", ".json", ".pbip", ".pbir", ".pbism", ".md", ".py", ".txt", ".csv", ""}


def files_to_check():
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if path.is_file() and not any(p in SKIP_DIRS for p in rel.parts) and path.suffix.lower() in TEXT_SUFFIXES:
            yield path


def main() -> int:
    check_only = "--check" in sys.argv
    changed = []
    for model in sorted(ROOT.glob("powerbi/*.SemanticModel/definition/expressions.tmdl")):
        raw = model.read_bytes().decode("utf-8")          # keep the file's own line endings
        current = RE_PARAM.search(raw)
        if current and current.group(2) != PLACEHOLDER:
            if not check_only:
                model.write_bytes(RE_PARAM.sub(lambda m: m.group(1) + PLACEHOLDER + m.group(3), raw).encode("utf-8"))
            changed.append(model.relative_to(ROOT))

    problems = []
    for path in files_to_check():
        if path.name == "sanitise_paths.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if check_only and path.name == "expressions.tmdl":
            continue                                      # already reported above
        for n, line in enumerate(text.splitlines(), start=1):
            if RE_LOCAL.search(line):
                problems.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:110]}")

    for c in changed:
        print(("would reset " if check_only else "reset ") + str(c) + f"  ->  DataFolder = {PLACEHOLDER}")
    if problems:
        print("Local paths found:")
        for p in problems:
            print("  " + p)
        return 1
    if check_only and changed:
        return 1
    print("No local paths in the files to be committed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
