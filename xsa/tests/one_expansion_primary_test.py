#!/usr/bin/env python3
"""Fast primary-wiring/fallback test for the one-expansion prototype.

Usage:
  one_expansion_primary_test.py XSA RAW MAP COLUMNS WORK [--pin SHA --size N]
      [--groups N --lanes N --target N] [--fallback-groups N]

Checks:
  * runtime gate unset (default/off) produces no ONE_EXPANSION_* stage lines;
  * gated primary run produces the same index bytes as the default/off run and
    reports primary_wires=GROUPS, expand_rows=0, position_reads=0;
  * optional forced-oversize geometry keeps the exact index and reports
    ONE_EXPANSION_GRID_FALLBACK ... source=Wires with expand_rows>0.
"""
import argparse
import hashlib
import shutil
import subprocess as sp
from pathlib import Path


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def run_build(xsa, raw, docs_map, columns, work, groups, workers, lanes, target,
              grant, cap, env, pinned):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    cmd = [str(xsa), "build", "--pfp", str(raw), "--docs-map", str(docs_map),
           "--range-native-internal", str(columns), "--range-native-work", str(work),
           "--range-native-fragments", "--range-native-groups", str(groups),
           "--range-native-workers", str(workers), "--range-native-expand-lanes", str(lanes),
           "--range-native-target", str(target), "--range-native-grant", str(grant),
           "--range-native-cap", str(cap)]
    if pinned:
        cmd += ["--expected-sha", pinned[0], "--expected-size", str(pinned[1])]
    else:
        cmd += ["--allow-unpinned"]
    p = sp.run(cmd, capture_output=True, text=True, timeout=1800, env=env)
    assert p.returncode == 0, p.stderr[-8000:]
    base = work / "range-fragment"
    return base, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("raw", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("columns", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--pin")
    ap.add_argument("--size", type=int)
    ap.add_argument("--groups", type=int, default=2)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--lanes", type=int, default=2)
    ap.add_argument("--target", type=int, default=8)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--cap", type=int, default=1 << 30)
    ap.add_argument("--fallback-groups", type=int, default=0)
    a = ap.parse_args()
    import os
    env_off = {k: v for k, v in os.environ.items() if k != "ONE_EXPANSION_PROTOTYPE"}
    env_on = dict(env_off, ONE_EXPANSION_PROTOTYPE="1")
    pinned = (a.pin, a.size) if a.pin and a.size else None

    base_d, _ = run_build(a.xsa, a.raw, a.map, a.columns, a.work / "default",
                          a.groups, a.workers, a.lanes, a.target, a.grant, a.cap,
                          env_off, None)
    index_d = base_d / "index"
    stages_d = (base_d / "logs" / "stages.stderr").read_text()
    assert "ONE_EXPANSION_GRID " not in stages_d, "gate-off path ran the grid"
    assert "ONE_EXPANSION_WRITER " not in stages_d, "gate-off path ran the writer"
    pin = (sha(index_d), index_d.stat().st_size)
    if pinned:
        assert pin == pinned, (pin, pinned)

    base_o, _ = run_build(a.xsa, a.raw, a.map, a.columns, a.work / "oe",
                          a.groups, a.workers, a.lanes, a.target, a.grant, a.cap,
                          env_on, pin)
    assert (base_o / "index").read_bytes() == index_d.read_bytes(), "gated index differs"
    stages_o = (base_o / "logs" / "stages.stderr").read_text()
    grid = [l for l in stages_o.splitlines() if l.startswith("ONE_EXPANSION_GRID ")]
    assert len(grid) == 1, grid
    f = fields(grid[0])
    assert f["enabled"] == "1" and f["checked"] == str(a.groups), f
    assert f["primary_wires"] == str(a.groups) and f["fallback"] == "0", f
    assert f["exact_jobs"] == "0" and f["position_reads"] == "0", f
    assert f["ownership"] == "1", f
    wires = fields([l for l in stages_o.splitlines()
                    if l.startswith("RANGE_FRAG_WIRES ")][0])
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000", wires
    fallback_line = "none"
    if a.fallback_groups:
        work_fb = a.work / "fallback"
        base_f, _ = run_build(a.xsa, a.raw, a.map, a.columns, work_fb,
                              a.fallback_groups, a.workers, a.lanes, a.target,
                              a.grant, a.cap, env_on, pin)
        assert (base_f / "index").read_bytes() == index_d.read_bytes(), "fallback index differs"
        stages_f = (base_f / "logs" / "stages.stderr").read_text()
        fb = [l for l in stages_f.splitlines() if l.startswith("ONE_EXPANSION_GRID_FALLBACK ")]
        assert len(fb) == 1 and "source=Wires" in fb[0], fb
        ff = fields(fb[0])
        assert int(ff["unsupported"]) > 0, ff
        fw = fields([l for l in stages_f.splitlines()
                     if l.startswith("RANGE_FRAG_WIRES ")][0])
        assert int(fw["expand_rows"]) > 0, fw
        fallback_line = fb[0].strip()
    print(f"ONE_EXPANSION_PRIMARY_PASS pin={pin[0][:16]} size={pin[1]} "
          f"primary_wires={a.groups} expand_rows=0 default_off_clean=1 "
          f"fallback=\"{fallback_line}\"")


if __name__ == "__main__":
    main()
