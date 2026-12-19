#!/usr/bin/env python3
"""Verify W47 receipt identity, preflight pins/policy, metrics, compare tables and artifacts."""
import argparse, json
from pathlib import Path

GIT = "09011d7461ad51441bb655ff179265fd5b445cbe"
BUNDLE = "759d34eb78392c5c994d3f2feb1024f8eac8bfa0d4ebd9974856786637226c58"
SOURCE_SHA = "99b4bf1c338bb6cd17a59b7efe9f14e1ee45ccc6276a035243ced27ce9c7ff98"
XSA = "291bbc7d4621dd07ab47c23e65d4bf655182458b6a2d0c2f09a5d002b5889ae7"
CHI = "2431fc88191cba84c7f726cb0bd0c11ddd9b4d5d5a264b284e732ee9519ce84a"
PINS = {
    "preflight-100m": ("ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
                       "d61977ca152c389a30a807ef5a6fee432b1facff0b3333f951665e9d3b996095",
                       "20bef2bebcf4e64ec36db4613ed15b9c0c2ccc400ac4a96fb75ad635d3fd1334"),
    "preflight-1g": ("5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
                     "d049b88a34e48a46e198ab530474937333fbf5f4d64c4cda1294b2e4cfc55a0d",
                     "20b8b5ec3feb3e75a7db2fd4851debde39a9bffced02715f7d2b6119f95daee6"),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt", type=Path, required=True)
    a = ap.parse_args()
    R = a.receipt

    # identity
    v = json.loads((R / "identity/version.json").read_text())
    assert v["git"]["sha"] == GIT and v["git"]["dirty"] is False, v["git"]
    assert v["bundle"] == BUNDLE and v["source_sha256"] == SOURCE_SHA
    assert (R / "identity/xsa.sha256").read_text().split()[0] == XSA
    bv = (R / "identity/bundle-verify-gated.txt").read_text()
    assert f"manifest_sha256 {BUNDLE}" in bv and "files_checked 49" in bv
    assert "mismatches []" in bv and "manifest_matches_expected True" in bv
    assert f"manifest_git {{'dirty': False, 'sha': '{GIT}'}}" in bv
    assert "CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400 refusals=22" in \
           (R / "identity/chi-unit-selftest.stdout.log").read_text()
    assert (R / "identity/chi_witness_chunks_test.sha256").read_text().split()[0] == CHI
    bt = (R / "identity/build-gated.time.txt").read_text()
    assert "Elapsed (wall clock) time (h:mm:ss or m:ss): 4:24.36" in bt and "Exit status: 0" in bt
    assert (R / "identity/git-status-before.txt").read_text().strip() == ""
    assert (R / "identity/git-head.txt").read_text().strip() == GIT
    assert "PFP_WIDE_LANE_ACCOUNTING=1" in (R / "logs/command.sh").read_text()

    # preflights
    pj = json.loads((R / "metrics/preflights.json").read_text())["preflights"]
    assert len(pj) == 2
    by = {p["arm"]: p for p in pj}
    for arm, (pin, plan, trailer) in PINS.items():
        p = by[arm]
        assert p["pin"] == pin and p["pin_exact"] and p["rc"] == 0
        assert p["plan_sha"] == plan and p["trailer_sha"] == trailer
        assert p["workers"] == 256 and p["lanes"] == 256
        assert p["wide_lane_policy_lines"] == 1
        assert p["wide_lane_policy_mode"] == "one_thread_per_lane"
        assert p["construction_policy_lines"] == 1
        assert p["construction_policy_frontier_source"] == "adaptive"
        assert p["construction_policy_page_source"] == "adaptive"
        assert p["construction_frontier_reserved"] == p["construction_policy_frontier_frames"]
        assert p["construction_frontier_peak"] <= p["construction_frontier_reserved"]
        assert p["contexts_total"] == p["contexts_text_at_zero"]
        assert p["journal_format"] == "xsa-range-fragment-v4" and p["journal_state"] == "complete"
        assert p["journal_writer_mode"] == "chi-only" and p["journal_tail_contract"] == "xsa-range-tail-v2"
        assert p["journal_groups_count"] == p["contexts_total"]
        assert p["grid_checked"] == p["contexts_total"]
        assert p["dir_plan_builds"] == 1 and p["dir_plan_adopts"] == 256
        assert p["shared_plan_publishes"] == 1
        w45 = p["w45_baseline"]
        assert w45["pin"] == pin and w45["plan_sha"] == plan
        if arm == "preflight-100m":
            assert w45["slots_prelim"] == 16792295 and w45["slots_final"] == 13889911
        else:
            assert w45["slots_prelim"] == 11294720 and w45["slots_final"] == 11177067
        assert w45["construction_frontier_reserved"] == 4096
        w46 = p["w46_baseline"]
        assert w46["pin_ok"] and w46["plan_sha"] == plan
        assert w46["slots_prelim"] == p["slots_prelim"]
        assert w46["slots_final"] == p["slots_final"]
        assert w46["capacity_target"] == p["capacity_target"]
        assert w46["target_effective"] == p["target_effective"]
        assert w46["construction_frontier_reserved"] == p["construction_frontier_reserved"]
        assert w46["construction_frontier_peak"] == p["construction_frontier_peak"]
        assert w46["construction_cache_pages"] == p["construction_cache_pages"]
        assert w46["construction_window_credit_bytes"] == p["construction_window_credit_bytes"]
        assert w46["construction_work_credit_bytes"] == p["construction_work_credit_bytes"]
        assert w46["parallel_pool"] == p["parallel_pool"]
        assert w46["rc"] == 0
    p100, p1g = by["preflight-100m"], by["preflight-1g"]
    assert (p100["size"], p100["slots_prelim"], p100["slots_final"], p100["target_effective"]) == (
        91598584, 22155777, 19449922, 400000)
    assert p100["capacity_target"] == 16616832
    assert (p100["chunk_header_raw_sum"], p100["chunk_count_sum"], p100["chunk_bytes_sum"]) == (
        29716347, 721, 43552205)
    assert (p100["construction_frontier_reserved"], p100["construction_frontier_peak"],
            p100["parallel_fallback"], p100["construction_mode"]) == (1690, 50, True, "serial")
    assert (p100["construction_cache_pages"], p100["construction_window_credit_bytes"],
            p100["construction_work_credit_bytes"]) == (4, 5259264, 8998960)
    assert (p1g["size"], p1g["slots_prelim"], p1g["slots_final"], p1g["target_effective"]) == (
        846903896, 22105725, 22104955, 4000000)
    assert p1g["capacity_target"] == 16579293
    assert (p1g["chunk_header_raw_sum"], p1g["chunk_count_sum"], p1g["chunk_bytes_sum"]) == (
        283296927, 4551, 415620908)
    assert (p1g["construction_frontier_reserved"], p1g["construction_frontier_peak"],
            p1g["parallel_pool"], p1g["parallel_fallback"], p1g["construction_mode"]) == (
        2182, 55, "256", False, "wave")
    assert (p1g["construction_cache_pages"], p1g["construction_window_credit_bytes"],
            p1g["construction_work_credit_bytes"]) == (4, 5259264, 47864352)
    for arm in by:
        d = R / "logs" / arm
        for fn in ("contexts.txt", "chunks.txt", "journal.json", "stages.stderr",
                   "plan-trailer.sha256", "command.sh"):
            assert (d / fn).is_file(), (arm, fn)
    for d in ("preflight-100m", "preflight-1g"):
        cmd = (R / "logs" / d / "command.sh").read_text()
        assert "PFP_WIDE_LANE_ACCOUNTING=1" in cmd
        assert "PFP_ROUTE_POOL=" not in cmd and "PFP_ROUTE_CONSTRUCTION_FRONTIER=" not in cmd
    assert (R / "logs/preflight-common/load-before.txt").is_file()
    assert (R / "logs/preflight-common/free-before.txt").is_file()

    # full gate metrics / verification
    m = json.loads((R / "metrics/metrics.json").read_text())
    assert m["rc"] == 0 and m["route_build_count"] == 1
    assert m["wall_s"] == 12145.0 and m["cpu_s"] == 1368192.7
    assert abs(m["avg_cores"] - 112.65481268011527) < 1e-6
    assert m["maxrss_kib"] == 445751884
    assert m["pss_peak_kib"] == 445813416 and m["pss_anon_peak_kib"] == 248411240
    assert m["pss_file_peak_kib"] == 213410305
    assert m["work_disk_bytes"] == 114312836871 and m["output_bytes"] == 69146841904
    assert m["retained_work_output_bytes"] == 183459678775
    assert m["sample_load1_peak"] == 268.09
    assert m["free_nvme1n1_min_sample"] == 7534179610624
    assert m["chunk_selfcheck_pass"] and m["chunk_verify_matched_exact"] == 111
    assert m["chunk_convert_matched_byte_identical"] == 111
    assert m["boundary_identical_vs_w37"] == 111 and m["boundary_differ_vs_w37"] == 401
    plan_sha = "d2c1b61de2b5f0f665d4cde008ccc90f26e15d598e2de25b6b03d92b114d8ea8"
    trailer_sha = "ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b"
    assert m["plan_sha"] == plan_sha and m["trailer_sha"] == trailer_sha
    assert m["plan_bytes"] == 50180 and m["trailer_bytes"] == 2305821176
    assert m["wide_lane_policy_lines"] == 1 and m["construction_policy_lines"] == 1
    assert m["wide_lane_policy"]["mode"] == "one_thread_per_lane"
    assert m["wide_lane_policy"]["pool_lanes"] == "256"
    assert m["construction_policy"]["frontier_source"] == "adaptive"
    assert m["construction_policy"]["frontier_frames"] == "6898"
    assert m["construction_policy"]["cache_pages"] == "6"
    assert m["construction_policy"]["window_credit_bytes"] == "7888896"
    assert m["construction_policy"]["work_required_bytes"] == "48090720"
    assert m["construction_final"]["frontier_reserved"] == "6898"
    assert m["construction_final"]["frontier_peak"] == "737"
    assert m["construction_final"]["cache_pages"] == "6"
    assert m["construction_final"]["window_credit_bytes"] == "7888896"
    assert m["construction_final"]["work_credit_bytes"] == "48090720"
    assert m["parallel"]["team"] == "256" and m["parallel"]["pool"] == "256"
    assert m["parallel"]["fallback"] == "0"
    assert m["route_directory_final"]["digest"] == "667bf1b005d9a256"
    assert m["route_directory_final"]["plan_builds"] == "1"
    assert m["route_directory_final"]["plan_adopts"] == "512"
    assert m["shared_plan"]["publishes"] == "1"
    assert m["pool"]["slot_cap"] == "22104849" and m["plan_capacity"]["target"] == "16579293"
    ver = (R / "logs/verification.txt").read_text()
    assert "FULL_100G_WIDE256_ACCOUNTING_GATE_PASS" in ver
    assert "pin=312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542" in ver
    assert "frontier_source=adaptive frontier_reserved=6898 frontier_peak=737" in ver
    assert "pool=team256" in ver and "cache_pages=6 window_credit=7888896 work_credit=48090720" in ver
    assert "matched_canonical_verify=111/111" in ver and "matched_w45_byte_identical=49/49" in ver
    assert "global_canonical_cmp=0" in ver

    # compare W37 / W45 / W47
    comp = (R / "metrics/compare-w37-w45.tsv").read_text().splitlines()
    rows = {}
    for line in comp[1:]:
        t = line.split("\t")
        if t:
            rows[t[0]] = t
    def val(k):
        return rows[k][1], rows[k][2], rows[k][3]
    assert val("pool.slot_cap") == ("18191360", "11160739", "22104849")
    assert val("jobs") == ("12372", "20030", "10171")
    assert val("plan_capacity.target") == ("13682832", "8471040", "16579293")
    assert val("directory_final.digest") == ("e5f76391bf55e84e", "69f07e9432c78fa5", "667bf1b005d9a256")
    assert val("parallel.pool") == ("64", "256", "256")
    assert val("construction_final.frontier_reserved") == ("1024", "4096", "6898")
    assert val("construction_final.frontier_peak") == ("902", "1487", "737")
    assert val("construction_final.cache_pages") == ("8", "8", "6")
    assert val("construction_final.window_credit_bytes") == ("2654208", "10518528", "7888896")
    assert val("construction_final.work_credit_bytes") == ("12109056", "47956224", "48090720")
    assert val("construction_final.bands_in") == ("1566", "2058", "1404")
    assert val("construction_final.bands_out") == ("12372", "20030", "10171")
    assert val("route_phases.max_depth") == ("619", "792", "555")
    assert val("route_phases.refine_parents") == ("3053", "4953", "2315")
    assert val("construction_policy.frontier_source") == ("", "", "adaptive")
    assert val("construction_policy.frontier_frames") == ("", "", "6898")
    assert val("plan.range_boundary_identical_vs_w47") == ("111/512", "49/512", "512")
    assert rows["budget.vs_6606s"][3] == "1.8385"
    assert rows["budget.wires_run_vs_6606s"][3] == "1.1605"
    assert rows["budget.vs_w37_wall"][3] == "0.789"
    assert rows["budget.vs_w45_wall"][3] == "0.8487"

    # files
    for rel in ("README.md", "logs/verify/chunk-selfcheck.txt", "logs/verify/range-boundary-diff-w37.tsv",
                "logs/verify/range-boundary-diff-w45.tsv", "logs/verify/matched-w37-byte-identical.txt",
                "logs/verify/matched-w45-byte-identical.txt", "logs/verify/index.sha256",
                "logs/verify/cmp.txt", "logs/verify/plan-trailer.sha256", "logs/samples.tsv",
                "logs/pss-samples.tsv", "logs/arm-time.txt", "logs/arm-stderr.log",
                "logs/verify/range-boundary-summary.txt", "logs/verify/chunk-verify-matched.txt",
                "logs/verify/chunk-convert-matched.txt", "logs/verify/chunk-selfcheck.rc",
                "logs/journal.json", "logs/groups.ndjson", "logs/range-plan.txt",
                "logs/contexts.txt", "logs/chunks.txt", "logs/command.sh",
                "logs/load-before-arm.txt", "logs/free-before-arm.txt", "logs/mem-before-arm.txt"):
        assert (R / rel).is_file(), rel
    print("W47_RECEIPT_PASS identity=09011d74+bundle759d34eb+bin291bbc7d "
          "preflights=ee8d83b1+d61977ca and 5aa10bac+d049b88a exact wide_lane_adaptive=1690/2182 "
          "full=rc0+pin312958d1+cmp0+plan"+plan_sha[:8]+"+trailer"+trailer_sha[:8]+
          " full_wide=pool256+frontier_reserved6898+frontier_peak737+cache6+window7888896+work48090720 "
          "matched_canonical=111/111 matched_w45=49/49 boundary_diff_vs_w37=401/512 chunk_selfcheck=512/512 "
          "wall=12145s=1.8385x_one_day budget_vs_w37=0.7890x budget_vs_w45=0.8487x")


if __name__ == "__main__":
    main()
