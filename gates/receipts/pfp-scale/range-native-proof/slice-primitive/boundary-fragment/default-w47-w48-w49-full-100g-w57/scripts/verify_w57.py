#!/usr/bin/env python3
"""W57: fresh ordinary-default full 100 GB exact gate on main 0158eb7a.

Verifies the W57 receipt + arm logs for the unconditional default `xsa build`
path with no private flags/env, no --pfp and no internal --range-native flags:
  * identity (git=0158eb7a dirty=false, bundle, source sha), guard PASS
  * ordinary command shape and absence of private env/flags
  * rc=0, exact pin/size, external cmp_rc=0, plan/trailer identity
  * default geometry 512/256/256, pool=team, lookahead L=128/G=3/bin=513
  * PFP_WIDE_LANE_POLICY default ACTIVE, adaptive construction frontier/page/work
  * paged directory/construction + shared immutable plan, one Route build
  * one-expansion primary grid 512/512 fallback=0 position_reads=0, one expansion
  * W48 staging active (refine_encode_batches>0, refine_encode_direct=0)
  * W49 overlap policy stream=1/ACTIVE, retained=0/nonretained=512, overlap phases
  * compressed chi chunks, journal v4/chi-only/tail-v2/512 groups, 512/512 contexts
  * no spool/temp/state/group leftovers, chunk selfcheck + matched verify/convert
"""
import argparse, json, re, struct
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
    ap.add_argument("--arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w57/100g-default"))
    ap.add_argument("--receipt", type=Path)
    a = ap.parse_args()
    W = a.arm
    R = a.receipt if a.receipt else Path(__file__).resolve().parents[1]
    D = W / "scratch" / ".xsa-pfp-9664dd677c7f5b31"
    RF = D / "range-fragment-work" / "range-fragment"
    L = W / "logs"

    # identity / guard / build
    ident = json.loads((R / "identity" / "version.json").read_text())
    assert ident["git"]["sha"] == "0158eb7a1f3d1d547115ab2e1cb2a86f50bc2665"
    assert ident["git"]["dirty"] is False
    assert ident["bundle"] == "9103741135f08fe56ede7fc77d8992c314e434678fc96a2bee3615dd44580098"
    assert ident["source_sha256"] == "c300cecf08fe31c29bea3314ad46424632d70209cba79411164458decdb7d3b0"
    assert (R / "identity" / "xsa.sha256").read_text().split()[0] == "8665ff57bb37979ca7cbfb29bef74954b87206674275f035afb313b0e6707378"
    assert "files_checked 49" in (R / "identity" / "bundle-verify-default.txt").read_text()
    assert "manifest_matches_expected True" in (R / "identity" / "bundle-verify-default.txt").read_text()
    assert (R / "logs" / "default-fast-stack-guard.log").read_text().startswith("DEFAULT_FAST_STACK_GUARD_PASS")
    assert "Exit status: 0" in (R / "identity" / "build-default.time.txt").read_text()

    # ordinary command shape, no private flags/env
    cmd = (R / "logs" / "command.sh").read_text()
    for off in ("XSA_BUILD_", "PFP_", "ONE_EXPANSION_", "--pfp", "--range-native", "--expected-sha", "--expected-size"):
        assert off not in cmd, off
    for need in (
        "env -i PATH=/usr/bin:/bin HOME=/home/erikg",
        "taskset -c 0-255",
        "/tmp/w57-target-default/release/xsa build",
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
    expected_entries = []
    for l in (RF / "groups.ndjson").read_text().splitlines():
        e = json.loads(l); expected_entries.append(e)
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

    # stage trace
    stages_lines = (RF / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    asm_lines = (RF / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    stages_txt = "\n".join(stages_lines)
    for p in ("PFP_ROUTE_REFINE_REFUSED", "PFP_ROUTE_DIRECTORY_REFUSED", "PFP_ROUTE_CONSTRUCTION_REFUSED",
              "PFP_ROUTE_LOOKAHEAD_REFUSED", "PFP_WIDE_LANE_REFUSED", "ONE_EXPANSION_GRID_FALLBACK",
              "ONE_EXPANSION_GRID_UNSUPPORTED", "PFP_ROUTE_PARALLEL_FALLBACK", "PFP_WIRES_RUN_FALLBACK",
              "PFP_WIRES_RUN_REFUSED"):
        assert p not in stages_txt, p
    assert len(pref(stages_lines, "PFP_VIEW_SCRATCH")) == 1
    assert single(stages_lines, "PFP_VIEW_SCRATCH")["scratch_bytes"] == "74363693677"
    view = single(stages_lines, "PFP_VIEW_PHASES")
    assert view["total_s"] == "198.971338"
    pcap = single(stages_lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert (pcap["workers"], pcap["requested_target"], pcap["target"], pcap["capacity_target"], pcap["action"]) == (
        "256", "100000000", str(CAP_TARGET), str(CAP_TARGET), "clamp")
    assert int(pcap["slots"]) == PRELIM_SLOTS and pcap["grant"] == "1073741824"
    pol = single(stages_lines, "PFP_WIDE_LANE_POLICY")
    assert pol["version"] == "1" and pol["mode"] == "one_thread_per_lane"
    assert pol["pool_lanes"] == "256" and pol["default_activation"] == "ACTIVE"
    assert pol["construction_credit"] == "adaptive_root_team"
    assert pol["parallel_route_pool"] == "team_unless_explicit_cap"
    cpol = single(stages_lines, "PFP_ROUTE_CONSTRUCTION_POLICY")
    assert cpol["wide_lane"] == "1" and cpol["team"] == "256" and cpol["wave_mode"] == "1"
    assert int(cpol["root_bands"]) == 1404 and cpol["max_children"] == "513"
    assert cpol["frontier_source"] == "adaptive" and int(cpol["frontier_frames"]) == 6898
    assert cpol["page_source"] == "adaptive" and int(cpol["cache_pages"]) == 6
    assert cpol["page_bytes"] == "1314816" and cpol["window_credit_bytes"] == "7888896"
    assert cpol["work_required_bytes"] == "48090720" and cpol["page_credit_cap_bytes"] == "8388608"
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128"
    assert la["generations"] == "3" and la["bin_cap"] == "513"
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256" and par["pool"] == "256"
    assert par["fallback"] == "0"
    occ = single(stages_lines, "PFP_ROUTE_OCCUPANCY")
    assert occ["team"] == "256" and int(occ["refine_encode_batches"]) > 0
    assert occ["refine_encode_direct"] == "0"
    assert occ["refine_decode_avg_cores"] != "0.00"
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1", rb
    assert len(pref(stages_lines, "RANGE_FRAG_ROUTE_BUILD")) == 1
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert int(rph["final_bands"]) == JOBS and int(rph["max_depth"]) == 555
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
    lanes = pref(stages_lines, "RANGE_NATIVE_LANE_BUDGET")
    assert len(lanes) == 257
    assert all(l["wide_lane"] == "1" and l["wide_lane_threads"] == "1" and l["wide_lane_pool"] == "256"
               and l["shared_once_bytes"] == "13215288" and l["shared_lane_bytes"] == "51623"
               and l["total_bytes"] == "1073741819" for l in lanes)
    floors = pref(stages_lines, "PFP_ROWS_FLOOR phase=route")
    emits = pref(stages_lines, "PFP_ROWS_FLOOR phase=emit")
    assert len(floors) == 283 and len(emits) == 257
    bounded = [f for f in floors if "construction_window" in f]
    assert len(bounded) == 282 and all(
        f["construction_window"] == "7888896" and f["construction_working"] == "48090720" for f in bounded)
    assert max(int(f["anonymous_bytes"]) for f in floors) == 57164656
    assert max(int(f["anonymous_bytes"]) for f in emits) == 9038671

    # one-expansion grid / Wires / Run / W49 overlap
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
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(RANGES) and int(wires["runs"]) == CLOSED_RUNS
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert wires["order_calls"] == str(JOBS) and wires["order_desc"] == str(ORDER_DESC)
    assert wires["fresh"] == "426" and wires["open"] == "85"
    wph = single(stages_lines, "RANGE_FRAG_WIRES_PHASES")
    assert wph["lanes"] == "256" and wph["ranges"] == str(RANGES)
    assert wph["wires_s"] == wires["wires_s"] and wph["oversize_scan_s"] == "7536.243485"
    scans = pref(stages_lines, "RANGE_FRAG_SCAN")
    assert len(scans) == RANGES
    assert all(s["retained"] == "0" and s["overlap"] == "1" for s in scans)
    loads = [int(s["load"]) for s in scans]
    assert sum(loads) == ORDER_DESC and min(loads) == 133531720 and max(loads) == 186400877
    assert all(x > SLOTS for x in loads)
    retain = single(stages_lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(RANGES)
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0"
    assert int(retain["slot_cap"]) == SLOTS and int(retain["total_slot_capacity"]) == 256 * SLOTS
    ov = single(stages_lines, "RANGE_FRAG_OVERLAP")
    assert ov["ranges"] == str(RANGES) and ov["lanes"] == "256"
    assert ov["scans"] == str(RANGES) and ov["emits"] == str(RANGES)
    assert ov["rows"] == "100000000000" and ov["expand_rows"] == "100000000000"
    assert ov["order_desc"] == str(ORDER_DESC)
    ovp = single(stages_lines, "RANGE_FRAG_OVERLAP_PHASES")
    assert ovp["schedule"] == "lpt" and ovp["stream_wall_s"] == "7536.243485"
    assert ovp["overlap_s"] == "4054.419965" and ovp["emit_before_all_scans"] == "475"
    assert ovp["lane_occupancy"] == "0.873853" and ovp["ready_credit"] == "256"
    run = single(stages_lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == str(RANGES) and run["lanes"] == "256" and run["rows"] == "100000000000"
    assert run["expand_rows"] == "100000000000" and int(run["order_calls"]) == JOBS
    assert run["order_desc"] == str(ORDER_DESC) and run["wall_s"] == "7536.243485"
    assert int(wires["expand_rows"]) + int(run["expand_rows"]) == 100000000000
    assert len(pref(stages_lines, "RANGE_FRAG_RANGE")) == RANGES
    assert all(r.get("overlap") == "1" for r in pref(stages_lines, "RANGE_FRAG_RANGE"))
    session = single(stages_lines, "RANGE_FRAG_SESSION_PHASES")
    assert session["session_wall_s"] == "10423.538825"

    # compressed chi chunks / writers / merges / reconciliation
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
    asm_txt = "\n".join(asm_lines)
    for token in ("XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=24185339204 fragment_unique_sum=24185339204 chunks=369287 chunk_bytes=38403890676",
                  "XSA_CHI_CHUNK_MERGE fragments=512 chunks=369287 ranges=64 windows=32768 max_active=512",
                  "XSA_CHI_UNION_SORTED fragments=512 ranges=64 raw=24185339204 distinct=24185339204 duplicates=0",
                  "BOUNDARY_FULL_M5 fragments=512 raw=24185339204 chi=24185339204 overlaps=0",
                  "SXI2_PASS bytes=69146841904 lite=1 members=10",
                  "RANGE_FRAG_ASSEMBLE_PHASES assemble_s=853.308301 ranges=512 bytes=69146841904"):
        assert token in asm_txt, token
    assert "RANGE_FOLD tails=512" in (RF / "logs" / "fold.stderr").read_text()
    assert "bytes=2305821176 contract=xsa-range-tail-v2" in (RF / "logs" / "fold.stderr").read_text()

    # chunk selfcheck and matched canonical verify/convert
    selfcheck = (R / "logs" / "verify" / "chunk-selfcheck.txt").read_text()
    assert "CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204 chunks=369287 bytes=38403890676" in selfcheck
    assert (R / "logs" / "verify" / "chunk-selfcheck.rc").read_text().strip() == "0"
    assert (R / "logs" / "verify" / "chunk-verify-matched.rc").read_text().strip() == "0"
    assert (R / "logs" / "verify" / "chunk-convert-matched.rc").read_text().strip() == "0"
    vlines = (R / "logs" / "verify" / "chunk-verify-matched.txt").read_text().splitlines()
    clines = (R / "logs" / "verify" / "chunk-convert-matched.txt").read_text().splitlines()
    assert len(vlines) == MATCHED and all("exact=1" in l for l in vlines)
    assert len(clines) == MATCHED and all("BYTE_IDENTICAL" in l for l in clines)
    assert all("exact=1" in l for l in clines)
    assert (R / "logs" / "verify" / "chi-file-sha256-check.txt").read_text().strip().endswith("mismatches=0 bad=[]")
    w47cmp = (R / "logs" / "verify" / "matched-w47-byte-identical.txt").read_text().splitlines()
    assert len(w47cmp) == 512 and all(l.endswith("byte_identical_w47=1") for l in w47cmp)

    metrics = json.loads((R / "metrics" / "metrics.json").read_text())
    assert metrics["rc"] == 0 and metrics["cmp_rc"] == 0
    assert metrics["wall_epoch_s"] > 0 and metrics["prep_wall_s"] > 0
    print("W57_DEFAULT_FULL_100G_GATE_PASS "
          "identity=git0158eb7a+dirtyfalse+bundle91037411+bin8665ff57 "
          "command=ordinary_default_no_private_env_flags "
          f"pin={PIN[:16]} size={SIZE} rc=0 cmp_rc=0 "
          "geometry=groups512/workers256/lanes256 slots22104849 target16579293 "
          "wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 "
          f"route_builds=1 jobs={JOBS} bands_in=1404 frontier_reserved=6898 frontier_peak=737 "
          "one_expansion=checked512/primary_wires512/fallback0/position_reads0 "
          "row_expansions=1 w48_staging=batches595/direct0 "
          "w49_overlap=stream1/ACTIVE/retained0/nonretained512/overlap_s4054.419965 "
          "chunks=369287/38403890676 raw=24185339204 "
          "contexts=512/512_text_at_calls0 journal=v4/chi-only/tail-v2/512_groups "
          f"chunk_selfcheck=512/512 matched_verify={MATCHED}/{MATCHED} matched_convert={MATCHED}/{MATCHED} "
          f"wall_full_s={metrics['wall_epoch_s']} prep_s={metrics['prep_wall_s']:.3f} "
          f"range_fragment_s={metrics['range_fragment_portion_wall_s']:.3f} "
          f"range_fragment_vs_w47={metrics['comparison']['range_fragment_portion_vs_w47']:.4f}x "
          f"full_vs_one_day={metrics['comparison']['full_pipeline_vs_one_day_6606']:.4f}x "
          f"maxrss_kib={metrics['maxrss_kib']} pss_peak_kib={metrics['pss_peak_kib']} "
          f"load_peak={metrics['load']['peak']:.2f}")


if __name__ == "__main__":
    main()
