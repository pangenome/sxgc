#!/usr/bin/env python3
"""W45 full 100 GB wide (workers=lanes=256) with explicit private controls.

Verifies the completed gate for:
  * PFP_ROUTE_POOL=256 and PFP_ROUTE_CONSTRUCTION_FRONTIER=4096 (bounded
    private controls; frontier_reserved=4096, observed frontier_peak=1487)
  * exact canonical output pin/size, external cmp_rc=0
  * one Route build, one row expansion, journal v4/chi-only/tail-v2/512 groups,
    512/512 contexts text_at_calls=0, no spool/temp/state/group artifacts
  * paged Route directory/construction/shared immutable plan, W37 two-pass
    shape, exact slot/plan differences vs W37 recorded in metrics/compare-w37
  * chunk reconciliation plus internal selfcheck of all 512 chunk files and
    canonical per-range verify/convert for the 51 ranges whose row boundaries
    match W37/M5 (461/512 ranges have different row boundaries because the
    width-256 plan has 20,030 bands vs W37's 12,372; global canonical parity is
    proven by exact output cmp_rc=0 plus assembly's external union counters).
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
W37_TARGET = 13682832
W37_PLAN_SHA = "dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8"
W37_TRAILER_SHA = "ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b"
W45_PLAN_SHA = "5afee243274e7e995551170ba3208245acff41fa9b8dbc2947d7528ae76fa6b2"
TRAILER_SIZE = 2305821176
PLAN_BYTES = 50723
CONTROL_POOL = "256"
CONTROL_FRONTIER = "4096"
FRONTIER_PEAK = 1487
FINAL_SLOTS = 11160739
PRELIM_SLOTS = 11294720
CAPACITY_TARGET = 8471040
JOBS = 20030
BANDS_IN = 2058
ROOT_DIGEST = "69f07e9432c78fa5"
ORDER_CALLS = 20030
EXPECTED_CLOSED_RUNS = 31381597694
EXPECTED_M11_SEED = 490337464
MATCHED_BOUNDARIES = 51
DIFF_BOUNDARIES = 461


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
    R = a.receipt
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
    for p in ("PFP_ROUTE_REFINE_REFUSED", "PFP_ROUTE_DIRECTORY_REFUSED",
              "PFP_ROUTE_CONSTRUCTION_REFUSED", "PFP_ROUTE_LOOKAHEAD_REFUSED",
              "ONE_EXPANSION_GRID_FALLBACK", "ONE_EXPANSION_GRID_UNSUPPORTED"):
        assert p not in stages_txt, p
    assert not [l for l in stages_lines if l.startswith("PFP_ROUTE_PARALLEL_FALLBACK")]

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
    assert all(e["record"].get("basis_plan_sha256") == W45_PLAN_SHA for e in entries)
    assert not list(RF.glob("full/range.*/group"))
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.tmp", "*.temp", "*.tmp-range-fragment", ".route-dir-*"):
        assert not list(RF.rglob(pat)), pat
    assert not [p for p in (RF / "state").rglob("*") if p.is_file()]
    assert not list(RF.glob("full/range.*/scratch/*"))
    assert len([l for l in drv_lines if l.startswith("RANGE_FRAG_RANGE_RECORDED ")]) == LABELS

    # output / trailer / cmp / plan
    idx = W / "out" / "index"
    assert idx.stat().st_size == SIZE
    assert (W / "logs" / "verify" / "index-size.txt").read_text().strip() == str(SIZE)
    sha_line = (W / "logs" / "verify" / "index.sha256").read_text().strip()
    assert sha_line.split()[0] == PIN, sha_line
    assert (W / "logs" / "verify" / "cmp.txt").read_text().strip() == "cmp_rc=0"
    assert (W / "logs" / "verify" / "reference.sha256").read_text().split()[0] == PIN
    assert (RF / "trailer").stat().st_size == TRAILER_SIZE
    assert (RF / "range-plan.txt").stat().st_size == PLAN_BYTES
    pt = (W / "logs" / "verify" / "plan-trailer.sha256").read_text()
    assert W45_PLAN_SHA in pt and W37_TRAILER_SHA in pt, pt
    assert W45_PLAN_SHA != W37_PLAN_SHA  # width-256 plan/bands/jobs/target differ

    # contexts
    for g in range(LABELS):
        t = (RF / "full" / f"range.{g}" / "context.stderr").read_text()
        calls = re.findall(r"text_at_calls=(\d+)", t)
        assert "SIDEBAND_TIME" in t and calls and all(int(x) == 0 for x in calls), (g, calls)

    # route build / plan / radix / controls
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1"
    plan = single(stages_lines, "RANGE_FRAG_PLAN")
    assert (plan["n"], plan["m"], plan["ranges"], plan["requested"]) == (
        str(NROW), str(M), str(LABELS), str(LABELS)), plan
    jobs = int(plan["jobs"])
    assert jobs == JOBS
    assert plan["target"] == "100000000"
    ps = single(stages_lines, "RANGE_FRAG_PLAN_PHASES")
    assert int(ps["jobs"]) == jobs and int(ps["ranges"]) == LABELS
    pcap = single(stages_lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert pcap["workers"] == "256"
    assert pcap["requested_target"] == "100000000"
    assert int(pcap["slots"]) == PRELIM_SLOTS
    assert int(pcap["target"]) == CAPACITY_TARGET == int(pcap["capacity_target"])
    assert pcap["action"] == "clamp"
    radix = single(stages_lines, "PFP_RADIX")
    assert int(radix["ranges"]) == jobs
    assert radix["target"] == str(CAPACITY_TARGET)
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert int(rph["final_bands"]) == jobs

    # lookahead / parallel controls (pool=256)
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128"
    assert la["generations"] == "3" and la["bin_cap"] == "513"
    assert (la["parents"], la["passes"], la["stops"], la["open_windows"], la["max_children"]) == (
        "3378", "3378", "1083", "4", "257"), la
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256"
    assert par["pool"] == CONTROL_POOL, par["pool"]
    assert par["fallback"] == "0"
    assert (par["waves"], par["max_wave"], par["splits"], par["jobs"]) == (
        "447", "1483", "4953", "1267968"), par
    assert par["extent_reserve_peak"] == "4890799384"

    # paged directory / construction / shared immutable plan
    pub = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=publish")
    fin = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=final")
    assert pub["version"] == "1" and pub["magic"] == "XRPAGED1" and pub["lexical_order"] == "1"
    assert pub["team"] == "256"
    assert int(pub["bands"]) == jobs and int(fin["bands"]) == jobs
    assert fin["plan_builds"] == "1", fin["plan_builds"]
    assert int(fin["plan_adopts"]) == 512, fin["plan_adopts"]
    assert fin["plan_jobs"] == str(jobs)
    assert fin["digest"] == pub["digest"] == ROOT_DIGEST
    assert fin["verify_pages"] == "0"
    assert pub["cache_pages"] == "8" and fin["max_cached_pages"] == "8"
    assert int(fin["pages"]) == 313
    cons = single(stages_lines, "PFP_ROUTE_CONSTRUCTION phase=final")
    assert cons["version"] == "1" and cons["magic"] == "XRCONS01" and cons["mode"] == "wave"
    assert cons["team"] == "256" and cons["page_bands"] == "64"
    assert int(cons["bands_in"]) == BANDS_IN and int(cons["bands_out"]) == jobs
    assert int(cons["pages_in"]) == 33 and int(cons["pages_frontier"]) == 64 and int(cons["pages_out"]) == 313
    assert cons["frontier_reserved"] == CONTROL_FRONTIER, cons["frontier_reserved"]
    assert int(cons["frontier_peak"]) == FRONTIER_PEAK
    assert int(cons["wave_peak"]) == FRONTIER_PEAK
    assert int(cons["frontier_peak"]) <= int(cons["frontier_reserved"]) <= 65536
    assert cons["work_credit_bytes"] == cons["work_required_bytes"] == "47956224"
    assert cons["window_credit_bytes"] == "10518528"
    assert cons["frontier_peak"] == "1487" and int(cons["frontier_peak"]) > 1024
    assert cons["lexical_order"] == "1" and cons["fd_peak"] == "1"
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp["mode"] == "immutable" and sp["source"] == "fit_only_bands"
    assert int(sp["jobs"]) == jobs and sp["publishes"] == "1"
    assert sp["decodes"] == str(ORDER_DESC)
    slots = int(sp["slots"])
    assert slots == FINAL_SLOTS
    assert sp["resident_bytes"] == "0" and sp["plan_cache_jobs"] == "4096"
    pool = single(stages_lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256"
    assert int(pool["slot_cap"]) == slots
    assert int(pool["total_slot_capacity"]) == 256 * slots
    assert pool["posting_ram"] == "0"
    cap_line = single(stages_lines, "RANGE_NATIVE_CAPACITY")
    assert int(cap_line["slots"]) == slots and cap_line["workers"] == "256"

    floors = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=route ")]
    emits = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=emit ")]
    assert len(floors) == 568, len(floors)
    assert len(emits) == 513, len(emits)
    bounded = [f for f in floors if "construction_window" in f]
    assert len(bounded) == 567
    assert all(f["construction_window"] == "10518528" and f["construction_working"] == "47956224" for f in bounded)
    assert max(int(f["anonymous_bytes"]) for f in floors) == 59762640
    assert max(int(f["anonymous_bytes"]) for f in emits) == 174776996
    assert all(f.get("directory_window_bytes") == "10518528"
               and f.get("shared_plan_cache_bytes") == "294912"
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
    assert closed_runs == EXPECTED_CLOSED_RUNS and m11_seed == EXPECTED_M11_SEED
    assert (closed_runs - 1) // 64 + 1 == m11_seed
    cert = single(stages_lines, "ONE_EXPANSION_GRID_CERT")
    assert int(cert["ops"]) > 0 and cert["bytes"] == "6362668980"
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(LABELS) and int(wires["runs"]) == closed_runs
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert int(wires["order_calls"]) == jobs and wires["order_desc"] == str(ORDER_DESC)
    assert int(wires["fresh"]) + int(wires["open"]) == LABELS - 1
    assert int(wires["fresh"]) == 408 and int(wires["open"]) == 103
    wph = single(stages_lines, "RANGE_FRAG_WIRES_PHASES")
    assert wph["lanes"] == "256" and wph["ranges"] == str(LABELS)
    assert wph["oversize_scan_s"] == "2568.469087" and wph["wires_s"] == wires["wires_s"]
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
    assert int(wires["expand_rows"]) + int(run["expand_rows"]) == CORPUS_N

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
        assert int(mg["raw"]) == int(w["total"]) and int(mg["unique"]) == int(mg["raw"])
        chi = RF / "full" / f"range.{g}" / "chi"
        assert int(mg["chi_bytes"]) == chi.stat().st_size == int(w["chi_bytes"])
        wstderr = (RF / "full" / f"range.{g}" / "writer.stderr").read_text().splitlines()
        p1 = single(wstderr, "XSA_FINISH_CHI_CHUNKS")
        assert int(p1["raw"]) == int(w["ordinary"]) and int(p1["unique"]) == int(p1["raw"])
        assert p1["path"] == str(chi)
        p1_chunks += int(p1["chunks"]); p1_bytes += int(p1["bytes"])
        raw, unique, chunks = chunk_header(chi)
        assert raw == int(mg["raw"]) and unique == int(mg["unique"])
        assert chunks >= int(p1["chunks"])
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
    assert int(cmerge["windows"]) == 32768 and int(cmerge["max_active"]) == LABELS
    assert int(cmerge["budget_bytes"]) == 1006632960
    union = single(asm_lines, "XSA_CHI_UNION_SORTED")
    assert int(union["raw"]) == c_raw and int(union["distinct"]) == c_unique
    assert int(union["duplicates"]) == c_raw - c_unique and union["external"] == "1"
    assert int(union["ranges"]) == 64
    m5 = single(asm_lines, "BOUNDARY_FULL_M5")
    assert int(m5["raw"]) == c_raw and int(m5["chi"]) == c_unique
    assert int(m5["overlaps"]) == c_raw - c_unique
    assert m5["union"] == "external_sorted" and m5["bytes"] == "12194502226"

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

    # chunk selfcheck / canonical per-range verify/convert on matching boundaries
    vdir = W / "logs" / "verify"
    sc_lines = (vdir / "chunk-selfcheck.txt").read_text().splitlines()
    assert sc_lines[-1] == ("CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204 "
                            "chunks=369291 bytes=38403295824"), sc_lines[-1]
    cv = (vdir / "chunk-verify-matched.txt").read_text().splitlines()
    cc = (vdir / "chunk-convert-matched.txt").read_text().splitlines()
    assert sum(1 for l in cv if "exact=1" in l) == MATCHED_BOUNDARIES
    assert sum(1 for l in cc if "BYTE_IDENTICAL" in l) == MATCHED_BOUNDARIES
    wb = (vdir / "matched-w37-byte-identical.txt").read_text().splitlines()
    assert sum(1 for l in wb if "byte_identical_w37=1" in l) == MATCHED_BOUNDARIES
    bs = (vdir / "range-boundary-summary.txt").read_text()
    assert f"boundary_identical_vs_w37={MATCHED_BOUNDARIES}" in bs
    assert f"boundary_differ_vs_w37={DIFF_BOUNDARIES}" in bs
    dl = (vdir / "range-boundary-diff.tsv").read_text().splitlines()
    assert len(dl) == DIFF_BOUNDARIES + 1
    ms = (vdir / "chunk-verify-mismatch-sample.txt").read_text()
    assert "range=0 W45 rows=200191189 vs W37/M5 rows=206087647" in ms
    assert "verify_rc=1" in ms and "raw count mismatch" in ms
    # matched canonical convert lines carry exact=1 and byte-identical sha
    assert all("exact=1" in l and "BYTE_IDENTICAL sha256=" in l for l in cc)

    print(f"FULL_100G_WIDE256_CONTROLS_GATE_PASS pin={PIN} size={SIZE} rc=0 cmp_rc=0 "
          f"workers=256 lanes=256 pool={par['pool']} frontier_reserved={cons['frontier_reserved']} "
          f"frontier_peak={cons['frontier_peak']} wave_peak={cons['wave_peak']} "
          f"prelim_slots={pcap['slots']} final_slots={slots} jobs={jobs} bands={jobs} "
          f"capacity_target={CAPACITY_TARGET} plan_sha={W45_PLAN_SHA} trailer_sha={W37_TRAILER_SHA} "
          f"contexts_text_at_zero={LABELS}/{LABELS} spool=0 state=0 group_artifacts=0 "
          f"route_builds=1 route_floor_lines={len(floors)} route_bounded={len(bounded)} "
          f"emit_floor_lines={len(emits)} grid_checked={grid['checked']} primary_wires={grid['primary_wires']} "
          f"fallback={grid['fallback']} ownership={grid['ownership']} closed_runs={closed_runs} "
          f"m11_seed={m11_seed} scan_expand_rows={wires['expand_rows']} run_expand_rows={run['expand_rows']} "
          f"row_expansions=1 retained={retain['retained_ranges']} nonretained={retain['nonretained_ranges']} "
          f"load_min={min(loads)} load_max={max(loads)} order_desc={wires['order_desc']} "
          f"chi_raw={c_raw} chunks={c_chunks} chunk_bytes={c_bytes} raw_bytes={c_raw*8} "
          f"saved_bytes={c_raw*8-c_bytes} phase1_chunks={p1_chunks} phase1_bytes={p1_bytes} "
          f"ordinary={totals['ordinary']} deferred={totals['deferred']} finish={totals['finish']} "
          f"plan_builds={fin['plan_builds']} plan_adopts={fin['plan_adopts']} dir_pages={fin['pages']} "
          f"dir_digest={fin['digest']} construction_bands_in={cons['bands_in']} bands_out={cons['bands_out']} "
          f"construction_mode={cons['mode']} shared_publishes={sp['publishes']} "
          f"chunk_selfcheck=512/512 matched_canonical_verify={MATCHED_BOUNDARIES}/{MATCHED_BOUNDARIES} "
          f"matched_convert_byte_identical={MATCHED_BOUNDARIES}/{MATCHED_BOUNDARIES} "
          f"boundary_diff_vs_w37={DIFF_BOUNDARIES}/{LABELS} global_canonical_cmp=0 "
          f"wall_s={m['wall_s']} cpu_s={m['cpu_s']} avg_cores={m['avg_cores']:.2f} "
          f"maxrss_kib={m['maxrss_kib']} pss_peak_kib={m.get('pss_peak_kib')} "
          f"work_disk_bytes={m['work_disk_bytes']} output_bytes={m['output_bytes']} "
          f"w37_slot_cap={W37_SLOT_CAP} w37_jobs={W37_JOBS} w37_target={W37_TARGET}")


if __name__ == "__main__":
    main()
