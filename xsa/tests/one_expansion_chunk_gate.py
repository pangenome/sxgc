#!/usr/bin/env python3
"""Combined one-expansion + compressed chunk chi gate check (W18).

Compares:
  * default work tree (runtime gates off, raw u64 chi);
  * optional one-expansion raw work tree (ONE_EXPANSION_PROTOTYPE=1 only);
  * gated one-expansion + compressed chunk work tree
    (ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1, private build
     XSA_BUILD_COMPRESSED_CHI_CHUNKS=1).

Requires the standalone chi_witness_chunks_test binary (compiled by
compressed_chi_chunks.py unit) for exact raw-multiset verification and optional
canonical byte comparison.

Checks:
  * exact index pin/size and fragment/tail bytes;
  * per-range chunk raw multiset equals the default raw u64 chi fragment;
  * chunk header/raw sums, disk sizes and canonical byte identity;
  * writer ordinary/deferred/finish/event totals and per-range chunk merge
    reconciliation (`ONE_EXPANSION_WRITER` / `ONE_EXPANSION_CHUNK_MERGE`);
  * journal v4 / chi-only / tail-v2 / group log, contexts text_at_calls=0,
    no spool, temp, group or chunk spill leftovers;
  * default/off and one-expansion-only silence (no chunk format paths).
"""
import argparse
import hashlib
import json
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

MAGIC = b"XSCHIWC1"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def find_base(path):
    path = Path(path)
    if (path / "range-fragment").is_dir():
        return path / "range-fragment"
    return path


def parse_prefix(lines, prefix):
    return [fields(line) for line in lines if line.startswith(prefix + " ")]


def chunk_header(path):
    with open(path, "rb") as f:
        head = f.read(192)
    assert len(head) == 192 and head[:8] == MAGIC, (path, head[:8])
    import struct
    raw, unique = struct.unpack_from("<QQ", head, 40)
    chunks, = struct.unpack_from("<Q", head, 72)
    return {"raw": raw, "unique": unique, "chunks": chunks}


def check_journal(base, groups, label):
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4", (label, journal.get("format"))
    assert journal.get("writer_mode") == "chi-only", (label, journal.get("writer_mode"))
    assert journal.get("tail_contract") == "xsa-range-tail-v2", (label, journal.get("tail_contract"))
    assert journal.get("groups", {}).get("count") == groups, (label, journal.get("groups"))
    entries = [json.loads(line) for line in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == groups and sorted(e["g"] for e in entries) == list(range(groups)), label
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries), (label, entries[:1])
    assert not list(base.glob("full/range.*/group")), f"{label}: group artifact"
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*",
                "*.merge-tmp"):
        bad = list(base.rglob(pat))
        assert not bad, f"{label}: forbidden scratch {pat}: {bad[:3]}"
    return journal


def artifact_sha_exact(a, b, groups, kinds):
    exact = 0
    for g in range(groups):
        for rel in kinds(g):
            pa, pb = a / rel, b / rel
            assert pa.is_file() and pb.is_file(), (rel, pa, pb)
            assert sha(pa) == sha(pb), f"artifact differs: {rel}"
            exact += 1
    return exact


def contexts_zero(base, groups):
    count = 0
    for g in range(groups):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        if "SIDEBAND_TIME" in ctx and "text_at_calls=0" in ctx:
            count += 1
    return count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify-bin", type=Path, required=True)
    ap.add_argument("--default", type=Path, required=True)
    ap.add_argument("--chunk", type=Path, required=True)
    ap.add_argument("--oe-raw", type=Path)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--corpus-n", type=int, required=True)
    ap.add_argument("--raw-total", type=int, required=True)
    ap.add_argument("--pin", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--events", type=int)
    ap.add_argument("--ordinary", type=int)
    ap.add_argument("--deferred", type=int)
    ap.add_argument("--finish", type=int)
    ap.add_argument("--byte-identical", action="store_true",
                    help="convert default raw chi and require byte-identical chunk files")
    ap.add_argument("--expect-oversize", action="store_true",
                    help="require the combined run to be all nonretained/oversized "
                         "with the single expansion in the run stage")
    a = ap.parse_args()

    default = find_base(a.default)
    chunk = find_base(a.chunk)
    oe_raw = find_base(a.oe_raw) if a.oe_raw else None
    groups = a.groups
    verify_bin = a.verify_bin.resolve()

    # default: unchanged raw path and silence
    check_journal(default, groups, "default")
    dstage = (default / "logs" / "stages.stderr").read_text()
    assert "ONE_EXPANSION_" not in dstage, "default stage log contains one-expansion lines"
    assert "XSA_FINISH_CHI_CHUNKS" not in dstage, "default stage log contains chunk writer"
    assert "XSA_CHI_CHUNK_MERGE" not in (default / "logs" / "assemble.stderr").read_text(), \
        "default assembly emitted chunk merge"
    assert "XSA_CHI_CHUNKS_LAYOUT" not in (default / "logs" / "assemble.stderr").read_text()
    d_raw = 0
    for g in range(groups):
        p = default / "full" / f"range.{g}" / "chi"
        with open(p, "rb") as fh:
            b = fh.read(8)
        assert b != MAGIC, (p, b)
        assert p.stat().st_size % 8 == 0, p
        d_raw += p.stat().st_size // 8
    assert d_raw == a.raw_total, (d_raw, a.raw_total)
    assert (default / "index").stat().st_size == a.size
    assert sha(default / "index") == a.pin

    chunk_journal = check_journal(chunk, groups, "chunk")
    assert (chunk / "index").stat().st_size == a.size
    assert sha(chunk / "index") == a.pin
    cstage = (chunk / "logs" / "stages.stderr").read_text()
    cassemble = (chunk / "logs" / "assemble.stderr").read_text()

    # artifacts identical to default; cumulative/duplicate carries absent
    kinds = lambda g: (f"fragments/frag.{g}", f"full/range.{g}/tail")
    exact = artifact_sha_exact(default, chunk, groups, kinds)
    assert exact == groups * 2, (exact, groups * 2)
    for g in range(groups):
        for rel in (f"carries/full.{g}", f"full/range.{g}/chi-carry",
                    f"full/range.{g}/writer-carry"):
            assert not (chunk / rel).exists(), f"duplicate carry artifact: {rel}"

    # contexts / no leftovers
    ctx_zero = contexts_zero(chunk, groups)
    assert ctx_zero == groups, (ctx_zero, groups)

    # stage accounting
    grid = parse_prefix(cstage.splitlines(), "ONE_EXPANSION_GRID")
    assert len(grid) == 1, grid
    gf = grid[0]
    assert gf["enabled"] == "1" and gf["checked"] == str(groups) and gf["fallback"] == "0", gf
    assert gf["exact_jobs"] == "0" and gf["position_reads"] == "0", gf
    assert gf["ownership"] == "1" and gf["primary_wires"] == str(groups), gf
    wires = parse_prefix(cstage.splitlines(), "RANGE_FRAG_WIRES")
    assert len(wires) == 1 and wires[0]["expand_rows"] == "0" and \
        wires[0]["expand_s"] == "0.000000", wires
    if a.expect_oversize:
        retain = parse_prefix(cstage.splitlines(), "RANGE_FRAG_RETAIN")
        assert len(retain) == 1, retain
        rf = retain[0]
        assert rf["retained_ranges"] == "0" and rf["nonretained_ranges"] == str(groups), rf
        assert rf["replayed"] == "0" and rf["replay_rows"] == "0", rf
        scans = parse_prefix(cstage.splitlines(), "RANGE_FRAG_SCAN")
        assert len(scans) == groups, (len(scans), groups)
        for sc in scans:
            assert sc["retained"] == "0" and int(sc["load"]) > int(rf["slot_cap"]), (sc, rf)
        run = parse_prefix(cstage.splitlines(), "RANGE_FRAG_RUN")
        assert len(run) == 1, run
        corpus_rows = a.corpus_n - 1
        assert run[0]["ranges"] == str(groups), run
        assert run[0]["rows"] == str(corpus_rows), (run[0], corpus_rows)
        assert run[0]["expand_rows"] == str(corpus_rows), (run[0], corpus_rows)
    writers = parse_prefix(cstage.splitlines(), "ONE_EXPANSION_WRITER")
    merges = parse_prefix(cstage.splitlines(), "ONE_EXPANSION_CHUNK_MERGE")
    assert len(writers) == groups, len(writers)
    assert len(merges) == groups, len(merges)
    w_by_id = {int(w["range_id"]): w for w in writers}
    m_by_id = {int(m["range_id"]): m for m in merges}
    assert set(w_by_id) == set(range(groups)) and set(m_by_id) == set(range(groups))
    totals = {k: 0 for k in ("events", "ordinary", "deferred", "finish", "total")}
    phase1_chunks = 0
    phase1_bytes = 0
    for g in range(groups):
        w, m = w_by_id[g], m_by_id[g]
        assert w["state_ok"] == "1" and w["carry_ok"] == "1", w
        for k in totals:
            totals[k] += int(w[k])
        assert int(m["ordinary"]) == int(w["ordinary"]), (g, m, w)
        assert int(m["deferred"]) == int(w["deferred"]), (g, m, w)
        assert int(m["finish"]) == int(w["finish"]), (g, m, w)
        assert int(m["raw"]) == int(w["ordinary"]) + int(w["deferred"]) + int(w["finish"]), (g, m, w)
        assert int(m["unique"]) <= int(m["raw"]), (g, m)
        chi_p = chunk / "full" / f"range.{g}" / "chi"
        assert int(m["chi_bytes"]) == chi_p.stat().st_size, (g, m, chi_p.stat().st_size)
        assert int(m["chi_bytes"]) == int(w["chi_bytes"]), (g, m, w)
        wlog = (chunk / "full" / f"range.{g}" / "writer.stderr").read_text()
        p1 = parse_prefix(wlog.splitlines(), "XSA_FINISH_CHI_CHUNKS")
        assert len(p1) == 1, (g, p1)
        p1 = p1[0]
        assert int(p1["raw"]) == int(w["ordinary"]), (g, p1, w)
        assert int(p1["unique"]) == int(p1["raw"]), (g, p1)
        phase1_chunks += int(p1["chunks"])
        phase1_bytes += int(p1["bytes"])
    assert totals["ordinary"] + totals["deferred"] + totals["finish"] == totals["total"], totals
    assert totals["total"] == a.raw_total, (totals, a.raw_total)
    for key, want in (("events", a.events), ("ordinary", a.ordinary),
                      ("deferred", a.deferred), ("finish", a.finish)):
        if want is not None:
            assert totals[key] == want, (key, totals[key], want)

    # chunk artifacts: exact raw multiset vs default raw chi and canonical bytes
    c_raw = c_bytes = c_chunks = 0
    tmp_convert = Path(tempfile.mkdtemp(prefix="oe-chunk-convert-"))
    try:
        for g in range(groups):
            cp = chunk / "full" / f"range.{g}" / "chi"
            dp = default / "full" / f"range.{g}" / "chi"
            h = chunk_header(cp)
            c_raw += h["raw"]
            c_chunks += h["chunks"]
            c_bytes += cp.stat().st_size
            p = sp.run([str(verify_bin), "verify", str(cp), str(dp), str(a.corpus_n)],
                       capture_output=True, text=True)
            assert p.returncode == 0, (g, p.stdout[-2000:], p.stderr[-4000:])
            line = [s for s in p.stdout.splitlines() if s.startswith("CHI_CHUNKS_VERIFY ")]
            assert line, p.stdout
            vf = fields(line[-1])
            assert vf["exact"] == "1" and int(vf["raw_count"]) == int(dp.stat().st_size // 8), \
                (g, vf, dp.stat().st_size)
            if a.byte_identical:
                conv = tmp_convert / f"conv.{g}"
                q = sp.run([str(verify_bin), "convert", str(dp), str(conv), str(a.corpus_n)],
                           capture_output=True, text=True)
                assert q.returncode == 0, (g, q.stdout[-2000:], q.stderr[-4000:])
                assert sha(cp) == sha(conv), f"chunk differs from canonical convert: range {g}"
    finally:
        shutil.rmtree(tmp_convert, ignore_errors=True)
    assert c_raw == a.raw_total, (c_raw, a.raw_total)
    raw_bytes = a.raw_total * 8
    assert c_bytes < raw_bytes, (c_bytes, raw_bytes)
    assert phase1_bytes > 0, phase1_bytes

    layout = parse_prefix(cassemble.splitlines(), "XSA_CHI_CHUNKS_LAYOUT")
    assert len(layout) == 1, layout
    lf = layout[0]
    assert int(lf["fragments"]) == groups
    assert int(lf["raw"]) == a.raw_total
    assert int(lf["fragment_unique_sum"]) == a.raw_total
    assert int(lf["chunks"]) == c_chunks, (lf, c_chunks)
    assert phase1_chunks > 0, phase1_chunks
    assert int(lf["chunk_bytes"]) == c_bytes, (lf, c_bytes)
    assert int(lf["raw_bytes"]) == raw_bytes
    assert int(lf["saved_bytes"]) == raw_bytes - c_bytes
    merge = parse_prefix(cassemble.splitlines(), "XSA_CHI_CHUNK_MERGE")
    assert len(merge) == 1, merge
    mf = merge[0]
    assert int(mf["fragments"]) == groups and int(mf["chunks"]) == c_chunks
    assert int(mf["reader_fds"]) <= min(groups, 64) and int(mf["max_block_bytes"]) <= 8192
    assert int(mf["fd_cache_max"]) == 64 and int(mf["fanin_limit"]) == 64
    assert int(mf["max_tree_fanin"]) <= 64 and int(mf["max_tree_depth"]) >= 1
    assert int(mf["cursor_buffer_credit_bytes"]) <= int(mf["budget_bytes"])
    assert int(mf["windows"]) > 0
    dm5 = parse_prefix((default / "logs" / "assemble.stderr").read_text().splitlines(),
                       "BOUNDARY_FULL_M5")
    cm5 = parse_prefix(cassemble.splitlines(), "BOUNDARY_FULL_M5")
    assert len(dm5) == len(cm5) == 1
    for key in ("raw", "chi", "overlaps", "bytes"):
        assert dm5[0][key] == cm5[0][key], (key, dm5[0], cm5[0])
    ds = parse_prefix((default / "logs" / "assemble.stderr").read_text().splitlines(),
                      "XSA_CHI_UNION_SORTED")
    cs = parse_prefix(cassemble.splitlines(), "XSA_CHI_UNION_SORTED")
    for key in ("raw", "distinct", "duplicates", "ranges"):
        assert ds[0][key] == cs[0][key], (key, ds[0], cs[0])

    # optional one-expansion raw work tree: unchanged single-gate path and silence
    if oe_raw is not None:
        check_journal(oe_raw, groups, "oe-raw")
        assert (oe_raw / "index").stat().st_size == a.size
        assert sha(oe_raw / "index") == a.pin
        rst = (oe_raw / "logs" / "stages.stderr").read_text()
        assert "ONE_EXPANSION_CHUNK_MERGE" not in rst
        assert "XSA_FINISH_CHI_CHUNKS" not in rst
        assert "XSA_CHI_CHUNK_MERGE" not in (oe_raw / "logs" / "assemble.stderr").read_text()
        assert "XSA_CHI_CHUNKS_LAYOUT" not in (oe_raw / "logs" / "assemble.stderr").read_text()
        r_raw = 0
        for g in range(groups):
            p = oe_raw / "full" / f"range.{g}" / "chi"
            with open(p, "rb") as fh:
                b = fh.read(8)
            assert b != MAGIC, (p, b)
            assert p.stat().st_size % 8 == 0, p
            r_raw += p.stat().st_size // 8
        assert r_raw == a.raw_total
        rexact = artifact_sha_exact(default, oe_raw, groups, kinds)
        assert rexact == groups * 2, (rexact, groups * 2)
        rw = parse_prefix(rst.splitlines(), "ONE_EXPANSION_WRITER")
        assert len(rw) == groups
        rtot = {k: sum(int(w[k]) for w in rw) for k in ("events", "ordinary", "deferred", "finish", "total")}
        assert rtot == totals, (rtot, totals)

    print(f"ONE_EXPANSION_CHUNK_GATE_PASS groups={groups} pin={a.pin[:16]} size={a.size} "
          f"oversize={int(a.expect_oversize)} scan_expand_rows=0 "
          f"exact_artifacts={exact}/{groups * 2} contexts_text_at_zero={ctx_zero}/{groups} "
          f"chi_raw={c_raw} phase1_chunks={phase1_chunks} final_chunks={c_chunks} "
          f"phase1_bytes={phase1_bytes} chunk_bytes={c_bytes} raw_bytes={raw_bytes} "
          f"saved_bytes={raw_bytes - c_bytes} ratio={raw_bytes / c_bytes:.3f} "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} "
          f"finish={totals['finish']} total={totals['total']} "
          f"journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1 no_temp=1")


if __name__ == "__main__":
    main()
