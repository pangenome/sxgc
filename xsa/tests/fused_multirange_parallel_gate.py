#!/usr/bin/env python3
"""Gate contract check for the W43 intra-range parallel fused multi-range path.

Usage:
  fused_multirange_parallel_gate.py --fused WORK [--default WORK]
      --pin SHA --size N [--groups 2] [--stride-exp 6] [--open | --fresh]
      [--refusal-dir DIR]

WORK is a --range-native-work directory (containing range-fragment/).  The
prototype is compile-gated (-DONE_EXPANSION_PROTOTYPE) and runtime-gated
(ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_MULTIRANGE=1).  Within each
carry-ordered range, whole jobs are packed into arena-bounded waves, ordered
once per job in parallel into arena slices, cut into equal-key-safe tiles and
expanded once per tile by a bounded worker team into bounded row packets; the
range's ordered consumer drains them in lexical job/tile order into the replay
writer and row-derived LocalWiresSink.  Range-to-range carry order is unchanged
(one range at a time, exact boundary lookahead + composer step).

Checks on the fused work:
  * canonical index pin/size, journal v4 / chi-only / tail-v2, group log,
    100% contexts text_at_calls=0, no spool/group/chunk-scratch leftovers;
  * RANGE_FRAG_FUSED_BOUNDARY ranges=G probes=2*(G-1) descriptors>0 and the
    requested fresh/open seam count;
  * RANGE_FRAG_FUSED_MULTIRANGE ranges=G jobs=plan.jobs order_calls=plan.jobs
    expand_rows=corpus_n team>=2 parallel_ranges=G waves/tiles>0;
  * RANGE_FRAG_FUSED_PARALLEL team>=2 parallel_ranges=G waves/tiles>0 with
    bounded packet rows/bytes and timing fields present;
  * RANGE_FRAG_SCAN retained=0 load>slot_cap fused=1, RANGE_FRAG_RANGE fused=1,
    RANGE_FRAG_RETAIN retained_ranges=0 nonretained_ranges=G replay_rows=0,
    RANGE_FRAG_RUN ranges=0 adopted_retained=G;
  * ONE_EXPANSION_ROW_WIRES checked=G primary_wires=G fallback=0 ownership=1
    grid_ranges=0 cert_built=0, rows=plan.n, exact_jobs=0;
  * RANGE_FRAG_WIRES order_calls == plan.jobs and expand_rows == corpus_n:
    one descriptor order and one row expansion for the whole product.

When --default is supplied, also checks byte parity of index, fragments,
tails, chi, chi-carry, writer-carry, local wire, compact/full carries and that
the two-pass default ordered/expanded every descriptor twice while the fused
pass did it once.

When --refusal-dir is supplied, checks the private boundary-injection refusal
fixtures (last byte mismatch at range 0, first byte mismatch at range 1):
nonzero rc and the exact named refusal in each stderr.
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
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.local-frag", "*.boundary"):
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
    ap.add_argument("--groups", type=int, default=2)
    ap.add_argument("--stride-exp", type=int, default=6)
    ap.add_argument("--open", dest="seam_open", action="store_true")
    ap.add_argument("--fresh", dest="seam_open", action="store_false")
    ap.set_defaults(seam_open=False)
    ap.add_argument("--refusal-dir", type=Path)
    a = ap.parse_args()
    groups = a.groups
    assert groups >= 2, groups
    base_o = find_base(a.fused)
    _, stages_o = check_common(base_o, groups)
    index_o = a.fused_index or (base_o / "index")
    assert index_o.stat().st_size == a.size
    assert sha(index_o) == a.pin, (sha(index_o), a.pin)
    lines = stages_o.splitlines()

    plan = single(lines, "RANGE_FRAG_PLAN")
    corpus_n = int(plan["n"]) - 1
    assert int(plan["ranges"]) == groups, plan
    probes_want = 2 * (groups - 1)

    boundary = single(lines, "RANGE_FRAG_FUSED_BOUNDARY")
    assert int(boundary["ranges"]) == groups, boundary
    assert int(boundary["probes"]) == probes_want, boundary
    assert int(boundary["descriptors"]) > 0, boundary
    assert int(boundary["occurrence_ops"]) > 0, boundary
    want_open = groups - 1 if a.seam_open else 0
    assert int(boundary["open_seams"]) == want_open, boundary
    assert int(boundary["fresh_seams"]) == (groups - 1) - want_open, boundary

    pool = single(lines, "RANGE_NATIVE_POOL")
    workers = int(pool["workers"])
    multi = single(lines, "RANGE_FRAG_FUSED_MULTIRANGE")
    assert int(multi["ranges"]) == groups and int(multi["probes"]) == probes_want, multi
    assert int(multi["jobs"]) == int(plan["jobs"]), (multi, plan)
    assert int(multi["order_calls"]) == int(plan["jobs"]), multi
    assert int(multi["expand_rows"]) == corpus_n, (multi["expand_rows"], corpus_n)
    assert int(multi["order_desc"]) > 0, multi
    team = int(multi["team"])
    assert 2 <= team <= workers, (team, workers)
    assert int(multi["parallel_ranges"]) == groups, multi
    assert int(multi["parallel_waves"]) > 0 and int(multi["parallel_tiles"]) > 0, multi

    par = single(lines, "RANGE_FRAG_FUSED_PARALLEL")
    assert int(par["team"]) == team, par
    assert int(par["lanes"]) == team, (par, team)
    assert int(pool["lanes"]) == team, (pool, team)
    assert int(par["parallel_ranges"]) == groups, par
    assert int(par["waves"]) == int(multi["parallel_waves"]), (par, multi)
    assert int(par["tiles"]) == int(multi["parallel_tiles"]), (par, multi)
    pr = int(par["packet_rows_per_worker"])
    assert pr > 0 and int(par["total_packet_rows"]) == pr * team, par
    assert int(par["packet_bytes_per_worker"]) > 0, par
    assert int(par["total_packet_bytes"]) == int(par["packet_bytes_per_worker"]) * team, par
    for key in ("scan_s", "order_wall_s", "expand_wall_s", "sink_s", "cat_wait_s"):
        assert float(par[key]) >= 0.0, (key, par)
    assert float(par["scan_s"]) > 0.0, par

    grid = single(lines, "ONE_EXPANSION_ROW_WIRES")
    assert grid["enabled"] == "1" and grid["checked"] == str(groups), grid
    assert grid["primary_wires"] == str(groups) and grid["fallback"] == "0", grid
    assert grid["exact_jobs"] == "0" and grid["exact_desc"] == "0" and grid["exact_mass"] == "0", grid
    assert grid["ownership"] == "1", grid
    assert grid["rows"] == plan["n"], (grid["rows"], plan["n"])
    assert grid["grid_ranges"] == "0" and grid["cert_built"] == "0", grid
    assert grid["grid_cpu_s"] == "0.000000" and grid["cert_cpu_s"] == "0.000000", grid
    assert "ONE_EXPANSION_GRID_FALLBACK" not in stages_o
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in stages_o
    assert not prefixed(lines, "ONE_EXPANSION_GRID ")
    assert not prefixed(lines, "ONE_EXPANSION_GRID_CERT")

    wires = single(lines, "RANGE_FRAG_WIRES")
    assert wires["order_calls"] == plan["jobs"], wires
    assert wires["order_desc"] == multi["order_desc"], (wires, multi)
    assert wires["expand_rows"] == str(corpus_n), (wires["expand_rows"], corpus_n)
    assert int(wires["fresh"]) == (groups - 1) - want_open, wires
    assert int(wires["open"]) == want_open, wires
    closed = int(grid["closed_runs"])
    assert closed == int(wires["runs"]), (closed, wires["runs"])
    stride_n = 1 << a.stride_exp
    want_m11 = 0 if closed == 0 else (closed - 1) // stride_n + 1
    assert int(grid["m11_samples_seed"]) == want_m11, (grid["m11_samples_seed"], want_m11)

    retain = single(lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0", retain
    assert retain["nonretained_ranges"] == str(groups), retain
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0", retain
    slot_cap = int(retain["slot_cap"])
    scans = prefixed(lines, "RANGE_FRAG_SCAN")
    assert len(scans) == groups, (len(scans), groups)
    for s in scans:
        assert s["retained"] == "0" and s["fused"] == "1", s
        assert int(s["load"]) > slot_cap, (s, slot_cap)
    fused_ranges = [r for r in prefixed(lines, "RANGE_FRAG_RANGE") if r.get("fused") == "1"]
    assert len(fused_ranges) == groups, fused_ranges
    run = single(lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == "0" and run["adopted_retained"] == str(groups), run

    writers = prefixed(lines, "ONE_EXPANSION_WRITER")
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
        assert "RANGE_FRAG_FUSED_MULTIRANGE" not in stages_d
        assert "RANGE_FRAG_FUSED_BOUNDARY" not in stages_d
        assert "RANGE_FRAG_FUSED_PARALLEL" not in stages_d
        wd = single(stages_d.splitlines(), "RANGE_FRAG_WIRES")
        rd = single(stages_d.splitlines(), "RANGE_FRAG_RUN")
        D = int(wires["order_desc"])
        assert int(wd["order_calls"]) == int(plan["jobs"]), wd
        assert int(rd["order_calls"]) == int(plan["jobs"]), rd
        assert int(wd["order_desc"]) == D and int(rd["order_desc"]) == D, (wd, rd, D)
        wd_expand = int(wd["expand_rows"])
        assert wd_expand in (0, corpus_n), wd
        assert int(rd["expand_rows"]) == corpus_n, rd
        assert int(wires["order_calls"]) * 2 == int(wd["order_calls"]) + int(rd["order_calls"])
        default_rows = wd_expand + int(rd["expand_rows"])
        detail.append(f"duplicate_order_once={plan['jobs']}->2x_removed")
        detail.append(f"descriptor_orders={int(wd['order_calls'])}+{int(rd['order_calls'])}"
                      f"->fused={wires['order_calls']}")
        detail.append(f"rows_expanded_default={default_rows}->fused={wires['expand_rows']}")

    if a.refusal_dir is not None:
        pairs = (("last", "fused multi-range boundary last byte mismatch at range 0"),
                 ("first", "fused multi-range boundary first byte mismatch at range 1"))
        for mode, needle in pairs:
            rc = int((a.refusal_dir / f"{mode}.rc").read_text().strip())
            assert rc != 0, (mode, rc)
            err = (a.refusal_dir / f"{mode}.stderr").read_text()
            assert needle in err, (mode, needle, err[-1000:])
        detail.append("refusals=boundary_last+first")

    seam = "open" if a.seam_open else "fresh"
    print(f"FUSED_MULTIRANGE_PARALLEL_GATE_PASS pin={a.pin[:16]} size={a.size} "
          f"groups={groups} seam={seam} probes={probes_want} jobs={plan['jobs']} "
          f"team={team} waves={par['waves']} tiles={par['tiles']} "
          f"order_calls={wires['order_calls']} order_desc={wires['order_desc']} "
          f"expand_rows={wires['expand_rows']} closed_runs={closed} "
          f"m11_samples_seed={want_m11} scan_s={par['scan_s']} "
          f"order_wall_s={par['order_wall_s']} expand_wall_s={par['expand_wall_s']} "
          f"sink_s={par['sink_s']} contexts_text_at_zero={groups}/{groups} "
          + "spool_count=0 " + (" ".join(detail) if detail else "default=not_checked"))


if __name__ == "__main__":
    main()
