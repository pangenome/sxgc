#!/usr/bin/env python3
"""Fast primary-wiring/oversize/exact-fallback test for the one-expansion prototype.

Usage:
  one_expansion_primary_test.py XSA RAW MAP COLUMNS WORK [--pin SHA --size N]
      [--groups N --lanes N --target N] [--oversize-groups N] [--verify-wires]

Checks:
  * runtime gate unset (default/off) produces no ONE_EXPANSION_* stage lines;
  * gated retained geometry (--groups) produces the same index bytes and
    fragments/tail/chi-carry/writer-carry/wires artifacts as default/off,
    reports primary_wires=GROUPS, expand_rows=0 on the scan pass, and the
    single expansion is the retained replay (`RANGE_FRAG_RETAIN replay_rows`);
  * gated forced-oversize geometry (--oversize-groups) keeps the same exact
    index pin and all artifacts, reports retained_ranges=0 /
    nonretained_ranges=GROUPS, ONE_EXPANSION_GRID checked=GROUPS
    primary_wires=GROUPS fallback=0 ownership=1 with the exact m11 seed count,
    expand_rows=0 on the Wires scan pass, and the single expansion in the run
    stage (`RANGE_FRAG_RUN expand_rows=corpus_n`);
  * optional --verify-wires runs the gated oversize geometry with
    ONE_EXPANSION_VERIFY_WIRES=1 and requires every derived LocalWireSummary
    field to match the Wires expansion;
  * optional --exact-fixture DIR + --exact-grant G runs a real exact/rank-window
    fixture: the exact range stays an explicit Wires fallback
    (ONE_EXPANSION_GRID_FALLBACK ... source=Wires) while remaining ranges stay
    grid-primary, and default/gated artifacts are byte-identical.
"""
import argparse
import hashlib
import os
import shutil
import struct
import subprocess as sp
from pathlib import Path


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def prefixed(lines, prefix):
    return [fields(line) for line in lines if line.startswith(prefix + " ")]


def single(lines, prefix):
    out = prefixed(lines, prefix)
    assert len(out) == 1, (prefix, out)
    return out[0]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def parse_u64s(path):
    b = path.read_bytes()
    assert len(b) % 8 == 0, (path, len(b))
    return struct.unpack(f"<{len(b) // 8}Q", b)


def artifact_rel(groups):
    rels = ["index"]
    for g in range(groups):
        rels += [f"fragments/frag.{g}", f"full/range.{g}/tail",
                 f"full/range.{g}/chi-carry", f"full/range.{g}/writer-carry",
                 f"wires/local.{g}"]
    return rels


def artifact_bytes(base, groups):
    out = {}
    for rel in artifact_rel(groups):
        p = base / rel
        if p.is_file():
            out[rel] = p.read_bytes()
    return out


def check_journal_and_contexts(base, groups):
    import json
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4", journal.get("format")
    assert journal.get("writer_mode") == "chi-only", journal.get("writer_mode")
    assert journal.get("tail_contract") == "xsa-range-tail-v2", journal.get("tail_contract")
    assert journal.get("state") == "complete", journal.get("state")
    assert journal.get("groups", {}).get("count") == groups, journal.get("groups")
    entries = [json.loads(line) for line in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups and sorted(e["g"] for e in entries) == list(range(groups))
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries), entries[:1]
    assert not list(base.glob("full/range.*/group")), "chi-only writer produced a group artifact"
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp"):
        bad = list(base.rglob(pat))
        assert not bad, f"forbidden scratch {pat}: {bad[:3]}"
    for g in range(groups):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx, (g, ctx[-500:])
    return journal


def check_parity(default_base, oe_base, groups, raw_total=None):
    """Artifact, chi-multiset and writer accounting parity of one geometry."""
    db = artifact_bytes(default_base, groups)
    ob = artifact_bytes(oe_base, groups)
    assert len(db) == len(ob) == 5 * groups + 1, (len(db), len(ob), groups)
    for rel in sorted(db):
        assert db[rel] == ob[rel], f"artifact differs: {rel}"
    assert sha(default_base / "index") == sha(oe_base / "index")
    raw = 0
    for g in range(groups):
        vd = parse_u64s(default_base / "full" / f"range.{g}" / "chi")
        vo = parse_u64s(oe_base / "full" / f"range.{g}" / "chi")
        assert len(vd) == len(vo), (g, len(vd), len(vo))
        assert sorted(vd) == sorted(vo), f"chi multiset differs at range {g}"
        raw += len(vo)
    if raw_total is not None:
        assert raw == raw_total, (raw, raw_total)
    writers = prefixed((oe_base / "logs" / "stages.stderr").read_text().splitlines(),
                       "ONE_EXPANSION_WRITER")
    assert len(writers) == groups, len(writers)
    total = 0
    for w in writers:
        assert w["state_ok"] == "1" and w["carry_ok"] == "1", w
        assert int(w["ordinary"]) + int(w["deferred"]) + int(w["finish"]) == int(w["total"]), w
        total += int(w["total"])
    assert total == raw, (total, raw)
    return raw


def check_retained_stages(stages, groups, plan, stride):
    grid = single(stages.splitlines(), "ONE_EXPANSION_GRID")
    assert grid["enabled"] == "1" and grid["checked"] == str(groups), grid
    assert grid["fallback"] == "0" and grid["primary_wires"] == str(groups), grid
    assert grid["exact_jobs"] == "0" and grid["position_reads"] == "0", grid
    assert grid["ownership"] == "1", grid
    assert grid["rows"] == plan["n"], (grid["rows"], plan["n"])
    wires = single(stages.splitlines(), "RANGE_FRAG_WIRES")
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000", wires
    assert wires["order_calls"] == plan["jobs"], wires
    retain = single(stages.splitlines(), "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == str(groups), retain
    assert retain["nonretained_ranges"] == "0", retain
    assert retain["replayed"] == str(groups), retain
    assert retain["replay_rows"] == str(int(plan["n"]) - 1), retain
    run = single(stages.splitlines(), "RANGE_FRAG_RUN")
    assert run["ranges"] == "0" and run["adopted_retained"] == str(groups), run
    closed = int(grid["closed_runs"])
    assert closed == int(wires["runs"]), (closed, wires["runs"])
    stride_n = 1 << stride
    assert int(grid["m11_samples_seed"]) == (0 if closed == 0 else (closed - 1) // stride_n + 1)
    assert "ONE_EXPANSION_GRID_FALLBACK" not in stages
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in stages


def check_oversize_stages(stages, groups, plan, stride, verify=False):
    grid = single(stages.splitlines(), "ONE_EXPANSION_GRID")
    assert grid["enabled"] == "1" and grid["checked"] == str(groups), grid
    assert grid["fallback"] == "0" and grid["primary_wires"] == str(groups), grid
    assert grid["exact_jobs"] == "0" and grid["position_reads"] == "0", grid
    assert grid["ownership"] == "1", grid
    assert grid["rows"] == plan["n"], (grid["rows"], plan["n"])
    for key in ("run_seam_calls", "run_position_reads", "run_lce_calls",
                "run_prev_lcp_calls", "homog_tie_endpoint_successor_probes",
                "homog_tie_second_tail_probes", "run_seam_slot_cached",
                "sweep_witness_raises", "exact_desc", "exact_mass"):
        assert key in grid, (key, grid)
    assert grid["cache_verify_mismatches"] == "0", grid
    wires = single(stages.splitlines(), "RANGE_FRAG_WIRES")
    corpus_n = int(plan["n"]) - 1
    if verify:
        # ONE_EXPANSION_VERIFY_WIRES runs the reference Wires expansion too.
        assert wires["expand_rows"] == str(corpus_n), wires
        assert wires["order_calls"] == str(2 * int(plan["jobs"])), wires
    else:
        assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000", wires
        assert wires["order_calls"] == plan["jobs"], wires
    retain = single(stages.splitlines(), "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0", retain
    assert retain["nonretained_ranges"] == str(groups), retain
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0", retain
    scans = prefixed(stages.splitlines(), "RANGE_FRAG_SCAN")
    assert len(scans) == groups, (len(scans), groups)
    for s in scans:
        assert s["retained"] == "0", s
        assert int(s["load"]) > int(retain["slot_cap"]), (s, retain["slot_cap"])
    run = single(stages.splitlines(), "RANGE_FRAG_RUN")
    assert run["ranges"] == str(groups), run
    assert run["rows"] == str(corpus_n), (run["rows"], corpus_n)
    assert run["expand_rows"] == str(corpus_n), (run["expand_rows"], corpus_n)
    assert run["order_calls"] == plan["jobs"], run
    closed = int(grid["closed_runs"])
    assert closed == int(wires["runs"]), (closed, wires["runs"])
    stride_n = 1 << stride
    assert int(grid["m11_samples_seed"]) == (0 if closed == 0 else (closed - 1) // stride_n + 1)
    assert "ONE_EXPANSION_GRID_FALLBACK" not in stages
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in stages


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
    p = sp.run(cmd, capture_output=True, text=True, timeout=3600, env=env)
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
    ap.add_argument("--oversize-groups", type=int, default=0)
    ap.add_argument("--verify-wires", action="store_true")
    ap.add_argument("--exact-fixture", type=Path)
    ap.add_argument("--exact-grant", type=int)
    ap.add_argument("--exact-groups", type=int, default=2)
    a = ap.parse_args()
    env_off = {k: v for k, v in os.environ.items() if k != "ONE_EXPANSION_PROTOTYPE"}
    env_on = dict(env_off, ONE_EXPANSION_PROTOTYPE="1")
    env_verify = dict(env_on, ONE_EXPANSION_VERIFY_WIRES="1")
    stride = int(os.environ.get("XSA_SA_STRIDE", "6"))
    pinned = (a.pin, a.size) if a.pin and a.size else None

    # Retained geometry: default/off vs gated grid-primary.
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
    check_journal_and_contexts(base_d, a.groups)

    base_o, _ = run_build(a.xsa, a.raw, a.map, a.columns, a.work / "oe",
                          a.groups, a.workers, a.lanes, a.target, a.grant, a.cap,
                          env_on, pin)
    assert (base_o / "index").read_bytes() == index_d.read_bytes(), "gated index differs"
    stages_o = (base_o / "logs" / "stages.stderr").read_text()
    assert "ONE_EXPANSION_CHUNK_MERGE" not in stages_o
    check_journal_and_contexts(base_o, a.groups)
    plan = single(stages_o.splitlines(), "RANGE_FRAG_PLAN")
    check_retained_stages(stages_o, a.groups, plan, stride)
    raw_total = check_parity(base_d, base_o, a.groups)
    print(f"ONE_EXPANSION_PRIMARY_PASS pin={pin[0][:16]} size={pin[1]} "
          f"groups={a.groups} retained={a.groups} primary_wires={a.groups} "
          f"scan_expand_rows=0 replay_rows={int(plan['n']) - 1} chi_raw={raw_total} "
          f"default_off_clean=1")

    oversize_line = "none"
    if a.oversize_groups:
        og = a.oversize_groups
        base_od, _ = run_build(a.xsa, a.raw, a.map, a.columns, a.work / "oversize-default",
                               og, a.workers, a.lanes, a.target, a.grant, a.cap,
                               env_off, None)
        assert (base_od / "index").read_bytes() == index_d.read_bytes(), \
            "oversize default index differs"
        stage_od = (base_od / "logs" / "stages.stderr").read_text()
        assert "ONE_EXPANSION_GRID " not in stage_od, "oversize gate-off ran the grid"
        check_journal_and_contexts(base_od, og)
        base_oo, _ = run_build(a.xsa, a.raw, a.map, a.columns, a.work / "oversize-oe",
                               og, a.workers, a.lanes, a.target, a.grant, a.cap,
                               env_on, pin)
        assert (base_oo / "index").read_bytes() == index_d.read_bytes(), \
            "oversize gated index differs"
        stage_oo = (base_oo / "logs" / "stages.stderr").read_text()
        assert "ONE_EXPANSION_CHUNK_MERGE" not in stage_oo
        check_journal_and_contexts(base_oo, og)
        plan_o = single(stage_oo.splitlines(), "RANGE_FRAG_PLAN")
        check_oversize_stages(stage_oo, og, plan_o, stride)
        raw_o = check_parity(base_od, base_oo, og, raw_total)
        oversize_line = (f"oversize_groups={og} retained=0 nonretained={og} "
                         f"scan_expand_rows=0 run_expand_rows={int(plan_o['n']) - 1} "
                         f"chi_raw={raw_o}")
        print(f"ONE_EXPANSION_OVERSIZE_PASS pin={pin[0][:16]} size={pin[1]} "
              f"groups={og} retained=0 nonretained={og} primary_wires={og} "
              f"scan_expand_rows=0 replay_rows={int(plan_o['n']) - 1} "
              f"row_expansions=1 chi_raw={raw_o}")
        if a.verify_wires:
            base_v, _ = run_build(a.xsa, a.raw, a.map, a.columns, a.work / "oversize-verify",
                                  og, a.workers, a.lanes, a.target, a.grant, a.cap,
                                  env_verify, pin)
            stage_v = (base_v / "logs" / "stages.stderr").read_text()
            check_oversize_stages(stage_v, og, plan_o, stride, verify=True)
            wires_v = single(stage_v.splitlines(), "RANGE_FRAG_WIRES")
            assert wires_v["expand_rows"] == str(int(plan_o["n"]) - 1), wires_v
            check_journal_and_contexts(base_v, og)
            print(f"VERIFY_WIRES_EXACT=1 groups={og} "
                  f"verify_scan_expand_rows={wires_v['expand_rows']}")

    exact_line = "none"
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
        assert any("source=Wires" in l and int(fields(l)["exact_jobs"]) > 0 for l in unsup), \
            unsup
        wires_e = fields([l for l in stage_eo.splitlines()
                          if l.startswith("RANGE_FRAG_WIRES ")][0])
        assert int(wires_e["expand_rows"]) > 0, wires_e
        retain_e = fields([l for l in stage_eo.splitlines()
                           if l.startswith("RANGE_FRAG_RETAIN ")][0])
        assert int(retain_e["nonretained_ranges"]) >= 1, retain_e
        exact_line = fb_e[0].strip()
        print(f"ONE_EXPANSION_EXACT_PASS pin={pin_e[0][:16]} size={pin_e[1]} "
              f"groups={a.exact_groups} checked={eg['checked']} "
              f"unsupported={eg['fallback']} exact_jobs={eg['exact_jobs']} "
              f"exact_desc={eg['exact_desc']} fallback=\"{fb_e[0].strip()}\"")

    print(f"ONE_EXPANSION_TEST_PASS pin={pin[0][:16]} size={pin[1]} "
          f"retained={a.groups} oversize=\"{oversize_line}\" exact=\"{exact_line}\"")


if __name__ == "__main__":
    main()
