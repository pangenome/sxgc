#!/usr/bin/env python3
"""W94 accounting: inline rank-ordered PFP event producer + chunked-mask fold
vs W87/W86 measured 100 MB values and the accepted W83 no-store target ledger.
No 100 GB/Pile run is claimed; projections are linear/W83 values."""
import argparse
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "xsa").is_dir())
RECEIPT = Path(__file__).resolve().parents[1]
W83_LEDGER = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
              "disk/pile-ledger-w83/metrics/ledger.json")
W87_SUMMARY = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
               "boundary-fragment/band-local-core-w87/metrics/summary.json")

# W86 prototype constants, 100 MB / 12 active bands.
W86 = {
    "record_bytes_cols": 1_432_543_640,
    "need_rank_bytes": 286_508_728,
    "type_mask_bytes": 21_515_736,
    "base_bits_bytes": 4_755_936,
    "need_bits_bytes": 4_755_936,
    "stream_scans": 2,
    "stream_bytes": 101_456_992,
    "lce_calls": 34_850_722,
    "lce_bytes": 1_386_455_368,
    "lce_page_loads": 8_296_492,
    "lce_page_bytes": 33_982_097_532,
    "rss_bytes": 6_088_248 * 1024,
    "band0_emit_rss_bytes": 1_451_340 * 1024,
    "band0_local_view_bytes": 496_209_800,
    "band0_posting_extent": 6_587_064,
    "band0_marks_bytes": 402_632,
}
# W87 measured 100 MB values (receipt summary.json).
W87 = {
    "stream_scans": 26,
    "stream_bytes": 1_318_940_896,
    "pred_membership_probes": 135_037_584,
    "route_total_s": 42.267745,
    "route_pass1_s": 16.608616,
    "route_pass2_s": 23.097537,
    "route_build_s": 2.068418,
    "route_rss_bytes": 6_238_036 * 1024,
    "route_user_s": 48.940665,
    "route_sys_s": 8.881031,
    "lce_calls": 3_170_530,
    "lce_bytes": 135_238_448,
    "raw_page_loads": 727_132,
    "raw_page_bytes": 2_978_302_639,
    "emit_fold_total_s": {"0": 13.353734, "1": 14.056496, "11": 10.020339},
    "emit_fold_pred_probes": {"0": 11_253_132, "1": 11_253_132, "11": 11_253_132},
    "emit_rss_bytes": {"0": 1_339_436 * 1024, "1": 1_355_564 * 1024,
                       "11": 810_192 * 1024},
    "emit_total_s": {"0": 55.979453, "1": 71.409923, "11": 21.004295},
}
BAND_ROWS = 40_000_000
META_CREDIT = 192 << 30
CHUNK_CREDIT = 64 << 20
RANK_INLINE_WINDOW = 64 << 20


def load_json(path):
    return json.loads(Path(path).read_text())


def target_row(rows, name):
    for r in rows:
        if r["name"] == name:
            return r
    raise KeyError(name)


def savings_row(rows, name):
    for r in rows:
        if r["name"] == name:
            return r
    raise KeyError(name)


def target_summary(w83):
    rows = w83["target_no_store_100g"]
    window_names = ("selection_window", "selection_temp", "local_postings_window",
                    "rank_inline_window", "local_wires_window")
    windows = {n: target_row(rows, n) for n in window_names}
    union_100g = sum(r["bytes_100g"] for r in rows if r["category"] != "output_memo")
    union_pile = sum(r["bytes_pile"] for r in rows if r["category"] != "output_memo")
    return {
        "no_store_union_100g_bytes": union_100g,
        "no_store_union_100g_ratio": w83["totals"]["target_no_store_100g_union_ratio"],
        "no_store_union_pile_bytes": union_pile,
        "no_store_union_pile_ratio": w83["totals"]["target_no_store_pile_union_ratio"],
        "shared_uniform_100g_bytes": w83["totals"]["target_uniform_100g_union"],
        "shared_uniform_100g_ratio": w83["totals"]["target_uniform_100g_union_ratio"],
        "shared_mixed_100g_bytes": w83["totals"]["target_mixed_100g_union"],
        "shared_mixed_100g_ratio": w83["totals"]["target_mixed_100g_union_ratio"],
        "shared_pile_bytes": w83["totals"]["target_uniform_pile_union"],
        "shared_pile_ratio": w83["totals"]["target_uniform_pile_union_ratio"],
        "removed_global_view_100g":
            savings_row(w83["savings"], "target_remove_global_view")["bytes_100g_saved"],
        "removed_global_view_pile":
            savings_row(w83["savings"], "target_remove_global_view")["bytes_pile_saved"],
        "removed_global_posting_net_100g":
            savings_row(w83["savings"], "target_remove_global_posting_extent")["bytes_100g_saved"],
        "removed_global_posting_net_pile":
            savings_row(w83["savings"], "target_remove_global_posting_extent")["bytes_pile_saved"],
        "band_windows_added_cost_100g":
            -savings_row(w83["savings"], "target_band_windows_added_cost")["bytes_100g_saved"],
        "band_windows_added_cost_pile":
            -savings_row(w83["savings"], "target_band_windows_added_cost")["bytes_pile_saved"],
        "rank_cache_window_replaced_100g":
            savings_row(w83["savings"], "w53_target_rank_cache_window_replaced")["bytes_100g_saved"],
        "band_windows": {n: {"100g": v["bytes_100g"], "pile": v["bytes_pile"]}
                         for n, v in windows.items()},
        "band_window_sum_100g": sum(v["bytes_100g"] for v in windows.values()),
        "band_window_sum_pile": sum(v["bytes_pile"] for v in windows.values()),
        "w61_shared_store": {
            "uniform_100g": w83["amendment"]["w59_w61_rank_store_correction"]
                ["shared_store_uniform_100g"],
            "mixed_100g": w83["amendment"]["w59_w61_rank_store_correction"]
                ["shared_store_mixed_100g"],
            "pile": w83["amendment"]["w59_w61_rank_store_correction"]["shared_store_pile"],
        },
        "model": w83["model"],
    }


def _emit_band(e, art, w33, b):
    rows = int(e["emit"]["rows"])
    view = int(e["emit"]["local_metadata_bytes"])
    post = int(e["emit"]["posting_extent"])
    fold = e["fold"]
    return {
        "row_sha256": e["row_sha256"],
        "rows": rows,
        "descriptors": int(e["emit"]["descriptors"]),
        "row_base": int(e["emit"]["row_base"]),
        "row_end": int(e["emit"]["row_end"]),
        "run_base": int(e["emit"]["run_base"]),
        "local_view_bytes": view,
        "local_view_bytes_per_row": view / rows,
        "posting_extent": post,
        "posting_per_40m_row_band": post * BAND_ROWS / rows,
        "marks_bytes": int(e["emit"]["marks_bytes"]),
        "fold_total_s": float(fold["total_s"]),
        "fold_pass1_s": float(fold["pass1_s"]),
        "fold_pass2_s": float(fold["pass2_s"]),
        "fold_stream_scans": int(fold["stream_scans"]),
        "fold_stream_bytes": int(fold["stream_bytes"]),
        "fold_stream_events": int(fold["stream_events"]),
        "fold_pred_membership_probes": int(fold["pred_membership_probes"]),
        "fold_pred_mask_lookups": int(fold["pred_mask_lookups"]),
        "fold_type_index_bytes": int(fold["type_index_bytes"]),
        "fold_type_index_block": int(fold["type_index_block"]),
        "fold_type_index_bsearch_comparisons": int(fold["type_index_bsearch_comparisons"]),
        "fold_lce_calls": int(fold["lce_calls"]),
        "fold_lce_bytes": int(fold["lce_bytes"]),
        "fold_raw_page_loads": int(fold["raw_page_loads"]),
        "fold_raw_page_bytes": int(fold["raw_page_bytes"]),
        "fold_inverse_page_loads": int(fold["prod_inverse_page_loads"]),
        "fold_inverse_page_bytes": int(fold["prod_inverse_page_bytes"]),
        "fold_chunk_bytes_peak": int(fold["chunk_bytes_peak"]),
        "emit_total_s": float(e["emit"]["total_s"]),
        "emit_raw_lce_calls": int(e["emit"]["raw_lce_calls"]),
        "emit_outside_prev_lcp_calls": int(e["emit"]["outside_prev_lcp_calls"]),
        "emit_rss_bytes": int(e["rss"]["maxrss_kib"]) * 1024,
        "emit_user_s": float(e["rss"]["user_s"]),
        "emit_sys_s": float(e["rss"]["sys_s"]),
        "rank_stage_view_s": float(e["rank_stage"]["view_s"]),
        "rank_stage_scratch_bytes": int(e["rank_stage"]["view_scratch_bytes"]),
        "rank_stage_scratch_peak_bytes": int(e["rank_stage"]["view_scratch_peak_bytes"]),
        "writer_group_bytes": int(w33["group_bytes"]),
        "writer_chi_raw_bytes": int(w33["chi_raw_bytes"]),
        "writer_carry_bytes": int(w33["carry_file"]["bytes"]),
        "writer_chi_chunks_bytes": int(w33["chi_chunks_bytes"]),
        "writer_tail_bytes": int(w33["tail_bytes"]),
        "writer_carry_run_base": int(art["writer_carry"]["run_base"]),
        "writer_runs": int(art["writer_carry"]["runs"]),
        "writer_m13_fixes": int(art["writer_carry"]["m13_fixes"]),
        "w33_artifact_sha_equal": art["w33_artifact_sha_equal"],
        "group_sha256": art["group_sha256"],
        "chi_sha256": art["chi_sha256"],
        "carry_sha256": art["carry_sha256"],
        "chi_chunks_sha256": art["chi_chunks_sha256"],
        "tail_sha256": art["tail_sha256"],
    }


def prototype_summary(summary, w83):
    pr = summary["prototype_100m"]
    route = pr["route_12_bands"]
    tot = route["total"]
    rss = route["rss"]
    rs = route["rank_stage"]
    eo = route["event_oracle"]
    w33_pins = pr["w33_pins"]
    bands = {b: _emit_band(pr["emit_fold"][b], pr["writer_artifacts"][b],
                           w33_pins[int(b)], b) for b in ("0", "1", "11")}
    total_rows = sum(int(b["rows"]) for b in w33_pins)
    ring_meta = int(tot["metadata_bytes"])
    target_post_per_band = (
        target_summary(w83)["band_windows"]["local_postings_window"]["100g"] / 64.0)
    return {
        "fixture_row_sha_equal": summary["fixture"]["row_sha_equal"],
        "fixture_route_exact": summary["fixture"]["route"]["oracle"]["all_exact"] == "1",
        "fixture_metadata_equal": summary["fixture"]["metadata_bytes_equal"],
        "fixture_bands": summary["fixture"]["bands"],
        "fixture_route_chunk_bytes_peak":
            int(summary["fixture"]["route"]["total"]["chunk_bytes_peak"]),
        "fixture_event_oracle_exact":
            summary["fixture"]["route"]["event_oracle"]["exact"] == "1",
        "fixture_event_oracle_checked":
            int(summary["fixture"]["route"]["event_oracle"]["checked"]),
        "selection_files": len(pr["selection_files"]),
        "selection_compact_bytes": int(pr["selection"]["select"]["selection_file_bytes"]),
        "compact_columns": pr["inputs"]["compact_columns"],
        "event_oracle": {
            "checked": int(eo["checked"]),
            "mismatches": int(eo["mismatches"]),
            "exact": eo["exact"] == "1",
            "events": int(eo["events"]),
            "column_bytes": int(eo["column_bytes"]),
            "parse_bytes": int(eo["parse_bytes"]),
            "inverse_page_loads": int(eo["inverse_page_loads"]),
            "inverse_page_bytes": int(eo["inverse_page_bytes"]),
        },
        "rank_stage": {
            "view_s": float(rs["view_s"]),
            "scratch_bytes": int(rs["view_scratch_bytes"]),
            "scratch_peak_bytes": int(rs["view_scratch_peak_bytes"]),
            "inverse_page_bytes": int(rs["inverse_page_bytes"]),
            "inverse_credit_bytes": int(rs["inverse_credit_bytes"]),
            "view_workers": int(rs["view_workers"]),
            "compact_columns_bytes": sum(
                int(pr["inputs"]["compact_columns"][k]) for k in
                ("parse_bytes", "inverse_bytes", "typemeta_bytes")),
        },
        "route_12_bands": {
            "passes": int(tot["event_passes"]),
            "chunk_ranks": int(tot["chunk_ranks"]),
            "chunk_count": int(tot["chunk_count"]),
            "chunks_processed": int(tot["chunks_processed"]),
            "stream_scans": int(tot["stream_scans"]),
            "stream_events": int(tot["stream_events"]),
            "stream_bytes": int(tot["stream_bytes"]),
            "producer_column_bytes": int(tot["prod_rank_pos_bytes"]) +
                int(tot["prod_rank_successor_bytes"]) + int(tot["prod_rank_ordinal_bytes"]),
            "producer_parse_bytes": int(tot["prod_parse_bytes"]),
            "producer_inverse_value_bytes": int(tot["prod_inverse_value_bytes"]),
            "producer_inverse_lookups": int(tot["prod_inverse_lookups"]),
            "producer_inverse_page_loads": int(tot["prod_inverse_page_loads"]),
            "producer_inverse_page_bytes": int(tot["prod_inverse_page_bytes"]),
            "producer_inverse_cache_bytes": int(tot["prod_inverse_cache_bytes"]),
            "producer_inverse_cache_cap_bytes": int(tot["prod_inverse_cache_cap_bytes"]),
            "producer_inverse_credit_bytes": int(tot["prod_inverse_credit_bytes_cfg"]),
            "chunk_event_bytes_peak": int(tot["chunk_event_bytes_peak"]),
            "chunk_mask_bytes_peak": int(tot["chunk_mask_bytes_peak"]),
            "chunk_bytes_peak": int(tot["chunk_bytes_peak"]),
            "chunk_credit_bytes": int(tot["chunk_credit_bytes"]),
            "chunk_event_size": int(tot["chunk_event_size"]),
            "selected_ranks": int(tot["selected_ranks"]),
            "base_ranks": int(tot["base_ranks"]),
            "extra_only": int(tot["extra_only"]),
            "records": int(tot["records"]),
            "groups": int(tot["groups"]),
            "rmq_values": int(tot["rmq_values"]),
            "metadata_bytes": ring_meta,
            "metadata_reserved": int(tot["metadata_reserved"]),
            "metadata_total_rows": total_rows,
            "metadata_bytes_per_row": ring_meta / total_rows,
            "lce_calls": int(tot["lce_calls"]),
            "lce_bytes": int(tot["lce_bytes"]),
            "raw_page_loads": int(tot["raw_page_loads"]),
            "raw_page_bytes": int(tot["raw_page_bytes"]),
            "raw_cache_credit_bytes": int(tot["raw_cache_bytes"]),
            "pred_membership_probes": int(tot["pred_membership_probes"]),
            "pred_mask_lookups": int(tot["pred_mask_lookups"]),
            "type_index_bytes": int(tot["type_index_bytes"]),
            "type_index_credit_bytes": int(tot["type_index_credit_bytes"]),
            "type_index_block": int(tot["type_index_block"]),
            "type_index_bsearch_comparisons": int(tot["type_index_bsearch_comparisons"]),
            "pass1_s": float(tot["pass1_s"]),
            "pass2_s": float(tot["pass2_s"]),
            "build_s": float(tot["build_s"]),
            "total_s": float(tot["total_s"]),
            "oracle_all_exact": route["oracle"]["all_exact"] == "1",
            "w59_band_counts_equal": pr["w59_band_counts_equal"],
            "rss_bytes": int(rss["maxrss_kib"]) * 1024,
            "user_s": float(rss["user_s"]),
            "sys_s": float(rss["sys_s"]),
        },
        "emit_band0": bands["0"],
        "emit_band1": bands["1"],
        "emit_band11": bands["11"],
        "refusals": len(summary["refusals"]),
        "product_tree_diff": summary["product_tree_diff"],
        "product_tree_files": summary.get("product_tree_files", []),
        "environment": summary["environment"],
        "disk": summary.get("disk", {}),
    }


def parse_1g_log(path):
    path = Path(path)
    if not path.is_file():
        return None
    lines = path.read_text().splitlines()
    def one(prefix):
        for line in lines:
            if line.startswith(prefix + " "):
                out = {}
                for tok in line.split()[1:]:
                    if "=" in tok:
                        k, v = tok.split("=", 1)
                        out[k] = v
                return out
        return None
    tot = one("W94_FOLD_TOTAL")
    if not tot:
        return None
    band = one("W94_FOLD_BAND")
    oracle = one("W94_FOLD_ORACLE_BAND")
    eo = one("W94_EVENT_ORACLE")
    rss = one("W94_FOLD_RSS")
    stage = one("W94_RANK_STAGE")
    return {
        "route_band0": {
            "stream_scans": int(tot["stream_scans"]),
            "stream_events": int(tot["stream_events"]),
            "stream_bytes": int(tot["stream_bytes"]),
            "records": int(tot["records"]),
            "groups": int(tot["groups"]),
            "rmq_values": int(tot["rmq_values"]),
            "metadata_bytes": int(tot["metadata_bytes"]),
            "lce_calls": int(tot["lce_calls"]),
            "lce_bytes": int(tot["lce_bytes"]),
            "raw_page_loads": int(tot["raw_page_loads"]),
            "raw_page_bytes": int(tot["raw_page_bytes"]),
            "pred_membership_probes": int(tot["pred_membership_probes"]),
            "pred_mask_lookups": int(tot["pred_mask_lookups"]),
            "type_index_bytes": int(tot["type_index_bytes"]),
            "type_index_block": int(tot["type_index_block"]),
            "type_index_bsearch_comparisons": int(tot["type_index_bsearch_comparisons"]),
            "inverse_page_loads": int(tot["prod_inverse_page_loads"]),
            "inverse_page_bytes": int(tot["prod_inverse_page_bytes"]),
            "inverse_credit_bytes": int(tot["prod_inverse_credit_bytes_cfg"]),
            "pass1_s": float(tot["pass1_s"]),
            "pass2_s": float(tot["pass2_s"]),
            "build_s": float(tot["build_s"]),
            "total_s": float(tot["total_s"]),
            "bands": int(tot["bands"]),
            "oracle_exact": oracle["exact"] == "1" if oracle else False,
            "oracle_counts_equal": oracle["counts_equal"] == "1" if oracle else False,
            "oracle_records_equal": oracle["records_equal"] == "1" if oracle else False,
            "oracle_groups_equal": oracle["groups_equal"] == "1" if oracle else False,
            "event_oracle_exact": eo["exact"] == "1" if eo else False,
            "event_oracle_checked": int(eo["checked"]) if eo else 0,
            "event_oracle_mismatches": int(eo["mismatches"]) if eo else -1,
            "rank_stage_scratch_bytes": int(stage["view_scratch_bytes"]) if stage else 0,
            "rank_stage_scratch_peak_bytes": int(stage["view_scratch_peak_bytes"]) if stage else 0,
            "rss_bytes": int(rss["maxrss_kib"]) * 1024 if rss else 0,
            "user_s": float(rss["user_s"]) if rss else 0.0,
            "sys_s": float(rss["sys_s"]) if rss else 0.0,
        }
    }


def build(summary, w83, one_g=None):
    t = target_summary(w83)
    p = prototype_summary(summary, w83)
    r = p["route_12_bands"]
    e0 = p["emit_band0"]
    e1 = p["emit_band1"]
    e11 = p["emit_band11"]
    W = W86
    R = W87
    ring_per_row = r["metadata_bytes_per_row"]
    ring_per_40m = ring_per_row * BAND_ROWS
    ring_64x40m = ring_per_40m * 64.0
    band0_per_row = e0["local_view_bytes_per_row"]
    band0_per_40m = band0_per_row * BAND_ROWS
    band0_64x40m = band0_per_40m * 64.0
    target_post_per_band = (
        t["band_windows"]["local_postings_window"]["100g"] / 64.0)
    post_ratio = e0["posting_per_40m_row_band"] / target_post_per_band
    # W83 100 GB View scratch breakdown (W82 production View columns).
    w83_rank_cols_100g = {
        "ordinal": 12_725_337_952,
        "starts": 15_906_672_445,
        "position": 15_906_672_440,
        "psi": 12_725_337_952,
        "heads": 397_666_816,
        "stride": 10_312_869_625,
        "aligned": 15_906_672_440,
        "rmq": 795_333_632,
        "full_view_scratch": 74_363_693_677,
    }
    retained_100g = (w83_rank_cols_100g["ordinal"] +
                     w83_rank_cols_100g["position"] +
                     w83_rank_cols_100g["psi"])
    peak_100g = retained_100g + w83_rank_cols_100g["starts"] + \
        w83_rank_cols_100g["heads"]
    return {
        "lane": "W94 inline rank-ordered PFP event producer + chunked-mask fold",
        "units": "decimal bytes; GB=1e9; GiB=2^30; projections are W83/W82/W87 values",
        "w83_target": t,
        "prototype_100m": p,
        "one_g_band0": one_g,
        "comparison": {
            "stream_scans_w94": r["stream_scans"],
            "stream_scans_w87": R["stream_scans"],
            "stream_scans_w86": W["stream_scans"],
            "stream_bytes_w94": r["stream_bytes"],
            "stream_bytes_w87": R["stream_bytes"],
            "stream_bytes_w86": W["stream_bytes"],
            "producer_column_bytes": r["producer_column_bytes"],
            "producer_parse_bytes": r["producer_parse_bytes"],
            "producer_inverse_value_bytes": r["producer_inverse_value_bytes"],
            "stream_byte_reduction_vs_w87": R["stream_bytes"] / r["stream_bytes"],
            "stream_scan_reduction_vs_w87": R["stream_scans"] / r["stream_scans"],
            "pred_membership_probes_w94": r["pred_membership_probes"],
            "pred_membership_probes_w87": R["pred_membership_probes"],
            "pred_probe_reduction_vs_w87":
                R["pred_membership_probes"] / r["pred_membership_probes"],
            "pred_mask_lookups_w94": r["pred_mask_lookups"],
            "type_index_bytes": r["type_index_bytes"],
            "type_index_credit_bytes": r["type_index_credit_bytes"],
            "type_index_block": r["type_index_block"],
            "type_index_bsearch_comparisons": r["type_index_bsearch_comparisons"],
            "event_oracle_checked": p["event_oracle"]["checked"],
            "event_oracle_mismatches": p["event_oracle"]["mismatches"],
            "event_oracle_exact": p["event_oracle"]["exact"],
            "rank_stage_view_s": p["rank_stage"]["view_s"],
            "rank_stage_scratch_bytes": p["rank_stage"]["scratch_bytes"],
            "rank_stage_scratch_peak_bytes": p["rank_stage"]["scratch_peak_bytes"],
            "producer_inverse_page_loads": r["producer_inverse_page_loads"],
            "producer_inverse_page_bytes": r["producer_inverse_page_bytes"],
            "producer_inverse_cache_bytes": r["producer_inverse_cache_bytes"],
            "producer_inverse_credit_bytes": r["producer_inverse_credit_bytes"],
            "shared_lce_calls": r["lce_calls"],
            "w87_lce_calls": R["lce_calls"],
            "w86_per_band_lce_calls": W["lce_calls"],
            "lce_call_reduction_vs_w86": W["lce_calls"] / r["lce_calls"],
            "shared_lce_bytes": r["lce_bytes"],
            "w87_lce_bytes": R["lce_bytes"],
            "w86_per_band_lce_bytes": W["lce_bytes"],
            "lce_byte_reduction_vs_w86": W["lce_bytes"] / r["lce_bytes"],
            "shared_lce_page_loads": r["raw_page_loads"],
            "w87_lce_page_loads": R["raw_page_loads"],
            "w86_per_band_lce_page_loads": W["lce_page_loads"],
            "lce_page_load_reduction_vs_w86": W["lce_page_loads"] / r["raw_page_loads"],
            "lce_credit_bytes": r["raw_cache_credit_bytes"],
            "route_fold_total_s_w94": r["total_s"],
            "route_fold_total_s_w87": R["route_total_s"],
            "route_fold_total_ratio_w87_w94": R["route_total_s"] / r["total_s"],
            "route_fold_pass1_s_w94": r["pass1_s"],
            "route_fold_pass1_s_w87": R["route_pass1_s"],
            "route_fold_pass2_s_w94": r["pass2_s"],
            "route_fold_pass2_s_w87": R["route_pass2_s"],
            "route_fold_build_s_w94": r["build_s"],
            "route_fold_build_s_w87": R["route_build_s"],
            "route_user_s_w94": r["user_s"],
            "route_user_s_w87": R["route_user_s"],
            "route_sys_s_w94": r["sys_s"],
            "route_sys_s_w87": R["route_sys_s"],
            "route_rss_bytes_w94": r["rss_bytes"],
            "route_rss_bytes_w87": R["route_rss_bytes"],
            "route_rss_ratio_w94_w87": r["rss_bytes"] / R["route_rss_bytes"],
            "emit_fold_total_s_w94": {"0": e0["fold_total_s"],
                                      "1": e1["fold_total_s"],
                                      "11": e11["fold_total_s"]},
            "emit_fold_total_s_w87": R["emit_fold_total_s"],
            "emit_fold_ratio_w87_w94": {
                b: R["emit_fold_total_s"][b] / p[f"emit_band{b}"]["fold_total_s"]
                for b in ("0", "1", "11")},
            "emit_pred_probes_w94": {"0": e0["fold_pred_membership_probes"],
                                     "1": e1["fold_pred_membership_probes"],
                                     "11": e11["fold_pred_membership_probes"]},
            "emit_pred_probes_w87": R["emit_fold_pred_probes"],
            "emit_rss_bytes_w94": {"0": e0["emit_rss_bytes"],
                                   "1": e1["emit_rss_bytes"],
                                   "11": e11["emit_rss_bytes"]},
            "emit_rss_bytes_w87": R["emit_rss_bytes"],
            "emit_total_s_w94": {"0": e0["emit_total_s"],
                                 "1": e1["emit_total_s"],
                                 "11": e11["emit_total_s"]},
            "emit_total_s_w87": R["emit_total_s"],
            "chunk_mask_bytes_peak": r["chunk_mask_bytes_peak"],
            "chunk_event_bytes_peak": r["chunk_event_bytes_peak"],
            "chunk_bytes_peak": r["chunk_bytes_peak"],
            "chunk_credit_bytes": r["chunk_credit_bytes"],
            "projected_100g_event_stream_bytes": r["stream_bytes"] * 1000,
            "projected_100g_event_column_bytes": r["producer_column_bytes"] * 1000,
            "projected_100g_event_parse_bytes": r["producer_parse_bytes"] * 1000,
            "projected_100g_w87_rescan_bytes": R["stream_bytes"] * 1000,
            "projected_100g_pred_probes": r["pred_membership_probes"] * 1000,
            "projected_100g_type_index_bytes_bounded": RANK_INLINE_WINDOW,
            "projected_100g_rank_stage_retained_bytes": retained_100g,
            "projected_100g_rank_stage_peak_bytes": peak_100g,
            "projected_100g_inverse_column_bytes": 12_725_337_952,
            "projected_100g_inverse_cache_credit_bytes": RANK_INLINE_WINDOW,
            "view_bytes_per_row_band0": band0_per_row,
            "view_bytes_per_row_w53_reference": 53.0,
            "view_per_40m_row_band0_measured": band0_per_40m,
            "view_64_band_window_band0_measured": band0_64x40m,
            "ring_metadata_bytes_12_bands": r["metadata_bytes"],
            "ring_metadata_total_rows": r["metadata_total_rows"],
            "ring_metadata_bytes_per_row": ring_per_row,
            "ring_metadata_per_40m_row_band": ring_per_40m,
            "ring_metadata_64_band_window": ring_64x40m,
            "ring_metadata_credit_bytes": META_CREDIT,
            "ring_metadata_credit_admits_64x40m": ring_64x40m <= META_CREDIT,
            "band0_local_view_bytes": e0["local_view_bytes"],
            "band0_local_posting": e0["posting_extent"],
            "local_posting_per_40m_row_band_measured": e0["posting_per_40m_row_band"],
            "local_posting_per_40m_row_band_target": target_post_per_band,
            "local_posting_ratio_vs_target": post_ratio,
            "local_posting_window_target_64_bands":
                t["band_windows"]["local_postings_window"]["100g"],
            "marks_bytes_band0": e0["marks_bytes"],
            "marks_full_universe_bytes_at_100g_projection": 3_178_000_000 // 8,
            "no_fold_owned_rank_store": True,
            "no_global_postings": True,
            "no_fold_temp_or_spool_file": True,
            "rank_stage_rank_indexed_columns": True,
            "route_replaces_shared_store": {
                "avoided_uniform_100g": t["w61_shared_store"]["uniform_100g"],
                "avoided_mixed_100g": t["w61_shared_store"]["mixed_100g"],
                "avoided_pile": t["w61_shared_store"]["pile"],
            },
            "route_removes_global_100g": {
                "view": t["removed_global_view_100g"],
                "posting_net": t["removed_global_posting_net_100g"],
                "band_windows_added": t["band_windows_added_cost_100g"],
                "no_store_union_bytes": t["no_store_union_100g_bytes"],
                "no_store_union_ratio": t["no_store_union_100g_ratio"],
            },
            "route_removes_global_pile": {
                "view": t["removed_global_view_pile"],
                "posting_net": t["removed_global_posting_net_pile"],
                "band_windows_added": t["band_windows_added_cost_pile"],
                "no_store_union_bytes": t["no_store_union_pile_bytes"],
                "no_store_union_ratio": t["no_store_union_pile_ratio"],
            },
        },
        "residual_ram_and_blockers": {
            "active_ring_metadata_bytes_12_bands": r["metadata_bytes"],
            "active_ring_metadata_64x40m_projection": ring_64x40m,
            "active_ring_metadata_credit_bytes": META_CREDIT,
            "chunk_bytes_peak": r["chunk_bytes_peak"],
            "chunk_credit_bytes": r["chunk_credit_bytes"],
            "raw_lce_credit_bytes": r["raw_cache_credit_bytes"],
            "type_index_credit_bytes": r["type_index_credit_bytes"],
            "inverse_page_credit_bytes": r["producer_inverse_credit_bytes"],
            "rank_stage_scratch_bytes_100m": p["rank_stage"]["scratch_bytes"],
            "rank_stage_scratch_peak_bytes_100m": p["rank_stage"]["scratch_peak_bytes"],
            "projected_100g_rank_stage_retained_bytes": retained_100g,
            "projected_100g_rank_stage_peak_bytes": peak_100g,
            "notes": [
                "W94 fold passes: 2 shared rank-order passes over the rank stage's "
                "rank-indexed columns (W87 lab: 26 text-order rescans / "
                f"{R['stream_bytes']} B at 100 MB; W94 {r['stream_bytes']} B). "
                "No fold-owned shared rank store, global postings or temp/spool.",
                "The lab seam still consumes the production rank stage's "
                "rank-indexed pos/psi/ordinal columns (rank_events_only scratch "
                f"{p['rank_stage']['scratch_bytes']} B retained / "
                f"{p['rank_stage']['scratch_peak_bytes']} B peak at 100 MB). "
                "Projected 100 GB production rank_events_only is "
                f"{retained_100g} B retained / {peak_100g} B peak; pfp_lift must "
                "emit these event fields directly into the band ring to remove "
                "that global rank-indexed output (blocker).",
                "pred_rank uses the compact inverse at ordinal-1 through a bounded "
                f"{r['producer_inverse_credit_bytes']} B 4 KiB page cache; at "
                "100 MB the 12.68 MB inverse fits. At 100 GB the inverse is "
                f"{12_725_337_952} B, so random per-rank inverse reads would miss "
                "almost every lookup; production lift must emit pred_rank inline "
                "from text-order adjacency (blocker). The 1 GB band-0 run uses "
                "128 MiB inverse credit to hold the 127.1 MB inverse once.",
                "Pred membership now uses one pred mask lookup per event instead "
                "of two and a bounded sampled type-id block index: probes "
                f"{R['pred_membership_probes']} -> {r['pred_membership_probes']}, "
                f"type index {r['type_index_bytes']} B (block {r['type_index_block']}) "
                f"<= {r['type_index_credit_bytes']} B credit; exact same closure.",
                "finiteemit Marks remains O(m) for full-universe tie batches "
                "(band-0 marks_bytes={} unchanged); local postings extent "
                "unchanged. No 100 GB/10 GB run is claimed.".format(e0["marks_bytes"]),
            ],
        },
    }


def write_tsv(led, path):
    lines = ["section\tname\tunit\tvalue"]
    t = led["w83_target"]
    for k in ("no_store_union_100g_bytes", "no_store_union_100g_ratio",
              "no_store_union_pile_bytes", "no_store_union_pile_ratio",
              "shared_uniform_100g_bytes", "shared_mixed_100g_bytes",
              "shared_pile_bytes", "removed_global_view_100g",
              "removed_global_posting_net_100g", "band_window_sum_100g",
              "band_windows_added_cost_100g"):
        lines.append(f"w83_target\t{k}\t-\t{t[k]}")
    for n, v in t["band_windows"].items():
        lines.append(f"w83_target\tband_window.{n}.100g\tbytes\t{v['100g']}")
        lines.append(f"w83_target\tband_window.{n}.pile\tbytes\t{v['pile']}")
    c = led["comparison"]
    keys = [
        "stream_scans_w94", "stream_scans_w87", "stream_scans_w86",
        "stream_bytes_w94", "stream_bytes_w87", "stream_bytes_w86",
        "stream_byte_reduction_vs_w87", "stream_scan_reduction_vs_w87",
        "pred_membership_probes_w94", "pred_membership_probes_w87",
        "pred_probe_reduction_vs_w87", "pred_mask_lookups_w94",
        "type_index_bytes", "type_index_credit_bytes", "type_index_block",
        "type_index_bsearch_comparisons", "event_oracle_checked",
        "event_oracle_mismatches", "event_oracle_exact",
        "rank_stage_view_s", "rank_stage_scratch_bytes",
        "rank_stage_scratch_peak_bytes", "producer_inverse_page_loads",
        "producer_inverse_page_bytes", "producer_inverse_cache_bytes",
        "producer_inverse_credit_bytes", "shared_lce_calls", "w87_lce_calls",
        "w86_per_band_lce_calls", "lce_call_reduction_vs_w86", "shared_lce_bytes",
        "w87_lce_bytes", "w86_per_band_lce_bytes", "lce_byte_reduction_vs_w86",
        "shared_lce_page_loads", "w87_lce_page_loads",
        "w86_per_band_lce_page_loads", "lce_page_load_reduction_vs_w86",
        "lce_credit_bytes", "route_fold_total_s_w94", "route_fold_total_s_w87",
        "route_fold_total_ratio_w87_w94", "route_fold_pass1_s_w94",
        "route_fold_pass1_s_w87", "route_fold_pass2_s_w94",
        "route_fold_pass2_s_w87", "route_user_s_w94", "route_user_s_w87",
        "route_sys_s_w94", "route_sys_s_w87", "route_rss_bytes_w94",
        "route_rss_bytes_w87", "route_rss_ratio_w94_w87",
        "chunk_mask_bytes_peak", "chunk_event_bytes_peak", "chunk_bytes_peak",
        "chunk_credit_bytes", "projected_100g_event_stream_bytes",
        "projected_100g_event_column_bytes", "projected_100g_event_parse_bytes",
        "projected_100g_w87_rescan_bytes", "projected_100g_pred_probes",
        "projected_100g_type_index_bytes_bounded",
        "projected_100g_rank_stage_retained_bytes",
        "projected_100g_rank_stage_peak_bytes",
        "projected_100g_inverse_column_bytes",
        "projected_100g_inverse_cache_credit_bytes",
        "view_bytes_per_row_band0", "ring_metadata_bytes_12_bands",
        "ring_metadata_bytes_per_row", "ring_metadata_64_band_window",
        "ring_metadata_credit_bytes", "ring_metadata_credit_admits_64x40m",
        "band0_local_view_bytes", "band0_local_posting",
        "local_posting_per_40m_row_band_measured",
        "local_posting_ratio_vs_target", "marks_bytes_band0",
        "emit_total_s_w94", "emit_total_s_w87", "emit_fold_total_s_w94",
        "emit_fold_total_s_w87", "emit_rss_bytes_w94", "emit_rss_bytes_w87",
    ]
    for k in keys:
        lines.append(f"comparison\t{k}\t-\t{json.dumps(c[k], sort_keys=True)}")
    if led.get("one_g_band0"):
        for k, v in sorted(led["one_g_band0"]["route_band0"].items()):
            lines.append(f"one_g_band0\t{k}\t-\t{v}")
    Path(path).write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", type=Path, default=RECEIPT / "metrics" / "summary.json")
    ap.add_argument("--w83-ledger", type=Path, default=ROOT / W83_LEDGER)
    ap.add_argument("--one-g-log", type=Path,
                    default=RECEIPT / "logs" / "1g" / "route-band0.stderr")
    ap.add_argument("--out", type=Path, default=RECEIPT / "metrics" / "w94-accounting.json")
    ap.add_argument("--tsv", type=Path, default=RECEIPT / "metrics" / "w94-accounting.tsv")
    a = ap.parse_args()
    led = build(load_json(a.summary), load_json(a.w83_ledger),
                parse_1g_log(a.one_g_log))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(led, indent=1, sort_keys=True))
    write_tsv(led, a.tsv)
    print(f"W94_LEDGER_PASS out={a.out} tsv={a.tsv}")


if __name__ == "__main__":
    main()
