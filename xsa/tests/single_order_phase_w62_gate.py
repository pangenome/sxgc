#!/usr/bin/env python3
"""W62 job-level single-order run-grid phase pipeline gate.

Checks an exact default range-fragment work directory produced in the
all-oversize supported regime:

  * canonical pin/size and journal v4 / chi-only / tail-v2 / groups log;
  * every context interior has text_at_calls=0 and no spool/scratch leftover;
  * RANGE_FRAG_JOB_PIPELINE is present with one order pass (order_calls ==
    plan jobs, order_desc == the single passed descriptor total);
  * RANGE_FRAG_WIRES accounts the one order pass and zero scan expansion;
    RANGE_FRAG_RUN accounts zero further orders and exactly raw_total expanded
    rows; RANGE_FRAG_OVERLAP has job_pipeline=1 and matching pass counters;
  * ONE_EXPANSION_GRID remains primary for every range with position_reads=0,
    cache_verify_mismatches=0, ownership=1 and closed_runs == Wires runs;
  * optionally byte-identical per-range artifacts against a baseline arm.
"""
import argparse
import hashlib
import json
from pathlib import Path

TIMING_KEYS = {"grid_cpu_s", "cert_cpu_s", "order_s", "expand_s", "wall_s",
               "tile_plan_s", "scan_wall_sum", "emit_wall_sum", "sink_s",
               "proc_cpu_s", "child_cpu_s", "total_cpu_s", "avg_cores",
               "lane_occupancy", "overlap_s", "first_emit_start_s",
               "last_scan_end_s", "last_emit_end_s", "replay_expand_s",
               "order_pass_s"}


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def prefixed(lines, prefix):
    return [fields(l) for l in lines if l.startswith(prefix + " ")]


def single(lines, prefix):
    vals = prefixed(lines, prefix)
    assert len(vals) == 1, (prefix, vals)
    return vals[0]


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--baseline", type=Path, default=None)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--raw-total", type=int, required=True)
    ap.add_argument("--verify-log", type=Path, default=None)
    a = ap.parse_args()
    base = find_base(a.work)
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4"
    assert journal.get("writer_mode") == "chi-only"
    assert journal.get("tail_contract") == "xsa-range-tail-v2"
    assert journal.get("state") == "complete"
    assert journal.get("groups", {}).get("count") == a.groups
    entries = [json.loads(l) for l in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == a.groups and sorted(e["g"] for e in entries) == list(range(a.groups))
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries)
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp"):
        bad = list(base.rglob(pat))
        assert not bad, f"forbidden scratch {pat}: {bad[:3]}"
    assert not any(any((base / "full" / f"range.{g}" / "scratch").glob("*"))
                   for g in range(a.groups))
    for g in range(a.groups):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx, (g, ctx[-300:])

    idx = base.parent / "index"
    if not idx.is_file():
        idx = base / "index"
    if idx.is_file():
        assert idx.stat().st_size == a.size, idx.stat().st_size
        assert sha(idx) == a.pin, sha(idx)

    lines = (base / "logs" / "stages.stderr").read_text().splitlines()
    plan = single(lines, "RANGE_FRAG_PLAN")
    jobs = int(plan["jobs"])
    jp = single(lines, "RANGE_FRAG_JOB_PIPELINE")
    ov = single(lines, "RANGE_FRAG_OVERLAP")
    op = single(lines, "RANGE_FRAG_OVERLAP_PHASES")
    wr = single(lines, "RANGE_FRAG_WIRES")
    rn = single(lines, "RANGE_FRAG_RUN")
    grid = single(lines, "ONE_EXPANSION_GRID")
    bd = single(lines, "RANGE_FRAG_JOB_BOUNDARY")
    assert ov.get("job_pipeline") == "1" and op.get("job_pipeline") == "1"
    assert jp["jobs"] == str(jobs) and jp["order_calls"] == str(jobs)
    assert jp["phase_jobs"] == str(jobs)
    assert ov["order_calls"] == "0" and ov["order_desc"] == "0"
    assert ov["order_pass_calls"] == str(jobs)
    assert ov["order_pass_desc"] == jp["order_desc"]
    assert ov["expand_rows"] == jp["expand_rows"] == rn["expand_rows"] == str(a.raw_total)
    assert wr["order_calls"] == str(jobs)
    assert wr["order_desc"] == jp["order_desc"]
    assert wr["expand_rows"] == "0"
    assert rn["order_calls"] == "0" and rn["order_desc"] == "0"
    assert rn["rows"] == ov["rows"] == str(a.raw_total)
    # Wires stage accounts the one descriptor order; Run accounts one expansion.
    assert int(wr["order_calls"]) + int(rn["order_calls"]) == jobs
    assert int(wr["expand_rows"]) + int(rn["expand_rows"]) == a.raw_total
    assert 0 < int(op["ready_credit"]) <= a.groups
    assert 0 < int(op["scan_window"]) <= a.groups
    assert bd["probes"] == str(max(0, a.groups - 1))
    assert grid["checked"] == grid["primary_wires"] == str(a.groups)
    assert grid["fallback"] == "0" and grid["ownership"] == "1"
    assert grid["position_reads"] == "0" and grid["cache_verify_mismatches"] == "0"
    assert grid["closed_runs"] == wr["runs"]
    assert int(grid["m11_samples_seed"]) > 0
    assert jp["phase_m11"] == grid["m11_samples_seed"], (jp["phase_m11"], grid["m11_samples_seed"])
    assert "PFP_WIRES_RUN_FALLBACK" not in "\n".join(lines)
    if a.verify_log is not None:
        assert "VERIFY_WIRES_EXACT=1" in a.verify_log.read_text(), a.verify_log

    for g in range(a.groups):
        for rel in (f"carries/full.{g}", f"full/range.{g}/chi-carry",
                    f"full/range.{g}/writer-carry"):
            assert not (base / rel).exists(), f"duplicate carry artifact present: {rel}"
        assert not list((base / "full" / f"range.{g}" / "scratch").glob("*")), \
            f"range {g} scratch not clean"
        assert (base / "carries" / f"carry.{g}").stat().st_size == 8336
    if a.baseline is not None:
        bbase = find_base(a.baseline)
        rels = ["range-plan.txt", "ranges.txt"]
        for g in range(a.groups):
            rels += [f"fragments/frag.{g}", f"full/range.{g}/chi", f"full/range.{g}/tail",
                     f"wires/local.{g}", f"carries/carry.{g}"]
        for rel in rels:
            assert (bbase / rel).read_bytes() == (base / rel).read_bytes(), rel
        blines = (bbase / "logs" / "stages.stderr").read_text().splitlines()
        bg = single(blines, "ONE_EXPANSION_GRID")
        for k in sorted(set(bg) | set(grid)):
            if k in TIMING_KEYS or k in {"cache_verify", "run_position_reads",
                                          "run_prev_lcp_calls", "sweep_witness_raises",
                                          "run_seam_slot_cached", "span",
                                          "run_lce_calls"}:
                continue
            assert bg.get(k) == grid.get(k), ("grid semantic field", k, bg.get(k), grid.get(k))

    print(f"SINGLE_ORDER_PHASE_W62_GATE_PASS pin={a.pin[:16]} size={a.size} "
          f"groups={a.groups} jobs={jobs} order_calls={wr['order_calls']} "
          f"order_desc={wr['order_desc']} run_order_calls={rn['order_calls']} "
          f"expand_rows={rn['expand_rows']} tiles={jp['tiles']} "
          f"pool_cap={jp['pool_cap']} peak_retained_slots={jp['peak_retained_slots']} "
          f"boundary_probes={bd['probes']} baseline_artifacts="
          f"{'identical' if a.baseline else 'not_given'}")


if __name__ == "__main__":
    main()
