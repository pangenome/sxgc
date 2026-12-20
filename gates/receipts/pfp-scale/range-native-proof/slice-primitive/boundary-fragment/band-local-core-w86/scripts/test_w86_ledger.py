#!/usr/bin/env python3
"""Unit checks for the W86 accounting and prototype summary (no heavy runs)."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import w86_ledger as L  # noqa: E402

RECEIPT = HERE.parent
W83_LEDGER = L.ROOT / L.W83_LEDGER
RECEIPT_SUMMARY = RECEIPT / "metrics" / "summary.json"
RECEIPT_LEDGER = RECEIPT / "metrics" / "w86-accounting.json"


def run_checks(summary_path, ledger_path, w83_path):
    summary = json.loads(Path(summary_path).read_text())
    w83 = json.loads(Path(w83_path).read_text())
    led = json.loads(Path(ledger_path).read_text()) if Path(ledger_path).is_file() else None
    built = L.build(summary, w83)
    checks = 0
    t = built["w83_target"]

    # W83 target accounting reconciliation
    assert t["no_store_union_100g_bytes"] == 410_103_771_226
    assert abs(t["no_store_union_100g_ratio"] - 4.10103771226) < 1e-9
    assert t["no_store_union_pile_bytes"] == 5_271_836_185_330
    assert abs(t["no_store_union_pile_ratio"] - 4.030733143205572) < 1e-9
    assert t["no_store_union_100g_bytes"] == sum(
        r["bytes_100g"] for r in w83["target_no_store_100g"]
        if r["category"] != "output_memo")
    assert t["no_store_union_pile_bytes"] == sum(
        r["bytes_pile"] for r in w83["target_no_store_100g"]
        if r["category"] != "output_memo")
    assert t["shared_uniform_100g_bytes"] == 628_552_828_458
    assert t["shared_mixed_100g_bytes"] == 572_296_652_330
    assert t["shared_pile_bytes"] == 8_129_763_363_378
    assert t["shared_uniform_100g_bytes"] > t["shared_mixed_100g_bytes"] > \
        t["no_store_union_100g_bytes"]
    assert t["band_windows"]["local_postings_window"]["100g"] == 1_752_766_659
    assert t["band_windows"]["local_postings_window"]["pile"] == 1_752_766_659
    assert t["band_windows"]["selection_window"]["100g"] == 5_684_348_440
    assert t["band_windows"]["rank_inline_window"]["100g"] == 67_108_864
    assert t["band_windows"]["local_wires_window"]["100g"] == 7_668_355
    assert t["band_window_sum_100g"] == 5_684_348_440 + 100_590_563 + \
        1_752_766_659 + 67_108_864 + 7_668_355
    assert t["band_windows_added_cost_100g"] > 0
    assert t["removed_global_view_100g"] == 74_363_693_677
    assert t["removed_global_posting_net_100g"] == 160_619_609_850
    assert t["w61_shared_store"]["uniform_100g"] == 218_515_972_096
    assert t["w61_shared_store"]["mixed_100g"] == 162_259_795_968
    assert t["w61_shared_store"]["pile"] == 2_857_991_749_632
    checks += 22

    # Prototype summary checks (measured 100 MB slice)
    pr = summary["prototype_100m"]
    p = built["prototype_100m"]
    assert summary["result"] == "pass"
    assert p["fixture_row_sha_equal"] and p["fixture_route_exact"]
    assert summary["fixture"]["route"]["oracle"]["bands"] == "11"
    assert p["selection_files"] == 12
    assert p["selection_compact_bytes"] == 145_032_347
    assert p["route_12_bands"]["passes"] == 2
    assert p["route_12_bands"]["oracle_all_exact"]
    assert p["route_12_bands"]["w59_band_counts_equal"]
    assert p["route_12_bands"]["route_hits"] == p["route_12_bands"]["records"] \
        == 35_813_591
    assert p["route_12_bands"]["records"] == 35_813_591
    assert p["route_12_bands"]["selected_ranks"] == 25_862_317
    assert p["route_12_bands"]["groups"] == 23_735_396
    assert p["route_12_bands"]["rmq_values"] == 52_963_802
    assert p["route_12_bands"]["record_bytes_min"] == 573_017_456
    assert p["route_12_bands"]["group_bytes_min"] == 496_679_960
    assert p["route_12_bands"]["raw_cache_credit_bytes"] == 67_108_864
    assert p["route_12_bands"]["raw_page_loads"] > 0
    assert p["route_12_bands"]["total_s"] > 0
    assert p["emit_band0"]["pin_equal"]
    assert p["emit_band0"]["row_sha256"] == \
        "b9715e7e835550f692f430e9d541c528d448bfcfb230990b63bddb62965a9be5"
    assert p["emit_band0"]["rows"] == 9_867_574
    assert p["emit_band0"]["descriptors"] == 9_368_841
    assert p["emit_band0"]["posting_extent"] == 6_587_064
    assert p["emit_band0"]["local_view_bytes"] <= \
        p["emit_band0"]["baseline_local_view_bytes"]
    assert p["emit_band0"]["baseline_emit_lce_calls"] - \
        p["emit_band0"]["emit_lce_calls"] == 2_289_865 - 1
    assert p["emit_band1"]["pin_equal"]
    assert p["emit_band1"]["row_sha256"] == \
        "771dcd345177169485e4c842920d4cb71ba8590e98d4df93e3ec3ddf1cd65e9c"
    assert p["emit_band1"]["row_base"] == 9_867_574
    assert p["emit_band1"]["run_base"] == 5_021_219
    assert p["writer_band0"]["group_bytes"] == 10_887_768
    assert p["writer_band0"]["chi_raw_bytes"] == 31_983_544
    assert p["writer_band0"]["carry_bytes"] == 16_552
    assert p["writer_band0"]["chi_chunks_bytes"] == 3_284_127
    assert p["writer_band0"]["tail_bytes"] == 1_037_656
    assert p["writer_band0"]["carry_run_base"] == 5_021_219
    assert p["writer_band0"]["artifacts_equal_baseline"]
    assert p["writer_band0"]["chi_chunks_equal_convert"]
    assert p["writer_band1"]["group_bytes"] == 13_463_424
    assert p["writer_band1"]["chi_raw_bytes"] == 44_340_944
    assert p["writer_band1"]["carry_run_base"] == 11_966_874
    assert p["writer_band1"]["carry_fixes"] == 164
    assert p["refusals"] == 7
    assert p["product_tree_diff"] == []
    checks += 41

    # Window / scaling reconciliation against the W83 target
    c = built["comparison"]
    assert c["shared_passes"] == 2
    assert c["per_band_independent_passes_w59"] == 12
    assert c["pass_reduction_factor"] == 6.0
    assert c["shared_stream_bytes"] == 101_456_992
    assert c["per_band_independent_stream_bytes_w59"] == 608_741_952
    assert abs(c["stream_reduction_factor"] - 6.0) < 1e-9
    assert 45.0 <= c["view_bytes_per_row_measured"] <= 55.0
    assert abs(c["view_bytes_per_row_w53_reference"] - 53.0) < 1e-9
    assert 0.85 <= c["local_posting_ratio_vs_target"] <= 1.15, \
        c["local_posting_ratio_vs_target"]
    assert c["band0_local_posting"] == 6_587_064
    assert c["band0_local_view_bytes"] == p["emit_band0"]["local_view_bytes"]
    assert c["global_view_100m_oracle"] == 58_258_522
    assert c["global_posting_100m_oracle"] == 115_373_840
    assert c["closure_min_bytes_total_100m"] == \
        p["route_12_bands"]["record_bytes_min"] + \
        p["route_12_bands"]["group_bytes_min"]
    assert c["route_replaces_shared_store"]["avoided_uniform_100g"] == \
        218_515_972_096
    assert c["route_removes_global_100g"]["no_store_union_bytes"] == \
        410_103_771_226
    assert c["route_removes_global_pile"]["no_store_union_ratio"] > 4.0
    assert built["residual_ram_and_blockers"][
        "marks_full_universe_bytes_at_100g_projection"] == 397_250_000
    checks += 21

    if led is not None:
        assert led == built, "receipt ledger json differs from fresh computation"
        checks += 1
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", type=Path, default=RECEIPT_SUMMARY)
    ap.add_argument("--ledger", type=Path, default=RECEIPT_LEDGER)
    ap.add_argument("--w83-ledger", type=Path, default=W83_LEDGER)
    a = ap.parse_args()
    n = run_checks(a.summary, a.ledger, a.w83_ledger)
    print(f"W86_LEDGER_TEST_PASS checks={n}")


if __name__ == "__main__":
    main()
