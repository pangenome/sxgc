#!/usr/bin/env python3
"""Gate contract check for gated one-expansion on oversized/two-pass ranges.

Usage:
  one_expansion_oversize_gate.py --default WORK --oe WORK --groups G
      --pin SHA --size N [--mode oversize|retained] [--stride-exp K]
      [--raw-total N]

WORK is the --range-native-work directory (containing range-fragment/).
Compares the unchanged default run with the gated one-expansion run of the same
geometry and checks:
  * canonical index pin/size, fragment/tail/chi-carry/writer-carry/wires bytes;
  * per-range raw chi multiset equality and writer ordinary/deferred/finish
    reconciliation;
  * journal v4 / chi-only / tail-v2 / group log, contexts text_at_calls=0, no
    spool/group/chunk leftovers;
  * ONE_EXPANSION_GRID counters: every range grid-primary (checked=G,
    fallback=0, exact_jobs=0, position_reads=0, ownership=1) and
    m11_samples_seed equal to the stride sampler over the composed runs;
  * RANGE_FRAG_WIRES expand_rows=0/expand_s=0 (the scan pass skips the Wires
    row expansion);
  * mode=oversize: retained_ranges=0, nonretained_ranges=G, every scan load
    exceeds slot_cap, and the single full expansion is the run-stage replay
    (`RANGE_FRAG_RUN expand_rows=corpus_n`, RANGE_FRAG_RETAIN replay_rows=0);
  * mode=retained: retained_ranges=G, replayed=G, replay_rows=corpus_n and the
    run stage adopts all retained ranges (`RANGE_FRAG_RUN ranges=0`);
  * default/off silence: no ONE_EXPANSION_* lines and no chunk-writer lines.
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


def parse_u64s(path):
    b = path.read_bytes()
    assert len(b) % 8 == 0, (path, len(b))
    return struct.unpack(f"<{len(b) // 8}Q", b)


def find_base(path):
    path = Path(path)
    if (path / "range-fragment").is_dir():
        return path / "range-fragment"
    return path


def check_work(base, groups, gated):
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
    stages = (base / "logs" / "stages.stderr").read_text()
    if not gated:
        assert "ONE_EXPANSION_GRID " not in stages, "default run executed the gated grid"
        assert "ONE_EXPANSION_WRITER" not in stages
        assert "XSA_FINISH_CHI_CHUNKS" not in stages
        assert "XSA_CHI_CHUNK_MERGE" not in stages
    return journal, stages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--default", type=Path, required=True)
    ap.add_argument("--oe", type=Path, required=True)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--mode", choices=("oversize", "retained"), default="oversize")
    ap.add_argument("--stride-exp", type=int, default=6)
    ap.add_argument("--raw-total", type=int)
    a = ap.parse_args()
    groups = a.groups
    base_d = find_base(a.default)
    base_o = find_base(a.oe)
    check_work(base_d, groups, False)
    _, stages_o = check_work(base_o, groups, True)

    index_d, index_o = base_d / "index", base_o / "index"
    assert index_d.stat().st_size == a.size and index_o.stat().st_size == a.size
    assert sha(index_d) == sha(index_o) == a.pin, (sha(index_d), sha(index_o), a.pin)

    exact = writer_carry = wires_eq = 0
    for g in range(groups):
        for rel in (f"fragments/frag.{g}", f"full/range.{g}/tail",
                    f"full/range.{g}/chi-carry"):
            assert (base_d / rel).read_bytes() == (base_o / rel).read_bytes(), rel
            exact += 1
        assert (base_d / f"full/range.{g}/writer-carry").read_bytes() == \
            (base_o / f"full/range.{g}/writer-carry").read_bytes(), f"writer-carry {g}"
        writer_carry += 1
        assert (base_d / f"wires/local.{g}").read_bytes() == \
            (base_o / f"wires/local.{g}").read_bytes(), f"wires/local.{g}"
        wires_eq += 1

    chi_raw = byte_equal = 0
    for g in range(groups):
        vd = parse_u64s(base_d / "full" / f"range.{g}" / "chi")
        vo = parse_u64s(base_o / "full" / f"range.{g}" / "chi")
        assert len(vd) == len(vo), (g, len(vd), len(vo))
        assert sorted(vd) == sorted(vo), f"chi multiset differs at range {g}"
        chi_raw += len(vo)
        byte_equal += int((base_d / "full" / f"range.{g}" / "chi").read_bytes() ==
                          (base_o / "full" / f"range.{g}" / "chi").read_bytes())
    if a.raw_total is not None:
        assert chi_raw == a.raw_total, (chi_raw, a.raw_total)

    plan = single(stages_o.splitlines(), "RANGE_FRAG_PLAN")
    corpus_n = int(plan["n"]) - 1
    grid = single(stages_o.splitlines(), "ONE_EXPANSION_GRID")
    assert grid["enabled"] == "1" and grid["checked"] == str(groups), grid
    assert grid["fallback"] == "0" and grid["primary_wires"] == str(groups), grid
    assert grid["exact_jobs"] == "0", grid
    assert grid["exact_desc"] == "0" and grid["exact_mass"] == "0", grid
    assert grid["position_reads"] == "0", grid
    assert grid["ownership"] == "1", grid
    assert grid["rows"] == plan["n"], (grid["rows"], plan["n"])
    assert grid["cache_verify_mismatches"] == "0", grid
    for key in ("run_seam_calls", "run_position_reads", "run_lce_calls",
                "run_prev_lcp_calls", "homog_tie_endpoint_successor_probes",
                "homog_tie_second_tail_probes", "run_seam_slot_cached",
                "sweep_witness_raises"):
        assert key in grid, (key, grid)
    assert int(grid["homog_tie_endpoint_successor_probes"]) > 0, grid
    assert int(grid["run_seam_slot_cached"]) > 0, grid
    assert int(grid["sweep_witness_raises"]) > 0, grid
    assert "ONE_EXPANSION_GRID_FALLBACK" not in stages_o
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in stages_o
    assert "ONE_EXPANSION_CHUNK_MERGE" not in stages_o
    assert "XSA_FINISH_CHI_CHUNKS" not in stages_o
    assert "XSA_CHI_CHUNK_MERGE" not in stages_o
    cert = prefixed(stages_o.splitlines(), "ONE_EXPANSION_GRID_CERT")
    assert len(cert) == 1, cert

    wires = single(stages_o.splitlines(), "RANGE_FRAG_WIRES")
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000", wires
    assert wires["order_calls"] == plan["jobs"], wires
    closed = int(grid["closed_runs"])
    assert closed == int(wires["runs"]), (closed, wires["runs"])
    stride_n = 1 << a.stride_exp
    want_m11 = 0 if closed == 0 else (closed - 1) // stride_n + 1
    assert int(grid["m11_samples_seed"]) == want_m11, (grid["m11_samples_seed"], want_m11)

    retain = single(stages_o.splitlines(), "RANGE_FRAG_RETAIN")
    scans = prefixed(stages_o.splitlines(), "RANGE_FRAG_SCAN")
    assert len(scans) == groups, (len(scans), groups)
    if a.mode == "oversize":
        assert retain["retained_ranges"] == "0", retain
        assert retain["nonretained_ranges"] == str(groups), retain
        assert retain["replayed"] == "0" and retain["replay_rows"] == "0", retain
        slot_cap = int(retain["slot_cap"])
        for s in scans:
            assert s["retained"] == "0", s
            assert int(s["load"]) > slot_cap, (s, slot_cap)
        run = single(stages_o.splitlines(), "RANGE_FRAG_RUN")
        assert run["ranges"] == str(groups), run
        assert run["rows"] == str(corpus_n), (run["rows"], corpus_n)
        assert run["expand_rows"] == str(corpus_n), (run["expand_rows"], corpus_n)
        assert run["order_calls"] == plan["jobs"], run
        expansion_where = "run"
        replay_rows = int(run["expand_rows"])
    else:
        assert retain["retained_ranges"] == str(groups), retain
        assert retain["nonretained_ranges"] == "0", retain
        assert retain["replayed"] == str(groups), retain
        assert retain["replay_rows"] == str(corpus_n), retain
        for s in scans:
            assert s["retained"] == "1", s
        run = single(stages_o.splitlines(), "RANGE_FRAG_RUN")
        assert run["ranges"] == "0" and run["adopted_retained"] == str(groups), run
        expansion_where = "replay"
        replay_rows = int(retain["replay_rows"])

    writers = prefixed(stages_o.splitlines(), "ONE_EXPANSION_WRITER")
    assert len(writers) == groups, len(writers)
    totals = dict(events=0, ordinary=0, deferred=0, finish=0, total=0)
    for w in writers:
        assert w["state_ok"] == "1" and w["carry_ok"] == "1", w
        assert int(w["ordinary"]) + int(w["deferred"]) + int(w["finish"]) == int(w["total"]), w
        for key in totals:
            totals[key] += int(w[key])
    assert totals["total"] == chi_raw, (totals, chi_raw)

    print(f"ONE_EXPANSION_OVERSIZE_GATE_PASS mode={a.mode} pin={a.pin[:16]} "
          f"size={a.size} groups={groups} exact_artifacts={exact}/{groups * 3} "
          f"writer_carry_equal={writer_carry}/{groups} wires_equal={wires_eq}/{groups} "
          f"chi_multiset_equal=1 chi_raw={chi_raw} chi_byte_identical_ranges={byte_equal}/{groups} "
          f"contexts_text_at_zero={groups}/{groups} spool_count=0 "
          f"primary_wires={groups} scan_expand_rows=0 row_expansions=1 "
          f"expansion={expansion_where} expansion_rows={replay_rows} "
          f"closed_runs={closed} m11_samples_seed={want_m11} "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} "
          f"finish={totals['finish']} total={totals['total']}")


if __name__ == "__main__":
    main()
