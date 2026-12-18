#!/usr/bin/env python3
"""Combined W8-W21 full 10 GB gate verification (receipt checker)."""
import argparse, hashlib, json, re, struct, subprocess as sp
from pathlib import Path

MAGIC = b"XSCHIWC1"
PIN = "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7"
SIZE = 7780454408
PLAN_SHA = "d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e"
TRAILER_SHA = "7039b9f57c24cc47d99f0b134b9be24763fec633adc8e20d8df3f1a080fcb4b7"
TRAILER_SIZE = 368694320
CORPUS_N = 10000000000
NROW = CORPUS_N + 1
CLOSED_RUNS = 3474883891
LOCAL_RUNS = 3474883893
M11_SEED = 54295061
CHI_RAW = 2676925006
CHI_BYTES = 1294231276
SLOT_CAP = 81844151
JOBS = 297
LABELS = 64
CHUNK_VERIFY = "/mnt/nvme1n1/erikg/w23/chi-unit/build/chi_witness_chunks_test"
W17_DEFAULT = Path("/mnt/nvme1n1/erikg/w17/10g-default/work/range-fragment")

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()

def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])

def prefixed(lines, prefix):
    return [fields(l) for l in lines if l.startswith(prefix + " ")]

def single(lines, prefix):
    out = prefixed(lines, prefix)
    assert len(out) == 1, (prefix, len(out))
    return out[0]

def chunk_header(path):
    head = open(path, "rb").read(192)
    assert len(head) == 192 and head[:8] == MAGIC, (path, head[:8])
    raw, unique = struct.unpack_from("<QQ", head, 40)
    (chunks,) = struct.unpack_from("<Q", head, 72)
    return {"raw": raw, "unique": unique, "chunks": chunks}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--verify-chunks", action="store_true")
    ap.add_argument("--convert-chunks", action="store_true")
    ap.add_argument("--chunk-log", type=Path, required=True)
    a = ap.parse_args()
    base = a.work / "range-fragment"
    stages = (base / "logs" / "stages.stderr").read_text()
    lines = stages.splitlines()
    asm = (base / "logs" / "assemble.stderr").read_text()
    alines = asm.splitlines()

    # journal / groups / spool / contexts
    journal = json.loads((base / "journal.json").read_text())
    assert journal.get("format") == "xsa-range-fragment-v4", journal.get("format")
    assert journal.get("writer_mode") == "chi-only", journal.get("writer_mode")
    assert journal.get("tail_contract") == "xsa-range-tail-v2", journal.get("tail_contract")
    assert journal.get("state") == "complete", journal.get("state")
    assert journal["groups"]["count"] == LABELS, journal["groups"]
    entries = [json.loads(l) for l in (base / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == LABELS and sorted(e["g"] for e in entries) == list(range(LABELS))
    assert all(e["record"].get("writer_mode") == "chi-only" and "group" not in e["record"]
               for e in entries)
    assert not list(base.glob("full/range.*/group")), "chi-only writer group artifact"
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.tmp", "*.temp", ".route-dir-*"):
        bad = list(base.rglob(pat))
        assert not bad, f"forbidden scratch {pat}: {bad[:3]}"
    state_files = [p for p in (base / "state").rglob("*") if p.is_file()] if (base / "state").exists() else []
    assert not state_files, f"state leftovers: {state_files[:3]}"
    ctx_zero = 0
    for g in range(LABELS):
        ctx = (base / "full" / f"range.{g}" / "context.stderr").read_text()
        assert "SIDEBAND_TIME" in ctx, g
        m = re.findall(r"text_at_calls=(\d+)", ctx)
        assert m and all(int(x) == 0 for x in m), (g, m)
        ctx_zero += 1

    # exact index/plan/trailer
    idx = base / "index"
    assert idx.stat().st_size == SIZE, idx.stat().st_size
    idx_sha = sha(idx)
    assert idx_sha == PIN, idx_sha
    assert (base / "range-plan.txt").stat().st_size == 5926
    plan_sha = sha(base / "range-plan.txt")
    assert plan_sha == PLAN_SHA, plan_sha
    tr = base / "trailer"
    assert tr.stat().st_size == TRAILER_SIZE, tr.stat().st_size
    tr_sha = sha(tr)
    assert tr_sha == TRAILER_SHA, tr_sha

    # one Route build + route/plan/logical fields
    rb = prefixed(lines, "RANGE_FRAG_ROUTE_BUILD")
    assert len(rb) == 1 and rb[0]["builds"] == "1", rb
    rp = single(lines, "RANGE_FRAG_ROUTE_PHASES")
    plan = single(lines, "RANGE_FRAG_PLAN")
    assert plan["n"] == str(NROW) and plan["m"] == "318164488", plan
    assert plan["jobs"] == str(JOBS) and plan["ranges"] == str(LABELS), plan
    assert plan["requested"] == str(LABELS) and plan["target"] == "50000000", plan
    radix = single(lines, "PFP_RADIX")
    assert radix["ranges"] == "297", radix
    assert radix["w"] == "25" and radix["depth_passes"] == "24", radix
    assert radix["root_offsets"] == "9129290112", radix
    assert radix["refined_offsets"] == "3442399914", radix
    # lookahead / parallel / paged directory
    la = single(lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128", la
    assert la["generations"] == "3" and la["bin_cap"] == "513", la
    assert la["parents"] == "39" and la["passes"] == "39" and la["stops"] == "4", la
    assert la["open_windows"] == "0" and la["gen_fallbacks"] == "0", la
    assert la["digit_fallbacks"] == "35" and la["extra_decodes"] == "4", la
    assert la["max_children"] == "44" and la["look_bytes"] == "460288", la
    assert "PFP_ROUTE_PARALLEL_FALLBACK" not in stages
    assert "PFP_ROUTE_REFINE_REFUSED" not in stages
    par = single(lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "32" and par["pool"] == "32", par
    assert par["waves"] == "2" and par["max_wave"] == "38" and par["window"] == "8", par
    assert par["windows"] == "6" and par["max_window"] == "8", par
    assert par["extent_reserve_peak"] == "1022310792", par
    assert par["splits"] == "39" and par["jobs"] == "1248", par
    assert par["fallback"] == "0" and par["log_events"] == "0", par
    pub = single(lines, "PFP_ROUTE_DIRECTORY phase=publish")
    assert pub["version"] == "1" and pub["magic"] == "XRPAGED1", pub
    assert pub["bands"] == "297" and pub["team"] == "32" and pub["pages"] == "5", pub
    assert int(pub["flat_metadata_bytes"]) == 774576, pub
    final = single(lines, "PFP_ROUTE_DIRECTORY phase=final")
    assert final["bands"] == "297" and final["pages"] == "5", final
    assert final["plan_builds"] == "1" and int(final["plan_adopts"]) > 0, final
    assert final["plan_resident_bytes"] == "0", final
    assert final["fd_used"] == "1" and final["fd_peak"] == "2", final
    sp_line = single(lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp_line["mode"] == "immutable" and sp_line["publishes"] == "1", sp_line
    assert sp_line["jobs"] == str(JOBS), sp_line

    # one-expansion grid
    grid = single(lines, "ONE_EXPANSION_GRID")
    for k, v in (("enabled", "1"), ("ranges", str(LABELS)), ("checked", str(LABELS)),
                 ("fallback", "0"), ("primary_wires", str(LABELS)), ("exact_jobs", "0"),
                 ("exact_desc", "0"), ("exact_mass", "0"), ("ownership", "1"),
                 ("rows", str(NROW)), ("local_runs", str(LOCAL_RUNS)),
                 ("closed_runs", str(CLOSED_RUNS)), ("m11_samples_seed", str(M11_SEED)),
                 ("position_reads", "0"), ("cache_verify_mismatches", "0")):
        assert grid[k] == v, (k, grid[k], v)
    assert len(prefixed(lines, "ONE_EXPANSION_GRID_CERT")) == 1
    assert "ONE_EXPANSION_GRID_FALLBACK" not in stages
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in stages
    wires = single(lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(LABELS) and wires["runs"] == str(CLOSED_RUNS), wires
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000", wires
    assert wires["order_calls"] == str(JOBS) and wires["order_desc"] == "9129290112", wires
    assert int(grid["closed_runs"]) == int(wires["runs"])
    assert (int(grid["closed_runs"]) - 1) // 64 + 1 == int(grid["m11_samples_seed"])
    retain = single(lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(LABELS), retain
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0", retain
    assert retain["slot_cap"] == str(SLOT_CAP), retain
    scans = prefixed(lines, "RANGE_FRAG_SCAN")
    assert len(scans) == LABELS, len(scans)
    loads = []
    for s in scans:
        assert s["retained"] == "0", s
        assert int(s["load"]) > SLOT_CAP, (s, SLOT_CAP)
        loads.append(int(s["load"]))
    run = single(lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == str(LABELS) and run["rows"] == str(CORPUS_N), run
    assert run["expand_rows"] == str(CORPUS_N), run
    assert run["order_calls"] == str(JOBS) and run["order_desc"] == "9129290112", run
    # row expansions: scan 0 + run CORPUS_N = 1 full expansion
    assert int(wires["expand_rows"]) + int(run["expand_rows"]) == CORPUS_N

    # chunk writer / merge reconciliation
    writers = prefixed(lines, "ONE_EXPANSION_WRITER")
    merges = prefixed(lines, "ONE_EXPANSION_CHUNK_MERGE")
    assert len(writers) == LABELS and len(merges) == LABELS, (len(writers), len(merges))
    wmap = {int(x["range_id"]): x for x in writers}
    mmap = {int(x["range_id"]): x for x in merges}
    assert set(wmap) == set(range(LABELS)) == set(mmap)
    totals = {k: 0 for k in ("events", "ordinary", "deferred", "finish", "total")}
    phase1_chunks = phase1_bytes = c_raw = c_unique = c_chunks = c_bytes = 0
    chunk_logs = []
    for g in range(LABELS):
        w, m = wmap[g], mmap[g]
        assert w["state_ok"] == "1" and w["carry_ok"] == "1", w
        for k in totals:
            totals[k] += int(w[k])
        assert int(w["ordinary"]) + int(w["deferred"]) + int(w["finish"]) == int(w["total"]), w
        for k in ("ordinary", "deferred", "finish"):
            assert m[k] == w[k], (g, k, m[k], w[k])
        assert int(m["raw"]) == int(w["total"]), (g, m, w)
        assert int(m["unique"]) <= int(m["raw"]), (g, m)
        chi = base / "full" / f"range.{g}" / "chi"
        assert int(m["chi_bytes"]) == chi.stat().st_size == int(w["chi_bytes"]), (g, m, chi.stat().st_size)
        wlog = (base / "full" / f"range.{g}" / "writer.stderr").read_text()
        p1 = single(wlog.splitlines(), "XSA_FINISH_CHI_CHUNKS")
        assert int(p1["raw"]) == int(w["ordinary"]) and int(p1["unique"]) == int(p1["raw"]), (g, p1)
        assert p1["path"] == str(chi), (g, p1["path"])
        phase1_chunks += int(p1["chunks"])
        phase1_bytes += int(p1["bytes"])
        h = chunk_header(chi)
        assert h["raw"] == int(m["raw"]) and h["unique"] == int(m["unique"]), (g, h, m)
        assert h["chunks"] == int(p1["chunks"]), (g, h, p1)
        c_raw += h["raw"]; c_unique += h["unique"]; c_chunks += h["chunks"]
        c_bytes += chi.stat().st_size
        if a.verify_chunks:
            raw_ref = W17_DEFAULT / "full" / f"range.{g}" / "chi"
            p = sp.run([CHUNK_VERIFY, "verify", str(chi), str(raw_ref), str(NROW)],
                       capture_output=True, text=True)
            assert p.returncode == 0, (g, p.stdout[-1000:], p.stderr[-2000:])
            line = [s for s in p.stdout.splitlines() if s.startswith("CHI_CHUNKS_VERIFY ")]
            assert line, p.stdout
            vf = fields(line[-1])
            assert vf["exact"] == "1" and int(vf["raw_count"]) == h["raw"], (g, vf, h)
            chunk_logs.append(line[-1])
        if a.convert_chunks:
            raw_ref = W17_DEFAULT / "full" / f"range.{g}" / "chi"
            out = Path("/mnt/nvme1n1/erikg/w23/10g-combined/convert-chunks") / f"conv.{g}"
            out.parent.mkdir(parents=True, exist_ok=True)
            p = sp.run([CHUNK_VERIFY, "convert", str(raw_ref), str(out), str(NROW)],
                       capture_output=True, text=True)
            assert p.returncode == 0, (g, p.stdout[-1000:], p.stderr[-2000:])
            assert sha(chi) == sha(out), f"chunk canonical byte diff at range {g}"
            out.unlink()
            chunk_logs.append(f"CONVERT_BYTE_IDENTICAL range={g} sha={sha(chi)}")
    if a.chunk_log:
        a.chunk_log.write_text("\n".join(chunk_logs) + "\n")
    assert totals["ordinary"] + totals["deferred"] + totals["finish"] == totals["total"], totals
    assert totals["total"] == CHI_RAW, (totals, CHI_RAW)
    assert c_raw == c_unique == CHI_RAW, (c_raw, c_unique)
    assert c_bytes < CHI_RAW * 8
    assert phase1_chunks > 0 and phase1_bytes > 0

    # assembly layout/merge and canonical union
    layout = single(alines, "XSA_CHI_CHUNKS_LAYOUT")
    assert int(layout["fragments"]) == LABELS and int(layout["raw"]) == CHI_RAW, layout
    assert int(layout["fragment_unique_sum"]) == CHI_RAW, layout
    assert int(layout["chunks"]) == c_chunks, (layout, c_chunks)
    assert int(layout["chunk_bytes"]) == c_bytes, (layout, c_bytes)
    assert int(layout["raw_bytes"]) == CHI_RAW * 8, layout
    assert int(layout["saved_bytes"]) == CHI_RAW * 8 - c_bytes, layout
    merge = single(alines, "XSA_CHI_CHUNK_MERGE")
    assert int(merge["fragments"]) == LABELS and int(merge["chunks"]) == c_chunks, merge
    assert int(merge["reader_fds"]) == LABELS, merge
    m5 = single(alines, "BOUNDARY_FULL_M5")
    assert int(m5["raw"]) == CHI_RAW and int(m5["chi"]) == CHI_RAW, m5
    assert int(m5["overlaps"]) == 0 and int(m5["bytes"]) == CHI_BYTES, m5
    union = single(alines, "XSA_CHI_UNION_SORTED")
    assert int(union["raw"]) == CHI_RAW and int(union["distinct"]) == CHI_RAW, union
    assert int(union["duplicates"]) == 0 and int(union["ranges"]) == LABELS, union

    # route phases / counters
    assert rb[0]["wall_s"] and rp["route_s"]
    print(f"COMBINED_10G_GATE_PASS pin={PIN[:16]} size={SIZE} groups={LABELS} "
          f"contexts_text_at_zero={ctx_zero}/{LABELS} spool_count=0 state_files=0 "
          f"route_builds={rb[0]['builds']} paged_bands={final['bands']} pages={final['pages']} "
          f"plan_builds={final['plan_builds']} plan_adopts={final['plan_adopts']} "
          f"grid_checked={grid['checked']} primary_wires={grid['primary_wires']} "
          f"fallback={grid['fallback']} ownership={grid['ownership']} "
          f"closed_runs={grid['closed_runs']} m11_samples_seed={grid['m11_samples_seed']} "
          f"scan_expand_rows={wires['expand_rows']} run_rows={run['rows']} "
          f"run_expand_rows={run['expand_rows']} row_expansions=1 "
          f"retained={retain['retained_ranges']} nonretained={retain['nonretained_ranges']} "
          f"load_min={min(loads)} load_max={max(loads)} slot_cap={SLOT_CAP} "
          f"chi_raw={c_raw} chunk_bytes={c_bytes} chunks={c_chunks} "
          f"phase1_chunks={phase1_chunks} phase1_bytes={phase1_bytes} "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} "
          f"finish={totals['finish']} total={totals['total']} "
          f"plan_sha={plan_sha} trailer_sha={tr_sha}")

if __name__ == "__main__":
    main()
