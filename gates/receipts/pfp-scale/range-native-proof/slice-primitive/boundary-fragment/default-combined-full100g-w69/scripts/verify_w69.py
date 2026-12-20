#!/usr/bin/env python3
"""W69: fresh ordinary-default full 100 GB exact gate on merged main 5ee3889a.

Verifies the W69 receipt + arm logs for the unconditional default `xsa build`
path with no private flags/env, no --pfp and no internal --range-native flags:
  * identity (git=5ee3889a dirty=false, bundle, source sha, guard, chi selftest)
  * ordinary command shape and absence of private env/flags
  * rc=0, exact pin/size, external cmp_rc=0, W57-identical plan/ranges/trailer
  * W60 compact columns (XSCIDS01/XSCTYP01/XSCINV01) + dictionary_typemeta census
  * W68 compact-lift slab complete=1 evictions=0 reloads=0
  * W64 bounded prep workers + prep timing evidence
  * W65 Route occupancy (chunk decode passes/tasks, staged encode batches,
    serial witness) and W60 dictionary_typemeta root census
  * W62 single-order job pipeline: order once / Run order 0 / one expansion
  * W63 fragment v2 (512/512), bounded chi fan-in/FdCache, tail-v2 fold cap 16
  * compressed chi chunks, journal v4/chi-only/tail-v2/512 groups, 512 contexts
  * no spool/temp/state/group leftovers, chunk selfcheck + matched verify/convert
"""
import argparse, json, re, struct, subprocess
from pathlib import Path

PIN = "312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542"
SIZE = 69146841904
PLAN_SHA = "d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8"
TRAILER_SHA = "ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b"
TRAILER_SIZE = 2305821176
MATCHED = 111
JOBS = 10171
RANGES = 512
SLOTS = 22104849
PRELIM_SLOTS = 22105725
CAP_TARGET = 16579293
CLOSED_RUNS = 31381597694
M11_SEED = 490337464
LOCAL_RUNS = 31381597779
ORDER_DESC = 84966237833
GRID_CERT_OPS = 2589075429
GRID_CERT_BYTES = 6362668980
CHUNK_TOTAL = 24185339204
CHUNK_CHUNKS = 369287
CHUNK_BYTES = 38403890676
ROOT_DIGEST = "667bf1b005d9a256"
FRAG_BYTES_V2 = 62638716341
W57_FRAG_BYTES = 66806580693


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def pref(lines, prefix):
    return [fields(l) for l in lines if l.startswith(prefix + " ")]


def single(lines, prefix):
    xs = pref(lines, prefix)
    assert len(xs) == 1, (prefix, len(xs))
    return xs[0]


def chunk_header(path):
    h = open(path, "rb").read(192)
    assert h[:8] == b"XSCHIWC1", (path, h[:8])
    raw, unique = struct.unpack_from("<QQ", h, 40)
    (chunks,) = struct.unpack_from("<Q", h, 72)
    return raw, unique, chunks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w69/100g-default"))
    ap.add_argument("--receipt", type=Path)
    a = ap.parse_args()
    W = a.arm
    R = a.receipt if a.receipt else Path(__file__).resolve().parents[1]
    D = W / "scratch" / ".xsa-pfp-9664dd677c7f5b31"
    RF = D / "range-fragment-work" / "range-fragment"
    L = W / "logs"

    # identity / guard / build
    ident = json.loads((R / "identity" / "version.json").read_text())
    assert ident["git"]["sha"] == "5ee3889aa16709a5395fc953be8257c353b06824"
    assert ident["git"]["dirty"] is False
    assert ident["bundle"] == "8e44d46105a703dae00ed8ac67bc8fa85e2e4428235c72a2355126bec7afa95b"
    assert ident["source_sha256"] == "49a7e1afa50b2b454648ab79f0e4e5dbd2f4ed8154bcd6ff079efca5c00456bf"
    assert (R / "identity" / "xsa.sha256").read_text().split()[0] == "fa37521c0be6024a00ae811faffaf2f1c57bedce78b036eb4af24ca6e8e5c3b7"
    assert "files_checked 49" in (R / "identity" / "bundle-verify-default.txt").read_text()
    assert "manifest_matches_expected True" in (R / "identity" / "bundle-verify-default.txt").read_text()
    assert (R / "logs" / "default-fast-stack-guard.log").read_text().startswith("DEFAULT_FAST_STACK_GUARD_PASS")
    assert "Exit status: 0" in (R / "identity" / "build-default.time.txt").read_text()
    chi_sha = (R / "identity" / "chi-tools.sha256").read_text()
    assert "a0bb2b9e92a86e2a0cbafae307eba88faa1dd13cb976493978c83ffe84d812b3" in chi_sha
    assert "d221b561b5f5a3aa3d26f3730bfc935bfb7cc38ff4fcd32fa35838787d1f5231" in chi_sha
    selftest = (R / "identity" / "chi-unit-selftest.stdout.log").read_text()
    assert "CHI_CHUNKS_SELFTEST_PASS roundtrips=258 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4" in selftest

    # ordinary command shape, no private flags/env
    cmd = (R / "logs" / "command.sh").read_text()
    for off in ("XSA_BUILD_", "PFP_", "ONE_EXPANSION_", "--pfp", "--range-native", "--expected-sha", "--expected-size"):
        assert off not in cmd, off
    for need in (
        "env -i PATH=/usr/bin:/bin HOME=/home/erikg",
        "taskset -c 0-255",
        "/tmp/w69-target-default/release/xsa build",
        "/mnt/nvme2n1/erikg/pile-head100.txt",
        "--docs-map /mnt/nvme2n1/erikg/pilemap100",
        "-T $W/scratch",
        "-o $W/out/index",
    ):
        assert need in cmd, need

    # rc, output pin/size, external cmp, reference
    assert (R / "logs" / "arm-rc.txt").read_text().strip() == "0"
    assert "Exit status: 0" in (R / "logs" / "arm-time.txt").read_text()
    assert (R / "logs" / "verify" / "index-size.txt").read_text().strip() == str(SIZE)
    assert (R / "logs" / "verify" / "index.sha256").read_text().split()[0] == PIN
    assert (R / "logs" / "verify" / "reference.sha256").read_text().split()[0] == PIN
    assert (R / "logs" / "verify" / "cmp-rc.txt").read_text().strip() == "cmp_rc=0"
    assert (R / "logs" / "verify" / "cmp.txt").read_text().strip() == ""
    assert (W / "out" / "index").stat().st_size == SIZE
    ref = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2")
    assert ref.stat().st_size == SIZE

    # journal / groups / artifacts / contexts
    j = json.loads((RF / "journal.json").read_text())
    assert j["format"] == "xsa-range-fragment-v4"
    assert j["state"] == "complete"
    assert j["ranges"] == RANGES
    assert j["writer_mode"] == "chi-only"
    assert j["tail_contract"] == "xsa-range-tail-v2"
    assert j["groups"]["count"] == RANGES
    idf = j["identity"]
    assert (idf["groups"], idf["workers"], idf["lanes"]) == (512, 256, 256), idf
    assert (idf["grant"], idf["cap"], idf["target"]) == (1073741824, 1073741824, 100000000)
    assert j["index"]["sha256"] == PIN and j["index"]["bytes"] == SIZE
    assert j["plan"]["sha256"] == PLAN_SHA and j["plan"]["bytes"] == 50180
    assert j["trailer"]["sha256"] == TRAILER_SHA and j["trailer"]["bytes"] == TRAILER_SIZE
    assert (RF / "range-plan.txt").stat().st_size == 50180
    assert (RF / "trailer").stat().st_size == TRAILER_SIZE
    # W57-identical plan/ranges/trailer (byte-identical)
    W57RF = Path("/mnt/nvme1n1/erikg/w57/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment")
    for name in ("range-plan.txt", "ranges.txt", "trailer"):
        assert (RF / name).read_bytes() == (W57RF / name).read_bytes(), name
    expected_entries = [json.loads(l) for l in (RF / "groups.ndjson").read_text().splitlines()]
    assert len(expected_entries) == RANGES
    assert sorted(e["g"] for e in expected_entries) == list(range(RANGES))
    assert all(e["record"]["writer_mode"] == "chi-only" and "group" not in e["record"] for e in expected_entries)
    assert all(e["record"]["basis_plan_sha256"] == PLAN_SHA for e in expected_entries)
    assert not list(RF.glob("full/range.*/group"))
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.tmp", "*.temp", "*.tmp-range-fragment", ".route-dir-*"):
        assert not list(RF.rglob(pat)), pat
    assert not [p for p in (RF / "state").rglob("*") if p.is_file()]
    assert not list(RF.glob("full/range.*/scratch/*"))
    assert not list(D.glob("*.tmp*"))
    for g in range(RANGES):
        t = (RF / "full" / f"range.{g}" / "context.stderr").read_text()
        calls = re.findall(r"text_at_calls=(\d+)", t)
        assert "SIDEBAND_TIME" in t and calls and all(int(x) == 0 for x in calls), (g, calls)
    ctx = (R / "logs" / "contexts.txt").read_text().splitlines()
    assert len(ctx) == RANGES and sum(1 for l in ctx if "ok=1" in l) == RANGES
    jc = (R / "logs" / "journal-checks.txt").read_text()
    for token in ("journal.format=xsa-range-fragment-v4", "journal.state=complete",
                  "journal.writer_mode=chi-only", "journal.tail_contract=xsa-range-tail-v2",
                  "journal.groups_count=512", "groups.ndjson.group_key_any=False",
                  "group_artifacts=0", "spool_bad=[]", "state_empty=True",
                  "range_scratch_empty=True", "contexts_text_at_calls_zero=512/512"):
        assert token in jc, token

    # W60 compact columns + W64/W68 prep evidence (errors.log / columns.txt)
    col_txt = (R / "logs" / "columns.txt").read_text()
    for token in (
        "columns/parse.u64\t12725338016\tmagic=XSCIDS01 m=3181334488 k=2062573925 width=4",
        "columns/typemeta\t18563165389\tmagic=XSCTYP01 k=2062573925 m=3181334488 n=100000000000 terminal_id=862800296 freq_width=4 stride_width=5",
        "columns/inverse\t12725338016\tmagic=XSCINV01 m=3181334488 width=4",
        "columns/vocab\t117967420633",
        "columns/histogram\t2048",
    ):
        assert token in col_txt, token
    err_lines = (R / "logs" / "errors.log").read_text(errors="replace").splitlines()
    parse = single(err_lines, "PFP_PARSE")
    assert parse["occurrences"] == "3181334488" and parse["words"] == "2062573925"
    assert parse["owned_offsets"] == str(ORDER_DESC) and parse["naming"] == "msd_radix"
    assert parse["workers"] == "32"
    ids = pref(err_lines, "PFP_ID_PARSE")
    assert len(ids) == 2
    assert ids[0]["symbols"] == "3181334488" and ids[0]["occurrences"] == "102360138"
    assert ids[0]["owned_offsets"] == "3074358816" and ids[0]["workers"] == "32"
    assert ids[1]["symbols"] == "102360138" and ids[1]["occurrences"] == "3302298"
    lt = single(err_lines, "PFP_LIFT_TIME")
    assert lt["workers"] == "32" and lt["waves"] == "3" and lt["total"] == "1348.138"
    lift = single(err_lines, "PFP_LIFT")
    assert lift["lower"] == "3181334488" and lift["upper"] == "102360138"
    assert lift["routed"] == "3074358816" and lift["ordered"] == "3074358816"
    assert lift["posting_bytes"] == "49189741056" and lift["lower_resident_bytes"] == "12725338016"
    assert lift["slab_pages"] == "6213544" and lift["slab_pages_needed"] == "6213544"
    assert lift["slab_complete"] == "1" and lift["slab_evictions"] == "0" and lift["slab_reloads"] == "0"
    shapes = pref(err_lines, "XSA_SHAPE site=lift")
    assert len(shapes) == 1 and shapes[0]["footprint"] == "25450675904"
    assert shapes[0]["sequential_footprint"] == "12932619888" and shapes[0]["choice"] == "resident"
    vb = single(err_lines, "PFP_VOCAB_BUCKETS")
    assert vb["k"] == "2062573925" and vb["bytes"] == "117967420633"
    assert vb["source_ranges"] == "6" and vb["target_ranges"] == "1"
    assert vb["fragments"] == "2062573925" and vb["workers"] == "32" and vb["groups"] == "6"

    # stage trace
    stages_lines = (R / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    asm_lines = (R / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    stages_txt = "\n".join(stages_lines)
    for p in ("PFP_ROUTE_REFINE_REFUSED", "PFP_ROUTE_DIRECTORY_REFUSED", "PFP_ROUTE_CONSTRUCTION_REFUSED",
              "PFP_ROUTE_LOOKAHEAD_REFUSED", "PFP_WIDE_LANE_REFUSED", "ONE_EXPANSION_GRID_FALLBACK",
              "ONE_EXPANSION_GRID_UNSUPPORTED", "PFP_ROUTE_PARALLEL_FALLBACK", "PFP_WIRES_RUN_FALLBACK",
              "PFP_WIRES_RUN_REFUSED", "PFP_LIFT_BUCKETS_REFUSED"):
        assert p not in stages_txt, p
    assert len(pref(stages_lines, "PFP_VIEW_SCRATCH")) == 1
    vs = single(stages_lines, "PFP_VIEW_SCRATCH")
    assert vs["scratch_bytes"] == "74363693677" and vs["stride_bytes"] == "0"
    assert vs["input_parse_bytes"] == "12725338016"
    view = single(stages_lines, "PFP_VIEW_PHASES")
    assert view["total_s"] == "198.949502"
    pcap = single(stages_lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert (pcap["workers"], pcap["requested_target"], pcap["target"], pcap["capacity_target"], pcap["action"]) == (
        "256", "100000000", str(CAP_TARGET), str(CAP_TARGET), "clamp")
    assert int(pcap["slots"]) == PRELIM_SLOTS and pcap["grant"] == "1073741824"
    pol = single(stages_lines, "PFP_WIDE_LANE_POLICY")
    assert pol["version"] == "1" and pol["mode"] == "one_thread_per_lane"
    assert pol["pool_lanes"] == "256" and pol["default_activation"] == "ACTIVE"
    cpol = single(stages_lines, "PFP_ROUTE_CONSTRUCTION_POLICY")
    assert cpol["wide_lane"] == "1" and cpol["team"] == "256" and cpol["wave_mode"] == "1"
    assert int(cpol["root_bands"]) == 1404 and cpol["max_children"] == "513"
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128"
    assert la["generations"] == "3" and la["bin_cap"] == "513"
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256" and par["pool"] == "256"
    assert par["fallback"] == "0"
    # W60/W65 Route: dictionary_typemeta root census + occupancy work reduction
    rad = single(stages_lines, "PFP_RADIX")
    assert rad["source"] == "dictionary_typemeta" and rad["dictionary"] == "2062573925"
    assert int(rad["ranges"]) == JOBS and int(rad["buckets"]) == 247681
    assert int(rad["max_depth_used"]) == 555
    assert int(rad["refined_offsets"]) == 173378553358 and int(rad["root_offsets"]) == ORDER_DESC
    assert int(rad["posting_extent"]) == 162447153728 and int(rad["posting_peak"]) == 162447153728
    assert rad["census_unit"] == "logical_key_bytes" and rad["target"] == str(CAP_TARGET)
    occ = single(stages_lines, "PFP_ROUTE_OCCUPANCY")
    assert occ["team"] == "256" and occ["root_encode_lanes"] == "89"
    assert occ["root_encode_enc_type"] == "512" and occ["refine_encode_direct"] == "0"
    assert int(occ["refine_decode_chunk_passes"]) == 2790
    assert int(occ["refine_decode_chunk_tasks"]) == 3211566
    assert int(occ["refine_encode_stage_batches"]) == 858
    assert int(occ["refine_encode_stage_out_peak"]) == 596354200
    assert float(occ["refine_decode_avg_cores"]) > 150.0
    assert float(occ["refine_witness_s"]) < 22.493536
    assert int(occ["refine_encode_batches"]) == 858 and int(occ["refine_encode_threads_min"]) == 34
    assert occ["refine_waves_singletons"] == "204"
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1" and len(pref(stages_lines, "RANGE_FRAG_ROUTE_BUILD")) == 1
    assert rb["wall_s"] == "2124.385308"
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert int(rph["final_bands"]) == JOBS and int(rph["max_depth"]) == 555
    assert rph["root_buckets"] == "36590"
    assert int(rph["refine_parents"]) == 2315 and int(rph["refine_steps"]) == 11566
    assert int(rph["refined_offsets"]) == 173378553358
    assert int(rph["root_offsets"]) == ORDER_DESC
    assert rph["posting_ram"] == "0"
    plan = single(stages_lines, "RANGE_FRAG_PLAN")
    assert (plan["n"], plan["m"], plan["jobs"], plan["ranges"], plan["requested"], plan["target"]) == (
        "100000000001", "3181334488", str(JOBS), str(RANGES), str(RANGES), "100000000")
    ps = single(stages_lines, "RANGE_FRAG_PLAN_PHASES")
    assert (ps["jobs"], ps["ranges"], ps["target"], ps["parallel_workers"]) == (
        str(JOBS), str(RANGES), "100000000", "256")
    pub = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=publish")
    fin = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=final")
    assert pub["magic"] == "XRPAGED1" and pub["team"] == "256" and pub["lexical_order"] == "1"
    assert int(pub["bands"]) == JOBS and int(fin["bands"]) == JOBS
    assert pub["digest"] == fin["digest"] == ROOT_DIGEST
    assert fin["plan_builds"] == "1" and fin["plan_jobs"] == str(JOBS)
    assert fin["plan_from_bands"] == "1" and fin["plan_resident_bytes"] == "0"
    assert fin["plan_adopts"] == "256"
    assert int(fin["pages"]) == 159 and int(fin["page_bytes"]) == 1314816
    cons = single(stages_lines, "PFP_ROUTE_CONSTRUCTION phase=final")
    assert cons["magic"] == "XRCONS01" and cons["mode"] == "wave" and cons["team"] == "256"
    assert (int(cons["bands_in"]), int(cons["bands_out"])) == (1404, JOBS)
    assert int(cons["frontier_reserved"]) == 6898 and int(cons["frontier_peak"]) == 737
    assert int(cons["wave_peak"]) == 737 and int(cons["cache_pages"]) == 6
    assert cons["window_credit_bytes"] == cons["credit_bytes"] == "7888896"
    assert cons["work_credit_bytes"] == cons["work_required_bytes"] == "48090720"
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp["mode"] == "immutable" and sp["source"] == "fit_only_bands"
    assert sp["jobs"] == str(JOBS) and sp["publishes"] == "1" and sp["resident_bytes"] == "0"
    assert sp["scans"] == "0" and sp["exact"] == "0" and int(sp["slots"]) == SLOTS
    pool = single(stages_lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256"
    assert int(pool["slot_cap"]) == SLOTS and int(pool["total_slot_capacity"]) == 256 * SLOTS
    assert int(pool["posting_extent"]) == 162447153728 and pool["posting_ram"] == "0"
    cap = single(stages_lines, "RANGE_NATIVE_CAPACITY")
    assert int(cap["slots"]) == SLOTS and cap["workers"] == "256"
    assert len(pref(stages_lines, "RANGE_NATIVE_LANE_BUDGET")) == 257
    floors = pref(stages_lines, "PFP_ROWS_FLOOR phase=route")
    emits = pref(stages_lines, "PFP_ROWS_FLOOR phase=emit")
    assert len(floors) == 283 and len(emits) == 257
    assert all(f["construction_window"] == "7888896" and f["construction_working"] == "48090720"
               for f in floors if "construction_window" in f)

    # W62 single-order job pipeline: order once, Run order zero, one expansion
    jp = single(stages_lines, "RANGE_FRAG_JOB_PIPELINE")
    for k, v in {"jobs": str(JOBS), "ranges": str(RANGES), "order_calls": str(JOBS),
                 "order_desc": str(ORDER_DESC), "expand_rows": "100000000000",
                 "rows": "100000000000", "tiles": "51843401",
                 "pool_cap": str(256 * SLOTS), "peak_retained_slots": "5641290735",
                 "boundary_probes": "511", "boundary_desc": "5050134714",
                 "phase_jobs": str(JOBS), "phase_m11": str(M11_SEED)}.items():
        assert jp[k] == v, ("job_pipeline", k, jp[k], v)
    jb = single(stages_lines, "RANGE_FRAG_JOB_BOUNDARY")
    assert (jb["ranges"], jb["probes"], jb["descriptors"]) == (str(RANGES), "511", "5050134714")
    ov = single(stages_lines, "RANGE_FRAG_OVERLAP")
    assert (ov["ranges"], ov["lanes"], ov["scans"], ov["emits"], ov["rows"]) == (
        str(RANGES), "256", str(RANGES), str(RANGES), "100000000000")
    assert ov["order_calls"] == "0" and ov["order_desc"] == "0" and ov["order_s"] == "0.000000"
    assert ov["expand_rows"] == "100000000000"
    assert ov["order_pass_calls"] == str(JOBS) and ov["order_pass_desc"] == str(ORDER_DESC)
    assert ov["job_pipeline"] == "1"
    ovp = single(stages_lines, "RANGE_FRAG_OVERLAP_PHASES")
    assert ovp["schedule"] == "lpt" and ovp["stream_wall_s"] == "5634.587430"
    assert ovp["overlap_s"] == "5319.689441" and ovp["emit_before_all_scans"] == "499"
    assert ovp["lane_occupancy"] == "0.711035" and ovp["ready_credit"] == "256"
    assert ovp["scan_window"] == "256" and ovp["job_pipeline"] == "1"
    assert (ovp["order_workers"], ovp["expand_threads"], ovp["active_range_cap"]) == ("256", "128", "16")
    assert ovp["pool_cap"] == str(256 * SLOTS) and ovp["peak_retained_slots"] == "5641290735"
    assert ovp["pending_peak"] == "39" and ovp["ready_queue_peak"] == "23" and ovp["credit_hits"] == "0"
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(RANGES) and int(wires["runs"]) == CLOSED_RUNS
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert wires["order_calls"] == str(JOBS) and wires["order_desc"] == str(ORDER_DESC)
    assert wires["fresh"] == "426" and wires["open"] == "85"
    wph = single(stages_lines, "RANGE_FRAG_WIRES_PHASES")
    assert wph["lanes"] == "256" and wph["ranges"] == str(RANGES)
    assert wph["wires_s"] == wires["wires_s"] and wph["oversize_scan_s"] == "5634.587430"
    run = single(stages_lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == str(RANGES) and run["lanes"] == "256" and run["rows"] == "100000000000"
    assert run["expand_rows"] == "100000000000" and run["order_calls"] == "0" and run["order_desc"] == "0"
    assert run["order_s"] == "0.000000" and run["wall_s"] == "5634.587430"
    assert int(wires["expand_rows"]) + int(run["expand_rows"]) == 100000000000
    scans = pref(stages_lines, "RANGE_FRAG_SCAN")
    assert len(scans) == RANGES
    assert all(s["retained"] == "0" and s["overlap"] == "1" and s["job_pipeline"] == "1" for s in scans)
    loads = [int(s["load"]) for s in scans]
    assert sum(loads) == ORDER_DESC and min(loads) == 133531720 and max(loads) == 186400877
    assert all(x > SLOTS for x in loads)
    ranges_rows = pref(stages_lines, "RANGE_FRAG_RANGE")
    assert len(ranges_rows) == RANGES
    assert all(r.get("overlap") == "1" and r.get("job_pipeline") == "1" for r in ranges_rows)
    retain = single(stages_lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(RANGES)
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0"
    assert retain["replay_order_calls"] == "0"
    assert int(retain["slot_cap"]) == SLOTS and int(retain["total_slot_capacity"]) == 256 * SLOTS
    session = single(stages_lines, "RANGE_FRAG_SESSION_PHASES")
    assert session["plan_s"] == "44.806377" and session["wires_s"] == "5752.096042"
    assert session["run_s"] == "0.000033" and session["session_wall_s"] == "7924.914041"
    helper_self = single(stages_lines, "RANGE_NATIVE_SELF")
    assert helper_self["wall_s"] == "7958.226976" and helper_self["maxrss_kib"] == "450737616"

    # one-expansion grid / Wires / compressed chunks
    grid = single(stages_lines, "ONE_EXPANSION_GRID")
    for k, v in {"enabled": "1", "ranges": str(RANGES), "checked": str(RANGES), "fallback": "0",
                 "primary_wires": str(RANGES), "rows": "100000000001", "ownership": "1",
                 "position_reads": "0", "cache_verify_mismatches": "0",
                 "closed_runs": str(CLOSED_RUNS), "m11_samples_seed": str(M11_SEED),
                 "local_runs": str(LOCAL_RUNS), "after_head": str(ORDER_DESC)}.items():
        assert grid[k] == v, ("grid", k, grid[k], v)
    assert (CLOSED_RUNS - 1) // 64 + 1 == M11_SEED
    gcert = single(stages_lines, "ONE_EXPANSION_GRID_CERT")
    assert int(gcert["ops"]) == GRID_CERT_OPS and gcert["bytes"] == str(GRID_CERT_BYTES)
    assert gcert["after_head"] == "2062573925"
    wrc = single(stages_lines, "PFP_WIRES_RUN_CERT")
    assert wrc["parallel"] == "1" and wrc["threads"] == "256"
    assert int(wrc["ops"]) == GRID_CERT_OPS and wrc["bytes"] == str(GRID_CERT_BYTES)
    wp = single(stages_lines, "PFP_WIRES_RUN_POLICY")
    assert wp["version"] == "1" and wp["schedule"] == "lpt" and wp["lanes"] == "256"
    assert wp["ranges"] == str(RANGES) and wp["stream"] == "1" and wp["bounded_queue"] == "1"
    assert wp["default_activation"] == "ACTIVE" and wp["ready_credit"] == "256"
    writers = pref(stages_lines, "ONE_EXPANSION_WRITER")
    merges = pref(stages_lines, "ONE_EXPANSION_CHUNK_MERGE")
    assert len(writers) == RANGES and len(merges) == RANGES
    assert all(w["state_ok"] == "1" and w["carry_ok"] == "1" for w in writers)
    totals = {k: sum(int(w[k]) for w in writers) for k in ("events", "ordinary", "deferred", "finish", "total")}
    assert totals == {"events": CLOSED_RUNS, "ordinary": 24185279296, "deferred": 59905,
                      "finish": 3, "total": CHUNK_TOTAL}, totals
    assert all(int(m["raw"]) == int(m["unique"]) and int(m["chi_bytes"]) > 0 for m in merges)
    assert sum(int(m["raw"]) for m in merges) == CHUNK_TOTAL
    assert sum(int(m["chi_bytes"]) for m in merges) == CHUNK_BYTES
    c_raw = c_uniq = c_chunks = c_bytes = 0
    for g in range(RANGES):
        raw, uniq, ch = chunk_header(RF / "full" / f"range.{g}" / "chi")
        c_raw += raw; c_uniq += uniq; c_chunks += ch
        c_bytes += (RF / "full" / f"range.{g}" / "chi").stat().st_size
    assert (c_raw, c_uniq, c_chunks, c_bytes) == (CHUNK_TOTAL, CHUNK_TOTAL, CHUNK_CHUNKS, CHUNK_BYTES)
    assert chunk_header(RF / "full" / "range.0" / "chi") == (47243987, 47243987, 721)

    # W63 fragment v2 + bounded fan-in + fold
    f2 = (R / "logs" / "fragment-v2.txt").read_text().strip()
    assert f2 == ("fragments=512 version2=512 fragment_bytes=62638716341 block_count=30646602 "
                  "m11_count=490337464 m12_count=30646092 m13_count=862898581"), f2
    assert W57_FRAG_BYTES - FRAG_BYTES_V2 == 490337464 * 8 + 30646092 * 8 - 512 * 8
    # read the actual 512 headers as independent proof
    fbytes = 0
    for g in range(RANGES):
        p = RF / "fragments" / f"frag.{g}"
        fbytes += p.stat().st_size
        h = open(p, "rb").read(240)
        assert h[:8] == b"XSBFRG01"
        (ver,) = struct.unpack_from("<Q", h, 8)
        assert ver == 2, (g, ver)
    assert fbytes == FRAG_BYTES_V2
    cm = single(asm_lines, "XSA_CHI_CHUNK_MERGE")
    assert (cm["fragments"], cm["chunks"], cm["ranges"], cm["windows"], cm["max_active"]) == (
        "512", str(CHUNK_CHUNKS), "64", "32768", "512")
    assert cm["cursor_buffer_credit_bytes"] == "251658240" and cm["budget_bytes"] == "1006632960"
    assert (cm["reader_files"], cm["reader_fds"], cm["fd_cache_max"]) == ("512", "64", "64")
    assert (cm["fanin_limit"], cm["max_tree_fanin"], cm["max_tree_depth"]) == ("64", "64", "2")
    fold_txt = (R / "logs" / "fold.stderr").read_text()
    assert "BALANCED_FOLD shards=512 merges=511 rows=100000000001" in fold_txt
    assert "workers_cap=16" in fold_txt
    assert "RANGE_FOLD tails=512" in fold_txt and "bytes=2305821176 contract=xsa-range-tail-v2" in fold_txt
    asm_txt = "\n".join(asm_lines)
    for token in (
        "XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=24185339204 fragment_unique_sum=24185339204 chunks=369287 chunk_bytes=38403890676",
        "XSA_CHI_UNION_SORTED fragments=512 ranges=64 raw=24185339204 distinct=24185339204 duplicates=0 min_range=372504954 max_range=381246208 external=1",
        "BOUNDARY_FULL_M5 fragments=512 raw=24185339204 chi=24185339204 overlaps=0 bytes=12194502226 union=external_sorted",
        "SXI2_PASS bytes=69146841904 lite=1 members=10",
        "RANGE_FRAG_ASSEMBLE_PHASES assemble_s=1394.405874 ranges=512 bytes=69146841904",
        "m11=490337464 m12=30646092 m13=862898581",
    ):
        assert token in asm_txt, token

    # chunk selfcheck and matched canonical verify/convert + external SHA parity
    selfcheck = (R / "logs" / "verify" / "chunk-selfcheck.txt").read_text()
    assert "CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204 chunks=369287 bytes=38403890676" in selfcheck
    assert (R / "logs" / "verify" / "chunk-selfcheck.rc").read_text().strip() == "0"
    assert "Exit status: 0" in (R / "logs" / "verify" / "chunk-selfcheck.time.txt").read_text()
    assert (R / "logs" / "verify" / "chunk-verify-matched.rc").read_text().strip() == "0"
    assert (R / "logs" / "verify" / "chunk-convert-matched.rc").read_text().strip() == "0"
    vlines = (R / "logs" / "verify" / "chunk-verify-matched.txt").read_text().splitlines()
    clines = (R / "logs" / "verify" / "chunk-convert-matched.txt").read_text().splitlines()
    assert len(vlines) == MATCHED and all("exact=1" in l for l in vlines)
    assert len(clines) == MATCHED and all("BYTE_IDENTICAL" in l and "exact=1" in l for l in clines)
    assert (R / "logs" / "verify" / "chi-file-sha256-check.txt").read_text().strip() == "files=512 unique=512 mismatches=0 bad=[]"
    w47cmp = (R / "logs" / "verify" / "matched-w47-byte-identical.txt").read_text().splitlines()
    assert len(w47cmp) == 512
    assert all(l.endswith("byte_identical_w47=1 byte_identical_w57=1") for l in w47cmp)

    metrics = json.loads((R / "metrics" / "metrics.json").read_text())
    assert metrics["rc"] == 0 and metrics["cmp_rc"] == 0
    assert metrics["wall_epoch_s"] == 13517 and metrics["wall_gnu_s"] == 13516
    assert metrics["prep_wall_s"] > 0 and metrics["range_fragment_portion_wall_s"] > 0
    print("W69_DEFAULT_FULL_100G_GATE_PASS "
          "identity=git5ee3889a+dirtyfalse+bundle8e44d461+binfa37521c "
          "command=ordinary_default_no_private_env_flags "
          f"pin={PIN[:16]} size={SIZE} rc=0 cmp_rc=0 "
          "geometry=groups512/workers256/lanes256 slots22104849 target16579293 "
          "wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 "
          f"route_builds=1 jobs={JOBS} bands_in=1404 frontier_reserved=6898 frontier_peak=737 "
          f"route_wall_s={metrics['route_build']['wall_s']:.3f} "
          "w60=compact+dictionary_typemeta w68_lift_slab=complete1/evictions0/reloads0 "
          "w64_prep_workers=32 "
          "w65_route=decode_chunk_passes2790/tasks3211566/stage_batches858/direct0/witness10.93s "
          "w62_order=once10171/run0/rows100000000000 job_pipeline=1 "
          "one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1 "
          "w63_fragment=v2_512/512 fanin=64/fd_cache64/depth2 fold_workers_cap16 "
          "chunks=369287/38403890676 raw=24185339204 "
          "contexts=512/512_text_at_calls0 journal=v4/chi-only/tail-v2/512_groups "
          f"chunk_selfcheck=512/512 matched_verify={MATCHED}/{MATCHED} matched_convert={MATCHED}/{MATCHED} "
          f"wall_full_s={metrics['wall_epoch_s']} prep_s={metrics['prep_wall_s']:.3f} "
          f"range_fragment_s={metrics['range_fragment_portion_wall_s']:.3f} "
          f"wires_run_s={metrics['session_phases']['wires_s']:.3f} "
          f"vs_w57={metrics['comparison']['full_vs_w57']:.4f}x "
          f"vs_one_day={metrics['comparison']['full_vs_one_day_6606']:.4f}x "
          f"maxrss_kib={metrics['maxrss_kib']} pss_peak_kib={metrics['pss_peak_kib']} "
          f"load_peak={metrics['load']['peak']:.2f}")


if __name__ == "__main__":
    main()
