#!/usr/bin/env python3
"""Verify W45 receipt identity, preflight controls/pins, metrics and compare tables."""
import argparse, json
from pathlib import Path

GIT = "6bb40bf34f90e257d73b4e310cf6e90f062330fc"
BUNDLE = "5d7efe7113c9b691e8a751255bc93171766c85667f709f9a8bf060a6fc881423"
XSA = "95ad711dce31b13e45a45c5ea7eebebf5d5daf537ef6d92927588b922c3aef57"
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
    assert v["bundle"] == BUNDLE and v["source_sha256"] == "c927f1fe50a45282ac15ff6c889ebe102b4de926c4ffc0219caebacfe9540e34"
    assert (R / "identity/xsa.sha256").read_text().split()[0] == XSA
    bv = (R / "identity/bundle-verify-gated.txt").read_text()
    assert f"manifest_sha256 {BUNDLE}" in bv and "files_checked 49" in bv
    assert "mismatches []" in bv and "manifest_matches_expected True" in bv
    assert f"manifest_git {{'dirty': False, 'sha': '{GIT}'}}" in bv
    assert "CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400 refusals=22" in \
           (R / "identity/chi-unit-selftest.stdout.log").read_text()
    assert (R / "identity/chi_witness_chunks_test.sha256").read_text().split()[0] == CHI
    bt = (R / "identity/build-gated.time.txt").read_text()
    assert "Elapsed (wall clock) time (h:mm:ss or m:ss): 4:14.38" in bt and "Exit status: 0" in bt
    assert (R / "identity/git-status-before.txt").read_text().strip() == ""

    # preflights
    pj = json.loads((R / "metrics/preflights.json").read_text())["preflights"]
    assert len(pj) == 2
    by = {p["arm"]: p for p in pj}
    for arm, (pin, plan, trailer) in PINS.items():
        p = by[arm]
        assert p["pin"] == pin and p["pin_exact"] and p["rc"] == 0
        assert p["plan_sha"] == plan and p["trailer_sha"] == trailer
        assert p["workers"] == 256 and p["lanes"] == 256
        assert p["construction_frontier_reserved"] == 4096
        assert p["construction_frontier_peak"] <= 4096
        assert p["contexts_total"] == p["contexts_text_at_zero"]
        assert p["journal_format"] == "xsa-range-fragment-v4" and p["journal_state"] == "complete"
        assert p["journal_writer_mode"] == "chi-only" and p["journal_tail_contract"] == "xsa-range-tail-v2"
        assert p["journal_groups_count"] == p["contexts_total"]
        assert p["grid_checked"] == p["contexts_total"]
        assert p["w44_baseline"]["pin"] == pin and p["w44_baseline"]["plan_sha"] == plan
        assert p["w44_baseline"]["slots_prelim"] == p["slots_prelim"]
        assert p["w44_baseline"]["slots_final"] == p["slots_final"]
        assert p["w44_baseline"]["construction_frontier_reserved"] == 1024
        assert p["w44_baseline"]["parallel_pool"] == 64
    p100, p1g = by["preflight-100m"], by["preflight-1g"]
    assert (p100["size"], p100["slots_prelim"], p100["slots_final"], p100["target_effective"]) == (
        91598584, 16792295, 13889911, 400000)
    assert (p100["chunk_header_raw_sum"], p100["chunk_count_sum"], p100["chunk_bytes_sum"]) == (
        29716347, 721, 43552205)
    assert (p100["construction_frontier_peak"], p100["parallel_fallback"], p100["construction_mode"]) == (
        50, True, "serial")
    assert (p1g["size"], p1g["slots_prelim"], p1g["slots_final"], p1g["target_effective"]) == (
        846903896, 11294720, 11177067, 4000000)
    assert (p1g["chunk_header_raw_sum"], p1g["chunk_count_sum"], p1g["chunk_bytes_sum"]) == (
        283296927, 4551, 415620908)
    assert (p1g["construction_frontier_peak"], p1g["parallel_pool"], p1g["parallel_fallback"],
            p1g["construction_mode"]) == (55, "256", False, "wave")
    for arm in by:
        d = R / "logs" / arm
        assert (d / "contexts.txt").is_file() and (d / "chunks.txt").is_file()
        assert (d / "journal.json").is_file() and (d / "stages.stderr").is_file()
        assert (d / "plan-trailer.sha256").is_file() and (d / "command.sh").is_file()
    assert "PFP_ROUTE_POOL=256" in (R / "logs/preflight-1g/command.sh").read_text()
    assert "PFP_ROUTE_CONSTRUCTION_FRONTIER=4096" in (R / "logs/preflight-1g/command.sh").read_text()

    # full gate metrics / verification
    m = json.loads((R / "metrics/metrics.json").read_text())
    assert m["rc"] == 0 and m["route_build_count"] == 1
    assert m["wall_s"] == 14310.0 and m["cpu_s"] == 1408577.37
    assert abs(m["avg_cores"] - 98.43307966457024) < 1e-6
    assert m["maxrss_kib"] == 352541284
    assert m["pss_peak_kib"] == 352823415 and m["pss_anon_peak_kib"] == 155142576
    assert m["pss_file_peak_kib"] == 213410392
    assert m["work_disk_bytes"] == 114312640967 and m["output_bytes"] == 69146841904
    assert m["retained_work_output_bytes"] == 183459482871
    assert m["sample_load1_peak"] == 441.2
    assert m["free_nvme1n1_min_sample"] == 7713690988544
    assert m["chunk_selfcheck_pass"] and m["chunk_verify_matched_exact"] == 51
    assert m["chunk_convert_matched_byte_identical"] == 51
    assert m["boundary_identical_vs_w37"] == 51 and m["boundary_differ_vs_w37"] == 461
    ver = (R / "logs/verification.txt").read_text()
    assert "FULL_100G_WIDE256_CONTROLS_GATE_PASS" in ver
    assert "pin=312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542" in ver
    assert "frontier_reserved=4096 frontier_peak=1487" in ver
    assert "matched_canonical_verify=51/51" in ver and "global_canonical_cmp=0" in ver

    # compare W37
    comp = (R / "metrics/compare-w37.tsv").read_text().splitlines()
    rows = {}
    for line in comp[1:]:
        t = line.split("\t")
        if t:
            rows[t[0]] = t
    def val(k):
        return rows[k][1], rows[k][2]
    assert val("slot_cap") == ("18191360", "11160739")
    assert val("jobs") == ("12372", "20030")
    assert val("target") == ("13682832", "8471040")
    assert val("dir_digest") == ("e5f76391bf55e84e", "69f07e9432c78fa5")
    assert val("parallel.pool") == ("64", "256")
    assert val("construction_final.frontier_reserved") == ("1024", "4096")
    assert val("construction_final.frontier_peak") == ("902", "1487")
    assert val("construction_final.bands_in") == ("1566", "2058")
    assert val("construction_final.bands_out") == ("12372", "20030")
    assert val("wires.wires_s") == ("5637.515386", "4903.644880")
    assert val("run.wall_s") == ("5792.144719", "3462.540145")
    assert val("plan.range_boundary_identical") == ("51/512", "51/512")
    assert rows["budget.vs_6606s"][2] == "2.1662"
    assert rows["budget.wires_run_vs_6606s"][2] == "1.2665"
    assert rows["budget.vs_w37_wall"][2] == "0.9296"

    # files
    for rel in ("README.md", "logs/verify/chunk-selfcheck.txt", "logs/verify/range-boundary-diff.tsv",
                "logs/verify/matched-w37-byte-identical.txt", "logs/verify/index.sha256",
                "logs/verify/cmp.txt", "logs/verify/plan-trailer.sha256", "logs/samples.tsv",
                "logs/pss-samples.tsv", "logs/arm-time.txt", "logs/arm-stderr.log",
                "logs/verify/range-boundary-summary.txt"):
        assert (R / rel).is_file(), rel
    print("W45_RECEIPT_PASS identity=6bb40bf3+bundle5d7efe+bin95ad711d "
          "preflights=ee8d83b1+d61977ca and 5aa10bac+d049b88a exact controls=pool256+frontier4096 "
          "full=rc0+pin312958d1+cmp0+plan5afee243+trailerad23d48b "
          "full_controls=pool256+frontier_reserved4096+frontier_peak1487 "
          "matched_canonical=51/51 boundary_diff=461/512 chunk_selfcheck=512/512 "
          "wall=14310s=2.1662x_one_day budget_vs_w37=0.9296x")


if __name__ == "__main__":
    main()
