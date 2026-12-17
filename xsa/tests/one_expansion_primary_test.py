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
    ONE_EXPANSION_GRID_FALLBACK ... source=Wires with expand_rows>0;
  * optional --exact-fixture DIR + --exact-grant G runs a real exact/rank-window
    fixture: the planner marks exact jobs, the range holding them is an
    explicit Wires fallback (ONE_EXPANSION_GRID_FALLBACK exact_jobs>0
    source=Wires) while remaining ranges stay grid-primary, and default/gated
    artifacts are byte-identical.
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


def artifact_bytes(base, groups):
    out = {"index": (base / "index").read_bytes()}
    for g in range(groups):
        for rel in (f"fragments/frag.{g}", f"full/range.{g}/tail",
                    f"full/range.{g}/chi-carry", f"full/range.{g}/writer-carry"):
            p = base / rel
            if p.is_file():
                out[rel] = p.read_bytes()
    return out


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
    ap.add_argument("--exact-fixture", type=Path)
    ap.add_argument("--exact-grant", type=int)
    ap.add_argument("--exact-groups", type=int, default=2)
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
    if a.exact_fixture:
        assert a.exact_grant, "--exact-fixture needs --exact-grant"
        fx = a.exact_fixture
        fraw = fx / "raw"
        fmap = fx / "map" if (fx / "map").is_dir() else fx
        fcols = fx / "columns"
        assert fraw.is_file() and (fmap / "seps.bin").is_file() and fcols.is_dir(), fx
        work_ed = a.work / "exact-default"
        base_ed, _ = run_build(a.xsa, fraw, fmap, fcols, work_ed, a.exact_groups,
                               a.workers, a.lanes, a.target, a.exact_grant,
                               a.exact_grant, env_off, None)
        stage_ed = (base_ed / "logs" / "stages.stderr").read_text()
        assert "ONE_EXPANSION_GRID " not in stage_ed, "exact gate-off ran the grid"
        assert "ONE_EXPANSION_WRITER " not in stage_ed, "exact gate-off ran the writer"
        pin_e = (sha(base_ed / "index"), (base_ed / "index").stat().st_size)
        base_eo, _ = run_build(a.xsa, fraw, fmap, fcols, a.work / "exact-oe",
                               a.exact_groups, a.workers, a.lanes, a.target,
                               a.exact_grant, a.exact_grant, env_on, pin_e)
        assert artifact_bytes(base_ed, a.exact_groups) == \
               artifact_bytes(base_eo, a.exact_groups), "exact fixture artifacts differ"
        stage_eo = (base_eo / "logs" / "stages.stderr").read_text()
        refine = [l for l in stage_eo.splitlines()
                  if l.startswith("RANGE_NATIVE_PLAN_REFINE ")]
        assert len(refine) == 1 and int(fields(refine[0])["exact"]) > 0, refine
        grid_e = [l for l in stage_eo.splitlines()
                  if l.startswith("ONE_EXPANSION_GRID ")]
        assert len(grid_e) == 1, grid_e
        eg = fields(grid_e[0])
        assert eg["enabled"] == "1", eg
        assert int(eg["exact_jobs"]) > 0, eg
        assert int(eg["checked"]) >= 1, eg
        assert eg["primary_wires"] == eg["checked"], eg
        assert int(eg["fallback"]) == a.exact_groups - int(eg["checked"]), eg
        assert eg["position_reads"] == "0", eg
        fb_e = [l for l in stage_eo.splitlines()
                if l.startswith("ONE_EXPANSION_GRID_FALLBACK ")]
        assert len(fb_e) == 1 and "source=Wires" in fb_e[0], fb_e
        ef = fields(fb_e[0])
        assert ef["exact_jobs"] == eg["exact_jobs"] and int(ef["exact_jobs"]) > 0, ef
        assert int(ef["unsupported"]) == int(eg["fallback"]), ef
        unsup = [l for l in stage_eo.splitlines()
                 if l.startswith("ONE_EXPANSION_GRID_UNSUPPORTED ")]
        assert len(unsup) == int(ef["unsupported"]), unsup
        assert any("source=Wires" in l and int(fields(l)["exact_jobs"]) > 0 for l in unsup), unsup
        wires_e = fields([l for l in stage_eo.splitlines()
                          if l.startswith("RANGE_FRAG_WIRES ")][0])
        assert int(wires_e["expand_rows"]) > 0, wires_e
        retain_e = fields([l for l in stage_eo.splitlines()
                           if l.startswith("RANGE_FRAG_RETAIN ")][0])
        assert int(retain_e["nonretained_ranges"]) >= 1, retain_e
        print(f"ONE_EXPANSION_EXACT_PASS pin={pin_e[0][:16]} size={pin_e[1]} "
              f"groups={a.exact_groups} checked={eg['checked']} unsupported={eg['fallback']} "
              f"exact_jobs={eg['exact_jobs']} exact_desc={eg['exact_desc']} "
              f"fallback=\"{fb_e[0].strip()}\"")
    print(f"ONE_EXPANSION_PRIMARY_PASS pin={pin[0][:16]} size={pin[1]} "
          f"primary_wires={a.groups} expand_rows=0 default_off_clean=1 "
          f"fallback=\"{fallback_line}\"")


if __name__ == "__main__":
    main()
