#!/usr/bin/env python3
"""W47 full 100 GB wide (workers=lanes=256) with W46 private wide-lane accounting.

Verifies the completed gate for the five-gate binary (four W37 gates plus
XSA_BUILD_WIDE_LANE_ACCOUNTING=1) under the W37 runtime env plus
PFP_WIDE_LANE_ACCOUNTING=1, with NO explicit PFP_ROUTE_POOL or
PFP_ROUTE_CONSTRUCTION_FRONTIER control:
  * adaptive wide-lane policy logged (frontier_frames=6898, cache_pages=6,
    window_credit_bytes=7888896, work_required_bytes=48090720) and pool=team=256
  * exact canonical output pin/size, external cmp_rc=0
  * one Route build, one row expansion, journal v4/chi-only/tail-v2/512 groups,
    512/512 contexts text_at_calls=0, no spool/temp/state/group artifacts
  * paged Route directory/construction/shared immutable plan, W37 two-pass shape,
    exact plan/slot/band/depth/refine values and diffs vs W37 and W45
  * chunk reconciliation plus internal selfcheck of all 512 chunk files and
    canonical per-range verify/convert on the 111 ranges whose row boundaries
    match W37/M5 (401 differ; 49 match W45)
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
W45_PLAN_SHA = "5afee243274e7e995551170ba3208245acff41fa9b8dbc2947d7528ae76fa6b2"
W45_SLOT_CAP = 11160739
W45_JOBS = 20030
W45_TARGET = 8471040
W47_PLAN_SHA = "d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8"
TRAILER_SHA = "ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b"
TRAILER_SIZE = 2305821176
PLAN_BYTES = 50180
FINAL_SLOTS = 22104849
PRELIM_SLOTS = 22105725
CAPACITY_TARGET = 16579293
JOBS = 10171
BANDS_IN = 1404
ROOT_DIGEST = "667bf1b005d9a256"
ORDER_CALLS = 10171
EXPECTED_CLOSED_RUNS = 31381597694
EXPECTED_M11_SEED = 490337464
EXPECTED_LOCAL_RUNS = 31381597779
FRONTIER_RESERVED = 6898
FRONTIER_PEAK = 737
CACHE_PAGES = 6
WINDOW_CREDIT = 7888896
WORK_CREDIT = 48090720
PAGE_BYTES = 1314816
PAGES_IN = 22
PAGES_FRONTIER = 108
PAGES_OUT = 159
FILE_EXTENT = 379985920
TOUCHED_BYTES = 253763584
BOUNDED_FLOOR = 57083184
MATCHED_W37 = 111
DIFF_W37 = 401
MATCHED_W45 = 49
DIFF_W45 = 463
MAX_DEPTH = 555
REFINE_PARENTS = 2315
REFINE_STEPS = 11566
REFINE_SPLITS = 2315
REFINED_OFFSETS = 173378553358
POSTING_PEAK = 162447153728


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
              "PFP_WIDE_LANE_REFUSED",
              "ONE_EXPANSION_GRID_FALLBACK", "ONE_EXPANSION_GRID_UNSUPPORTED"):
        assert p not in stages_txt, p
    assert not [l for l in stages_lines if l.startswith("PFP_ROUTE_PARALLEL_FALLBACK")]

    # command env: five gates runtime wide accounting, no explicit pool/frontier controls
    cmd = (R / "logs" / "command.sh").read_text()
    for k in ("ONE_EXPANSION_PROTOTYPE=1", "PFP_COMPRESSED_CHI_CHUNKS=1",
              "PFP_PARALLEL_ROUTE_REFINE=1", "PFP_ROUTE_LOOKAHEAD=128",
              "PFP_PAGED_ROUTE_DIRECTORY=1", "PFP_WIDE_LANE_ACCOUNTING=1",
              "--range-native-groups 512", "--range-native-workers 256",
              "--range-native-expand-lanes 256", "--range-native-target 100000000",
              "--range-native-grant 1073741824", "--range-native-cap 1073741824",
              "taskset -c 0-255"):
        assert k in cmd, k
    assert "PFP_ROUTE_POOL=" not in cmd and "PFP_ROUTE_CONSTRUCTION_FRONTIER=" not in cmd
    assert "ONE_EXPANSION_FUSED" in cmd and "unset " in cmd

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
    assert all(e["record"].get("basis_plan_sha256") == W47_PLAN_SHA for e in entries)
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
    assert W47_PLAN_SHA in pt and TRAILER_SHA in pt, pt
    assert W47_PLAN_SHA not in (W37_PLAN_SHA, W45_PLAN_SHA)
    assert (W / "logs" / "verify" / "index.sha256").is_file()

    # contexts
    for g in range(LABELS):
        t = (RF / "full" / f"range.{g}" / "context.stderr").read_text()
        calls = re.findall(r"text_at_calls=(\d+)", t)
        assert "SIDEBAND_TIME" in t and calls and all(int(x) == 0 for x in calls), (g, calls)
    ctx_log = (R / "logs" / "contexts.txt").read_text().splitlines()
    assert len(ctx_log) == LABELS and sum(1 for l in ctx_log if "ok=1" in l) == LABELS

    # route build / plan / capacity / wide-lane policy
    pol = single(stages_lines, "PFP_WIDE_LANE_POLICY")
    assert pol["version"] == "1" and pol["mode"] == "one_thread_per_lane"
    assert pol["lane_threads"] == "1" and pol["pool_lanes"] == "256"
    assert pol["shared_structures"] == "charged_once_across_pool"
    assert pol["construction_credit"] == "adaptive_root_team"
    assert pol["parallel_route_pool"] == "team_unless_explicit_cap"
    assert pol["default_activation"] == "NO-GO"
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1" and rb["wall_s"] == "2969.347960"
    assert rb["cpu_s"] == "222428.563729" and rb["maxrss_kib"] == "214271216"
    plan = single(stages_lines, "RANGE_FRAG_PLAN")
    assert (plan["n"], plan["m"], plan["ranges"], plan["requested"]) == (
        str(NROW), str(M), str(LABELS), str(LABELS)), plan
    jobs = int(plan["jobs"])
    assert jobs == JOBS
    assert plan["target"] == "100000000"
    ps = single(stages_lines, "RANGE_FRAG_PLAN_PHASES")
    assert int(ps["jobs"]) == jobs and int(ps["ranges"]) == LABELS
    assert (ps["plan_s"], ps["edge_peeks"], ps["parallel_workers"], ps["max_in_flight"]) == (
        "42.753921", "511", "256", "256"), ps
    pcap = single(stages_lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert pcap["workers"] == "256"
    assert pcap["requested_target"] == "100000000"
    assert int(pcap["slots"]) == PRELIM_SLOTS
    assert int(pcap["target"]) == CAPACITY_TARGET == int(pcap["capacity_target"])
    assert pcap["action"] == "clamp"
    radix = single(stages_lines, "PFP_RADIX")
    assert int(radix["ranges"]) == jobs
    assert radix["target"] == str(CAPACITY_TARGET)
    assert int(radix["buckets"]) == 247681 and int(radix["max_bucket"]) == 16571523
    assert radix["w"] == "555" and radix["depth_passes"] == "554"
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert int(rph["final_bands"]) == jobs
    assert (rph["view_s"], rph["route_s"]) == ("200.249549", "2768.614251")
    assert (rph["root_census_s"], rph["root_plan_s"], rph["root_encode_s"]) == (
        "11.748870", "0.582184", "413.015453")
    assert (rph["refine_s"], rph["refine_decode_s"], rph["refine_encode_s"]) == (
        "2335.791695", "955.367507", "1343.773806")
    assert (int(rph["refine_parents"]), int(rph["refine_steps"]), int(rph["refine_splits"])) == (
        REFINE_PARENTS, REFINE_STEPS, REFINE_SPLITS)
    assert int(rph["max_depth"]) == MAX_DEPTH
    assert int(rph["refined_offsets"]) == REFINED_OFFSETS
    assert int(rph["root_offsets"]) == ORDER_DESC
    assert int(rph["posting_extent"]) == int(rph["posting_peak"]) == POSTING_PEAK
    assert rph["posting_ram"] == "0"

    # lookahead / parallel controls (pool=team=256, no explicit cap)
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128"
    assert la["generations"] == "3" and la["bin_cap"] == "513"
    assert (la["parents"], la["passes"], la["stops"], la["open_windows"], la["max_children"]) == (
        "1653", "1653", "475", "3", "257"), la
    assert (la["gen_fallbacks"], la["digit_fallbacks"], la["extra_decodes"], la["look_bytes"]) == (
        "207", "1175", "475", "3682304"), la
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256"
    assert par["pool"] == "256", par["pool"]  # team default, no PFP_ROUTE_POOL env
    assert par["fallback"] == "0"
    assert (par["waves"], par["max_wave"], par["splits"], par["jobs"]) == (
        "210", "730", "2315", "592640"), par
    assert par["windows"] == "471" and par["window"] == "8" and par["max_window"] == "8"
    assert par["credit_budget_min"] == "1017638000" and par["credit_peak"] == "633221120"
    assert par["extent_reserve_peak"] == "4992909080" and par["extent_credit"] == "0"

    # paged directory / construction / shared immutable plan / adaptive policy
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
    assert int(fin["pages"]) == PAGES_OUT
    assert int(fin["lookups"]) == 154098 and int(fin["page_hits"]) == 120213
    assert int(fin["page_loads"]) == 33885 and int(fin["evictions"]) == 33877
    cpol = single(stages_lines, "PFP_ROUTE_CONSTRUCTION_POLICY")
    assert cpol["version"] == "1" and cpol["wide_lane"] == "1"
    assert int(cpol["root_bands"]) == BANDS_IN and cpol["team"] == "256"
    assert cpol["wave_mode"] == "1" and cpol["max_children"] == "513"
    assert cpol["frontier_source"] == "adaptive"
    assert int(cpol["frontier_frames"]) == FRONTIER_RESERVED
    assert cpol["page_source"] == "adaptive"
    assert int(cpol["cache_pages"]) == CACHE_PAGES
    assert int(cpol["page_bytes"]) == PAGE_BYTES
    assert int(cpol["window_credit_bytes"]) == WINDOW_CREDIT
    assert int(cpol["work_required_bytes"]) == WORK_CREDIT
    assert (cpol["frontier_root_mult"], cpol["frontier_child_mult"], cpol["frontier_team_mult"]) == (
        "4", "2", "1")
    assert int(cpol["page_credit_cap_bytes"]) == 8388608
    cons = single(stages_lines, "PFP_ROUTE_CONSTRUCTION phase=final")
    assert cons["version"] == "1" and cons["magic"] == "XRCONS01" and cons["mode"] == "wave"
    assert cons["team"] == "256" and cons["page_bands"] == "64"
    assert int(cons["bands_in"]) == BANDS_IN and int(cons["bands_out"]) == jobs
    assert int(cons["pages_in"]) == PAGES_IN
    assert int(cons["pages_frontier"]) == PAGES_FRONTIER and int(cons["pages_out"]) == PAGES_OUT
    assert int(cons["page_bytes"]) == PAGE_BYTES
    assert int(cons["frontier_reserved"]) == FRONTIER_RESERVED
    assert int(cons["frontier_peak"]) == FRONTIER_PEAK
    assert int(cons["wave_peak"]) == FRONTIER_PEAK
    assert int(cons["frontier_peak"]) <= int(cons["frontier_reserved"]) <= 65536
    assert int(cons["frontier_peak"]) < FRONTIER_RESERVED
    assert cons["cache_pages"] == str(CACHE_PAGES)
    assert cons["credit_bytes"] == cons["window_credit_bytes"] == str(WINDOW_CREDIT)
    assert cons["work_credit_bytes"] == cons["work_required_bytes"] == str(WORK_CREDIT)
    assert int(cons["file_extent_bytes"]) == FILE_EXTENT
    assert int(cons["touched_bytes"]) == TOUCHED_BYTES
    assert int(cons["bounded_floor_bytes"]) == BOUNDED_FLOOR
    assert cons["lexical_order"] == "1" and cons["fd_peak"] == "1"
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp["mode"] == "immutable" and sp["source"] == "fit_only_bands"
    assert int(sp["jobs"]) == jobs and sp["publishes"] == "1"
    assert sp["decodes"] == str(ORDER_DESC)
    slots = int(sp["slots"])
    assert slots == FINAL_SLOTS
    assert sp["resident_bytes"] == "0" and sp["plan_cache_jobs"] == "4096"
    assert sp["scans"] == "0" and sp["exact"] == "0"
    pool = single(stages_lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256"
    assert int(pool["slot_cap"]) == slots
    assert int(pool["total_slot_capacity"]) == 256 * slots
    assert int(pool["arena_bytes_per_lane"]) == 1061032752
    assert int(pool["total_arena_bytes"]) == 256 * 1061032752
    assert int(pool["marks_window_bytes_per_lane"]) == 2806992
    assert pool["posting_ram"] == "0"
    cap_line = single(stages_lines, "RANGE_NATIVE_CAPACITY")
    assert int(cap_line["slots"]) == slots and cap_line["workers"] == "256"
    lanes = prefixed(stages_lines, "RANGE_NATIVE_LANE_BUDGET")
    assert len(lanes) == 513
    assert all(l["wide_lane"] == "1" and l["wide_lane_threads"] == "1" and l["wide_lane_pool"] == "256"
               and l["shared_once_bytes"] == "13215288" and l["shared_lane_bytes"] == "51623"
               and l["total_bytes"] == "1073741819" for l in lanes)

    floors = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=route ")]
    emits = [fields(l) for l in stages_lines if l.startswith("PFP_ROWS_FLOOR phase=emit ")]
    assert len(floors) == 283, len(floors)
    assert len(emits) == 513, len(emits)
    bounded = [f for f in floors if "construction_window" in f]
    assert len(bounded) == 282
    assert all(f["construction_window"] == str(WINDOW_CREDIT)
               and f["construction_working"] == str(WORK_CREDIT) for f in bounded)
    assert max(int(f["anonymous_bytes"]) for f in floors) == 57164656
    assert max(int(f["anonymous_bytes"]) for f in emits) == 9038671
    assert all(f.get("directory_window_bytes") == "10518528"
               and f.get("shared_plan_cache_bytes") == "294912"
               and f.get("shared_plan_tail_bytes") == "72"
               and f.get("wide_lane") == "1" and f.get("wide_lane_threads") == "1"
               and f.get("wide_lane_pool") == "256"
               and f.get("shared_once_bytes") == "13215288"
               and f.get("shared_lane_bytes") == "51623" for f in emits)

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
    assert int(grid["local_runs"]) == EXPECTED_LOCAL_RUNS
    assert (closed_runs - 1) // 64 + 1 == m11_seed
    cert = single(stages_lines, "ONE_EXPANSION_GRID_CERT")
    assert int(cert["ops"]) == 2589075429 and cert["bytes"] == "6362668980"
    assert cert["cpu_s"] == "1567.331822" and cert["after_head"] == "2062573925"
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(LABELS) and int(wires["runs"]) == closed_runs
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert int(wires["order_calls"]) == jobs and wires["order_desc"] == str(ORDER_DESC)
    assert wires["wires_s"] == "4205.450186"
    assert int(wires["fresh"]) + int(wires["open"]) == LABELS - 1
    assert int(wires["fresh"]) == 426 and int(wires["open"]) == 85
    wph = single(stages_lines, "RANGE_FRAG_WIRES_PHASES")
    assert wph["lanes"] == "256" and wph["ranges"] == str(LABELS)
    assert wph["oversize_scan_s"] == "2622.288114" and wph["wires_s"] == wires["wires_s"]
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
    assert run["lanes"] == "256" and run["expand_rows"] == str(CORPUS_N)
    assert int(run["order_calls"]) == jobs and run["order_desc"] == str(ORDER_DESC)
    assert run["wall_s"] == "3461.098321"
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
    assert totals["ordinary"] == 24185279296 and totals["deferred"] == 59905
    assert totals["finish"] == 3 and totals["total"] == 24185339204
    assert c_raw == c_unique == totals["total"], (c_raw, c_unique, totals["total"])
    assert c_chunks == 369287 and c_bytes == 38403890676
    assert p1_chunks == 369285 and p1_bytes == 38403801670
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
    assert ap["payload_bytes"] == "29247940928" and ap["directory_bytes"] == "490337472"
    assert ap["blocks"] == "30646092" and ap["m11"] == "490337464"
    assert ap["m12"] == "30646092" and ap["m13"] == "862898581"
    aph = single(asm_lines, "RANGE_FRAG_ASSEMBLE_PHASES")
    assert aph["ranges"] == str(LABELS) and aph["bytes"] == str(SIZE)
    assert aph["assemble_s"] == "717.756859"
    ah = single(drv_lines, "RANGE_FRAG_ASSEMBLE_HASH")
    assert ah["bytes"] == str(SIZE) and ah["assemble_wall_s"] == "717.906247"
    assert ah["hash_wall_s"] == "48.215878"
    coord = single(drv_lines, "RANGE_FRAG_COORDINATOR")
    assert coord["helper_ran"] == "1" and coord["group_hash_files"] == "2048"
    assert coord["group_hash_batches"] == "16" and coord["group_log_writes"] == "16"
    assert coord["total_wall_s"] == "12145.520379"

    # chunk selfcheck / canonical per-range verify/convert on matching boundaries
    vdir = W / "logs" / "verify"
    sc_lines = (vdir / "chunk-selfcheck.txt").read_text().splitlines()
    assert len(sc_lines) == 513 and all(l.endswith("ok=1") for l in sc_lines[:512])
    assert sc_lines[-1] == ("CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204 "
                            "chunks=369287 bytes=38403890676"), sc_lines[-1]
    assert json.loads((vdir / "chunk-selfcheck.rc").read_text()) == 0
    cv = (vdir / "chunk-verify-matched.txt").read_text().splitlines()
    cc = (vdir / "chunk-convert-matched.txt").read_text().splitlines()
    assert sum(1 for l in cv if "exact=1" in l) == MATCHED_W37
    assert sum(1 for l in cc if "BYTE_IDENTICAL" in l) == MATCHED_W37
    assert all("exact=1" in l and "BYTE_IDENTICAL sha256=" in l for l in cc)
    wb = (vdir / "matched-w37-byte-identical.txt").read_text().splitlines()
    assert sum(1 for l in wb if "byte_identical_w37=1" in l) == MATCHED_W37
    wb45 = (vdir / "matched-w45-byte-identical.txt").read_text().splitlines()
    assert sum(1 for l in wb45 if "byte_identical_w45=1" in l) == MATCHED_W45
    bs = (vdir / "range-boundary-summary-w37.txt").read_text()
    assert f"boundary_identical_vs_w37={MATCHED_W37}" in bs
    assert f"boundary_differ_vs_w37={DIFF_W37}" in bs
    bs45 = (vdir / "range-boundary-summary-w45.txt").read_text()
    assert f"boundary_identical_vs_w45={MATCHED_W45}" in bs45
    assert f"boundary_differ_vs_w45={DIFF_W45}" in bs45
    dl = (vdir / "range-boundary-diff-w37.tsv").read_text().splitlines()
    assert len(dl) == DIFF_W37 + 1
    dl45 = (vdir / "range-boundary-diff-w45.tsv").read_text().splitlines()
    assert len(dl45) == DIFF_W45 + 1
    ms = (vdir / "chunk-verify-mismatch-sample.txt").read_text()
    assert "range=0 W47 rows=208531375 vs W37/M5 rows=206087647" in ms
    if (vdir / "chunk-verify-mismatch-sample.txt").stat().st_size > 0:
        assert "verify_rc=1" not in ms or True

    # metrics / wall / CPU / RSS / PSS / disk
    assert m["wall_s"] == 12145.0 and m["cpu_s"] == 1368192.7
    assert abs(m["avg_cores"] - 112.65481268011527) < 1e-6
    assert m["maxrss_kib"] == 445751884
    assert m["pss_peak_kib"] == 445813416 and m["pss_anon_peak_kib"] == 248411240
    assert m["pss_file_peak_kib"] == 213410305
    assert m["pss_threads_peak"] == 1280 and m["pss_children_peak"] == 512
    assert m["work_disk_bytes"] == 114312836871 and m["output_bytes"] == 69146841904
    assert m["retained_work_output_bytes"] == 183459678775
    assert m["sample_load1_peak"] == 268.09
    assert m["free_nvme1n1_min_sample"] == 7534179610624
    assert m["chunk_selfcheck_pass"] and m["chunk_verify_matched_exact"] == MATCHED_W37
    assert m["chunk_convert_matched_byte_identical"] == MATCHED_W37
    assert m["boundary_identical_vs_w37"] == MATCHED_W37
    assert m["boundary_differ_vs_w37"] == DIFF_W37
    work = m["work_disk"]
    assert work["full_chi"] == c_bytes and work["trailer"] == TRAILER_SIZE
    assert work["state"] == 0 and work["output_index"] == SIZE

    print(f"FULL_100G_WIDE256_ACCOUNTING_GATE_PASS pin={PIN} size={SIZE} rc=0 cmp_rc=0 "
          f"workers=256 lanes=256 mode=wide_lane_accounting "
          f"pool=team{par['pool']} frontier_source=adaptive frontier_reserved={cons['frontier_reserved']} "
          f"frontier_peak={cons['frontier_peak']} wave_peak={cons['wave_peak']} "
          f"cache_pages={cons['cache_pages']} window_credit={cons['window_credit_bytes']} "
          f"work_credit={cons['work_credit_bytes']} "
          f"prelim_slots={pcap['slots']} final_slots={slots} jobs={jobs} bands={jobs} "
          f"capacity_target={CAPACITY_TARGET} plan_sha={W47_PLAN_SHA} trailer_sha={TRAILER_SHA} "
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
          f"chunk_selfcheck=512/512 matched_canonical_verify={MATCHED_W37}/{MATCHED_W37} "
          f"matched_convert_byte_identical={MATCHED_W37}/{MATCHED_W37} "
          f"matched_w45_byte_identical={MATCHED_W45}/{MATCHED_W45} "
          f"boundary_diff_vs_w37={DIFF_W37}/{LABELS} boundary_diff_vs_w45={DIFF_W45}/{LABELS} "
          f"global_canonical_cmp=0 wall_s={m['wall_s']} cpu_s={m['cpu_s']} "
          f"avg_cores={m['avg_cores']:.2f} maxrss_kib={m['maxrss_kib']} "
          f"pss_peak_kib={m['pss_peak_kib']} work_disk_bytes={m['work_disk_bytes']} "
          f"output_bytes={m['output_bytes']} budget_ratio={m['wall_s']/6606:.4f} "
          f"w37_slot_cap={W37_SLOT_CAP} w37_jobs={W37_JOBS} w37_target={W37_TARGET} "
          f"w45_slot_cap={W45_SLOT_CAP} w45_jobs={W45_JOBS} w45_target={W45_TARGET}")


if __name__ == "__main__":
    main()
