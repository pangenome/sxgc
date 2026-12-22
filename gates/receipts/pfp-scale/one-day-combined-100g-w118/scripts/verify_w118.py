#!/usr/bin/env python3
"""W118: fresh ordinary-default full 100 GB exact gate on merged main 98e291a1 (after W117 fallback + W115 marker + W114 credit).

Verifies the W113/W92 canonical reference + arm logs for the unconditional
ordinary default `xsa build` path with no private flags/env, no --pfp and no
internal --range-native flags. The merged tree carries the W113 baseline
(W110/W111/W112) plus:
  * W114 bounded Route stop-divergence histogram credit (3,158,016 B cap) and
    2 B/posting routing side array
  * W117 per-parent exact tag fallback within the existing ~1 GiB credit
    (PFP_ROUTE_TAG_FALLBACK action=exact; no tag_credit refusal)
  * W115 bounded 1-bit key-group marker credit (707,355,168 B pool cap;
    KEY_GROUP_MARKER; no KEY_GROUP_MARKER_REFUSED)
Product SXI2 bytes are unchanged: cmp_rc=0, same pin/plan/ranges/trailer/
columns, 512/512 chi hashes, 512/512 contexts text_at_calls=0.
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
ROOT_DIGEST = "308d37389831c485"
M1_BLOCKS = 30646092
M1_DIR_BYTES = 490337472
W69_FRAG_BYTES = 62638716341
W82_FRAG_BYTES = 55738673421
W82_TILES = 9988534
W76_TILES = 51843401
W76_VIEW_CENSUS = 34.742897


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


def fnv64(data, h=1469598103934665603):
    for byte in data:
        h ^= byte
        h = (h * 1099511628211) & 0xffffffffffffffff
    return h


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w118/100g-default"))
    ap.add_argument("--receipt", type=Path)
    a = ap.parse_args()
    W = a.arm
    R = a.receipt if a.receipt else Path(__file__).resolve().parents[1]
    D = W / "scratch" / ".xsa-pfp-9664dd677c7f5b31"
    RF = D / "range-fragment-work" / "range-fragment"
    L = W / "logs"

    # identity / guard / build
    ident = json.loads((R / "identity" / "version.json").read_text())
    assert ident["git"]["sha"] == "98e291a1b5c845bd2391dbcab01e8e6bff890934"
    assert ident["git"]["dirty"] is False
    assert ident["bundle"] == "4eff945bc795afeb00963490ad6044cba1277921ff0ac96da80b30506497ea7a"
    assert ident["source_sha256"] == "24c92d76fdc9a24c74a862db0901f1acf547a52ff3258d8be8f1aa00040573f4"
    assert (R / "identity" / "xsa.sha256").read_text().split()[0] == "c09b69e8e814df0bc1a8a6bf91ff5eb6e037f01e0f9a5c31d9b82dde7d2bb3cd"
    bv = (R / "identity" / "bundle-verify-default.txt").read_text()
    assert "files_checked 49" in bv and "manifest_matches_expected True" in bv
    guard = (R / "logs" / "default-fast-stack-guard.log").read_text()
    assert guard.startswith("DEFAULT_FAST_STACK_GUARD_PASS")
    assert "compact_repair_ledger=1" in guard and "max_lanes=256" in guard
    assert "Exit status: 0" in (R / "identity" / "build-default.time.txt").read_text()
    # ordinary command shape, no private flags/env
    cmd = (R / "logs" / "command.sh").read_text()
    for off in ("XSA_BUILD_", "PFP_", "ONE_EXPANSION_", "--pfp", "--range-native", "--expected-sha", "--expected-size"):
        assert off not in cmd, off
    for need in (
        "env -i PATH=/usr/bin:/bin HOME=/home/erikg",
        "taskset -c 0-255",
        "/tmp/w118-target-default/release/xsa build",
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
    assert (R / "logs" / "verify" / "reference-w92.sha256").read_text().split()[0] == PIN
    assert (R / "logs" / "verify" / "cmp-rc.txt").read_text().strip() == "cmp_rc=0"
    assert (R / "logs" / "verify" / "cmp.txt").read_text().strip() == ""
    assert (R / "logs" / "verify" / "cmp-w92-rc.txt").read_text().strip() == "cmp_rc=0"
    assert (R / "logs" / "verify" / "cmp-w92.txt").read_text().strip() == ""
    assert (W / "out" / "index").stat().st_size == SIZE
    ref113 = Path("/mnt/nvme1n1/erikg/w113/100g-default/out/index")
    ref = Path("/mnt/nvme1n1/erikg/w92/100g-default/out/index")
    assert ref113.stat().st_size == SIZE and ref.stat().st_size == SIZE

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
    W92RF = Path("/mnt/nvme1n1/erikg/w92/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment")
    W113RF = Path("/mnt/nvme1n1/erikg/w113/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment")
    W57RF = Path("/mnt/nvme1n1/erikg/w57/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment")
    W82RF = Path("/mnt/nvme1n1/erikg/w82/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31/range-fragment-work/range-fragment")
    for name in ("range-plan.txt", "ranges.txt", "trailer"):
        assert (RF / name).read_bytes() == (W92RF / name).read_bytes(), name
        assert (RF / name).read_bytes() == (W113RF / name).read_bytes(), name
        if W57RF.is_dir():
            assert (RF / name).read_bytes() == (W57RF / name).read_bytes(), name
        if W82RF.is_dir():
            assert (RF / name).read_bytes() == (W82RF / name).read_bytes(), name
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
    state_files = sorted(p.name for p in (RF / "state").iterdir())
    assert state_files == ["m1-direct.ckpt", "m1-direct.dir"], state_files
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
                  "state_extra=[]", "range_scratch_empty=True",
                  "contexts_text_at_calls_zero=512/512"):
        assert token in jc, token

    # W60 compact columns + W75/W68/W71/W90 prep evidence
    col_txt = (R / "logs" / "columns.txt").read_text()
    for token in (
        "columns/parse.u64\t12725338016\tmagic=XSCIDS01 m=3181334488 k=2062573925 width=4",
        "columns/typemeta\t18563165389\tmagic=XSCTYP01 k=2062573925 m=3181334488 n=100000000000 terminal_id=862800296 freq_width=4 stride_width=5",
        "columns/inverse\t12725338016\tmagic=XSCINV01 m=3181334488 width=4",
        "columns/vocab\t117967420633",
        "columns/histogram\t2048",
    ):
        assert token in col_txt, token
    jcols = j["identity"]["columns"]
    for name, sha in {
        "parse.u64": "0c8ee022df709f35b46e6c1c5d4e82950c844919b98f4ad20a4c7b6345f79e74",
        "typemeta": "6858f6286d8b3241bc534ab6dfb84c16603a0b88f0c87b06922d18baf571e5da",
        "inverse": "30ae91c288d26d944b0d95befe70f5d818638292811f99a55a2c85c98196d880",
        "histogram": "d8bd9ad36d4a847bb71fcf807cd5c094a700dded03eb8618e63325f6f9e264b9",
        "vocab": "64bfd881efb63686c22709ac62ec63172de7dd58a7f7aa84fa43c1101706975b",
    }.items():
        assert jcols[name]["sha256"] == sha, (name, jcols[name]["sha256"])
    metrics0 = json.loads((R / "metrics" / "metrics.json").read_text())
    assert metrics0["columns_identical_to_w92"] and all(metrics0["columns_identical_to_w92"].values())
    err_lines = (R / "logs" / "errors.log").read_text(errors="replace").splitlines()
    parse = single(err_lines, "PFP_PARSE")
    assert parse["occurrences"] == "3181334488" and parse["words"] == "2062573925"
    assert parse["owned_offsets"] == str(ORDER_DESC) and parse["naming"] == "msd_radix"
    assert parse["workers"] == "32" and parse["root_workers"] == "8"
    assert num(parse["root_s"]) < 174.080670  # W80: root scatter capped (W76 174.081)
    ids = pref(err_lines, "PFP_ID_PARSE")
    assert len(ids) == 2
    assert ids[0]["symbols"] == "3181334488" and ids[0]["occurrences"] == "102360138"
    assert ids[0]["owned_offsets"] == "3074358816" and ids[0]["workers"] == "32"
    assert ids[0]["root_workers"] == "8"
    assert ids[1]["symbols"] == "102360138" and ids[1]["occurrences"] == "3302298"
    assert ids[1]["root_workers"] == "8"
    lt = single(err_lines, "PFP_LIFT_TIME")
    # W112 balanced lift geometry: 32 ranges in one wave (W109: 67 ranges/3 waves)
    assert lt["workers"] == "32" and lt["waves"] == "1" and lt["ranges"] == "32"
    assert lt["team_sum"] == "32" and lt["expand_team_sum"] == "32" and lt["expand_lanes_max"] == "32"
    for phase in ("view", "count", "plan", "route", "sort", "expand", "finish", "total"):
        assert phase in lt and num(lt[phase]) >= 0.0, phase
    assert num(lt["total"]) < 700.0  # W90/W112 parallel prep + contention headroom
    lanes = pref(err_lines, "PFP_LIFT_LANES")
    assert len(lanes) == 1, lanes
    assert lanes[0]["wave"] == "1" and lanes[0]["ranges"] == "32"
    assert [x["expand_lanes"] for x in lanes] == ["32"]
    assert [x["expand_team"] for x in lanes] == ["32"]
    assert sum(int(x["expand_team"]) for x in lanes) == 32
    lift = single(err_lines, "PFP_LIFT")
    assert lift["lower"] == "3181334488" and lift["upper"] == "102360138"
    assert lift["ranges"] == "32" and lift["shared_groups"] == "16270772"
    assert lift["routed"] == "3074358816" and lift["ordered"] == "3074358816"
    assert lift["posting_bytes"] == "49189741056" and lift["lower_resident_bytes"] == "12725338016"
    assert lift["slab_pages"] == "6213544" and lift["slab_pages_needed"] == "6213544"
    assert lift["slab_complete"] == "1" and lift["slab_evictions"] == "0" and lift["slab_reloads"] == "0"
    shapes = pref(err_lines, "XSA_SHAPE site=lift")
    assert len(shapes) == 1 and shapes[0]["footprint"] == "25450675904"
    assert shapes[0]["sequential_footprint"] == "12932619888" and shapes[0]["choice"] == "resident"
    vb = single(err_lines, "PFP_VOCAB_BUCKETS")
    assert vb["k"] == "2062573925" and vb["bytes"] == "117967420633"
    assert vb["target_ranges"] == "1" and vb["fragments"] == "2062573925"
    assert vb["workers"] == "32" and vb["target_ranges"] == "1"
    assert vb["source_ranges"] == "32" and vb["groups"] == "32", vb
    assert vb["payload_spool"] == "0" and vb["block"] == "1048576"
    assert vb["request_spool"] == "49501774200"
    vshape = single(err_lines, "XSA_SHAPE site=vocab")
    assert vshape["choice"] == "buckets" and vshape["reason"] == "forced_buckets"
    assert vshape["footprint"] == "136530586022"
    assert vshape["request_bytes"] == "49501774200" and vshape["tagged_payload_min"] == "134468012025"
    ckpt_lines = (R / "logs" / "checkpoint.journal").read_text(errors="replace").splitlines()
    vline = [l for l in err_lines + ckpt_lines if l.startswith("PFP_VOCAB ")]
    assert len(vline) == 1, len(vline)
    vocab = fields(vline[0])
    assert vocab["k"] == "2062573925" and vocab["bytes"] == "117967420633"
    assert vocab["sha"] == "64bfd881efb63686c22709ac62ec63172de7dd58a7f7aa84fa43c1101706975b"

    # stage trace
    stages_lines = (R / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    asm_lines = (R / "logs" / "assemble.stderr").read_text(errors="replace").splitlines()
    fold_lines = (R / "logs" / "fold.stderr").read_text(errors="replace").splitlines()
    stages_txt = "\n".join(stages_lines)
    for p in ("PFP_ROUTE_REFINE_REFUSED", "PFP_ROUTE_DIRECTORY_REFUSED", "PFP_ROUTE_CONSTRUCTION_REFUSED",
              "PFP_ROUTE_LOOKAHEAD_REFUSED", "PFP_WIDE_LANE_REFUSED", "ONE_EXPANSION_GRID_FALLBACK",
              "ONE_EXPANSION_GRID_UNSUPPORTED", "PFP_ROUTE_PARALLEL_FALLBACK", "PFP_WIRES_RUN_FALLBACK",
              "PFP_WIRES_RUN_REFUSED", "PFP_LIFT_BUCKETS_REFUSED", "PFP_CHI_UNION_REFUSED",
              "KEY_GROUP_MARKER_REFUSED", "kind=tag_credit", "kind=stop_hist_credit"):
        assert p not in stages_txt, p
    assert len(pref(stages_lines, "PFP_VIEW_SCRATCH")) == 1
    vs = single(stages_lines, "PFP_VIEW_SCRATCH")
    assert vs["stride_bytes"] == "0"
    assert vs["input_parse_bytes"] == "12725338016"
    assert int(vs["scratch_bytes"]) > 0
    view = single(stages_lines, "PFP_VIEW_PHASES")
    assert num(view["census_s"]) < 5.0  # W80 parallel census preserved
    assert num(view["total_s"]) < 300.0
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
    assert la["parents"] == "1653" and la["stops"] == "475" and la["max_children"] == "257"
    par = single(stages_lines, "PFP_ROUTE_PARALLEL")
    assert par["mode"] == "lookahead" and par["team"] == "256" and par["pool"] == "256"
    assert par["fallback"] == "0" and par["splits"] == "2315" and par["jobs"] == "592640"
    # W114 stop-histogram credit + W117 per-parent exact tag fallback
    stop_unit = int(la["stop_hist_unit"]); look_bytes = int(la["look_bytes"])
    assert stop_unit == 256 * 12336 == 3158016, stop_unit
    assert stop_unit <= 3158016, stop_unit
    assert look_bytes == 3682304, look_bytes
    look_stop = look_bytes + stop_unit
    assert look_stop == 6840320, look_stop
    assert int(par["credit_budget_min"]) <= 1017904976, par["credit_budget_min"]
    assert int(par["credit_configured"]) <= 1017904976, par["credit_configured"]
    assert int(par["credit_peak"]) <= int(par["credit_configured"]), (par["credit_peak"], par["credit_configured"])
    assert int(par["credit_peak"]) >= look_stop, (par["credit_peak"], look_stop)
    tag_reserve = 63168880
    tag_budget = int(par["credit_budget_min"]) - look_stop - tag_reserve
    assert tag_budget > 0, tag_budget
    assert int(la["tag_peak"]) <= tag_budget, (la["tag_peak"], tag_budget)
    tag_parents = int(la["tag_parents"]); fallback_parents = int(la["fallback_parents"])
    assert tag_parents + fallback_parents == 2315, (tag_parents, fallback_parents)
    assert int(la["tag_windows"]) + int(la["fallback_windows"]) == int(par["windows"]) == 986, (
        la["tag_windows"], la["fallback_windows"], par["windows"])
    fb_lines = pref(stages_lines, "PFP_ROUTE_TAG_FALLBACK")
    assert len(fb_lines) == fallback_parents, (len(fb_lines), fallback_parents)
    assert all(x.get("action") == "exact" for x in fb_lines)
    assert int(la["stop_hist_recon"]) == 449 and int(la["extra_decodes"]) == 26
    assert not pref(stages_lines, "PFP_ROUTE_REFINE_REFUSED")
    rad = single(stages_lines, "PFP_RADIX")
    assert rad["source"] == "dictionary_typemeta" and rad["dictionary"] == "2062573925"
    assert int(rad["ranges"]) == JOBS and int(rad["buckets"]) == 247681
    assert int(rad["max_depth_used"]) == 555 and rad["multiword_buckets"] == "0"
    assert int(rad["refined_offsets"]) == 173378553358 and int(rad["root_offsets"]) == ORDER_DESC
    assert int(rad["posting_extent"]) == 162332327000 and int(rad["posting_peak"]) == 162332327000
    assert rad["census_unit"] == "logical_key_bytes" and rad["target"] == str(CAP_TARGET)
    assert int(rad["census_bytes"]) == 539841283280
    assert int(rad["census_posting_bytes"]) == 268898534472
    occ = single(stages_lines, "PFP_ROUTE_OCCUPANCY")
    assert occ["team"] == "256"
    # W79/W85: adaptive rung fills the team (256 lanes/rung 128), maps payload
    # writes, and decodes mapped refine sources with no staged output peak.
    assert occ["root_encode_lanes"] == "256" and occ["root_encode_enc_type"] == "128"
    assert occ["root_encode_map"] == "1"
    assert occ["refine_encode_direct"] == "0"
    assert occ["refine_encode_stage_out_peak"] == "0"
    assert int(occ["refine_encode_map_batches"]) > 0
    assert int(occ["refine_encode_map_batches"]) == int(occ["refine_encode_stage_batches"])
    assert int(occ["refine_encode_map_out_peak"]) > 0
    assert int(occ["refine_decode_chunk_passes"]) == 2341  # 2790 - 449 stop_hist_recon
    assert int(occ["refine_decode_chunk_tasks"]) == 2695123
    assert occ["refine_waves_singletons"] == "204"
    assert occ["root_counted_lane_min"] == "224908794" and occ["root_counted_lane_max"] == "392573654"
    assert occ["root_routed_lane_min"] == "224908794" and occ["root_routed_lane_max"] == "392573654"
    assert int(occ["refine_encode_threads_min"]) > 0
    rb = single(stages_lines, "RANGE_FRAG_ROUTE_BUILD")
    assert rb["builds"] == "1" and len(pref(stages_lines, "RANGE_FRAG_ROUTE_BUILD")) == 1
    # W85 bounded 2 GiB mapped release window bounds Route resident payload:
    # W82 Route build max RSS was 335,897,404 KiB; W85 projection ~222-226 GB.
    assert int(rb["maxrss_kib"]) < 300000000, rb["maxrss_kib"]
    assert int(rb["maxrss_kib"]) > 100000000
    rph = single(stages_lines, "RANGE_FRAG_ROUTE_PHASES")
    assert rph["route_wall_s"] == rb["wall_s"]
    assert rph["root_census_s"] == rad["root_census_s"]
    assert int(rph["final_bands"]) == JOBS and int(rph["max_depth"]) == 555
    assert rph["root_buckets"] == "36590"
    assert int(rph["refine_parents"]) == 2315 and int(rph["refine_steps"]) == 11566
    assert int(rph["refine_splits"]) == 2315 and rph["refine_unary"] == "0" and rph["refine_keep"] == "0"
    assert int(rph["refined_offsets"]) == 173378553358
    assert int(rph["root_offsets"]) == ORDER_DESC
    assert rph["posting_ram"] == "0" and int(rph["posting_extent"]) == 162332327000
    assert int(rph["census_bytes"]) == 539841283280
    assert rph["workers"] == "256" and rph["grant"] == "1073741824"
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
    assert cons["bounded_floor_bytes"] == "57083216" and cons["lexical_order"] == "1"
    sp = single(stages_lines, "RANGE_NATIVE_SHARED_PLAN")
    assert sp["mode"] == "immutable" and sp["source"] == "fit_only_bands"
    assert sp["jobs"] == str(JOBS) and sp["publishes"] == "1" and sp["resident_bytes"] == "0"
    assert sp["scans"] == "0" and sp["exact"] == "0" and int(sp["slots"]) == SLOTS
    pool = single(stages_lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256"
    assert int(pool["slot_cap"]) == SLOTS and int(pool["total_slot_capacity"]) == 256 * SLOTS
    assert int(pool["posting_extent"]) == 162332327000 and pool["posting_ram"] == "0"
    cap = single(stages_lines, "RANGE_NATIVE_CAPACITY")
    assert int(cap["slots"]) == SLOTS and cap["workers"] == "256"
    assert cap["grant"] == "1073741824" and cap["budget_bytes"] == "1073741819"
    assert len(pref(stages_lines, "RANGE_NATIVE_LANE_BUDGET")) == 257
    floors = pref(stages_lines, "PFP_ROWS_FLOOR phase=route")
    emits = pref(stages_lines, "PFP_ROWS_FLOOR phase=emit")
    assert len(floors) == 432 and len(emits) == 257  # W114 bounded-window subdivision adds floor records
    assert all(f["construction_window"] == "7888896" and f["construction_working"] == "48090720"
               for f in floors if "construction_window" in f)

    # W62 single-order job pipeline + W81 tile/pipe + W89 compute/occupancy
    jp = single(stages_lines, "RANGE_FRAG_JOB_PIPELINE")
    for k, v in {"jobs": str(JOBS), "ranges": str(RANGES), "order_calls": str(JOBS),
                 "order_desc": str(ORDER_DESC), "expand_rows": "100000000000",
                 "rows": "100000000000", "tiles": str(W82_TILES),
                 "pool_cap": str(256 * SLOTS),
                 "boundary_probes": "511", "boundary_desc": "5050134714",
                 "phase_jobs": str(JOBS), "phase_m11": str(M11_SEED)}.items():
        assert jp[k] == v, ("job_pipeline", k, jp[k], v)
    assert int(jp["tiles"]) == W82_TILES and W82_TILES / W76_TILES < 0.25
    assert 0 < int(jp["peak_retained_slots"]) <= int(jp["pool_cap"])
    for c in ("pipe_block_s", "cat_wait_s", "drain_wait_s", "merge_s", "tile_plan_s", "sink_s"):
        assert c in jp and num(jp[c]) >= 0.0, c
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
    assert ovp["schedule"] == "lpt" and ovp["job_pipeline"] == "1"
    assert ovp["scan_wall_sum"] == jp["scan_wall_sum"] and ovp["emit_wall_sum"] == jp["emit_wall_sum"]
    assert num(ovp["overlap_s"]) > 0
    assert ovp["ready_credit"] == "256" and ovp["scan_window"] == "256"
    assert ovp["credit_hits"] == "0" and ovp["scan_inflight_peak"] == "256"
    assert (ovp["order_workers"], ovp["expand_threads"], ovp["active_range_cap"]) == ("256", "256", "32")
    assert ovp["pool_cap"] == str(256 * SLOTS)
    assert num(ovp["stream_wall_s"]) > 0
    wires = single(stages_lines, "RANGE_FRAG_WIRES")
    assert wires["ranges"] == str(RANGES) and int(wires["runs"]) == CLOSED_RUNS
    assert wires["expand_rows"] == "0" and wires["expand_s"] == "0.000000"
    assert wires["order_calls"] == str(JOBS) and wires["order_desc"] == str(ORDER_DESC)
    assert wires["fresh"] == "426" and wires["open"] == "85"
    wph = single(stages_lines, "RANGE_FRAG_WIRES_PHASES")
    assert wph["lanes"] == "256" and wph["ranges"] == str(RANGES)
    assert wph["wires_s"] == wires["wires_s"] and wph["oversize_scan_s"] == ovp["stream_wall_s"]
    assert wph["retained_scan_s"] == "0.000000" and wph["replay_s"] == "0.000000"
    run = single(stages_lines, "RANGE_FRAG_RUN")
    assert run["ranges"] == str(RANGES) and run["lanes"] == "256" and run["rows"] == "100000000000"
    assert run["expand_rows"] == "100000000000" and run["order_calls"] == "0" and run["order_desc"] == "0"
    assert run["order_s"] == "0.000000" and run["wall_s"] == ovp["stream_wall_s"]
    assert int(wires["expand_rows"]) + int(run["expand_rows"]) == 100000000000
    scans = pref(stages_lines, "RANGE_FRAG_SCAN")
    assert len(scans) == RANGES
    assert all(s["retained"] == "0" and s["overlap"] == "1" and s["job_pipeline"] == "1" for s in scans)
    loads = [int(s["load"]) for s in scans]
    assert sum(loads) == ORDER_DESC and min(loads) == 133531720 and max(loads) == 186400877
    assert all(x > SLOTS for x in loads)
    ranges_rows = pref(stages_lines, "RANGE_FRAG_RANGE")
    assert len(ranges_rows) == RANGES
    assert all(r.get("overlap") == "1" and r.get("job_pipeline") == "1" and r.get("group_bytes") == "0"
               for r in ranges_rows)
    retain = single(stages_lines, "RANGE_FRAG_RETAIN")
    assert retain["retained_ranges"] == "0" and retain["nonretained_ranges"] == str(RANGES)
    assert retain["replayed"] == "0" and retain["replay_rows"] == "0"
    assert retain["replay_order_calls"] == "0"
    assert int(retain["slot_cap"]) == SLOTS and int(retain["total_slot_capacity"]) == 256 * SLOTS
    session = single(stages_lines, "RANGE_FRAG_SESSION_PHASES")
    assert num(session["wires_s"]) > 0
    assert float(session["run_s"]) < 0.01
    helper_self = single(stages_lines, "RANGE_NATIVE_SELF")
    assert helper_self["wall_s"] and helper_self["maxrss_kib"]

    # one-expansion grid / Wires / compressed chunks
    grid = single(stages_lines, "ONE_EXPANSION_GRID")
    for k, v in {"enabled": "1", "ranges": str(RANGES), "checked": str(RANGES), "fallback": "0",
                 "primary_wires": str(RANGES), "rows": "100000000001", "ownership": "1",
                 "position_reads": "0", "cache_verify_mismatches": "0",
                 "closed_runs": str(CLOSED_RUNS), "m11_samples_seed": str(M11_SEED),
                 "local_runs": str(LOCAL_RUNS), "after_head": str(ORDER_DESC),
                 "exact_jobs": "0", "exact_desc": "0", "exact_mass": "0"}.items():
        assert grid[k] == v, ("grid", k, grid[k], v)
    # W110 deferred-witness sweep: only the surviving witness per code is resolved
    assert grid["run_position_reads"] == "0" or int(grid["run_position_reads"]) < 1000000, grid["run_position_reads"]
    assert grid["sweep_witness_raises"] == "32176699981", grid["sweep_witness_raises"]
    assert (CLOSED_RUNS - 1) // 64 + 1 == M11_SEED
    # W115 bounded 1-bit key-group marker credit at 100 GB
    marker_all = [fields(l) for l in stages_lines if l.startswith("KEY_GROUP_MARKER ")]
    mp = [x for x in marker_all if x.get("path") == "pool"]
    assert len(mp) == 1, mp
    assert mp[0]["slots"] == "5658841344" and mp[0]["bytes"] == "707355168", mp[0]
    assert mp[0]["cap_bytes"] == "707355168" and mp[0]["cap_slots"] == "5658841344", mp[0]
    assert mp[0]["per_lane_cap_bytes"] == "2763107" and mp[0]["credit"] == "charged_pool", mp[0]
    assert int(mp[0]["bytes"]) <= 707355168
    mtag = {x["tag"]: x for x in marker_all if "tag" in x and x["tag"] != "pool"}
    assert "job_pipeline" in mtag and "wires_run" in mtag, sorted(mtag)
    for tag, x in mtag.items():
        assert int(x["peak_bytes"]) <= 707355168, (tag, x["peak_bytes"])
        assert x["cap_per_lane_bytes"] == "2763107" and x["cap_pool_bytes"] == "707355168", (tag, x)
        assert x["bits_per_slot"] == "1", (tag, x)
    assert int(mtag["job_pipeline"]["marker_groups"]) > 0
    assert int(mtag["job_pipeline"]["boundary_steps_replaced"]) > 0
    assert int(mtag["job_pipeline"]["seam_fast_jumps"]) > 0
    assert "KEY_GROUP_MARKER_REFUSED" not in stages_txt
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

    # W70 fragment v3 + W84/W91 direct final m1 streaming (all-oversize 100 GB)
    f3 = (R / "logs" / "fragment-v3.txt").read_text().strip()
    assert "fragments=512 version3=512" in f3
    assert "block_count=0 " in f3, f3
    assert "m11_count=490337464 m12_count=30646092 m13_count=862898581 m13_stage_dir_bytes=3145728" in f3, f3
    frag_bytes = 0
    for g in range(RANGES):
        p = RF / "fragments" / f"frag.{g}"
        frag_bytes += p.stat().st_size
        h = open(p, "rb").read(264)
        assert h[:8] == b"XSBFRG01"
        (ver,) = struct.unpack_from("<Q", h, 8)
        assert ver == 3, (g, ver)
        (bc,) = struct.unpack_from("<Q", h, 208)
        assert bc == 0, (g, bc)
    assert frag_bytes < W82_FRAG_BYTES
    assert metrics0["fragment_v3"]["block_count"] == 0
    assert metrics0["fragment_v3"]["frag_bytes"] == frag_bytes
    assert metrics0["m1_direct"]["m1_staging_removed_bytes"] == W82_FRAG_BYTES - frag_bytes
    direct = single(stages_lines, "RANGE_FRAG_M1_DIRECT")
    assert direct["mode"] == "direct"
    assert direct["ranges"] == str(RANGES) and int(direct["runs"]) == CLOSED_RUNS
    assert int(direct["blocks"]) == M1_BLOCKS
    assert int(direct["direct_blocks"]) + int(direct["seam_blocks"]) == M1_BLOCKS
    assert 1 <= int(direct["seam_blocks"]) <= RANGES
    assert int(direct["directory_bytes"]) == M1_DIR_BYTES == M1_BLOCKS * 16
    assert int(direct["deferred_ranges"]) == 0
    assert direct["reorder_window"] == "64" and direct["reorder_credit"] == "4294967296"
    assert int(direct["peak_reorder_bytes"]) <= int(direct["reorder_credit"])
    assert int(direct["peak_reorder_ranges"]) > 0
    assert int(direct["payload_bytes"]) > 0 and int(direct["m1_crc"]) > 0
    assert not pref(stages_lines, "RANGE_FRAG_M1_DEFER")
    assert not pref(stages_lines, "RANGE_FRAG_M1_HOLD")
    assert not pref(stages_lines, "RANGE_FRAG_M1_REBUILD")
    ck = RF / "state" / "m1-direct.ckpt"
    dr = RF / "state" / "m1-direct.dir"
    assert ck.stat().st_size == 96
    assert dr.stat().st_size == M1_DIR_BYTES
    cb = ck.read_bytes()
    vals = struct.unpack("<8sQQQQQQQQQQQ", cb)
    assert vals[0] == b"XSAM1DR1" and vals[1] == 1
    ckf = dict(zip(("range_count", "runs_total", "block_count", "payload_bytes", "directory_bytes",
                    "direct_blocks", "seam_blocks", "m1_crc", "directory_fnv"), vals[2:11]))
    assert ckf["range_count"] == RANGES and ckf["runs_total"] == CLOSED_RUNS
    assert ckf["block_count"] == M1_BLOCKS and ckf["directory_bytes"] == M1_DIR_BYTES
    for k in ("payload_bytes", "direct_blocks", "seam_blocks", "m1_crc", "directory_fnv"):
        assert ckf[k] == int(direct[k]), (k, ckf[k], direct[k])
    zeroed = bytearray(cb); zeroed[88:96] = b"\0" * 8
    assert fnv64(zeroed) == vals[11]
    dm_txt = (R / "logs" / "direct-m1.txt").read_text()
    assert "checksum_ok=1" in dm_txt and f"direct_m1_dir bytes={M1_DIR_BYTES}" in dm_txt
    adopt = single(asm_lines, "RANGE_FRAG_M1_ADOPT")
    assert adopt["mode"] == "direct" and adopt["ranges"] == str(RANGES)
    assert adopt["runs"] == str(CLOSED_RUNS) and int(adopt["blocks"]) == M1_BLOCKS
    for k in ("direct_blocks", "seam_blocks", "payload_bytes", "directory_bytes", "m1_crc", "directory_fnv"):
        assert adopt[k] == direct[k], (k, adopt[k], direct[k])
    concat = single(asm_lines, "BOUNDARY_CONCAT_PROFILE")
    assert int(concat["blocks"]) == M1_BLOCKS
    assert concat["m1_direct_blocks"] == direct["direct_blocks"]
    assert concat["m1_seam_blocks"] == direct["seam_blocks"]
    aprof = single(asm_lines, "BOUNDARY_ASSEMBLE_PROFILE")
    assert aprof["payload_bytes"] == direct["payload_bytes"]
    assert aprof["directory_bytes"] == direct["directory_bytes"]
    assert (aprof["blocks"], aprof["m11"], aprof["m12"], aprof["m13"]) == (
        str(M1_BLOCKS), "490337464", "30646092", "862898581")
    assert aprof["chi_raw"] == aprof["chi_distinct"] == str(CHUNK_TOTAL)
    assert aprof["chi_overlaps"] == "0" and aprof["chi_runs"] == "512"
    assert num(aprof["encode_sum_s"]) == 0.0
    assert num(aprof["ingest_block_s"]) < 1.0

    # W72 compact carry ledger: only carries/carry.<g>, no duplicates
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
    assert rl["repairs"] == "88726" and rl["max_local"] == "240"
    assert rl["naive_prefix_bytes"] == "738960864"
    rc_lines = 0
    for g in range(RANGES):
        t = (RF / "full" / f"range.{g}" / "writer.stderr").read_text()
        mcarry = re.search(r"^XSA_FINISH_ROW_CARRY out=(\S+)", t, re.M)
        assert mcarry and mcarry.group(1).endswith(f"full/range.{g}/scratch/writer-carry.tmp"), (g, t[:200])
        assert "chi-carry" not in t
        rc_lines += 1
    assert rc_lines == RANGES

    # W73 bounded tail fold (credit/spill/tail-list transport)
    ft = single(fold_lines, "RANGE_FOLD_TRANSPORT")
    assert ft["tails"] == str(RANGES) and ft["source"] == "list"
    assert ft["argv_tail_paths"] == "0" and ft["argv_bytes"] == "331"
    assert int(ft["credit_bytes"]) > 0
    bf = fields([l for l in fold_lines if "BALANCED_FOLD shards=512" in l][0])
    assert bf["shards"] == "512" and bf["merges"] == "511" and bf["rows"] == "100000000001"
    assert bf["acc_bytes"] == "4252773328"
    assert bf["acc_sha256"] == "534ad2831d929e519cdfbb8acbc49b52528c1f2f3ababc2269bfe7eeed1d5473"
    assert bf["workers_cap"] == "16" and int(bf["workers_used"]) <= 16
    assert bf["credit_bytes"] == ft["credit_bytes"]
    assert int(bf["resident_peak_bytes"]) <= int(bf["credit_bytes"])
    assert bf["spill_files"] == bf["spill_files_deleted"] and bf["spill_files"] == "0"
    assert bf["spill_bytes"] == bf["spill_bytes_read"] == bf["spill_peak_bytes"] == "0"
    rf_fold = single(fold_lines, "RANGE_FOLD")
    assert rf_fold["tails"] == str(RANGES) and rf_fold["bytes"] == str(TRAILER_SIZE)
    assert rf_fold["contract"] == "xsa-range-tail-v2"
    assert rf_fold["credit_bytes"] == ft["credit_bytes"] and rf_fold["workers_used"] == "16"
    assert rf_fold["spill_files"] == "0" and rf_fold["spill_files_deleted"] == "0"
    assert rf_fold["spill_bytes"] == "0" and rf_fold["spill_peak_bytes"] == "0"
    assert not list(RF.rglob("fold.spill.*"))

    # W74 bounded chi-union FdCache/merge-tree + assembly recovery
    cm = single(asm_lines, "XSA_CHI_CHUNK_MERGE")
    assert (cm["fragments"], cm["chunks"], cm["ranges"], cm["windows"], cm["max_active"]) == (
        "512", str(CHUNK_CHUNKS), "64", "32768", "512")
    assert cm["max_block_bytes"] == "7680"
    assert cm["cursor_buffer_credit_bytes"] == "503316480" and cm["budget_bytes"] == "1006632960"
    assert (cm["reader_files"], cm["reader_fds"], cm["fd_cache_max"]) == ("512", "64", "64")
    assert int(cm["fd_cache_opens"]) > 0 and int(cm["fd_cache_evictions"]) <= int(cm["fd_cache_opens"])
    assert int(cm["fd_cache_hits"]) > 0
    assert (cm["fanin_limit"], cm["max_tree_fanin"], cm["max_tree_depth"]) == ("64", "64", "2")
    cu = single(asm_lines, "XSA_CHI_UNION_EXTERNAL")
    assert cu["reason"] == "auto_raw_exceeds_grant"
    assert cu["fragments"] == "512" and cu["ranges"] == "64" and cu["raw"] == str(CHUNK_TOTAL)
    assert cu["distinct"] == str(CHUNK_TOTAL) and cu["duplicates"] == "0"
    assert cu["chunk_values"] == "7864320" and cu["generation_workers"] == "1"
    assert num(cu["count_s"]) < 100.0 and num(cu["encode_s"]) < 200.0
    cus = single(asm_lines, "XSA_CHI_UNION_STREAM")
    assert cus["min_range"] == "372504954" and cus["max_range"] == "381246208"
    cusrt = single(asm_lines, "XSA_CHI_UNION_SORTED")
    assert cusrt["raw"] == str(CHUNK_TOTAL) and cusrt["distinct"] == str(CHUNK_TOTAL)
    asm_txt = "\n".join(asm_lines)
    for token in (
        f"XSA_CHI_CHUNKS_LAYOUT fragments=512 raw={CHUNK_TOTAL} fragment_unique_sum={CHUNK_TOTAL} chunks={CHUNK_CHUNKS} chunk_bytes={CHUNK_BYTES}",
        f"BOUNDARY_FULL_M5 fragments=512 raw={CHUNK_TOTAL} chi={CHUNK_TOTAL} overlaps=0 bytes=12194502226 union=external_sorted",
        f"SXI2_PASS bytes={SIZE} lite=1 members=10",
    ):
        assert token in asm_txt, token
    asm_ph = single(asm_lines, "RANGE_FRAG_ASSEMBLE_PHASES")
    assert asm_ph["ranges"] == str(RANGES) and asm_ph["bytes"] == str(SIZE)
    asm_self = single(asm_lines, "RANGE_NATIVE_SELF")
    assert asm_self["wall_s"] and asm_self["maxrss_kib"]

    # W118 exactness vs W113: chi file SHA-256 for all 512 ranges (external) and
    # byte-identical check vs the W113 per-range chi files/groups.ndjson.
    chk = (R / "logs" / "verify" / "chi-file-sha256-check.txt").read_text().strip()
    assert chk == "files=512 unique=512 mismatches=0 bad=[]", chk
    w113cmp = (R / "logs" / "verify" / "chi-byte-identical-w113.txt").read_text().splitlines()
    assert len(w113cmp) == 512
    assert all(l.endswith("byte_identical_w113=1") for l in w113cmp)

    # source markers for merged lanes
    sm = (R / "logs" / "source-markers-w84-w117.txt").read_text()
    for token in ("present=1", "KEY_META_MAX_PAYLOAD = 50", "grow_row_pipe",
                  "PAYLOAD_MAP_RELEASE_BUDGET", "DirectM1Stream", "release_deferred",
                  "pack_resolved_tape", "receipt_output_sha", "BandLocalFold",
                  "span_batch_offsets", "exact_sort_k12", "claim_bit", "popcount_bits",
                  "max_sources", "SpanMemo", "std::stable_sort(jobs.begin(),jobs.end()",
                  "verify_fnv", "m13_buf", "next_validate", "build_verified_single_output",
                  "PublishedProduct", "finish_ref", "write_trailer_bytes",
                  "grow_row_pipe(chi_writer.in)",
                  "defer_witness", "WitnessRef", "carry_next", "known + 16", "static constexpr U Q = 8",
                  "W110: fixed-width column loads", "W110: keep the group key span",
                  "W110: the previous row", "W110: one bounded 1 MiB read buffer",
                  "const bool dense=pages.base_ranks.empty()", "void reset(U leff)",
                  "look_lane_pool", "bool extra_page(U page)", "chunk_occ", "chunk_payload",
                  "U route_buf=std::min<U>(64<<20,memory/16)", "view.offsets_range",
                  "const U per_wave=ceildiv(nonzero,U(workers))", "std::unique_ptr<IdPage[]> pages",
                  "std::make_unique_for_overwrite<U[]>(n)", "raw_hash = Some(std::thread::spawn",
                  "corpus_sha_pre", "journal.adopt(&leaf", "fresh=rank_tape",
                  "STOP_HIST_K=3", "kind=stop_hist_credit", "ROUTE_TAG_WINDOW_BYTES=U(384)<<20",
                  "win_tag_enabled", "PFP_ROUTE_TAG_FALLBACK", "const U tag_reserve=",
                  "GROUP_MARKER_MAX_BYTES_POOL=707355168ULL", "GROUP_MARKER_MAX_BYTES_PER_LANE=2763107ULL",
                  "GROUP_MARKER_MAX_SLOTS_POOL=5658841344ULL", "KEY_GROUP_MARKER_REFUSED",
                  "KEY_GROUP_MARKER path=pool", "GroupMarker", "KEY_GROUP_MARKER_TEST_PASS"):
        assert token in sm, token
    for line in sm.splitlines():
        if "file=" in line:
            assert "present=1" in line, line

    metrics = json.loads((R / "metrics" / "metrics.json").read_text())
    cmpw = json.loads((R / "metrics" / "compare-w113.json").read_text())
    assert cmpw["unexpected_differences"] == [], cmpw["unexpected_differences"]
    assert metrics["rc"] == 0 and metrics["cmp_rc"] == 0
    assert metrics["wall_epoch_s"] > 0 and metrics["prep_wall_s"] > 0
    assert metrics["range_fragment_portion_wall_s"] > 0 and metrics["post_helper_tail_s"] > 0
    assert metrics["m1_direct"]["fragment_block_count"] == 0
    assert metrics["w89_compute"]["active_range_cap"] == 32
    assert metrics["w85_route_release"]["route_build_maxrss_kib"] < 300000000
    assert metrics["w110_wires_run"]["run_position_reads"] < 1000000
    assert metrics["w110_wires_run"]["sweep_witness_raises"] == 32176699981
    assert metrics["w110_wires_run"]["row_pipe_q_packets"] == 8
    assert metrics["w111_route_refine"]["refine_decode_chunk_passes"] == 2341
    assert metrics["w111_route_refine"]["refine_decode_chunk_tasks"] == 2695123
    assert metrics["w112_prep_residual"]["lift_ranges"] == 32
    assert metrics["w112_prep_residual"]["lift_waves"] == 1
    assert metrics["w112_prep_residual"]["lift_team_sum"] == 32
    assert metrics["w112_prep_residual"]["lift_expand_team_sum"] == 32
    assert metrics["w114_stop_hist_credit"]["stop_hist_unit"] == 3158016
    assert metrics["w114_stop_hist_credit"]["stop_hist_recon"] == 449
    assert int(metrics["route_lookahead"]["extra_decodes"]) == 26
    assert int(metrics["route_lookahead"]["tag_parents"]) == 2268
    assert int(metrics["route_lookahead"]["fallback_parents"]) == 47
    assert metrics["w115_marker"]["marker_groups"] == 130002559268
    assert metrics["w114_stop_hist_credit"]["configured_credit_le_ceiling"] is True
    assert metrics["w117_tag_fallback"]["fallback_lines_match_counter"] is True
    assert metrics["w117_tag_fallback"]["fallback_lines_all_action_exact"] is True
    assert metrics["w115_marker"]["pool_bytes"] == 707355168
    assert metrics["w115_marker"]["peak_bytes_all_tags"] <= 707355168
    print("W118_DEFAULT_FULL_100G_GATE_PASS "
          "identity=git98e291a1+dirtyfalse+bundle4eff945b+binc09b69e8 "
          "command=ordinary_default_no_private_env_flags "
          f"pin={PIN[:16]} size={SIZE} rc=0 cmp_rc=0 "
          "geometry=groups512/workers256/lanes256 slots22104849 target16579293 "
          "wide=ACTIVE pool=team256 lookahead=L128/G3/bin513 paged=1 shared_plan=1 "
          f"route_builds=1 jobs={JOBS} bands_in=1404 frontier_reserved=6898 frontier_peak=737 "
          f"route_wall_s={metrics['route_build']['wall_s']:.3f} "
          f"route_maxrss_kib={metrics['route_build']['maxrss_kib']} "
          "w85_release=mapped/window2GiB/refine_map/stage_out0 "
          "w60=compact+dictionary_typemeta columns_identical_w92=1 "
          "w68_lift_slab=complete1/evictions0/reloads0 "
          f"w71_lift_expand={metrics['lift_time']['expand']}s/expand_team_sum{metrics['lift_time']['expand_team_sum']}/expand_lanes_max32 "
          f"lift_total={metrics['lift_time']['total']}s "
          f"w75_vocab=payload_spool0/vocab{metrics['prep_breakdown_s']['vocab']:.3f}s "
          f"root_census={metrics['route_phases']['root_census_s']}s "
          "w79_route=root_map1/rung128/lanes256/refine_map{batches}/stage_out0/threads_min{thr} ".format(
              batches=occ['refine_encode_map_batches'], thr=occ['refine_encode_threads_min'])
          + "w80_view=census{census:.3f}s/root_workers8 ".format(census=num(view['census_s']))
          + f"w81_w89=tiles{W82_TILES}/active_slots32/pipe512K/expand_threads256 "
          "w62_order=once10171/run0/rows100000000000 job_pipeline=1 "
          "one_expansion=checked512/primary_wires512/fallback0/position_reads0 row_expansions=1 "
          "w70_fragment=v3_512/512_m13_24B "
          f"w84_w91_m1=mode_direct/direct{direct['direct_blocks']}/seam{direct['seam_blocks']}/dir{M1_DIR_BYTES}/block_count0 "
          "w72_carry=compact512/4268032B/no_duplicates "
          + "w73_fold=credit{credit}/workers16/spill0/list_transport ".format(credit=ft['credit_bytes'])
          + "w74_fanin=fd_cache64/opens{opens}/evictions{evict}/hits{hits}/block7680/credit503316480/depth2 ".format(
              opens=cm['fd_cache_opens'], evict=cm['fd_cache_evictions'], hits=cm['fd_cache_hits'])
          + "chunks=369287/38403890676 raw=24185339204 "
          "contexts=512/512_text_at_calls0 journal=v4/chi-only/tail-v2/512_groups "
          f"wall_full_s={metrics['wall_epoch_s']} prep_s={metrics['prep_wall_s']:.3f} "
          f"range_fragment_s={metrics['range_fragment_portion_wall_s']:.3f} "
          f"wires_run_s={metrics['session_phases']['wires_s']:.3f} "
          f"vs_w92={metrics['comparison']['full_vs_w92']:.4f}x "
          f"vs_w82={metrics['comparison']['full_vs_w82']:.4f}x "
          f"vs_w76={metrics['comparison']['full_vs_w76']:.4f}x "
          f"vs_w109={metrics['comparison']['full_vs_w109']:.4f}x "
          f"vs_one_day={metrics['comparison']['full_vs_one_day_6606']:.4f}x "
          f"gap_vs_one_day_s={metrics['comparison']['full_gap_vs_one_day_6606_s']} "
          f"one_day_claimed={int(metrics['wall_epoch_s'] <= 6606)} "
          f"w110=run_position_reads{metrics['w110_wires_run']['run_position_reads']}/Q8 "
          f"w111=refine_decode_passes{metrics['w111_route_refine']['refine_decode_chunk_passes']}/tasks{metrics['w111_route_refine']['refine_decode_chunk_tasks']} "
          f"w112=lift_ranges{metrics['w112_prep_residual']['lift_ranges']}/waves{metrics['w112_prep_residual']['lift_waves']} "
          f"w114_stop_hist={metrics['w114_stop_hist_credit']['stop_hist_unit']}B "
          f"w117_tag_peak={metrics['route_lookahead']['tag_peak']}B/fallback_parents{metrics['route_lookahead']['fallback_parents']}/tag_parents{metrics['route_lookahead']['tag_parents']} "
          f"w115_marker_peak={metrics['w115_marker']['peak_bytes_all_tags']}B/cap{metrics['w115_marker']['pool_cap_bytes']}B "
          f"rss_peak_kib={metrics['maxrss_kib']}/rss_sampled_peak_kib={metrics['rss_peak_sampled_kib']}/pss_samples{metrics['pss_samples']} "
          f"vs_w113={metrics['comparison']['full_vs_w113']:.4f}x "
          f"load_peak={metrics['load']['peak']:.2f}")


if __name__ == "__main__":
    main()
