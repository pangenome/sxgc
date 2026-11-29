#!/usr/bin/env python3
"""Check docs/spec-traceability.md against the code it cites.

Each row of the traceability table cites one or more `path:line` sites and, in
the next column, one backticked symbol per site (same order).  This script
asserts that every cited file exists and that the cited line still contains the
cited symbol, so the map cannot rot silently when the code moves.

Usage:
  python3 -B gates/spec_trace_check.py            # check, exit 1 on stale rows
  python3 -B gates/spec_trace_check.py --list     # print the matrix
  python3 -B gates/spec_trace_check.py --doc PATH # check another document

No dependencies; python3 standard library only.
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOC = os.path.join(ROOT, "docs", "spec-traceability.md")

SITE_RE = re.compile(r"`([A-Za-z0-9_][A-Za-z0-9_./+-]*\.(?:hpp|cpp|rs)):(\d+)`")
SYMBOL_RE = re.compile(r"`([^`]+)`")


CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")


def split_row(line):
    """Cells of a markdown table row, stripped; `\\|` is a literal pipe."""
    body = line.strip()
    if not body.startswith("|"):
        return None
    cells = CELL_SPLIT_RE.split(body)
    if not cells[-1].strip():
        cells = cells[:-1]
    return [cell.strip().replace("\\|", "|") for cell in cells[1:]]


def parse(doc_path):
    """Rows of the first table whose header names Theorem and Symbol."""
    rows = []
    header = None
    with open(doc_path, "r", encoding="utf-8") as fh:
        for number, line in enumerate(fh, 1):
            cells = split_row(line)
            if cells is None:
                if header is not None and rows:
                    break
                continue
            if "Theorem" in cells[0]:
                header = cells
                continue
            if header is None:
                continue
            if all(set(c) <= set("-: ") for c in cells):
                continue
            if len(cells) != len(header):
                rows.append({"line": number, "cells": cells, "theorem": cells[0],
                             "sites": [], "symbols": [], "malformed": True})
                continue
            row = dict(zip(header, cells))
            row["line"] = number
            row["sites"] = SITE_RE.findall(row.get("Code site", ""))
            row["symbols"] = SYMBOL_RE.findall(row.get("Symbol", ""))
            row["malformed"] = False
            row["theorem"] = row["Theorem"]
            rows.append(row)
    return rows


def check(rows):
    """Stale rows: (row, problem) pairs."""
    stale = []
    cache = {}
    for row in rows:
        if row["malformed"]:
            stale.append((row, "row does not have the header's column count"))
            continue
        if not row["sites"]:
            stale.append((row, "no `file:line` site cited"))
            continue
        if len(row["sites"]) != len(row["symbols"]):
            stale.append((row, "%d sites but %d cited symbols"
                          % (len(row["sites"]), len(row["symbols"]))))
            continue
        for (rel, line_no), symbol in zip(row["sites"], row["symbols"]):
            path = os.path.join(ROOT, rel)
            if not os.path.isfile(path):
                stale.append((row, "%s: file does not exist" % rel))
                continue
            if rel not in cache:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    cache[rel] = fh.read().splitlines()
            lines = cache[rel]
            index = int(line_no) - 1
            if index < 0 or index >= len(lines):
                stale.append((row, "%s:%s: file has only %d lines"
                              % (rel, line_no, len(lines))))
                continue
            if symbol not in lines[index]:
                stale.append((row, "%s:%s does not contain %r (it reads: %s)"
                              % (rel, line_no, symbol, lines[index].strip()[:160])))
    return stale


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doc", default=DEFAULT_DOC, help="traceability document")
    parser.add_argument("--list", action="store_true", help="print the matrix")
    args = parser.parse_args(argv)

    rows = parse(args.doc)
    if not rows:
        print("spec_trace_check: no traceability table found in %s" % args.doc)
        return 1

    if args.list:
        for row in rows:
            sites = row.get("sites") or []
            print("%-42s %s" % (row["theorem"], " ".join("%s:%s" % s for s in sites)))

    stale = check(rows)
    if stale:
        print("spec_trace_check: %d stale row(s) in %s" % (len(stale), args.doc))
        for row, problem in stale:
            print("  line %d  %s\n      %s" % (row["line"], row["theorem"], problem))
        return 1

    print("spec_trace_check: %d row(s) checked, %d code site(s) live, no stale rows"
          % (len(rows), sum(len(r["sites"]) for r in rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
