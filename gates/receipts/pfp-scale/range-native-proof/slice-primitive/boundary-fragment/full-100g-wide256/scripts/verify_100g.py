#!/usr/bin/env python3
"""W44 full 100 GB wide (workers=lanes=256) gate verification (read-only receipt checker).

Checks the two-pass W37 production shape invariants on the wide arm.  Plan,
bands, slots and target are allowed to differ from W37 (they are recorded in
the metrics and compared in the README); the canonical output pin, one Route
build, one row expansion, journal/context/spool contracts, chunk
reconciliation, paged directory/construction/shared plan and the fold/trailer
must hold exactly.
"""
import argparse, json, re, struct
from pathlib import Path

MAGIC = b"XSCHIWC1"
PIN = "312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542"
SIZE = 69146841904
CORPUS_N = 100000000000
NROW = CORPUS_N + 1
M = 3181334488
ORDER_DESC = 84966237833
LABELS = 512
W37_SLOT_CAP = 18191360
W37_JOBS = 12372
W37_BANDS = 12372
W37_TARGET = 13682832
W37_PLAN_SHA = "dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8"
W37_TRAILER_SHA = "ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b"
TRAILER_SIZE = 2305821176
W37_DIR_DIGEST = "e5f76391bf55e84e"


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
    stages_lines = (RF / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    asm_lines = (RF / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    fold_lines = (RF / "logs" / "fold.stderr").read_text(errors="replace").splitlines()
    drv_lines = (W / "logs" / "arm-stderr.log").read_text(errors="replace").splitlines()
    m = json.loads(a.metrics.read_text())
    stages_txt = "\n".join(stages_lines)

    # rc / route build / refusal lines
    assert (W / "logs" / "arm-rc.txt").read_text().strip() == "0"
    assert m["rc"] == 0
    assert m["route_build_count"] == 1, m["route_build_count"]
    forbidden_refusal_prefixes = ("PFP_ROUTE_REFINE_REFUSED", "PFP_ROUTE_DIRECTORY_REFUSED",
                                  "PFP_ROUTE_CONSTRUCTION_REFUSED", "PFP_ROUTE_LOOKAHEAD_REFUSED",
                                  "ONE_EXPANSION_GRID_FALLBACK", "ONE_EXPANSION_GRID_UNSUPPORTED")
    for p in forbidden_refusal_prefixes:
        assert p not in stages_txt, p
    fallback_lines = [l for l in stages_lines if l.startswith("PFP_ROUTE_PARALLEL_FALLBACK")]
    assert not fallback_lines, fallback_lines

    # journal / group records / artifacts / no spool/temp/state/group
    j = json.loads((RF / "journal.json").read_text())
    assert j["format"] == "xsa-range-fragment-v4"
    assert j["state"] == "complete"
    assert j["ranges"] == LABELS
    assert j["writer_mode"] == "chi-only"
    assert j["tail_contract"] == "xsa-range-tail-v2"
    assert j["groups"]["count"] == LABELS
    ident = j["identity"]
    assert ident["workers"] == 256 and ident["lanes"] == 256, (ident["workers"], ident["lanes"])
    assert ident["groups"] == 512 and ident["target"] == 100000000
    assert ident["grant"] == 1073741824 and ident["cap"] == 1073741824
    entries = [json.loads(l) for l in (RF / "groups.ndjson").read_text().splitlines()]
    assert len(entries) == LABELS and sorted(e["g"] for e in entries) == list(range(LABELS))
    assert all(e["record"]["writer_mode"] == "chi-only" and "group" not in e["record"] for e in entries)
    assert not list(RF.glob("full/range.*/group"))
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.tmp", "*.temp", "*.tmp-range-fragment", ".route-dir-*"):
        assert not list(RF.rglob(pat)), pat
    assert not [p for p in (RF / "state").rglob("*") if p.is_file()]
    assert len([l for l in drv_lines if l.startswith("RANGE_FRAG_RANGE_RECORDED ")]) == LABELS

    # output / trailer / cmp
    idx = W / "out" / "index"
    assert idx.stat().st_size == SIZE
    assert (W / "logs" / "verify" / "index-size.txt").read_text().strip() == str(SIZE)
    sha_line = (W / "logs" / "verify" / "index.sha256").read_text().strip()
    assert sha_line.split()[0] == PIN, sha_line
    assert (W / "logs" / "verify" / "cmp.txt").read_text().strip() == "cmp_rc=0"
    assert (RF / "trailer").stat().st_size == TRAILER_SIZE
    pt = (W / "logs" / "verify" / "plan-trailer.sha256").read_text()
    assert W37_TRAILER_SHA in pt, pt
    assert (W / "logs" / "verify" / "trailer.sha256").read_text().split()[0] == W37_TRAILER_SHA

    # contexts
    for g in range(LABELS):
        t = (RF / "full" / f"range.{g}" / "context.stderr").read_text()
        calls = re.findall(r"text_at_calls=(\d+)", t)
        assert "SIDEBAND_TIME" in t and calls and all(int(x) == 0 for x in calls), (g, calls)

    # route build / plan / radix
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1"
    plan = single(stages_lines, "RANGE_FRAG_PLAN")
    assert (plan["n"], plan["m"], plan["ranges"], plan["requested"]) == (
        str(NROW), str(M), str(LABELS), str(LABELS)), plan
    jobs = int(plan["jobs"])
    assert jobs > 0
    ps = single(stages_lines, "RANGE_FRAG_PLAN_PHASES")
    assert int(ps["jobs"]) == jobs and int(ps["ranges"]) == LABELS
    pcap = single(stages_lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert pcap["workers"] == "256"
    assert pcap["requested_target"] == "100000000"
    target = int(pcap["target"])
    assert target == int(pcap["capacity_target"])
    assert plan["target"] == str(target)
    radix = single(stages_lines, "PFP_RADIX")
    assert int(radix["ranges"]) == jobs
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert int(rph["final_bands"]) == jobs

    # lookahead / parallel / paged directory / construction / shared plan
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128"
    assert la["generations"] == "3" and la["bin_cap"] == "513"
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256" and par["pool"] == "64"
    assert par["fallback"] == "0"
    assert int(par["splits"]) == int(radix["ranges"]) or int(par["splits"]) > 0
    pub = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=publish")
    fin = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=final")
    assert pub["version"] == "1" and pub["magic"] == "XRPAGED1" and pub["lexical_order"] == "1"
    assert pub["team"] == "256" and fin["team"] == "256"
    assert int(pub["bands"]) == jobs and int(fin["bands"]) == jobs
    assert fin["plan_builds"] == "1", fin["plan_builds"]
    assert int(fin["plan_adopts"]) >= 256, fin["plan_adopts"]
    assert fin["plan_jobs"] == str(jobs)
    assert fin["digest"] == pub["digest"]
    assert fin["verify_pages"] == "0"
    assert pub["cache_pages"] == "8" and fin["max_cached_pages"] == "8"
    cons = single(stages_lines, "PFP_ROUTE_CONSTRUCTION")
    assert cons["version"] == "1" and cons["magic"] == "XRCONS01"
    assert cons["team"] == "256" and cons["page_bands"] == "64"
    assert int(cons["bands_out"]) == jobs
    assert cons["lexical_order"] == "1"
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp["mode"] == "immutable" and sp["source"] == "fit_only_bands"
    assert int(sp["jobs"]) == jobs and sp["publishes"] == "1"
    assert sp["decodes"] == str(ORDER_DESC)
    slots = int(sp["slots"])
    assert sp["resident_bytes"] == "0" and sp["plan_cache_jobs"] == "4096"
    pool = single(stages_lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256"
    assert int(pool["slot_cap"]) == slots
    assert int(pool["total_slot_capacity"]) == 256 * slots
    cap_line = single(stages_lines, "RANGE_NATIVE_CAPACITY")
    assert int(cap_line["slots"]) == slots and cap_line["workers"] == "256"

    floors = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=route ")]
    emits = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=emit ")]
    assert floors, "no route floors"
    assert emits, "no emit floors"
    bounded = [f for f in floors if "construction_window" in f]
    assert bounded, "paged construction floors missing"
    assert all(f.get("directory_window_bytes") and f.get("shared_plan_cache_bytes") == "294912"
               and f.get("shared_plan_tail_bytes") == "72" for f in emits)

    # one-expansion grid / wires / retain / run
    grid = single(stages_lines, "ONE_EXPANSION_GRID")
    for k, v in {"enabled": "1", "ranges": str(LABELS), "checked": str(LABELS), "fallback": "0",
                 "primary_wires": str(LABELS), "exact_jobs": "0", "exact_desc": "0",
                 "exact_mass": "0", "rows": str(NROW), "ownership": "1",
                 "position_reads": "0", "cache_verify_mismatches": "0"}.items():
        assert grid[k] == v, ("grid", k, grid[k], v)
    closed_runs = int(grid["closed_runs"])
    m11_seed = int(grid["m11_samples_seed"])
    assert (closed_runs - 1) // 64 + 1 == m11_seed, (closed_runs, m11_seed)
    cert = single(stages_lines, "ONE_EXPANSION_GRID_CERT")
    assert int(cert["ops"]) > 0
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(LABELS) and int(wires["runs"]) == closed_runs
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert int(wires["order_calls"]) == jobs and wires["order_desc"] == str(ORDER_DESC)
    assert int(wires["fresh"]) + int(wires["open"]) == LABELS - 1, (wires["fresh"], wires["open"])
    retain = single(stages_lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(LABELS)
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0"
    assert int(retain["slot_cap"]) == slots
    assert int(retain["total_slot_capacity"]) == 256 * slots
    scans = prefixed(stages_lines, "RANGE_FRAG_SCAN")
    assert len(scans) == LABELS
    loads = []
    for s in scans:
        assert s["retained"] == "0"
        assert int(s["load"]) > slots
        loads.append(int(s["load"]))
    assert sum(loads) == ORDER_DESC, sum(loads)
    run = single(stages_lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == str(LABELS) and run["rows"] == str(CORPUS_N)
    assert run["expand_rows"] == str(CORPUS_N)
    assert int(run["order_calls"]) == jobs and run["order_desc"] == str(ORDER_DESC)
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
    assert totals["events"] == closed_runs, (totals["events"], closed_runs)
    assert c_raw == c_unique == totals["total"], (c_raw, c_unique, totals["total"])
    layout = single(asm_lines, "XSA_CHI_CHUNKS_LAYOUT")
    assert int(layout["fragments"]) == LABELS and int(layout["raw"]) == c_raw
    assert int(layout["fragment_unique_sum"]) == c_raw
    assert int(layout["chunks"]) == c_chunks and int(layout["chunk_bytes"]) == c_bytes
    assert int(layout["raw_bytes"]) == c_raw * 8
    assert int(layout["saved_bytes"]) == c_raw * 8 - c_bytes
    cmerge = single(asm_lines, "XSA_CHI_CHUNK_MERGE")
    assert int(cmerge["fragments"]) == LABELS and int(cmerge["chunks"]) == c_chunks
    assert int(cmerge["ranges"]) == 64 and int(cmerge["reader_fds"]) == LABELS
    assert int(cmerge["raw"]) == c_raw and int(cmerge["distinct"]) == c_unique
    assert int(cmerge["duplicates"]) == c_raw - c_unique
    union = single(asm_lines, "XSA_CHI_UNION_SORTED")
    assert int(union["raw"]) == c_raw and int(union["distinct"]) == c_unique
    assert int(union["duplicates"]) == c_raw - c_unique and union["external"] == "1"
    m5 = single(asm_lines, "BOUNDARY_FULL_M5")
    assert int(m5["raw"]) == c_raw and int(m5["chi"]) == c_unique
    assert int(m5["overlaps"]) == c_raw - c_unique
    assert m5["union"] == "external_sorted"

    # fold / assemble / coordinator
    fold = single(fold_lines, "RANGE_FOLD")
    assert fold["tails"] == str(LABELS) and fold["bytes"] == str(TRAILER_SIZE)
    assert fold["contract"] == "xsa-range-tail-v2"
    ap = single(asm_lines, "BOUNDARY_ASSEMBLE_PROFILE")
    assert int(ap["chi_raw"]) == c_raw and int(ap["chi_distinct"]) == c_unique
    assert int(ap["chi_overlaps"]) == c_raw - c_unique
    assert int(ap["chi_runs"]) == LABELS and ap["lanes"] == "256"
    aph = single(asm_lines, "RANGE_FRAG_ASSEMBLE_PHASES")
    assert aph["ranges"] == str(LABELS) and aph["bytes"] == str(SIZE)
    ah = single(drv_lines, "RANGE_FRAG_ASSEMBLE_HASH")
    assert ah["bytes"] == str(SIZE)
    coord = single(drv_lines, "RANGE_FRAG_COORDINATOR")
    assert coord["helper_ran"] == "1" and coord["group_hash_files"] == "2048"
    assert coord["group_hash_batches"] == "16" and coord["group_log_writes"] == "16"

    # chunk verify / convert logs (canonical per-range check vs M5 raw chi)
    cv_path = W / "logs" / "verify" / "chunk-verify.txt"
    cc_path = W / "logs" / "verify" / "chunk-convert.txt"
    cv = cv_path.read_text().splitlines() if cv_path.is_file() else []
    cc = cc_path.read_text().splitlines() if cc_path.is_file() else []
    cv_ok = sum(1 for l in cv if "exact=1" in l)
    cc_ok = sum(1 for l in cc if "BYTE_IDENTICAL" in l)
    convert_rc = (W / "logs" / "verify" / "convert-rc.txt").read_text().strip() if (W / "logs" / "verify" / "convert-rc.txt").is_file() else "missing"

    print(f"FULL_100G_WIDE256_GATE_PASS pin={PIN} size={SIZE} rc=0 cmp_rc=0 "
          f"workers=256 lanes=256 slots={slots} jobs={jobs} bands={jobs} target={target} "
          f"plan_sha={m.get('journal', {}).get('plan_sha256')} "
          f"contexts_text_at_zero={LABELS}/{LABELS} spool=0 state=0 group_artifacts=0 "
          f"route_builds=1 route_floor_lines={len(floors)} route_bounded={len(bounded)} emit_floor_lines={len(emits)} "
          f"grid_checked={grid['checked']} primary_wires={grid['primary_wires']} fallback={grid['fallback']} "
          f"ownership={grid['ownership']} closed_runs={closed_runs} m11_seed={m11_seed} "
          f"scan_expand_rows={wires['expand_rows']} run_expand_rows={run['expand_rows']} row_expansions=1 "
          f"retained={retain['retained_ranges']} nonretained={retain['nonretained_ranges']} "
          f"load_min={min(loads)} load_max={max(loads)} load_sum={sum(loads)} "
          f"order_desc={wires['order_desc']} chi_raw={c_raw} chunks={c_chunks} "
          f"chunk_bytes={c_bytes} raw_bytes={c_raw*8} saved_bytes={c_raw*8-c_bytes} "
          f"phase1_chunks={p1_chunks} phase1_bytes={p1_bytes} "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} finish={totals['finish']} "
          f"plan_builds={fin['plan_builds']} plan_adopts={fin['plan_adopts']} dir_pages={fin['pages']} "
          f"dir_digest={fin['digest']} construction_bands_in={cons['bands_in']} bands_out={cons['bands_out']} "
          f"construction_mode={cons['mode']} shared_publishes={sp['publishes']} "
          f"chunk_verify_exact={cv_ok}/{LABELS} chunk_convert_byte_identical={cc_ok}/{LABELS} convert_rc={convert_rc} "
          f"trailer_sha={W37_TRAILER_SHA} w37_slot_cap={W37_SLOT_CAP} w37_jobs={W37_JOBS} w37_target={W37_TARGET}")


if __name__ == "__main__":
    main()
