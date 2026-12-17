#!/usr/bin/env python3
"""Artifact/gate contract check for the W7 one-expansion prototype.

Usage: one_expansion_gate.py --default WORK --oe WORK [--pin SHA --size N]
  WORK is the --range-native-work directory (containing range-fragment/).

Compares the gated 100 MB run with the unchanged default replay run:
  * canonical index pin/size;
  * fragment/tail/chi-carry exact bytes;
  * per-range raw chi multiset equality (raw chi order is not claimed);
  * v4 journal / chi-only writer / tail-v2 / groups.ndjson contract;
  * 16/16 context tails text_at_calls=0 and no spool files;
  * ONE_EXPANSION_GRID counters (primary Wires derivation, zero sampled-tail
    position reads, explicit homogeneous-tie endpoint probes, no fallback/exact
    jobs at 100 MB), RANGE_FRAG_WIRES expand_rows=0 (row_expansions=1) and
    ONE_EXPANSION_WRITER totals.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

PIN = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE = 91_598_584
GROUPS = 16
RAW_TOTAL = 29_716_347


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def parse_u64s(path):
    b = path.read_bytes()
    assert len(b) % 8 == 0, (path, len(b))
    return list(struct.unpack(f"<{len(b) // 8}Q", b))


def check_work(root, gated):
    base = root / "range-fragment"
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4", journal.get("format")
    assert journal.get("writer_mode") == "chi-only", journal.get("writer_mode")
    assert journal.get("tail_contract") == "xsa-range-tail-v2", journal.get("tail_contract")
    assert journal.get("groups", {}).get("count") == GROUPS, journal.get("groups")
    entries = [json.loads(line) for line in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == GROUPS and sorted(e["g"] for e in entries) == list(range(GROUPS))
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries), entries[:1]
    assert not list(base.glob("full/range.*/group")), "chi-only writer produced a group artifact"
    for name in ("rows.*", "sideband.*", "*.transport", "*.runs"):
        assert not list(base.rglob(name)), f"forbidden artifact {name}"
    for g in range(GROUPS):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx, (g, ctx[-500:])
    stages = (base / "logs" / "stages.stderr").read_text()
    lines = [line for line in stages.splitlines() if line.startswith("ONE_EXPANSION_GRID ")]
    if gated:
        assert len(lines) == 1, "expected one ONE_EXPANSION_GRID summary"
        f = fields(lines[0])
        assert f["enabled"] == "1" and f["checked"] == str(GROUPS) and f["fallback"] == "0", f
        assert f["exact_jobs"] == "0", f
        assert f["position_reads"] == "0", f
        assert f["ownership"] == "1", f
        assert f["m11_samples_seed"] == "603868", f
        assert f["cache_verify_mismatches"] == "0", f
        assert f["rows"] == "100000504", f
        assert f["primary_wires"] == str(GROUPS), f
        for key in ("run_seam_calls", "run_position_reads", "run_lce_calls",
                    "run_prev_lcp_calls", "homog_tie_endpoint_successor_probes",
                    "homog_tie_second_tail_probes", "run_seam_slot_cached",
                    "sweep_witness_raises", "exact_desc", "exact_mass"):
            assert key in f, (key, f)
        assert int(f["homog_tie_endpoint_successor_probes"]) > 0, f
        assert int(f["run_seam_slot_cached"]) > 0, f
        assert int(f["sweep_witness_raises"]) > 0, f
        assert f["exact_desc"] == "0" and f["exact_mass"] == "0", f
        wires = [line for line in stages.splitlines()
                 if line.startswith("RANGE_FRAG_WIRES ")]
        assert len(wires) == 1, wires
        wf = fields(wires[0])
        assert wf["expand_rows"] == "0" and wf["expand_s"] == "0.000000", wf
        retain = [line for line in stages.splitlines()
                  if line.startswith("RANGE_FRAG_RETAIN ")]
        assert len(retain) == 1, retain
        rf = fields(retain[0])
        assert rf["replay_rows"] == "100000503", rf
        writers = [line for line in stages.splitlines() if line.startswith("ONE_EXPANSION_WRITER ")]
        assert len(writers) == GROUPS, len(writers)
        total = dict(events=0, ordinary=0, deferred=0, finish=0, total=0)
        for line in writers:
            w = fields(line)
            assert w["state_ok"] == "1" and w["carry_ok"] == "1", w
            for key in total:
                total[key] += int(w[key])
        assert total["events"] == 38_647_521, total
        assert total["finish"] == 5, total
        assert total["total"] == RAW_TOTAL, total
        assert total["ordinary"] + total["deferred"] + total["finish"] == RAW_TOTAL, total
    else:
        assert not lines, "default run executed the gated grid"
        assert "ONE_EXPANSION_WRITER" not in stages
    return base, json.loads(json.dumps(total)) if gated else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--default", type=Path, required=True)
    ap.add_argument("--oe", type=Path, required=True)
    ap.add_argument("--pin", default=PIN)
    ap.add_argument("--size", type=int, default=SIZE)
    a = ap.parse_args()
    base_d, _ = check_work(a.default, False)
    base_o, totals = check_work(a.oe, True)
    index_d, index_o = base_d / "index", base_o / "index"
    assert index_d.stat().st_size == a.size and index_o.stat().st_size == a.size
    assert sha(index_d) == sha(index_o) == a.pin
    exact = 0
    for g in range(GROUPS):
        for name in ("fragments/frag.%d" % g, "full/range.%d/tail" % g,
                     "full/range.%d/chi-carry" % g):
            assert (base_d / name).read_bytes() == (base_o / name).read_bytes(), name
            exact += 1
    writer_carry = 0
    for g in range(GROUPS):
        name = "full/range.%d/writer-carry" % g
        assert (base_d / name).read_bytes() == (base_o / name).read_bytes(), name
        writer_carry += 1
    chi_raw = 0
    byte_equal = 0
    for g in range(GROUPS):
        vd = parse_u64s(base_d / "full" / f"range.{g}" / "chi")
        vo = parse_u64s(base_o / "full" / f"range.{g}" / "chi")
        assert len(vd) == len(vo), (g, len(vd), len(vo))
        assert sorted(vd) == sorted(vo), f"chi multiset differs at range {g}"
        chi_raw += len(vo)
        byte_equal += int((base_d / "full" / f"range.{g}" / "chi").read_bytes() ==
                          (base_o / "full" / f"range.{g}" / "chi").read_bytes())
    assert chi_raw == RAW_TOTAL, chi_raw
    print(f"ONE_EXPANSION_GATE_PASS pin={a.pin[:16]} exact_artifacts={exact}/{GROUPS*3} "
          f"writer_carry_equal={writer_carry}/{GROUPS} "
          f"chi_multiset_equal=1 chi_raw={chi_raw} chi_byte_identical_ranges={byte_equal}/{GROUPS} "
          f"contexts_text_at_zero={GROUPS}/{GROUPS} spool_count=0 "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} finish={totals['finish']} "
          f"total={totals['total']}")


if __name__ == "__main__":
    main()
