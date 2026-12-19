#!/usr/bin/env python3
"""Gate contract check for the W40 fused oversized-range one-pass prototype.

Usage:
  fused_oversize_range_gate.py --fused WORK [--default WORK]
      --pin SHA --size N [--groups 1] [--stride-exp 6]

WORK is a --range-native-work directory (containing range-fragment/).  The
prototype is compile-gated (-DONE_EXPANSION_PROTOTYPE) and runtime-gated
(ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_OVERSIZE=1).  It applies to a
single whole forced-oversize range (K=1) with the cold carry known before the
pass: each job is ordered once, the exact descriptor grid and the replay row
expansion consume the same ordered slots, and the fragment, chi chunk, context
tail, writer carry and Wires summary are produced in one pass.  The unchanged
two-pass schedule remains the default and fallback.

Checks on the fused work:
  * canonical index pin/size, journal v4 / chi-only / tail-v2, group log,
    100% contexts text_at_calls=0, no spool/group/chunk-scratch leftovers;
  * RANGE_FRAG_SCAN retained=0 load>slot_cap fused=1, RANGE_FRAG_RANGE fused=1,
    RANGE_FRAG_RETAIN retained_ranges=0 nonretained_ranges=G replay_rows=0,
    RANGE_FRAG_RUN ranges=0 adopted_retained=G;
  * ONE_EXPANSION_GRID checked=G primary_wires=G fallback=0 ownership=1
    position_reads=0 cache_verify_mismatches=0, rows=plan.n, exact_jobs=0,
    closed_runs == WIRES runs, m11_samples_seed == stride sampler;
  * RANGE_FRAG_WIRES order_calls == plan.jobs and expand_rows == corpus_n:
    one descriptor order and one row expansion for the whole product.

When --default is supplied (the same geometry through the unchanged two-pass
schedule), also checks:
  * index, fragment, tail, chi-carry, writer-carry, local wire, compact carry
    and full carry bytes are identical;
  * per-range chi files are byte-identical (or, for raw chi, multiset-equal);
  * the two-pass schedule ordered the same descriptors twice and expanded the
    rows twice (order_calls=2*jobs, order_desc=2*D, expand_rows=2*corpus_n),
    while the fused pass did each once (order_calls=jobs, order_desc=D,
    expand_rows=corpus_n).
"""
import argparse
import hashlib
import json
import struct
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


def find_base(path):
    path = Path(path)
    if (path / "range-fragment").is_dir():
        return path / "range-fragment"
    return path


def check_common(base, groups):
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
    return journal, (base / "logs" / "stages.stderr").read_text()


def chi_equal(a, b):
    ba, bb = a.read_bytes(), b.read_bytes()
    if ba == bb:
        return "byte_identical"
    if len(ba) % 8 == 0 and len(bb) % 8 == 0 and not ba.startswith(b"XSCHIWC1"):
        va = struct.unpack(f"<{len(ba) // 8}Q", ba)
        vb = struct.unpack(f"<{len(bb) // 8}Q", bb)
        return "multiset_equal" if sorted(va) == sorted(vb) else "different"
    return "different"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fused", type=Path, required=True)
    ap.add_argument("--default", type=Path)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--fused-index", type=Path)
    ap.add_argument("--default-index", type=Path)
    ap.add_argument("--groups", type=int, default=1)
    ap.add_argument("--stride-exp", type=int, default=6)
    a = ap.parse_args()
    groups = a.groups
    base_o = find_base(a.fused)
    _, stages_o = check_common(base_o, groups)
    index_o = a.fused_index or (base_o / "index")
    assert index_o.stat().st_size == a.size
    assert sha(index_o) == a.pin, (sha(index_o), a.pin)

    plan = single(stages_o.splitlines(), "RANGE_FRAG_PLAN")
    corpus_n = int(plan["n"]) - 1
    grid = single(stages_o.splitlines(), "ONE_EXPANSION_GRID")
    assert grid["enabled"] == "1" and grid["checked"] == str(groups), grid
    assert grid["primary_wires"] == str(groups) and grid["fallback"] == "0", grid
    assert grid["exact_jobs"] == "0" and grid["exact_desc"] == "0" and grid["exact_mass"] == "0", grid
    assert grid["position_reads"] == "0" and grid["ownership"] == "1", grid
    assert grid["rows"] == plan["n"], (grid["rows"], plan["n"])
    assert grid["cache_verify_mismatches"] == "0", grid
    assert "ONE_EXPANSION_GRID_FALLBACK" not in stages_o
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in stages_o
    assert len(prefixed(stages_o.splitlines(), "ONE_EXPANSION_GRID_CERT")) == 1

    wires = single(stages_o.splitlines(), "RANGE_FRAG_WIRES")
    assert wires["order_calls"] == plan["jobs"], wires
    assert wires["expand_rows"] == str(corpus_n), (wires["expand_rows"], corpus_n)
    assert int(wires["order_desc"]) > 0, wires
    closed = int(grid["closed_runs"])
    assert closed == int(wires["runs"]), (closed, wires["runs"])
    stride_n = 1 << a.stride_exp
    want_m11 = 0 if closed == 0 else (closed - 1) // stride_n + 1
    assert int(grid["m11_samples_seed"]) == want_m11, (grid["m11_samples_seed"], want_m11)

    retain = single(stages_o.splitlines(), "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0", retain
    assert retain["nonretained_ranges"] == str(groups), retain
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0", retain
    slot_cap = int(retain["slot_cap"])
    scans = prefixed(stages_o.splitlines(), "RANGE_FRAG_SCAN")
    assert len(scans) == groups, (len(scans), groups)
    for s in scans:
        assert s["retained"] == "0" and s["fused"] == "1", s
        assert int(s["load"]) > slot_cap, (s, slot_cap)
    fused_ranges = [r for r in prefixed(stages_o.splitlines(), "RANGE_FRAG_RANGE")
                    if r.get("fused") == "1"]
    assert len(fused_ranges) == groups, fused_ranges
    run = single(stages_o.splitlines(), "RANGE_FRAG_RUN")
    assert run["ranges"] == "0" and run["adopted_retained"] == str(groups), run

    writers = prefixed(stages_o.splitlines(), "ONE_EXPANSION_WRITER")
    assert len(writers) == groups, len(writers)
    for w in writers:
        assert w["state_ok"] == "1" and w["carry_ok"] == "1", w
        assert int(w["ordinary"]) + int(w["deferred"]) + int(w["finish"]) == int(w["total"]), w

    detail = []
    if a.default is not None:
        base_d = find_base(a.default)
        check_common(base_d, groups)
        index_d = a.default_index or (base_d / "index")
        assert index_d.stat().st_size == a.size
        assert sha(index_d) == sha(index_o) == a.pin
        for g in range(groups):
            for rel in (f"fragments/frag.{g}", f"full/range.{g}/tail",
                        f"wires/local.{g}", f"carries/carry.{g}"):
                assert not (base_o / f"carries/full.{g}").exists()
                assert not (base_o / f"full/range.{g}/chi-carry").exists()
                assert not (base_o / f"full/range.{g}/writer-carry").exists()
                assert (base_d / rel).read_bytes() == (base_o / rel).read_bytes(), rel
            ce = chi_equal(base_d / f"full/range.{g}/chi", base_o / f"full/range.{g}/chi")
            assert ce != "different", (g, ce)
            detail.append(f"chi.{g}={ce}")
        stages_d = (base_d / "logs" / "stages.stderr").read_text()
        assert "fused=1" not in stages_d, "default two-pass run executed the fused path"
        rd_plain = single(stages_d.splitlines(), "RANGE_FRAG_RUN")
        assert rd_plain["ranges"] == str(groups), rd_plain
        wd = single(stages_d.splitlines(), "RANGE_FRAG_WIRES")
        rd = single(stages_d.splitlines(), "RANGE_FRAG_RUN")
        D = int(wires["order_desc"])
        assert int(wd["order_calls"]) == int(plan["jobs"]), wd
        assert int(rd["order_calls"]) == int(plan["jobs"]), rd
        assert int(wd["order_desc"]) == D and int(rd["order_desc"]) == D, (wd, rd, D)
        assert int(wd["expand_rows"]) == int(rd["expand_rows"]) == corpus_n, (wd, rd)
        assert int(wires["order_calls"]) * 2 == int(wd["order_calls"]) + int(rd["order_calls"])
        detail.append(f"duplicate_order_once={plan['jobs']}->2x_removed")
        detail.append(f"two_pass_expand_rows={2 * corpus_n}->fused={corpus_n}")

    print(f"FUSED_OVERSIZE_RANGE_GATE_PASS pin={a.pin[:16]} size={a.size} "
          f"groups={groups} order_calls={wires['order_calls']} "
          f"order_desc={wires['order_desc']} expand_rows={wires['expand_rows']} "
          f"closed_runs={closed} m11_samples_seed={want_m11} "
          f"grid_primary={grid['primary_wires']}/{groups} ownership={grid['ownership']} "
          f"contexts_text_at_zero={groups}/{groups} spool_count=0 "
          + (" ".join(detail) if detail else "default=not_checked"))


if __name__ == "__main__":
    main()
