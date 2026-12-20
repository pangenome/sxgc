#!/usr/bin/env python3
"""Unit checks for the W87 accounting and fold summary (no heavy runs)."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import w87_ledger as L  # noqa: E402

RECEIPT = HERE.parent
W83_LEDGER = L.ROOT / L.W83_LEDGER
RECEIPT_SUMMARY = RECEIPT / "metrics" / "summary.json"
RECEIPT_LEDGER = RECEIPT / "metrics" / "w87-accounting.json"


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
    assert t["removed_global_view_100g"] == 74_363_693_677
    assert t["removed_global_posting_net_100g"] == 160_619_609_850
    assert t["w61_shared_store"]["uniform_100g"] == 218_515_972_096
    assert t["w61_shared_store"]["mixed_100g"] == 162_259_795_968
    assert t["w61_shared_store"]["pile"] == 2_857_991_749_632
    checks += 21

    pr = summary["prototype_100m"]
    p = built["prototype_100m"]
    assert summary["result"] == "pass"
    assert p["fixture_row_sha_equal"] and p["fixture_route_exact"]
    assert p["fixture_metadata_equal"]
    assert summary["fixture"]["route"]["oracle"]["bands"] == "11"
    assert p["fixture_bands"] == 11
    assert p["fixture_route_chunk_bytes_peak"] <= 1_048_576
    assert p["selection_files"] == 12
    assert p["selection_compact_bytes"] == 145_032_347
    r = p["route_12_bands"]
    assert r["passes"] == 2
    assert r["chunk_ranks"] == 262_144 and r["chunk_count"] == 13
    assert r["chunks_processed"] == 26 and r["stream_scans"] == 26
    assert r["oracle_all_exact"] and r["w59_band_counts_equal"]
    assert r["selected_ranks"] == 25_862_317
    assert r["base_ranks"] == 30_018_513
    assert r["extra_only"] == 5_795_078
    assert r["records"] == 35_813_591
    assert r["groups"] == 23_735_396
    assert r["rmq_values"] == 52_963_802
    assert r["chunk_event_size"] == 56
    assert r["chunk_event_bytes_peak"] == 14_680_120
    assert r["chunk_mask_bytes_peak"] == 2_097_160
    assert r["chunk_bytes_peak"] == 16_777_280
    assert r["chunk_credit_bytes"] == 67_108_864
    assert r["chunk_bytes_peak"] <= r["chunk_credit_bytes"]
    assert r["metadata_bytes"] == 5_681_107_296
    assert r["metadata_reserved"] == r["metadata_bytes"]
    assert r["metadata_total_rows"] == 100_000_504
    assert r["lce_calls"] == 3_170_530
    assert r["lce_bytes"] == 135_238_448
    assert r["raw_cache_credit_bytes"] == 67_108_864
    assert r["raw_page_loads"] > 0 and r["total_s"] > 0
    assert p["refusals"] == 9
    assert p["product_tree_diff"] == ""
    checks += 38

    # open/middle/final row pins, local postings/View bytes and artifacts
    e0, e1, e11 = p["emit_band0"], p["emit_band1"], p["emit_band11"]
    assert e0["row_sha256"] == \
        "b9715e7e835550f692f430e9d541c528d448bfcfb230990b63bddb62965a9be5"
    assert e1["row_sha256"] == \
        "771dcd345177169485e4c842920d4cb71ba8590e98d4df93e3ec3ddf1cd65e9c"
    assert e11["row_sha256"] == \
        "3b36caea70c8ce3a8cade2f11bcec54650cfc96775ac9c1e790b5d3f863896a5"
    assert e0["rows"] == 9_867_574 and e1["rows"] == 9_918_952 and \
        e11["rows"] == 3_101_100
    assert e0["row_base"] == 0 and e1["row_base"] == 9_867_574 and \
        e11["row_base"] == 96_899_404
    assert e0["run_base"] == 0 and e1["run_base"] == 5_021_219 and \
        e11["run_base"] == 37_645_635
    assert e0["local_view_bytes"] == 496_209_800
    assert e1["local_view_bytes"] == 510_075_744
    assert e11["local_view_bytes"] == 341_931_992
    assert e0["posting_extent"] == 6_587_064
    assert e1["posting_extent"] == 6_721_328
    assert e11["posting_extent"] == 2_435_232
    assert e0["marks_bytes"] == 402_632 and e1["marks_bytes"] == 402_632 and \
        e11["marks_bytes"] == 402_632
    assert e0["fold_chunk_bytes_peak"] == 16_777_280
    assert e0["fold_stream_scans"] == 26 and e1["fold_stream_scans"] == 26
    assert e0["fold_lce_calls"] == 3_044_104
    assert e1["fold_lce_calls"] == 3_050_363
    assert e11["fold_lce_calls"] == 2_216_798
    assert e0["writer_group_bytes"] == 10_887_768
    assert e0["writer_chi_raw_bytes"] == 31_983_544
    assert e0["writer_carry_bytes"] == 16_552
    assert e0["writer_chi_chunks_bytes"] == 3_284_127
    assert e0["writer_tail_bytes"] == 1_037_656
    assert e0["writer_carry_run_base"] == 5_021_219 and e0["writer_runs"] == 5_021_219
    assert e1["writer_group_bytes"] == 13_463_424
    assert e1["writer_chi_raw_bytes"] == 44_340_944
    assert e1["writer_carry_bytes"] == 21_800
    assert e1["writer_chi_chunks_bytes"] == 4_241_456
    assert e1["writer_tail_bytes"] == 1_230_136
    assert e1["writer_carry_run_base"] == 11_966_874
    assert e1["writer_runs"] == 6_945_655 and e1["writer_m13_fixes"] == 164
    assert e11["writer_group_bytes"] == 2_128_328
    assert e11["writer_chi_raw_bytes"] == 6_137_608
    assert e11["writer_carry_bytes"] == 72_616
    assert e11["writer_chi_chunks_bytes"] == 862_759
    assert e11["writer_tail_bytes"] == 359_960
    assert e11["writer_carry_run_base"] == 38_647_521
    assert e11["writer_runs"] == 1_001_886 and e11["writer_m13_fixes"] == 1752
    for e in (e0, e1, e11):
        assert e["w33_artifact_sha_equal"]
        assert e["fold_total_s"] > 0 and e["emit_total_s"] > 0
    checks += 53

    # Fold vs W86 prototype and W83 target reconciliation
    c = built["comparison"]
    assert c["closure_vectors_w86_100m_bytes"] == 1_719_052_368
    assert c["closure_vectors_w87_100m_bytes"] == 0
    assert c["closure_vectors_avoided_bytes"] == 1_719_052_368
    assert c["band0_closure_vectors_w86_bytes"] == 148_121_856
    assert c["band0_closure_vectors_w87_bytes"] == 0
    assert c["type_mask_w86_100m_bytes"] == 21_515_736
    assert c["type_mask_w87_100m_bytes"] == 0
    assert c["per_band_bitsets_w86_100m_bytes"] == 9_511_872
    assert c["per_band_bitsets_w87_100m_bytes"] == 0
    assert c["chunk_mask_bytes_peak"] == 2_097_160
    assert c["chunk_event_bytes_peak"] == 14_680_120
    assert c["projected_100g_bitsets_eliminated"] == 50_729_984_000.0
    assert c["projected_100g_type_mask_eliminated"] == 21_515_736_000.0
    assert c["projected_100g_masks_eliminated_total"] == 72_245_720_000.0
    assert c["projected_100g_chunk_mask_replacement"] == 2_097_160
    assert c["shared_lce_calls"] == r["lce_calls"]
    assert c["w86_per_band_lce_calls"] == 34_850_722
    assert 10.0 < c["lce_call_reduction_factor"] < 12.0
    assert 10.0 < c["lce_byte_reduction_factor"] < 11.0
    assert 11.0 < c["lce_page_load_reduction_factor"] < 12.0
    assert c["lce_credit_bytes"] == 67_108_864
    assert c["stream_scans_lab"] == 26 and c["stream_scans_w86"] == 2
    assert c["stream_bytes_lab"] == 1_318_940_896
    assert c["stream_bytes_w86"] == 101_456_992
    assert c["lab_chunk_rescan_factor"] == 13.0
    assert c["production_rank_order_projected_passes"] == 2
    assert c["production_rank_order_projected_stream_bytes"] == 101_456_992
    assert abs(c["view_bytes_per_row_band0"] - 50.28690942677501) < 1e-9
    assert c["view_bytes_per_row_w53_reference"] == 53.0
    assert e0["local_view_bytes"] == c["band0_local_view_bytes"]
    assert e0["posting_extent"] == c["band0_local_posting"]
    assert 0.90 <= c["local_posting_ratio_vs_target"] <= 1.10
    assert c["local_posting_window_target_64_bands"] == 1_752_766_659
    assert c["ring_metadata_bytes_12_bands"] == 5_681_107_296
    assert c["ring_metadata_credit_bytes"] == 192 << 30
    assert c["ring_metadata_credit_admits_64x40m"]
    assert c["ring_metadata_64_band_window"] < c["ring_metadata_credit_bytes"]
    assert c["no_persisted_shared_store"]
    assert c["no_global_view_or_postings"]
    assert c["no_temp_or_spool_file"]
    assert c["no_random_raw_rmw"]
    assert c["route_replaces_shared_store"]["avoided_uniform_100g"] == \
        218_515_972_096
    assert c["route_replaces_shared_store"]["avoided_mixed_100g"] == \
        162_259_795_968
    assert c["route_replaces_shared_store"]["avoided_pile"] == 2_857_991_749_632
    assert c["route_removes_global_100g"]["no_store_union_bytes"] == \
        410_103_771_226
    assert c["route_removes_global_pile"]["no_store_union_ratio"] > 4.0
    assert c["marks_bytes_band0"] == 402_632
    assert c["marks_full_universe_bytes_at_100g_projection"] == 397_250_000
    checks += 45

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
    print(f"W87_LEDGER_TEST_PASS checks={n}")


if __name__ == "__main__":
    main()
