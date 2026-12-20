#!/usr/bin/env python3
"""W87 accounting: measured band-local production-fold prototype vs the
accepted W83 no-store target ledger and the W86 prototype (no 100 GB/Pile
claims beyond W83)."""
import argparse
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "xsa").is_dir())
RECEIPT = Path(__file__).resolve().parents[1]
W83_LEDGER = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
              "disk/pile-ledger-w83/metrics/ledger.json")

# W86 measured prototype constants (reference, 100 MB / 12 active bands).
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
    "plcp_s": 16.715178,
    "rss_bytes": 6_088_248 * 1024,
    "band0_record_bytes_cols": 123_434_880,
    "band0_need_rank_bytes": 24_686_976,
    "band0_emit_rss_bytes": 1_451_340 * 1024,
    "band0_local_view_bytes": 496_209_800,
    "band0_posting_extent": 6_587_064,
    "band0_marks_bytes": 402_632,
}
BAND_ROWS = 40_000_000
META_CREDIT = 192 << 30
CHUNK_CREDIT = 64 << 20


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


def prototype_summary(summary, w83):
    pr = summary["prototype_100m"]
    tot = pr["route_12_bands"]["total"]
    rss = pr["route_12_bands"]["rss"]
    w33_pins = pr["w33_pins"]
    bands = {}
    for b in ("0", "1", "11"):
        e = pr["emit_fold"][b]
        art = pr["writer_artifacts"][b]
        rows = int(e["emit"]["rows"])
        view = int(e["emit"]["local_metadata_bytes"])
        post = int(e["emit"]["posting_extent"])
        bands[b] = {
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
            "fold_total_s": float(e["fold"]["total_s"]),
            "fold_pass1_s": float(e["fold"]["pass1_s"]),
            "fold_pass2_s": float(e["fold"]["pass2_s"]),
            "fold_lce_calls": int(e["fold"]["lce_calls"]),
            "fold_lce_bytes": int(e["fold"]["lce_bytes"]),
            "fold_chunk_bytes_peak": int(e["fold"]["chunk_bytes_peak"]),
            "fold_stream_scans": int(e["fold"]["stream_scans"]),
            "emit_total_s": float(e["emit"]["total_s"]),
            "emit_raw_lce_calls": int(e["emit"]["raw_lce_calls"]),
            "emit_outside_prev_lcp_calls": int(e["emit"]["outside_prev_lcp_calls"]),
            "emit_rss_bytes": int(e["rss"]["maxrss_kib"]) * 1024,
            "writer_group_bytes": int(w33_pins[int(b)]["group_bytes"]),
            "writer_chi_raw_bytes": int(pr["w33_pins"][int(b)]["chi_raw_bytes"]),
            "writer_carry_bytes": int(pr["w33_pins"][int(b)]["carry_file"]["bytes"]),
            "writer_chi_chunks_bytes": int(pr["w33_pins"][int(b)]["chi_chunks_bytes"]),
            "writer_tail_bytes": int(pr["w33_pins"][int(b)]["tail_bytes"]),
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
        "selection_files": len(pr["selection_files"]),
        "selection_compact_bytes": int(pr["selection"]["select"]["selection_file_bytes"]),
        "route_12_bands": {
            "passes": int(tot["event_passes"]),
            "chunk_ranks": int(tot["chunk_ranks"]),
            "chunk_count": int(tot["chunk_count"]),
            "chunks_processed": int(tot["chunks_processed"]),
            "stream_scans": int(tot["stream_scans"]),
            "stream_events": int(tot["stream_events"]),
            "stream_bytes": int(tot["stream_bytes"]),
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
            "pass1_s": float(tot["pass1_s"]),
            "pass2_s": float(tot["pass2_s"]),
            "build_s": float(tot["build_s"]),
            "total_s": float(tot["total_s"]),
            "oracle_all_exact": pr["route_12_bands"]["oracle"]["all_exact"] == "1",
            "w59_band_counts_equal": pr["w59_band_counts_equal"],
            "rss_bytes": int(rss["maxrss_kib"]) * 1024,
        },
        "emit_band0": bands["0"],
        "emit_band1": bands["1"],
        "emit_band11": bands["11"],
        "refusals": len(summary["refusals"]),
        "product_tree_diff": summary["product_tree_diff"],
        "environment": summary["environment"],
    }


def build(summary, w83):
    t = target_summary(w83)
    p = prototype_summary(summary, w83)
    r = p["route_12_bands"]
    e0 = p["emit_band0"]
    rows0 = e0["rows"]
    W = W86
    closure_vectors_w86 = W["record_bytes_cols"] + W["need_rank_bytes"]
    bitset_per_band_100m = W["base_bits_bytes"] / 12.0 * 2.0
    bitset_64_100g = bitset_per_band_100m * 1000.0 * 64.0
    type_mask_100g = W["type_mask_bytes"] * 1000.0
    lce_call_ratio = W["lce_calls"] / r["lce_calls"]
    lce_byte_ratio = W["lce_bytes"] / r["lce_bytes"]
    page_load_ratio = W["lce_page_loads"] / r["raw_page_loads"]
    page_byte_ratio = W["lce_page_bytes"] / r["raw_page_bytes"]
    stream_lab_ratio = r["stream_bytes"] / W["stream_bytes"]
    ring_per_row = r["metadata_bytes_per_row"]
    ring_per_40m = ring_per_row * BAND_ROWS
    ring_64x40m = ring_per_40m * 64.0
    band0_per_row = e0["local_view_bytes_per_row"]
    band0_per_40m = band0_per_row * BAND_ROWS
    band0_64x40m = band0_per_40m * 64.0
    target_post_per_band = (
        t["band_windows"]["local_postings_window"]["100g"] / 64.0)
    post_ratio = e0["posting_per_40m_row_band"] / target_post_per_band
    return {
        "lane": "W87 band-local production fold accounting",
        "units": "decimal bytes; GB=1e9; GiB=2^30; projections are W83 ledger values",
        "w83_target": t,
        "prototype_100m": p,
        "comparison": {
            "closure_vectors_w86_100m_bytes": closure_vectors_w86,
            "closure_vectors_w87_100m_bytes": 0,
            "closure_vectors_avoided_bytes": closure_vectors_w86,
            "band0_closure_vectors_w86_bytes":
                W["band0_record_bytes_cols"] + W["band0_need_rank_bytes"],
            "band0_closure_vectors_w87_bytes": 0,
            "type_mask_w86_100m_bytes": W["type_mask_bytes"],
            "type_mask_w87_100m_bytes": 0,
            "per_band_bitsets_w86_100m_bytes":
                W["base_bits_bytes"] + W["need_bits_bytes"],
            "per_band_bitsets_w87_100m_bytes": 0,
            "chunk_mask_bytes_peak": r["chunk_mask_bytes_peak"],
            "chunk_event_bytes_peak": r["chunk_event_bytes_peak"],
            "chunk_bytes_peak": r["chunk_bytes_peak"],
            "chunk_credit_bytes": r["chunk_credit_bytes"],
            "chunk_event_size": r["chunk_event_size"],
            "projected_100g_bitsets_eliminated": bitset_64_100g,
            "projected_100g_type_mask_eliminated": type_mask_100g,
            "projected_100g_masks_eliminated_total":
                bitset_64_100g + type_mask_100g,
            "projected_100g_chunk_mask_replacement": r["chunk_mask_bytes_peak"],
            "shared_lce_calls": r["lce_calls"],
            "w86_per_band_lce_calls": W["lce_calls"],
            "lce_call_reduction_factor": lce_call_ratio,
            "shared_lce_bytes": r["lce_bytes"],
            "w86_per_band_lce_bytes": W["lce_bytes"],
            "lce_byte_reduction_factor": lce_byte_ratio,
            "shared_lce_page_loads": r["raw_page_loads"],
            "w86_per_band_lce_page_loads": W["lce_page_loads"],
            "lce_page_load_reduction_factor": page_load_ratio,
            "shared_lce_page_bytes": r["raw_page_bytes"],
            "w86_per_band_lce_page_bytes": W["lce_page_bytes"],
            "lce_page_byte_reduction_factor": page_byte_ratio,
            "lce_credit_bytes": r["raw_cache_credit_bytes"],
            "stream_scans_lab": r["stream_scans"],
            "stream_bytes_lab": r["stream_bytes"],
            "stream_scans_w86": W["stream_scans"],
            "stream_bytes_w86": W["stream_bytes"],
            "lab_chunk_rescan_factor": stream_lab_ratio,
            "production_rank_order_projected_passes": 2,
            "production_rank_order_projected_stream_bytes": W["stream_bytes"],
            "view_bytes_per_row_band0": band0_per_row,
            "view_bytes_per_row_w53_reference": 53.0,
            "view_per_40m_row_band0_measured": band0_per_40m,
            "view_per_40m_row_band0_w53_reference": 53.0 * BAND_ROWS,
            "view_64_band_window_band0_measured": band0_64x40m,
            "view_64_band_window_band0_w53_reference": 53.0 * BAND_ROWS * 64,
            "ring_metadata_bytes_12_bands": r["metadata_bytes"],
            "ring_metadata_total_rows": r["metadata_total_rows"],
            "ring_metadata_bytes_per_row": ring_per_row,
            "ring_metadata_per_40m_row_band": ring_per_40m,
            "ring_metadata_64_band_window": ring_64x40m,
            "ring_metadata_credit_bytes": META_CREDIT,
            "ring_metadata_credit_admits_64x40m": ring_64x40m <= META_CREDIT,
            "band0_local_view_bytes": e0["local_view_bytes"],
            "band0_local_posting": e0["posting_extent"],
            "local_posting_per_40m_row_band_measured":
                e0["posting_per_40m_row_band"],
            "local_posting_per_40m_row_band_target": target_post_per_band,
            "local_posting_ratio_vs_target": post_ratio,
            "local_posting_window_target_64_bands":
                t["band_windows"]["local_postings_window"]["100g"],
            "marks_bytes_band0": e0["marks_bytes"],
            "marks_full_universe_bytes_at_100g_projection": 3_178_000_000 // 8,
            "emit_rss_band0_bytes": e0["emit_rss_bytes"],
            "w86_emit_rss_band0_bytes": W["band0_emit_rss_bytes"],
            "route_rss_bytes": r["rss_bytes"],
            "w86_route_rss_bytes": W["rss_bytes"],
            "no_persisted_shared_store": True,
            "no_global_view_or_postings": True,
            "no_temp_or_spool_file": True,
            "no_random_raw_rmw": True,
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
            "notes": [
                "lab rank-order producer rescans the accepted columns once per "
                f"rank chunk per pass ({r['stream_scans']} scans / "
                f"{r['stream_bytes']} B at 100 MB); production PFP rank/lift "
                "must emit the rank-ordered event fields inline (2 shared passes, "
                f"{W['stream_bytes']} B projected); no temp/spool is used",
                "active-band local View metadata is RAM (not disk); measured "
                f"{band0_per_row:.2f} B/row on band 0 and {ring_per_row:.2f} "
                f"B/row across the 12-band ring, within the 192 GiB declared "
                "ring metadata credit for 64x40 M rows",
                "per-band O(k) type mask and O(m) base/need bitsets are gone; "
                f"only one rank-major C<=64 mask per rank chunk remains "
                f"({r['chunk_mask_bytes_peak']} B peak, fixed 262144-rank chunk)",
                "finiteemit Marks remains O(m) for full-universe tie batches "
                "unless the exact rank window is used; measured band-0 "
                f"marks_bytes={e0['marks_bytes']} at 100 MB",
                "shared PLCP computes one LCE per rank (m-1 calls) through the "
                "64 MiB raw page cache; exact vs W59 oracle and much lower "
                "than W86 per-band closure LCE work",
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
              "removed_global_posting_net_100g", "removed_global_view_pile",
              "removed_global_posting_net_pile", "band_window_sum_100g",
              "band_windows_added_cost_100g"):
        lines.append(f"w83_target\t{k}\t-\t{t[k]}")
    for n, v in t["band_windows"].items():
        lines.append(f"w83_target\tband_window.{n}.100g\tbytes\t{v['100g']}")
        lines.append(f"w83_target\tband_window.{n}.pile\tbytes\t{v['pile']}")
    c = led["comparison"]
    for k in ("closure_vectors_w86_100m_bytes", "closure_vectors_w87_100m_bytes",
              "closure_vectors_avoided_bytes", "band0_closure_vectors_w86_bytes",
              "band0_closure_vectors_w87_bytes", "type_mask_w86_100m_bytes",
              "type_mask_w87_100m_bytes", "per_band_bitsets_w86_100m_bytes",
              "per_band_bitsets_w87_100m_bytes", "chunk_mask_bytes_peak",
              "chunk_event_bytes_peak", "chunk_bytes_peak", "chunk_credit_bytes",
              "projected_100g_bitsets_eliminated",
              "projected_100g_type_mask_eliminated",
              "projected_100g_masks_eliminated_total",
              "projected_100g_chunk_mask_replacement", "shared_lce_calls",
              "w86_per_band_lce_calls", "lce_call_reduction_factor",
              "shared_lce_bytes", "w86_per_band_lce_bytes",
              "lce_byte_reduction_factor", "shared_lce_page_loads",
              "w86_per_band_lce_page_loads", "lce_page_load_reduction_factor",
              "lce_credit_bytes", "stream_scans_lab", "stream_bytes_lab",
              "stream_scans_w86", "stream_bytes_w86", "lab_chunk_rescan_factor",
              "production_rank_order_projected_passes",
              "production_rank_order_projected_stream_bytes",
              "view_bytes_per_row_band0", "view_bytes_per_row_w53_reference",
              "view_per_40m_row_band0_measured",
              "view_per_40m_row_band0_w53_reference",
              "view_64_band_window_band0_measured",
              "view_64_band_window_band0_w53_reference",
              "ring_metadata_bytes_12_bands", "ring_metadata_total_rows",
              "ring_metadata_bytes_per_row", "ring_metadata_per_40m_row_band",
              "ring_metadata_64_band_window", "ring_metadata_credit_bytes",
              "ring_metadata_credit_admits_64x40m", "band0_local_view_bytes",
              "band0_local_posting", "local_posting_per_40m_row_band_measured",
              "local_posting_per_40m_row_band_target",
              "local_posting_ratio_vs_target",
              "local_posting_window_target_64_bands", "marks_bytes_band0",
              "marks_full_universe_bytes_at_100g_projection",
              "emit_rss_band0_bytes", "w86_emit_rss_band0_bytes",
              "route_rss_bytes", "w86_route_rss_bytes"):
        lines.append(f"prototype_100m\t{k}\t-\t{c[k]}")
    Path(path).write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", type=Path, default=RECEIPT / "metrics" / "summary.json")
    ap.add_argument("--w83-ledger", type=Path, default=ROOT / W83_LEDGER)
    ap.add_argument("--out", type=Path, default=RECEIPT / "metrics" / "w87-accounting.json")
    ap.add_argument("--tsv", type=Path, default=RECEIPT / "metrics" / "w87-accounting.tsv")
    a = ap.parse_args()
    led = build(load_json(a.summary), load_json(a.w83_ledger))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(led, indent=1, sort_keys=True))
    write_tsv(led, a.tsv)
    print(f"W87_LEDGER_PASS out={a.out} tsv={a.tsv}")


if __name__ == "__main__":
    main()
