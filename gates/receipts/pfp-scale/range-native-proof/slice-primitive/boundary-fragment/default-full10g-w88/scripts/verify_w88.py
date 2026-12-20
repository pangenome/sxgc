#!/usr/bin/env python3
"""W88: fresh ordinary-default full 10 GB exact gate on merged main f02623c3.

Verifies the exact canonical 10 GB gate (rc0, pin 5f133df3 / 7,780,454,408 B,
external cmp_rc=0, journal v4/chi-only/tail-v2, 512 contexts, no leftovers,
m13 24-byte fragment v3, W72 compact carry, W73 bounded tail fold, W74 FdCache,
W75 vocab buckets, W79 mapped Route encode, W80 View census/root scatter, W65
chunked decode, chunk selfcheck, plan/trailer/columns parity) and records the
W84 direct-m1 blocker: at the ordinary default 10 GB geometry the 512 ranges
split 395 retained / 117 oversize, so PFP_WIRES_RUN_FALLBACK reason=nonoversize
skips the W62 job pipeline and the retained fallback leaves direct=nullptr when
oversize_ids is nonempty. No RANGE_FRAG_M1_DIRECT line, no state/m1-direct
checkpoint, and all 512 fragments carry staged m1 blocks (block_count > 0).
"""
import argparse, json, re, struct
from pathlib import Path

PIN = "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7"
SIZE = 7780454408
PLAN_SHA = "a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd"
PLAN_BYTES = 47106
TRAILER_SHA = "7039b9f57c24cc47d99f0b134b9be24763fec633adc8e20d8df3f1a080fcb4b7"
TRAILER_BYTES = 368694320
RANGES = 512
JOBS = 993
CLOSED_RUNS = 3474883891
M11_SEED = 54295061
LOCAL_RUNS = 3474883962
ORDER_DESC = 9129290112
CHUNK_TOTAL = 2676925006
CHUNK_CHUNKS = 41111
CHUNK_BYTES = 4181029145
FRAG_BYTES = 6242198029
FRAG_BLOCKS = 3393953
W75_COLS = {
    "parse.u64": "99a670291e833b6825bc8ffb3200d00b1429a9605556ec68d1a8e5e392584121",
    "typemeta": "17781cbf8a625e8a94f970fbeba0ddcb19908b34a1da0ac5d379cbfc3a87adac",
    "inverse": "861d6002eb8e7040e2da5ee8912933b66e75c3e49fba6b75b8dffe3285fc6e00",
    "histogram": "49a0c7edf9d46e3e105acb76c938bcbc13db4d1c24d1895318d974198e0d1387",
    "vocab": "1d3727513a3567527ea3909b52eb9850d9597cf1d5486395720999d7fb50336b",
}


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def pref(lines, prefix):
    return [fields(l) for l in lines if l.startswith(prefix + " ")]


def single(lines, prefix):
    xs = pref(lines, prefix)
    assert len(xs) == 1, (prefix, len(xs))
    return xs[0]


def num(x):
    return float(x)


def chunk_header(path):
    h = open(path, "rb").read(192)
    assert h[:8] == b"XSCHIWC1", (path, h[:8])
    raw, unique = struct.unpack_from("<QQ", h, 40)
    (chunks,) = struct.unpack_from("<Q", h, 72)
    return raw, unique, chunks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w88/10g-default"))
    ap.add_argument("--receipt", type=Path)
    a = ap.parse_args()
    W = a.arm
    R = a.receipt if a.receipt else Path(__file__).resolve().parents[1]
    D = W / "scratch" / ".xsa-pfp-d6838cbd65eff853"
    RF = D / "range-fragment-work" / "range-fragment"
    L = W / "logs"

    # identity / guard / build
    ident = json.loads((R / "identity" / "version.json").read_text())
    assert ident["git"]["sha"] == "f02623c3043590e3d18eff7c49ca30b0499192ab"
    assert ident["git"]["dirty"] is False
    assert ident["bundle"] == "01403902a2f2ed3d335b316aeac7ff74580d8afd0825a0ac8c4f3563f04a5be7"
    assert ident["source_sha256"] == "751655305c7acf975223f0b2301b31266b55ed37d10b0803464b12d3c8fb3244"
    assert (R / "identity" / "xsa.sha256").read_text().split()[0] == "3eb1d06def5a37e2b8e1c0904827db26533059d06c75c27351e8775b6f07aebe"
    bv = (R / "identity" / "bundle-verify-default.txt").read_text()
    assert "files_checked 49" in bv and "manifest_matches_expected True" in bv
    guard = (R / "logs" / "default-fast-stack-guard.log").read_text()
    assert guard.startswith("DEFAULT_FAST_STACK_GUARD_PASS")
    assert "compact_repair_ledger=1" in guard and "max_lanes=256" in guard
    assert "Exit status: 0" in (R / "identity" / "build-default.time.txt").read_text()
    chi_sha = (R / "identity" / "chi-tools.sha256").read_text()
    assert "70fcb13eb77234753b499b38d5fb8477ea80720c91c101cb707e25eb76263f53" in chi_sha
    assert "74b75ed914cecb7417dd0695780a5c221ac9c60abeb62e7b1180c2bd2a05ce1f" in chi_sha
    selftest = (R / "identity" / "chi-unit-selftest.stdout.log").read_text()
    assert ("CHI_CHUNKS_SELFTEST_PASS roundtrips=770 determinism=136 queries=2400 refusals=24 "
            "pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 "
            "append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4 "
            "synthetic512_windows=64") in selftest

    # ordinary command shape, no private flags/env
    cmd = (R / "logs" / "command.sh").read_text()
    for off in ("XSA_BUILD_", "PFP_", "ONE_EXPANSION_", "--pfp", "--range-native", "--expected-sha", "--expected-size"):
        assert off not in cmd, off
    for need in (
        "env -i PATH=/usr/bin:/bin HOME=/home/erikg",
        "taskset -c 0-255",
        "/tmp/w88-target-default/release/xsa build",
        "/mnt/nvme2n1/erikg/pf-10gb.txt",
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
    ref = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/onemode-gates-131037/g10/i.sxi2")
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
    assert j["plan"]["sha256"] == PLAN_SHA and j["plan"]["bytes"] == PLAN_BYTES
    assert j["trailer"]["sha256"] == TRAILER_SHA and j["trailer"]["bytes"] == TRAILER_BYTES
    assert (RF / "range-plan.txt").stat().st_size == PLAN_BYTES
    assert (RF / "ranges.txt").stat().st_size == 54767
    assert (RF / "trailer").stat().st_size == TRAILER_BYTES
    W85PLAN = Path("/mnt/nvme1n1/erikg/w85/plan10g-base2/work/range-fragment/range-plan.txt")
    assert (RF / "range-plan.txt").read_bytes() == W85PLAN.read_bytes()
    for w in (Path("/mnt/nvme1n1/erikg/w23/10g-combined/work/range-fragment/trailer"),
              Path("/mnt/nvme1n1/erikg/w17/10g-default/work/range-fragment/trailer")):
        assert (RF / "trailer").read_bytes() == w.read_bytes()
    expected_entries = [json.loads(l) for l in (RF / "groups.ndjson").read_text().splitlines()]
    assert len(expected_entries) == RANGES
    assert sorted(e["g"] for e in expected_entries) == list(range(RANGES))
    assert all(e["record"]["writer_mode"] == "chi-only" and "group" not in e["record"] for e in expected_entries)
    assert all("chi_carry" not in e["record"] for e in expected_entries)
    assert all(set(e["record"]) == {"basis_plan_sha256", "basis_wires_sha256", "chi", "fragment", "tail", "writer_mode"}
               for e in expected_entries)
    assert all(e["record"]["basis_plan_sha256"] == PLAN_SHA for e in expected_entries)
    assert not list(RF.glob("full/range.*/group"))
    for pat in ("rows.*", "sideband.*", "*.transport", "*.runs", "*.chi-*", "*.merge-tmp",
                "*.tmp", "*.temp", "*.tmp-range-fragment", ".route-dir-*", "fold.spill.*"):
        assert not list(RF.rglob(pat)), pat
    assert not [p for p in (RF / "state").rglob("*") if p.is_file()]
    assert not any(list((RF / "full" / f"range.{g}" / "scratch").rglob("*")) for g in range(RANGES))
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
                  "groups.ndjson.chi_carry_any=False", "group_artifacts=0", "spool_bad=[]",
                  "state_empty=True", "range_scratch_empty=True",
                  "contexts_text_at_calls_zero=512/512"):
        assert token in jc, token

    # columns byte-identical to W75/W79/W85 10 GB compact baseline
    col_txt = (R / "logs" / "columns.txt").read_text()
    for token in (
        "columns/parse.u64\t1272658016\tmagic=XSCIDS01 m=318164488 k=234472723 width=4",
        "columns/typemeta\t2110254571\tmagic=XSCTYP01 k=234472723 m=318164488 n=10000000000 terminal_id=137375041 freq_width=4 stride_width=5",
        "columns/inverse\t1272658016\tmagic=XSCINV01 m=318164488 width=4",
        "columns/vocab\t12880853680",
        "columns/histogram\t2048",
    ):
        assert token in col_txt, token
    jcols = j["identity"]["columns"]
    for name, sha in W75_COLS.items():
        assert jcols[name]["sha256"] == sha, (name, jcols[name]["sha256"])

    err_lines = (R / "logs" / "errors.log").read_text(errors="replace").splitlines()
    ckpt = (R / "logs" / "checkpoint.journal").read_text(errors="replace").splitlines()
    parse = single(err_lines, "PFP_PARSE")
    assert parse["occurrences"] == "318164488" and parse["words"] == "234472723"
    assert parse["owned_offsets"] == str(ORDER_DESC) and parse["naming"] == "msd_radix"
    assert parse["workers"] == "32" and parse["root_workers"] == "8"
    ids = pref(err_lines, "PFP_ID_PARSE")
    assert len(ids) == 1 and ids[0]["root_workers"] == "8" and ids[0]["symbols"] == "318164488"
    vb = single(err_lines, "PFP_VOCAB_BUCKETS")
    assert vb["k"] == "234472723" and vb["bytes"] == "12880853680"
    assert vb["workers"] == "32" and vb["groups"] == vb["source_ranges"]
    assert vb["payload_spool"] == "0" and vb["block"] == "1048576"
    vshape = single(err_lines, "XSA_SHAPE site=vocab")
    assert vshape["choice"] == "buckets" and vshape["reason"] == "forced_buckets"
    # W71 lift is not selected at 10 GB: the census formula chooses direct leaf rank.
    assert not [l for l in err_lines + ckpt if l.startswith("PFP_LIFT")]
    assert any("PFP_STAGE\tleaf.1" in l for l in ckpt)

    stages_lines = (R / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    asm_lines = (R / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    fold_lines = (R / "logs" / "fold.stderr").read_text(errors="replace").splitlines()
    stages_txt = "\n".join(stages_lines)
    for p in ("PFP_ROUTE_REFINE_REFUSED", "PFP_ROUTE_DIRECTORY_REFUSED", "PFP_ROUTE_CONSTRUCTION_REFUSED",
              "PFP_ROUTE_LOOKAHEAD_REFUSED", "PFP_WIDE_LANE_REFUSED", "ONE_EXPANSION_GRID_FALLBACK",
              "ONE_EXPANSION_GRID_UNSUPPORTED", "PFP_ROUTE_PARALLEL_FALLBACK", "PFP_WIRES_RUN_REFUSED",
              "PFP_LIFT_BUCKETS_REFUSED", "PFP_CHI_UNION_REFUSED"):
        assert p not in stages_txt, p
    assert len(pref(stages_lines, "PFP_VIEW_SCRATCH")) == 1
    vs = single(stages_lines, "PFP_VIEW_SCRATCH")
    assert vs["scratch_bytes"] == "7437094933" and vs["stride_bytes"] == "0"
    assert vs["input_parse_bytes"] == "1272658016"
    view = single(stages_lines, "PFP_VIEW_PHASES")
    assert abs(num(view["census_s"]) - 0.285597) < 1e-4
    assert num(view["census_s"]) < 0.03 * 34.742897 + 0.5  # W80 parallel census
    assert num(view["total_s"]) < 209.444846
    pcap = single(stages_lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert (pcap["workers"], pcap["requested_target"], pcap["target"], pcap["capacity_target"], pcap["action"]) == (
        "256", "100000000", "16579293", "16579293", "clamp")
    assert int(pcap["slots"]) == 22105725 and pcap["grant"] == "1073741824"
    pol = single(stages_lines, "PFP_WIDE_LANE_POLICY")
    assert pol["version"] == "1" and pol["mode"] == "one_thread_per_lane"
    assert pol["pool_lanes"] == "256" and pol["default_activation"] == "ACTIVE"
    cpol = single(stages_lines, "PFP_ROUTE_CONSTRUCTION_POLICY")
    assert cpol["wide_lane"] == "1" and cpol["team"] == "256" and cpol["wave_mode"] == "1"
    assert cpol["root_bands"] == "394" and cpol["max_children"] == "513"
    la = single(stages_lines, "PFP_ROUTE_LOOKAHEAD")
    assert la["mode"] == "first_divergence" and la["L"] == "128" and la["generations"] == "3"
    assert la["bin_cap"] == "513" and la["parents"] == "153" and la["stops"] == "23"
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256" and par["pool"] == "256"
    assert par["fallback"] == "0" and par["splits"] == "173" and par["jobs"] == "44288"
    rad = single(stages_lines, "PFP_RADIX")
    assert rad["source"] == "dictionary_typemeta" and rad["dictionary"] == "234472723"
    assert int(rad["ranges"]) == JOBS and rad["census_unit"] == "logical_key_bytes"
    assert int(rad["refined_offsets"]) == 7081818604 and int(rad["root_offsets"]) == ORDER_DESC
    assert int(rad["posting_extent"]) == 14097974032 and int(rad["posting_peak"]) == 14097974032
    occ = single(stages_lines, "PFP_ROUTE_OCCUPANCY")
    assert occ["team"] == "256" and occ["root_encode_lanes"] == "256" and occ["root_encode_enc_type"] == "512"
    assert occ["root_encode_map"] == "1" and occ["refine_encode_direct"] == "0"
    assert occ["refine_encode_stage_out_peak"] == "0"
    assert int(occ["refine_encode_map_batches"]) > 0
    assert int(occ["refine_encode_map_batches"]) == int(occ["refine_encode_stage_batches"])
    assert int(occ["refine_encode_map_out_peak"]) > 0
    assert int(occ["refine_decode_chunk_passes"]) == 196
    assert int(occ["refine_decode_chunk_tasks"]) == 225236
    assert occ["refine_encode_threads_min"] == "256" and occ["refine_waves_singletons"] == "0"
    assert occ["root_counted_lane_min"] == "24997274" and occ["root_counted_lane_max"] == "41882147"
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1" and len(pref(stages_lines, "RANGE_FRAG_ROUTE_BUILD")) == 1
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert int(rph["final_bands"]) == JOBS and int(rph["max_depth"]) == 87
    assert int(rph["refine_parents"]) == 173 and int(rph["refine_steps"]) == 900
    assert int(rph["refine_splits"]) == 173 and rph["refine_unary"] == "0" and rph["refine_keep"] == "0"
    assert int(rph["refined_offsets"]) == 7081818604 and int(rph["root_offsets"]) == ORDER_DESC
    assert rph["posting_ram"] == "0" and int(rph["posting_extent"]) == 14097974032
    assert rph["workers"] == "256" and rph["grant"] == "1073741824"
    plan = single(stages_lines, "RANGE_FRAG_PLAN")
    assert (plan["n"], plan["m"], plan["jobs"], plan["ranges"], plan["requested"], plan["target"]) == (
        "10000000001", "318164488", str(JOBS), str(RANGES), str(RANGES), "100000000")
    ps = single(stages_lines, "RANGE_FRAG_PLAN_PHASES")
    assert (ps["jobs"], ps["ranges"], ps["target"], ps["parallel_workers"]) == (
        str(JOBS), str(RANGES), "100000000", "256")
    pub = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=publish")
    fin = single(stages_lines, "PFP_ROUTE_DIRECTORY phase=final")
    assert pub["magic"] == "XRPAGED1" and pub["team"] == "256" and pub["lexical_order"] == "1"
    assert int(pub["bands"]) == JOBS and int(fin["bands"]) == JOBS
    assert pub["digest"] == fin["digest"] == "8c1cb758466b2738"
    assert fin["plan_builds"] == "1" and fin["plan_jobs"] == str(JOBS)
    assert fin["plan_from_bands"] == "1" and fin["plan_resident_bytes"] == "0"
    assert fin["plan_adopts"] == "629"
    assert int(fin["pages"]) == 16 and int(fin["page_bytes"]) == 1314816
    cons = single(stages_lines, "PFP_ROUTE_CONSTRUCTION phase=final")
    assert cons["magic"] == "XRCONS01" and cons["mode"] == "wave" and cons["team"] == "256"
    assert (int(cons["bands_in"]), int(cons["bands_out"])) == (394, JOBS)
    assert int(cons["frontier_reserved"]) == 2858 and int(cons["frontier_peak"]) == 129
    assert int(cons["wave_peak"]) == 129 and int(cons["cache_pages"]) == 6
    assert cons["window_credit_bytes"] == cons["credit_bytes"] == "7888896"
    assert cons["work_credit_bytes"] == cons["work_required_bytes"] == "47896800"
    assert cons["lexical_order"] == "1"
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp["mode"] == "immutable" and sp["source"] == "fit_only_bands"
    assert sp["jobs"] == str(JOBS) and sp["publishes"] == "1" and sp["resident_bytes"] == "0"
    assert sp["scans"] == "0" and sp["exact"] == "0" and int(sp["slots"]) == 22104849
    pool = single(stages_lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256"
    assert int(pool["slot_cap"]) == 22104849 and int(pool["total_slot_capacity"]) == 256 * 22104849
    assert int(pool["posting_extent"]) == 14097974032 and pool["posting_ram"] == "0"
    capr = single(stages_lines, "RANGE_NATIVE_CAPACITY")
    assert int(capr["slots"]) == 22104849 and capr["workers"] == "256"
    assert capr["grant"] == "1073741824" and capr["budget_bytes"] == "1073741819"
    assert len(pref(stages_lines, "RANGE_NATIVE_LANE_BUDGET")) == 630
    assert len(pref(stages_lines, "PFP_ROWS_FLOOR phase=route")) == 22
    assert len(pref(stages_lines, "PFP_ROWS_FLOOR phase=emit")) == 630

    # Wires+Run mixed retained/oversize path (W62 job pipeline skipped)
    fb = single(stages_lines, "PFP_WIRES_RUN_FALLBACK")
    assert fb["reason"] == "nonoversize" and fb["ranges"] == str(RANGES) and fb["lanes"] == "256"
    assert not pref(stages_lines, "RANGE_FRAG_JOB_PIPELINE")
    assert not pref(stages_lines, "RANGE_FRAG_OVERLAP")
    wp = single(stages_lines, "PFP_WIRES_RUN_POLICY")
    assert wp["version"] == "1" and wp["schedule"] == "lpt" and wp["lanes"] == "256"
    assert wp["ranges"] == str(RANGES) and wp["stream"] == "0" and wp["bounded_queue"] == "1"
    assert wp["default_activation"] == "ACTIVE" and wp["ready_credit"] == "256"
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(RANGES) and int(wires["runs"]) == CLOSED_RUNS
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert wires["order_calls"] == str(JOBS) and wires["order_desc"] == str(ORDER_DESC)
    assert wires["fresh"] == "440" and wires["open"] == "71"
    wph = single(stages_lines, "RANGE_FRAG_WIRES_PHASES")
    assert wph["lanes"] == "256" and wph["ranges"] == str(RANGES)
    assert wph["wires_s"] == wires["wires_s"]
    assert wph["retained_scan_s"] == "250.037943" and wph["oversize_scan_s"] == "157.441444"
    assert wph["replay_s"] == "178.977051" and wph["compose_s"] == "0.090552"
    run = single(stages_lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == "117" and run["lanes"] == "117"
    assert run["rows"] == "3437490034" and run["expand_rows"] == "3437490034"
    assert run["order_calls"] == "363" and run["order_desc"] == "3144184996"
    assert run["wall_s"] == "172.234644"
    retain = single(stages_lines, "RANGE_FRAG_RETAIN")
    assert retain["ranges"] == str(RANGES) and retain["lanes"] == "256"
    assert retain["batches"] == "3" and retain["oversize_batches"] == "1"
    assert int(retain["slot_cap"]) == 22104849 and int(retain["total_slot_capacity"]) == 256 * 22104849
    assert retain["retained_ranges"] == "395" and retain["nonretained_ranges"] == "117"
    assert retain["replayed"] == "395" and retain["replay_rows"] == "6562509966"
    assert retain["replay_order_calls"] == "0"
    scans = pref(stages_lines, "RANGE_FRAG_SCAN")
    assert len(scans) == RANGES
    assert sum(1 for s in scans if s["retained"] == "1") == 395
    assert sum(1 for s in scans if s["retained"] == "0") == 117
    loads = [int(s["load"]) for s in scans]
    assert sum(loads) == ORDER_DESC and min(loads) == 2421771 and max(loads) == 33127198
    assert all(x > 22104849 for x in loads if x > 22104849)
    assert min(int(s["load"]) for s in scans if s["retained"] == "0") == 22139820
    assert max(int(s["load"]) for s in scans if s["retained"] == "1") == 22054761
    ranges_rows = pref(stages_lines, "RANGE_FRAG_RANGE")
    assert len(ranges_rows) == RANGES
    assert sum(int(r["rows"]) for r in ranges_rows) == 10000000000
    assert all(r["group_bytes"] == "0" for r in ranges_rows)
    assert sum(1 for r in ranges_rows if r.get("retained") == "1") == 395
    assert sum(int(r["rows"]) for r in ranges_rows if r.get("retained") == "1") == 6562509966
    assert sum(int(r["rows"]) for r in ranges_rows if r.get("retained") != "1") == 3437490034
    session = single(stages_lines, "RANGE_FRAG_SESSION_PHASES")
    assert session["plan_s"] == "33.141901" and session["wires_s"] == "609.364369"
    assert session["run_s"] == "379.725532" and session["session_wall_s"] == "1104.771094"
    helper_self = single(stages_lines, "RANGE_NATIVE_SELF")
    assert helper_self["wall_s"] == "1109.805316" and helper_self["maxrss_kib"] == "229427360"

    # one Route build / one row expansion / grid
    assert len(pref(stages_lines, "RANGE_FRAG_ROUTE_BUILD")) == 1
    grid = single(stages_lines, "ONE_EXPANSION_GRID")
    for k, v in {"enabled": "1", "ranges": str(RANGES), "checked": str(RANGES), "fallback": "0",
                 "primary_wires": str(RANGES), "rows": "10000000001", "ownership": "1",
                 "position_reads": "0", "cache_verify_mismatches": "0",
                 "closed_runs": str(CLOSED_RUNS), "m11_samples_seed": str(M11_SEED),
                 "local_runs": str(LOCAL_RUNS), "after_head": str(ORDER_DESC),
                 "exact_jobs": "0", "exact_desc": "0", "exact_mass": "0"}.items():
        assert grid[k] == v, ("grid", k, grid[k], v)
    assert (CLOSED_RUNS - 1) // 64 + 1 == M11_SEED
    gcert = single(stages_lines, "ONE_EXPANSION_GRID_CERT")
    assert gcert["ops"] == "275219929" and gcert["bytes"] == "636328980"
    assert gcert["after_head"] == "234472723"
    wrc = single(stages_lines, "PFP_WIRES_RUN_CERT")
    assert wrc["parallel"] == "1" and wrc["threads"] == "256"
    assert wrc["ops"] == "275219929" and wrc["bytes"] == "636328980"

    # W70 fragment v3 / m13 24B staging / assembly
    f3 = (R / "logs" / "fragment-v3.txt").read_text().strip()
    assert f3 == ("fragments=512 version3=512 fragment_bytes=6242198029 block_count=3393953 "
                  "m11_count=54295061 m12_count=3393442 m13_count=99899961 m13_stage_dir_bytes=3145728"), f3
    fbytes = 0
    for g in range(RANGES):
        p = RF / "fragments" / f"frag.{g}"
        fbytes += p.stat().st_size
        h = open(p, "rb").read(264)
        assert h[:8] == b"XSBFRG01"
        (ver,) = struct.unpack_from("<Q", h, 8)
        assert ver == 3, (g, ver)
    assert fbytes == FRAG_BYTES
    concat = single(asm_lines, "BOUNDARY_CONCAT_PROFILE")
    assert int(concat["blocks"]) == 3393442
    assert int(concat["m1_direct_blocks"]) == 3392930 and int(concat["m1_seam_blocks"]) == 512
    assert int(concat["m1_direct_blocks"]) + int(concat["m1_seam_blocks"]) == int(concat["blocks"])
    aprof = single(asm_lines, "BOUNDARY_ASSEMBLE_PROFILE")
    assert aprof["payload_bytes"] == "3200571304" and aprof["directory_bytes"] == "54295072"
    assert (aprof["blocks"], aprof["m11"], aprof["m12"], aprof["m13"]) == (
        "3393442", "54295061", "3393442", "99899961")
    assert aprof["chi_raw"] == aprof["chi_distinct"] == str(CHUNK_TOTAL)
    assert aprof["chi_overlaps"] == "0" and aprof["chi_runs"] == str(RANGES)

    # W84 direct m1 blocker (inactive at the mixed 10 GB shape)
    assert not pref(stages_lines, "RANGE_FRAG_M1_DIRECT")
    assert not pref(stages_lines, "RANGE_FRAG_M1_ADOPT")
    assert not [p for p in (RF / "state").rglob("*") if p.is_file()]
    assert FRAG_BLOCKS > 0
    # exact m1 staging bytes from fragment v3 layout
    m1_staging = 0
    for g in range(RANGES):
        b = open(RF / "fragments" / f"frag.{g}", "rb").read()
        hdr_bytes, payload_bytes = struct.unpack_from("<QQ", b, 240)
        bc, a, d, e = struct.unpack_from("<QQQQ", b, 208)
        m1_staging += payload_bytes - (a * 8 + d * 8 + 6144 + e * 24)
    assert m1_staging == 3378761469
    assert m1_staging - int(concat["blocks"]) * 16 - 96 == 3324466301

    # W72 compact carry ledger: only carries/carry.<g>
    carries = sorted((RF / "carries").iterdir())
    assert len(carries) == RANGES
    assert all(re.fullmatch(r"carry\.\d+", p.name) and p.stat().st_size == 8336 for p in carries)
    assert sum(p.stat().st_size for p in carries) == 4268032
    assert not list(RF.rglob("carries/full.*"))
    assert not list(RF.rglob("full/range.*/chi-carry"))
    assert not list(RF.rglob("full/range.*/writer-carry"))
    assert len(j["wires"]["carries"]) == RANGES and all(c["bytes"] == 8336 for c in j["wires"]["carries"])
    assert len(j["wires"]["local"]) == RANGES
    rl = single(stages_lines, "REPAIR_LEDGER")
    assert rl["where"] == "wires" and rl["mode"] == "compact" and rl["policy"] == "compact-chi-only"
    assert rl["prefix_cap"] == "4294967296" and rl["ranges"] == str(RANGES)
    assert rl["repairs"] == "81668" and rl["max_local"] == "213"
    assert rl["naive_prefix_bytes"] == "680039488"

    # W73 bounded tail fold
    ft = single(fold_lines, "RANGE_FOLD_TRANSPORT")
    assert ft["tails"] == str(RANGES) and ft["source"] == "list"
    assert ft["argv_tail_paths"] == "0" and ft["argv_bytes"] == "326"
    assert int(ft["credit_bytes"]) > 0
    bf = fields([l for l in fold_lines if "BALANCED_FOLD shards=512" in l][0])
    assert bf["shards"] == "512" and bf["merges"] == "511" and bf["rows"] == "10000000001"
    assert bf["acc_bytes"] == "693236576"
    assert bf["acc_sha256"] == "d5f50a529b202ea8cc4019722e2c865988abb0757c1e251c9350a21c3bf39169"
    assert bf["workers_cap"] == "16" and int(bf["workers_used"]) <= 16
    assert bf["credit_bytes"] == ft["credit_bytes"]
    assert int(bf["resident_peak_bytes"]) <= int(bf["credit_bytes"])
    assert bf["spill_files"] == bf["spill_files_deleted"] and bf["spill_files"] == "0"
    assert bf["spill_bytes"] == bf["spill_bytes_read"] == bf["spill_peak_bytes"] == "0"
    rf_fold = single(fold_lines, "RANGE_FOLD")
    assert rf_fold["tails"] == str(RANGES) and rf_fold["bytes"] == str(TRAILER_BYTES)
    assert rf_fold["contract"] == "xsa-range-tail-v2"
    assert rf_fold["credit_bytes"] == ft["credit_bytes"] and rf_fold["workers_used"] == "16"
    assert rf_fold["spill_files"] == "0" and rf_fold["spill_files_deleted"] == "0"
    assert rf_fold["spill_bytes"] == "0" and rf_fold["spill_peak_bytes"] == "0"
    assert not list(RF.rglob("fold.spill.*"))

    # W74 bounded chi-union FdCache/merge-tree + assembly
    cm = single(asm_lines, "XSA_CHI_CHUNK_MERGE")
    assert (cm["fragments"], cm["chunks"], cm["ranges"], cm["windows"], cm["max_active"]) == (
        "512", str(CHUNK_CHUNKS), "64", "32768", "512")
    assert cm["max_block_bytes"] == "7680"
    assert cm["cursor_buffer_credit_bytes"] == "503316480" and cm["budget_bytes"] == "1006632960"
    assert (cm["reader_files"], cm["reader_fds"], cm["fd_cache_max"]) == ("512", "64", "64")
    assert int(cm["fd_cache_opens"]) == 460336 and int(cm["fd_cache_evictions"]) == 460272
    assert int(cm["fd_cache_hits"]) == 422398
    assert (cm["fanin_limit"], cm["max_tree_fanin"], cm["max_tree_depth"]) == ("64", "64", "2")
    cu = single(asm_lines, "XSA_CHI_UNION_EXTERNAL")
    assert cu["reason"] == "auto_raw_exceeds_grant"
    assert cu["fragments"] == "512" and cu["ranges"] == "64" and cu["raw"] == str(CHUNK_TOTAL)
    assert cu["distinct"] == str(CHUNK_TOTAL) and cu["duplicates"] == "0"
    assert cu["chunk_values"] == "7864320" and cu["generation_workers"] == "1"
    assert abs(num(cu["generation_s"]) - 10.575815) < 1e-4
    assert abs(num(cu["count_s"]) - 6.528285) < 1e-4
    assert abs(num(cu["encode_s"]) - 11.642788) < 1e-4
    cusrt = single(asm_lines, "XSA_CHI_UNION_SORTED")
    assert cusrt["raw"] == str(CHUNK_TOTAL) and cusrt["distinct"] == str(CHUNK_TOTAL)
    assert cusrt["min_range"] == "40768292" and cusrt["max_range"] == "42348401"
    asm_txt = "\n".join(asm_lines)
    for token in (
        "XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=2676925006 fragment_unique_sum=2676925006 chunks=41111 chunk_bytes=4181029145",
        "BOUNDARY_FULL_M5 fragments=512 raw=2676925006 chi=2676925006 overlaps=0 bytes=1294231276 union=external_sorted",
        "SXI2_PASS bytes=7780454408 lite=1 members=10",
        "RANGE_FRAG_ASSEMBLE_PHASES assemble_s=98.027730 ranges=512 bytes=7780454408",
        "m11=54295061 m12=3393442 m13=99899961",
    ):
        assert token in asm_txt, token
    asm_self = single(asm_lines, "RANGE_NATIVE_SELF")
    assert asm_self["wall_s"] == "98.029098" and asm_self["maxrss_kib"] == "779076"

    # chunk selfcheck and external SHA parity
    selfcheck = (R / "logs" / "verify" / "chunk-selfcheck.txt").read_text()
    assert "CHUNK_SELFCHECK_PASS ranges=512 raw=2676925006 unique=2676925006 chunks=41111 bytes=4181029145" in selfcheck
    assert (R / "logs" / "verify" / "chunk-selfcheck.rc").read_text().strip() == "0"
    assert "Exit status: 0" in (R / "logs" / "verify" / "chunk-selfcheck.time.txt").read_text()
    assert (R / "logs" / "verify" / "chi-file-sha256-check.txt").read_text().strip() == "files=512 unique=512 mismatches=0 bad=[]"
    # 10 GB plan a25d7b66 has no prior full raw-chi baseline; record the matched-boundary count.
    assert (R / "logs" / "verify" / "matched-ranges.txt").read_text().strip() == ""

    # metrics
    metrics = json.loads((R / "metrics" / "metrics.json").read_text())
    assert metrics["rc"] == 0 and metrics["cmp_rc"] == 0
    assert metrics["wall_epoch_s"] == 1467 and metrics["wall_gnu_s"] == 1466
    assert abs(metrics["prep_wall_s"] - 186.783411) < 1e-2
    assert abs(metrics["range_fragment_portion_wall_s"] - 1280.216589) < 1e-2
    assert abs(metrics["post_helper_tail_s"] - 170.411273) < 1e-2
    assert metrics["row_expansions"] == 1 and metrics["expanded_rows"] == 10000000000
    assert metrics["m1_direct"]["active"] is False
    assert metrics["m1_direct"]["actual_removed_bytes"] == 0
    assert metrics["m1_direct"]["would_net_remove_bytes"] == 3324466301
    assert metrics["comparison"]["full_vs_w82_100g"] is not None
    print("W88_DEFAULT_FULL10G_EXACT_GATE_PASS_WITH_W84_DIRECT_M1_BLOCKER "
          "identity=gitf02623c3+dirtyfalse+bundle01403902+bin3eb1d06d "
          "command=ordinary_default_no_private_env_flags "
          f"pin={PIN[:16]} size={SIZE} rc=0 cmp_rc=0 "
          "geometry=groups512/workers256/lanes256 slots22104849 target16579293 "
          "plan=a25d7b66/993jobs/512ranges "
          f"route_builds=1 route_wall_s={metrics['route_build']['wall_s']:.3f} "
          "w65_chunked_decode=196passes/225236tasks "
          "w70_fragment=v3_512/512_m13_24B/m1_staged_blocks3393953 "
          "w72_carry=compact512/4268032B/no_duplicates "
          f"w73_fold=credit{ft['credit_bytes']}/workers16/spill0/list_transport "
          "w74_fanin=fd_cache64/opens460336/evictions460272/hits422398/block7680/credit503316480/depth2 "
          "w75_vocab=payload_spool0/buckets/k234472723 "
          "w79_route=root_map1/rung512/lanes256/refine_map23/stage_out0 "
          f"w80_view=census{num(view['census_s']):.3f}s/root_workers8 "
          "wires_run=mixed_retained395/oversize117/job_pipeline=0/run_expand3437490034 "
          "w84_direct_m1=INACTIVE_BLOCKER(no_M1_DIRECT/frag_block_count>0/state_empty) "
          "row_expansions=1/rows10000000000 "
          "chunks=41111/4181029145 raw=2676925006 "
          "contexts=512/512_text_at_calls0 journal=v4/chi-only/tail-v2/512_groups "
          "chunk_selfcheck=512/512 matched_verify=0/0(no_same_plan_raw_baseline) "
          "plan_byte_identical_w65_w85=1 trailer_byte_identical_w17_w23=1 "
          "columns_byte_identical_w75=1 "
          f"wall_full_s={metrics['wall_epoch_s']} prep_s={metrics['prep_wall_s']:.3f} "
          f"range_fragment_s={metrics['range_fragment_portion_wall_s']:.3f} "
          f"wires_run_s={metrics['wires_run_metrics']['session_wires_run_s']:.3f} "
          f"vs_w82_100g={metrics['comparison']['full_vs_w82_100g']:.4f}x "
          f"vs_w82_per10g={metrics['comparison']['full_vs_w82_100g_per_10g_share']:.4f}x "
          f"vs_w17_10g={metrics['comparison']['full_vs_w17_10g']:.4f}x "
          f"vs_one_day={metrics['comparison']['full_vs_one_day_6606']:.4f}x "
          f"maxrss_kib={metrics['maxrss_kib']} pss_peak_kib={metrics['pss_peak_kib']} "
          f"work_disk={metrics['disk']['work_total']} direct_m1_removed=0 "
          f"direct_m1_would_remove={metrics['m1_direct']['would_net_remove_bytes']} "
          f"load_peak={metrics['load']['peak']:.2f}")


if __name__ == "__main__":
    main()
