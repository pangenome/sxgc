#!/usr/bin/env python3
"""W37 full 100 GB combined gate verification (read-only receipt checker)."""
import argparse, json, re, struct, sys
from pathlib import Path

MAGIC = b"XSCHIWC1"
PIN = "312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542"
SIZE = 69146841904
PLAN_SHA = "dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8"
TRAILER_SHA = "ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b"
TRAILER_SIZE = 2305821176
CORPUS_N = 100000000000
NROW = CORPUS_N + 1
M = 3181334488
JOBS = 12372
LABELS = 512
SLOT_CAP = 18191360
TOTAL_SLOT_CAP = 1164247040
CLOSED_RUNS = 31381597694
LOCAL_RUNS = 31381597775
M11_SEED = 490337464
WIRES_FRESH = 430
WIRES_OPEN = 81
CHI_RAW = 24185339204
CHI_ORDINARY = 24185279495
CHI_DEFERRED = 59706
CHI_FINISH = 3
CHUNKS = 369291
CHUNK_BYTES = 38405519588
PHASE1_CHUNKS = 369291
PHASE1_BYTES = 38405435730
RAW_BYTES = CHI_RAW * 8
SAVED_BYTES = RAW_BYTES - CHUNK_BYTES
M5_BYTES = 12194502226
GRID_CERT_OPS = 2589075429
GRID_CERT_AFTER_HEAD = 2062573925
GRID_CERT_BYTES = 6362668980
DIR_DIGEST = "e5f76391bf55e84e"

def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)

def prefixed(lines, prefix):
    return [fields(l) for l in lines if l.startswith(prefix + " ")]

def single(lines, prefix):
    out = prefixed(lines, prefix)
    assert len(out) == 1, (prefix, len(out))
    return out[0]

def chunk_header(path):
    h = open(path, "rb").read(192)
    assert h[:8] == MAGIC, (path, h[:8])
    raw, unique = struct.unpack_from("<QQ", h, 40)
    (chunks,) = struct.unpack_from("<Q", h, 72)
    return raw, unique, chunks

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, required=True)
    ap.add_argument("--receipt", type=Path, required=True)
    ap.add_argument("--metrics", type=Path, required=True)
    a = ap.parse_args()
    W = a.arm
    RF = W / "work" / "range-fragment"
    stages_lines = (RF / "logs" / "stages.stderr").read_text().splitlines()
    asm_lines = (RF / "logs" / "assemble.stderr").read_text().splitlines()
    fold_lines = (RF / "logs" / "fold.stderr").read_text().splitlines()
    drv_lines = (W / "logs" / "arm-stderr.log").read_text().splitlines()
    m = json.loads(a.metrics.read_text())

    assert (W / "logs" / "arm-rc.txt").read_text().strip() == "0"
    assert m["rc"] == 0
    assert m["route_build_count"] == 1 and m["refusal_or_fallback_lines"] == []

    # journal / group records / artifacts
    j = json.loads((RF / "journal.json").read_text())
    assert j["format"] == "xsa-range-fragment-v4"
    assert j["state"] == "complete"
    assert j["ranges"] == LABELS
    assert j["writer_mode"] == "chi-only"
    assert j["tail_contract"] == "xsa-range-tail-v2"
    assert j["groups"]["count"] == LABELS
    entries = [json.loads(l) for l in (RF / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == LABELS and sorted(e["g"] for e in entries) == list(range(LABELS))
    assert all(e["record"]["writer_mode"] == "chi-only" and "group" not in e["record"] for e in entries)
    assert not list(RF.glob("full/range.*/group"))
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.tmp", "*.temp", "*.tmp-range-fragment", ".route-dir-*"):
        assert not list(RF.rglob(pat)), pat
    assert not [p for p in (RF / "state").rglob("*") if p.is_file()]
    assert len(lines_with := [l for l in drv_lines if l.startswith("RANGE_FRAG_RANGE_RECORDED ")]) == LABELS

    # output / plan / trailer / cmp
    idx = W / "out" / "index"
    assert idx.stat().st_size == SIZE
    assert (W / "logs" / "verify" / "index-size.txt").read_text().strip() == str(SIZE)
    sha_line = (W / "logs" / "verify" / "index.sha256").read_text().strip()
    assert sha_line.split()[0] == PIN, sha_line
    assert (W / "logs" / "verify" / "cmp.txt").read_text().strip() == "cmp_rc=0"
    assert (RF / "range-plan.txt").stat().st_size == 50390
    assert (RF / "trailer").stat().st_size == TRAILER_SIZE
    pt = (W / "logs" / "verify" / "plan-trailer.sha256").read_text()
    assert PLAN_SHA in pt and TRAILER_SHA in pt, pt

    # contexts
    for g in range(LABELS):
        t = (RF / "full" / f"range.{g}" / "context.stderr").read_text()
        calls = re.findall(r"text_at_calls=(\d+)", t)
        assert "SIDEBAND_TIME" in t and calls and all(int(x) == 0 for x in calls), (g, calls)

    # route build / plan / radix
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1"
    plan = single(stages_lines, "RANGE_FRAG_PLAN")
    assert (plan["n"], plan["m"], plan["jobs"], plan["ranges"], plan["requested"], plan["target"]) == (
        str(NROW), str(M), str(JOBS), str(LABELS), str(LABELS), "100000000"), plan
    radix = single(stages_lines, "PFP_RADIX")
    assert radix["ranges"] == "12372" and radix["w"] == "619" and radix["depth_passes"] == "618"
    assert radix["refined_offsets"] == "192390850170" and radix["root_offsets"] == "84966237833"
    assert radix["census_bytes"] == "615677256261" and radix["census_posting_bytes"] == "386468624272"
    assert radix["posting_extent"] == "166727913296" and radix["dictionary"] == "2062573925"
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert rph["refine_parents"] == "3053" and rph["refine_steps"] == "14399" and rph["final_bands"] == "12372"

    # lookahead / parallel / paged directory / construction / shared plan
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    for k, v in {"mode": "first_divergence", "L": "128", "generations": "3", "bin_cap": "513",
                 "parents": "2137", "passes": "2137", "stops": "554", "open_windows": "2",
                 "gen_fallbacks": "399", "digit_fallbacks": "1581", "extra_decodes": "554",
                 "max_children": "257", "look_bytes": "920576"}.items():
        assert la[k] == v, (k, la[k], v)
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    for k, v in {"mode": "lookahead", "team": "64", "pool": "64",
                 "credit_budget_min": "1058776400", "credit_configured": "1058776400",
                 "credit_peak": "152494080", "waves": "377", "max_wave": "897", "window": "8",
                 "windows": "708", "max_window": "8", "extent_reserve_peak": "5017807112",
                 "extent_credit": "0", "splits": "3053", "jobs": "195392", "log_events": "64",
                 "fallback": "0"}.items():
        assert par[k] == v, (k, par[k], v)
    assert "PFP_ROUTE_PARALLEL_FALLBACK" not in "\n".join(stages_lines)
    assert "PFP_ROUTE_REFINE_REFUSED" not in "\n".join(stages_lines)
    pub = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=publish")
    fin = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=final")
    for k, v in {"version": "1", "magic": "XRPAGED1", "bands": "12372", "team": "64",
                 "pages": "194", "page_bytes": "331776", "file_bytes": "64368640",
                 "flat_metadata_bytes": "63938496", "cache_pages": "8", "credit_bytes": "2654208",
                 "plan_cache_jobs": "4096", "fd_used": "1", "fd_peak": "2",
                 "digest": DIR_DIGEST, "released_bytes": "63938496"}.items():
        assert pub[k] == v, ("pub", k, pub[k], v)
    for k, v in {"version": "1", "bands": "12372", "pages": "194", "page_bytes": "331776",
                 "file_bytes": "64368640", "flat_metadata_bytes": "63938496", "cache_pages": "8",
                 "credit_bytes": "2654208", "max_cached_pages": "8",
                 "pinned_peak_bytes": "2654208", "verify_pages": "0", "fd_used": "1",
                 "fd_peak": "2", "plan_builds": "1", "plan_adopts": "128", "plan_jobs": "12372",
                 "plan_resident_bytes": "0", "plan_from_bands": "1", "digest": DIR_DIGEST}.items():
        assert fin[k] == v, ("fin", k, fin[k], v)
    assert fin["page_loads"] == "37515" and fin["evictions"] == "37507"
    assert fin["lookups"] == "187113" and fin["page_hits"] == "149598"
    cons = single(stages_lines, "PFP_ROUTE_CONSTRUCTION")
    for k, v in {"phase": "final", "version": "1", "magic": "XRCONS01", "mode": "wave",
                 "bands_in": "1566", "bands_out": "12372", "team": "64", "page_bands": "64",
                 "pages_in": "25", "pages_frontier": "16", "pages_out": "194",
                 "page_bytes": "331776", "payload_bytes": "330752",
                 "file_extent_bytes": "77971456", "touched_bytes": "77639680",
                 "cache_pages": "8", "credit_bytes": "2654208",
                 "window_credit_bytes": "2654208", "work_credit_bytes": "12109056",
                 "work_required_bytes": "12109056", "frontier_reserved": "1024",
                 "frontier_peak": "902", "wave_peak": "902", "lookups": "96207",
                 "page_hits": "94873", "page_loads": "1125", "evictions": "1326",
                 "page_read_bytes": "373248000", "page_write_bytes": "191434752",
                 "pages_written": "577", "max_cached_pages": "8",
                 "cached_peak_bytes": "2654208", "pinned_peak_bytes": "0", "fd_used": "1",
                 "fd_peak": "1", "input_digest": "e31822ef350fa806",
                 "output_digest": "823f5c3f9525e837", "order_digest": "e1afc02c8ce21be7",
                 "bounded_floor_bytes": "15048144", "lexical_order": "1"}.items():
        assert cons[k] == v, ("cons", k, cons[k], v)
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    for k, v in {"mode": "immutable", "source": "fit_only_bands", "jobs": "12372",
                 "resident_bytes": "0", "plan_cache_jobs": "4096", "plan_cache_credit": "294912",
                 "plan_tail_credit": "72", "plan_tail_bytes": "0", "slots": str(SLOT_CAP),
                 "publishes": "1", "decodes": "84966237833"}.items():
        assert sp[k] == v, ("sp", k, sp[k], v)
    floors = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=route ")]
    emits = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=emit ")]
    assert len(floors) == 487 and sum(1 for f in floors if f.get("construction_window") == "2654208") == 486
    assert max(int(f["anonymous_bytes"]) for f in floors) == 15236624
    assert len(emits) == 129 and max(int(f["anonymous_bytes"]) for f in emits) == 52003748
    assert all(f.get("directory_window_bytes") == "2654208" and f.get("shared_plan_cache_bytes") == "294912"
               and f.get("shared_plan_tail_bytes") == "72" for f in emits)

    # one-expansion grid / wires / retain / run
    grid = single(stages_lines, "ONE_EXPANSION_GRID")
    for k, v in {"enabled": "1", "ranges": str(LABELS), "checked": str(LABELS), "fallback": "0",
                 "primary_wires": str(LABELS), "exact_jobs": "0", "exact_desc": "0",
                 "exact_mass": "0", "rows": str(NROW), "local_runs": str(LOCAL_RUNS),
                 "closed_runs": str(CLOSED_RUNS), "ownership": "1", "m11_samples_seed": str(M11_SEED),
                 "position_reads": "0", "cache_verify_mismatches": "0"}.items():
        assert grid[k] == v, ("grid", k, grid[k], v)
    cert = single(stages_lines, "ONE_EXPANSION_GRID_CERT")
    assert cert["ops"] == str(GRID_CERT_OPS) and cert["after_head"] == str(GRID_CERT_AFTER_HEAD)
    assert cert["bytes"] == str(GRID_CERT_BYTES)
    assert "ONE_EXPANSION_GRID_FALLBACK" not in "\n".join(stages_lines)
    assert "ONE_EXPANSION_GRID_UNSUPPORTED" not in "\n".join(stages_lines)
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(LABELS) and wires["runs"] == str(CLOSED_RUNS)
    assert wires["fresh"] == str(WIRES_FRESH) and wires["open"] == str(WIRES_OPEN)
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert wires["order_calls"] == str(JOBS) and wires["order_desc"] == "84966237833"
    assert (CLOSED_RUNS - 1) // 64 + 1 == M11_SEED
    retain = single(stages_lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(LABELS)
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0"
    assert retain["slot_cap"] == str(SLOT_CAP) and retain["total_slot_capacity"] == str(TOTAL_SLOT_CAP)
    scans = prefixed(stages_lines, "RANGE_FRAG_SCAN")
    assert len(scans) == LABELS
    loads = []
    for s in scans:
        assert s["retained"] == "0"
        assert int(s["load"]) > SLOT_CAP
        loads.append(int(s["load"]))
    run = single(stages_lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == str(LABELS) and run["rows"] == str(CORPUS_N)
    assert run["expand_rows"] == str(CORPUS_N)
    assert run["order_calls"] == str(JOBS) and run["order_desc"] == "84966237833"
    assert int(wires["expand_rows"]) + int(run["expand_rows"]) == CORPUS_N  # row_expansions=1

    # chunk writers / merges / headers / phase1 / layout / merge / union
    writers = prefixed(stages_lines, "ONE_EXPANSION_WRITER")
    merges = prefixed(stages_lines, "ONE_EXPANSION_CHUNK_MERGE")
    assert len(writers) == LABELS and len(merges) == LABELS
    wmap = {int(x["range_id"]): x for x in writers}
    mmap = {int(x["range_id"]): x for x in merges}
    assert set(wmap) == set(range(LABELS)) == set(mmap)
    totals = {k: 0 for k in ("events", "ordinary", "deferred", "finish", "total")}
    c_raw = c_unique = c_chunks = c_bytes = p1_chunks = p1_bytes = 0
    for g in range(LABELS):
        w, mg = wmap[g], mmap[g]
        assert w["state_ok"] == "1" and w["carry_ok"] == "1"
        for k in totals:
            totals[k] += int(w[k])
        assert int(w["ordinary"]) + int(w["deferred"]) + int(w["finish"]) == int(w["total"])
        for k in ("ordinary", "deferred", "finish"):
            assert mg[k] == w[k], (g, k, mg[k], w[k])
        assert int(mg["raw"]) == int(w["total"]) and int(mg["unique"]) <= int(mg["raw"])
        chi = RF / "full" / f"range.{g}" / "chi"
        assert int(mg["chi_bytes"]) == chi.stat().st_size == int(w["chi_bytes"])
        wstderr = (RF / "full" / f"range.{g}" / "writer.stderr").read_text().splitlines()
        p1 = single(wstderr, "XSA_FINISH_CHI_CHUNKS")
        assert int(p1["raw"]) == int(w["ordinary"]) and int(p1["unique"]) == int(p1["raw"])
        assert p1["path"] == str(chi)
        p1_chunks += int(p1["chunks"]); p1_bytes += int(p1["bytes"])
        raw, unique, chunks = chunk_header(chi)
        assert raw == int(mg["raw"]) and unique == int(mg["unique"])
        assert chunks == int(p1["chunks"])
        c_raw += raw; c_unique += unique; c_chunks += chunks; c_bytes += chi.stat().st_size
    assert totals == {"events": CLOSED_RUNS, "ordinary": CHI_ORDINARY,
                      "deferred": CHI_DEFERRED, "finish": CHI_FINISH, "total": CHI_RAW}, totals
    assert c_raw == c_unique == CHI_RAW
    assert (c_chunks, c_bytes, p1_chunks, p1_bytes) == (CHUNKS, CHUNK_BYTES, PHASE1_CHUNKS, PHASE1_BYTES)
    layout = single(asm_lines, "XSA_CHI_CHUNKS_LAYOUT")
    assert int(layout["fragments"]) == LABELS and int(layout["raw"]) == CHI_RAW
    assert int(layout["fragment_unique_sum"]) == CHI_RAW
    assert int(layout["chunks"]) == CHUNKS and int(layout["chunk_bytes"]) == CHUNK_BYTES
    assert int(layout["raw_bytes"]) == RAW_BYTES and int(layout["saved_bytes"]) == SAVED_BYTES
    cmerge = single(asm_lines, "XSA_CHI_CHUNK_MERGE")
    assert int(cmerge["fragments"]) == LABELS and int(cmerge["chunks"]) == CHUNKS
    assert int(cmerge["ranges"]) == 64 and int(cmerge["reader_fds"]) == LABELS
    union = single(asm_lines, "XSA_CHI_UNION_SORTED")
    assert int(union["raw"]) == CHI_RAW and int(union["distinct"]) == CHI_RAW
    assert int(union["duplicates"]) == 0 and int(union["ranges"]) == 64 and union["external"] == "1"
    m5 = single(asm_lines, "BOUNDARY_FULL_M5")
    assert int(m5["raw"]) == CHI_RAW and int(m5["chi"]) == CHI_RAW
    assert int(m5["overlaps"]) == 0 and int(m5["bytes"]) == M5_BYTES

    # fold / assemble / coordinator
    fold = single(fold_lines, "RANGE_FOLD")
    assert fold["tails"] == str(LABELS) and fold["bytes"] == str(TRAILER_SIZE)
    assert fold["contract"] == "xsa-range-tail-v2"
    ap = single(asm_lines, "BOUNDARY_ASSEMBLE_PROFILE")
    assert ap["chi_raw"] == str(CHI_RAW) and ap["chi_distinct"] == str(CHI_RAW)
    assert ap["chi_overlaps"] == "0" and ap["chi_runs"] == str(LABELS) and ap["lanes"] == "64"
    aph = single(asm_lines, "RANGE_FRAG_ASSEMBLE_PHASES")
    assert aph["ranges"] == str(LABELS) and aph["bytes"] == str(SIZE)
    ah = single(drv_lines, "RANGE_FRAG_ASSEMBLE_HASH")
    assert ah["bytes"] == str(SIZE)
    coord = single(drv_lines, "RANGE_FRAG_COORDINATOR")
    assert coord["helper_ran"] == "1" and coord["group_hash_files"] == "2048"
    assert coord["group_hash_batches"] == "16" and coord["group_hash_bytes"] == "110210425816"
    assert coord["group_log_writes"] == "16" and coord["group_log_bytes"] == "541439"

    # chunk verify / convert logs
    cv = (W / "logs" / "verify" / "chunk-verify.txt").read_text().splitlines()
    assert len(cv) == LABELS and sum(1 for l in cv if "exact=1" in l) == LABELS
    cc = (W / "logs" / "verify" / "chunk-convert.txt").read_text().splitlines()
    assert len(cc) == LABELS and sum(1 for l in cc if "BYTE_IDENTICAL" in l) == LABELS, (len(cc), sum(1 for l in cc if "BYTE_IDENTICAL" in l))
    assert (W / "logs" / "verify" / "convert-rc.txt").read_text().strip() == "0"

    print(f"FULL_100G_COMBINED_GATE_PASS pin={PIN} size={SIZE} rc=0 cmp_rc=0 "
          f"contexts_text_at_zero={LABELS}/{LABELS} spool=0 state=0 group_artifacts=0 "
          f"route_builds=1 rows_floor_route={len(floors)}/{sum(1 for f in floors if f.get('construction_window'))} "
          f"grid_checked={grid['checked']} primary_wires={grid['primary_wires']} fallback={grid['fallback']} "
          f"ownership={grid['ownership']} closed_runs={grid['closed_runs']} m11_seed={grid['m11_samples_seed']} "
          f"scan_expand_rows={wires['expand_rows']} run_expand_rows={run['expand_rows']} row_expansions=1 "
          f"retained={retain['retained_ranges']} nonretained={retain['nonretained_ranges']} slot_cap={SLOT_CAP} "
          f"load_min={min(loads)} load_max={max(loads)} chi_raw={c_raw} chunks={c_chunks} "
          f"chunk_bytes={c_bytes} raw_bytes={RAW_BYTES} saved_bytes={SAVED_BYTES} "
          f"phase1_chunks={p1_chunks} phase1_bytes={p1_bytes} "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} finish={totals['finish']} "
          f"plan_builds={fin['plan_builds']} plan_adopts={fin['plan_adopts']} dir_pages={fin['pages']} "
          f"construction_file_extent={cons['file_extent_bytes']} shared_publishes={sp['publishes']} "
          f"verify_exact={LABELS}/{LABELS} convert_byte_identical={LABELS}/{LABELS} "
          f"plan_sha={PLAN_SHA} trailer_sha={TRAILER_SHA}")

if __name__ == "__main__":
    main()
