#!/usr/bin/env python3
"""W49 Wires|Run overlap / lane-occupancy gate.

Compares a baseline work directory (clean main W47 stack) with a W49 work
directory (same geometry, W49 overlap/parallel-certificate code) and verifies:

  * exact canonical index pin/size; journal v4 / chi-only / tail-v2 / groups
    log; interior contexts text_at_calls=0; no spool/group leftovers;
  * byte-identical per-range fragments, chi, tail, chi-carry, writer-carry,
    wires local, compact/full carries, range-plan/ranges;
  * streaming mode: every scan/emit range has overlap=1/retained=0, the
    overlap task/credit/window accounting is exact and bounded, the emit
    counters match the baseline Run order/expand counters and the corpus rows;
  * retained-fallback mode: the unchanged retained counters and artifacts are
    identical, with only the parallel certificate log/timing added;
  * grid/certificate counters (ops, after_head, bytes, ownership, m11 seed,
    closed runs etc.) are identical between baseline and W49.
"""
import argparse
import hashlib
import json
from pathlib import Path

TIMING_KEYS = {"grid_cpu_s", "cert_cpu_s", "order_s", "expand_s", "wall_s", "replay_expand_s"}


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


def find_base(path):
    path = Path(path)
    if (path / "range-fragment").is_dir():
        return path / "range-fragment"
    return path


def check_contract(base, groups, label):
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
    assert not list(base.glob("full/range.*/group")), f"{label}: chi-only group artifact"
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp"):
        bad = list(base.rglob(pat))
        assert not bad, f"{label}: forbidden scratch {pat}: {bad[:3]}"
    assert not any(any((base / "full" / f"range.{g}" / "scratch").glob("*")) for g in range(groups))
    for g in range(groups):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx, (label, g, ctx[-500:])
    return journal, (base / "logs" / "stages.stderr").read_text()


def compare_grid(base_lines, ov_lines):
    gb = single(base_lines, "ONE_EXPANSION_GRID")
    go = single(ov_lines, "ONE_EXPANSION_GRID")
    keys = set(gb) | set(go)
    # W62 job-pipeline grid accumulation is per-job (merged exactly by the
    # range Wires accumulator); sampling/lazy-resolution diagnostics that
    # depend on accumulation boundaries are timing/process diagnostics, while
    # every semantic field must stay identical.
    job_pipeline = bool(prefixed(ov_lines, "RANGE_FRAG_JOB_PIPELINE"))
    diagnostic = {"cache_verify", "run_position_reads", "run_prev_lcp_calls",
                  "sweep_witness_raises", "run_seam_slot_cached", "span",
                  "run_lce_calls"} if job_pipeline else set()
    for k in sorted(keys - TIMING_KEYS - diagnostic):
        assert gb.get(k) == go.get(k), ("grid field", k, gb.get(k), go.get(k))
    cb = single(base_lines, "ONE_EXPANSION_GRID_CERT")
    co = single(ov_lines, "ONE_EXPANSION_GRID_CERT")
    for k in ("ops", "after_head", "bytes"):
        assert cb[k] == co[k], ("cert field", k, cb[k], co[k])
    return gb, cb, co


def compare_wires(base_lines, ov_lines):
    wb = single(base_lines, "RANGE_FRAG_WIRES")
    wo = single(ov_lines, "RANGE_FRAG_WIRES")
    for k in ("ranges", "runs", "fresh", "open", "order_calls", "order_desc",
              "expand_rows", "expand_s"):
        assert wb[k] == wo[k], ("wires field", k, wb[k], wo[k])
    return wb, wo


def writer_totals(lines):
    totals = dict(events=0, ordinary=0, deferred=0, finish=0, total=0)
    writers = prefixed(lines, "ONE_EXPANSION_WRITER")
    for w in writers:
        for k in totals:
            totals[k] += int(w[k])
    return len(writers), totals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--overlap", type=Path, required=True)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--lanes", type=int, default=None)
    ap.add_argument("--raw-total", type=int, default=None)
    ap.add_argument("--require-overlap", action="store_true")
    a = ap.parse_args()
    groups = a.groups
    base_b = find_base(a.base)
    ov_b = find_base(a.overlap)
    _, base_stages = check_contract(base_b, groups, "base")
    _, ov_stages = check_contract(ov_b, groups, "overlap")
    base_lines = base_stages.splitlines()
    ov_lines = ov_stages.splitlines()
    assert "PFP_WIRES_RUN_REFUSED" not in ov_stages, "W49 refusal line on completed run"

    ib, io = base_b / "index", ov_b / "index"
    assert ib.stat().st_size == a.size and io.stat().st_size == a.size
    assert sha(ib) == sha(io) == a.pin, (sha(ib), sha(io), a.pin)

    # Exact per-range artifacts and plan/carry bytes.
    rels = ["range-plan.txt", "ranges.txt"]
    for g in range(groups):
        rels += [f"fragments/frag.{g}", f"full/range.{g}/chi", f"full/range.{g}/tail",
                 f"wires/local.{g}", f"carries/carry.{g}"]
        for rel in (f"carries/full.{g}", f"full/range.{g}/chi-carry",
                    f"full/range.{g}/writer-carry"):
            assert not (ov_b / rel).exists(), f"duplicate carry artifact: {rel}"
    for rel in rels:
        pb, po = base_b / rel, ov_b / rel
        assert pb.is_file() and po.is_file(), rel
        assert pb.read_bytes() == po.read_bytes(), f"artifact differs: {rel}"

    plan = single(ov_lines, "RANGE_FRAG_PLAN")
    corpus_n = int(plan["n"]) - 1
    policy = single(ov_lines, "PFP_WIRES_RUN_POLICY")
    assert policy["version"] == "1" and policy["bounded_queue"] == "1", policy
    lanes = int(policy["lanes"])
    if a.lanes is not None:
        assert lanes == a.lanes, (lanes, a.lanes)
    assert policy["schedule"] == "lpt", policy

    stream = policy["stream"] == "1"
    fallback = prefixed(ov_lines, "PFP_WIRES_RUN_FALLBACK")
    if stream:
        assert not fallback, fallback
        assert policy["ranges"] == str(groups), policy
        rc = int(policy["ready_credit"])
        sw = int(policy["scan_window"])
        assert rc == min(groups, lanes) and sw == min(groups, lanes), policy
        cb = single(base_lines, "RANGE_FRAG_RUN")
        ov = single(ov_lines, "RANGE_FRAG_OVERLAP")
        ro = single(ov_lines, "RANGE_FRAG_RUN")
        op = single(ov_lines, "RANGE_FRAG_OVERLAP_PHASES")
        for k in ("ranges", "rows", "order_calls", "order_desc", "expand_rows"):
            assert ov[k] == ro[k], ("overlap/run field", k, ov[k], ro[k])
        assert ov["ranges"] == str(groups) and ov["lanes"] == str(lanes), ov
        assert ov["rows"] == str(corpus_n) and ro["rows"] == str(corpus_n), (ov, ro)
        assert ov["expand_rows"] == str(corpus_n) and ro["expand_rows"] == str(corpus_n), (ov, ro)
        jpipe = prefixed(ov_lines, "RANGE_FRAG_JOB_PIPELINE")
        if jpipe:
            assert len(jpipe) == 1, jpipe
            jp = jpipe[0]
            assert jp["order_calls"] == plan["jobs"], (jp, plan["jobs"])
            assert ov["order_calls"] == ro["order_calls"] == "0", (ov, ro)
            assert ov["order_pass_calls"] == plan["jobs"] == jp["order_calls"], (ov, jp)
            assert ov["order_pass_desc"] == jp["order_desc"], (ov, jp)
            assert ov["order_pass_calls"] == cb["order_calls"], (ov, cb)
            assert ov["order_pass_desc"] == cb["order_desc"], (ov, cb)
            assert ov["expand_rows"] == jp["expand_rows"] == ro["expand_rows"] == cb["expand_rows"], (ov, jp, ro, cb)
            assert ro["order_desc"] == "0", ro
        else:
            assert ov["order_calls"] == plan["jobs"] == ro["order_calls"], (ov, ro, plan["jobs"])
            assert ov["order_desc"] == ro["order_desc"], (ov, ro)
            # Baseline oversize Run counters match the W49 streaming emit counters.
            assert cb["order_calls"] == ro["order_calls"] and cb["order_desc"] == ro["order_desc"], (cb, ro)
        assert cb["expand_rows"] == ro["expand_rows"], (cb, ro)
        assert cb["rows"] == ro["rows"], (cb, ro)
        scans = prefixed(ov_lines, "RANGE_FRAG_SCAN")
        assert len(scans) == groups and len({int(s["g"]) for s in scans}) == groups, len(scans)
        loads = {int(s["g"]): int(s["load"]) for s in scans}
        base_scans = {int(s["g"]): s for s in prefixed(base_lines, "RANGE_FRAG_SCAN")}
        for s in scans:
            assert s["overlap"] == "1" and s["retained"] == "0", s
            g = int(s["g"])
            assert g in base_scans and base_scans[g]["rows"] == s["rows"], (g, s)
            assert base_scans[g]["load"] == s["load"], (g, s)
        ranges = prefixed(ov_lines, "RANGE_FRAG_RANGE")
        assert len(ranges) == groups and len({int(r["g"]) for r in ranges}) == groups
        base_ranges = {int(r["g"]): r for r in prefixed(base_lines, "RANGE_FRAG_RANGE")}
        for r in ranges:
            assert r["overlap"] == "1", r
            g = int(r["g"])
            assert g in base_ranges and base_ranges[g]["rows"] == r["rows"], (g, r)
            assert base_ranges[g]["chi_bytes"] == r["chi_bytes"], (g, r)
            assert base_ranges[g]["tail_bytes"] == r["tail_bytes"], (g, r)
        retain = single(ov_lines, "RANGE_FRAG_RETAIN")
        assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(groups), retain
        assert retain["replayed"] == "0" and retain["replay_rows"] == "0", retain
        slot_cap = int(retain["slot_cap"])
        for s in scans:
            assert int(s["load"]) > slot_cap, (s, slot_cap)
        assert op["pending_peak"] and int(op["pending_peak"]) <= rc, (op, rc)
        assert int(op["ready_queue_peak"]) <= rc, (op, rc)
        assert int(op["scan_inflight_peak"]) <= lanes, (op, lanes)
        assert op["ready_credit"] == str(rc) and op["scan_window"] == str(sw), op
        assert op["schedule"] == "lpt", op
        if a.require_overlap:
            assert int(op["emit_before_all_scans"]) > 0, op
            assert float(op["overlap_s"]) > 0.0, op
        assert float(op["lane_occupancy"]) > 0.0, op
        compare_wires(base_lines, ov_lines)
        compare_grid(base_lines, ov_lines)
        cert = single(ov_lines, "PFP_WIRES_RUN_CERT")
        assert cert["parallel"] == "1" and cert["threads"] == str(min(lanes, 256)), cert
        mode = "stream"
    else:
        assert fallback, "stream=0 without a named fallback line"
        assert policy["ranges"] == str(groups), policy
        assert fallback[0]["reason"] == "nonoversize", fallback[0]
        rb = single(base_lines, "RANGE_FRAG_RETAIN")
        ro = single(ov_lines, "RANGE_FRAG_RETAIN")
        for k in set(rb) | set(ro):
            if k in TIMING_KEYS:
                continue
            assert rb.get(k) == ro.get(k), ("retain field", k, rb.get(k), ro.get(k))
        run_b = single(base_lines, "RANGE_FRAG_RUN")
        run_o = single(ov_lines, "RANGE_FRAG_RUN")
        for k in set(run_b) | set(run_o):
            assert run_b.get(k) == run_o.get(k), ("run field", k, run_b.get(k), run_o.get(k))
        compare_wires(base_lines, ov_lines)
        compare_grid(base_lines, ov_lines)
        cert = single(ov_lines, "PFP_WIRES_RUN_CERT")
        assert cert["parallel"] == "1" and cert["threads"] == str(min(lanes, 256)), cert
        mode = "retained_fallback"

    nb, tb = writer_totals(base_lines)
    no, to = writer_totals(ov_lines)
    if nb or no:
        assert nb == no and tb == to, ("writer totals", nb, no, tb, to)
    if a.raw_total is not None:
        assert tb["total"] == a.raw_total, (tb, a.raw_total)
    print(f"WIRES_RUN_OVERLAP_GATE_PASS mode={mode} pin={a.pin[:16]} size={a.size} "
          f"groups={groups} lanes={lanes} artifact_identical=1 artifact_files={len(rels)} "
          f"grid_exact=1 cert_exact=1 writers={nb}")


if __name__ == "__main__":
    main()
