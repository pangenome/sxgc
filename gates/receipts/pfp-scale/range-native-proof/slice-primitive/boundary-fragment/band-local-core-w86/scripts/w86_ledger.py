#!/usr/bin/env python3
"""W86 accounting: measured 100 MB band-local inline-routing prototype vs the
accepted W83 no-store target ledger (no 100 GB/Pile claims beyond W83)."""
import argparse
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "xsa").is_dir())
RECEIPT = Path(__file__).resolve().parents[1]
W83_LEDGER = ("gates/receipts/pfp-scale/range-native-proof/slice-primitive/"
              "disk/pile-ledger-w83/metrics/ledger.json")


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
    r12 = pr["route_12_bands"]
    tot = r12["total"]
    e0 = pr["emit_inline_band0"]
    e1 = pr["emit_inline_band1"]
    b0 = pr["baseline_emit_band0"]
    w0 = pr["writer_band0"]
    w1 = pr["writer_band1"]
    rows0 = int(e0["emit"]["rows"])
    view0 = int(e0["emit"]["local_metadata_bytes"])
    post0 = int(e0["emit"]["posting_extent"])
    target_post_per_band = (
        target_summary(w83)["band_windows"]["local_postings_window"]["100g"] / 64.0)
    return {
        "fixture_row_sha_equal":
            summary["fixture"]["row_sha_equal"],
        "fixture_route_exact":
            summary["fixture"]["route"]["oracle"]["all_exact"] == "1",
        "selection_compact_bytes": pr["selection"]["bytes"],
        "selection_files": len(pr["selection"]["files"]),
        "route_12_bands": {
            "passes": int(tot["passes"]),
            "events": int(tot["events"]),
            "stream_bytes": int(tot["stream_bytes"]),
            "route_probes": int(tot["route_probes"]),
            "route_hits": int(tot["route_hits"]),
            "selected_ranks": int(tot["selected_ranks"]),
            "base_ranks": int(tot["base_ranks"]),
            "extra_only": int(tot["extra_only"]),
            "records": int(tot["records"]),
            "groups": int(tot["groups"]),
            "rmq_values": int(tot["rmq_values"]),
            "record_bytes_min": int(tot["record_bytes_min"]),
            "group_bytes_min": int(tot["group_bytes_min"]),
            "record_bytes_cols": int(tot["record_bytes_cols"]),
            "need_rank_bytes": int(tot["need_rank_bytes"]),
            "type_mask_bytes": int(tot["type_mask_bytes"]),
            "base_bits_bytes": int(tot["base_bits_bytes"]),
            "need_bits_bytes": int(tot["need_bits_bytes"]),
            "raw_lce_calls": int(tot["raw_lce_calls"]),
            "raw_lce_bytes": int(tot["raw_lce_bytes"]),
            "raw_page_loads": int(tot["raw_page_loads"]),
            "raw_page_bytes": int(tot["raw_page_bytes"]),
            "raw_cache_credit_bytes": int(tot["raw_cache_credit_bytes"]),
            "pass1_s": float(tot["pass1_s"]),
            "pass2_s": float(tot["pass2_s"]),
            "sort_s": float(tot["sort_s"]),
            "plcp_s": float(tot["plcp_s"]),
            "total_s": float(tot["total_s"]),
            "oracle_all_exact": r12["oracle"]["all_exact"] == "1",
            "w59_band_counts_equal": pr["w59_band_counts_equal"],
            "rss_bytes": int(r12["rss"]["maxrss_kib"]) * 1024,
        },
        "emit_band0": {
            "row_sha256": e0["row_sha256"],
            "pin_equal": pr["band0_pin_equal"],
            "rows": rows0,
            "descriptors": int(e0["emit"]["descriptors"]),
            "local_view_bytes": view0,
            "local_view_bytes_per_row": view0 / rows0,
            "posting_extent": post0,
            "posting_per_40m_row_band": post0 * 40_000_000 / rows0,
            "target_local_posting_per_40m_row_band": target_post_per_band,
            "marks_bytes": int(e0["emit"]["marks_bytes"]),
            "arena_bytes": int(e0["emit"]["arena_bytes"]),
            "inline_route_s": float(e0["emit"]["inline_route_s"]),
            "emit_total_s": float(e0["emit"]["total_s"]),
            "view_s": float(e0["emit"]["view_s"]),
            "emit_lce_calls": int(e0["emit"]["raw_lce_calls"]),
            "baseline_emit_lce_calls": int(b0["emit"]["raw_lce_calls"]),
            "baseline_local_view_bytes": int(b0["emit"]["local_metadata_bytes"]),
            "baseline_view_s": float(b0["emit"]["view_s"]),
        },
        "emit_band1": {
            "row_sha256": e1["row_sha256"],
            "pin_equal": pr["band1_pin_equal"],
            "rows": int(e1["emit"]["rows"]),
            "row_base": int(e1["emit"]["row_base"]),
            "run_base": int(e1["emit"]["run_base"]),
            "local_view_bytes": int(e1["emit"]["local_metadata_bytes"]),
            "posting_extent": int(e1["emit"]["posting_extent"]),
            "inline_route_s": float(e1["emit"]["inline_route_s"]),
            "emit_total_s": float(e1["emit"]["total_s"]),
        },
        "writer_band0": {
            "group_bytes": w0["group_bytes"],
            "chi_raw_bytes": w0["chi_raw_bytes"],
            "carry_bytes": w0["carry_file"]["bytes"],
            "chi_chunks_bytes": w0["chi_chunks_bytes"],
            "tail_bytes": w0["tail_bytes"],
            "carry_run_base": w0["carry_file"]["run_base"],
            "artifacts_equal_baseline":
                summary.get("writer_artifacts_equal_baseline") is not None,
            "chi_chunks_equal_convert": w0["chi_chunks_equal_convert"],
        },
        "writer_band1": {
            "group_bytes": w1["group_bytes"],
            "chi_raw_bytes": w1["chi_raw_bytes"],
            "carry_bytes": w1["carry_file"]["bytes"],
            "carry_run_base": w1["carry_file"]["run_base"],
            "carry_fixes": w1["carry_file"]["fixes"],
        },
        "refusals": len(summary["refusals"]),
        "product_tree_diff": summary["product_tree_diff"],
    }


def build(summary, w83):
    t = target_summary(w83)
    p = prototype_summary(summary, w83)
    r = p["route_12_bands"]
    e = p["emit_band0"]
    shared_route_events = r["events"]
    shared_route_bytes = r["stream_bytes"]
    w59_passes = 12
    w59_events = 38_046_372
    w59_stream_bytes = 608_741_952
    return {
        "lane": "W86 band-local execution core accounting",
        "units": "decimal bytes; GB=1e9; TB=1e12; projections are W83 ledger values",
        "w83_target": t,
        "prototype_100m": p,
        "comparison": {
            "shared_passes": r["passes"],
            "per_band_independent_passes_w59": w59_passes,
            "shared_events": shared_route_events,
            "per_band_independent_events_w59": w59_events,
            "shared_stream_bytes": shared_route_bytes,
            "per_band_independent_stream_bytes_w59": w59_stream_bytes,
            "pass_reduction_factor": w59_passes / r["passes"],
            "stream_reduction_factor": w59_stream_bytes / shared_route_bytes,
            "fanout_records_per_event": r["route_hits"] / r["events"],
            "occurrence_events": r["events"] // 2,
            "fanout_records_per_occurrence":
                r["route_hits"] / (r["events"] // 2),
            "route_probes_per_occurrence": r["route_probes"] / (r["events"] // 2),
            "closure_min_bytes_total_100m": r["record_bytes_min"] + r["group_bytes_min"],
            "closure_min_bytes_band0": int(summary["prototype_100m"]
                                           ["emit_inline_band0"]["route"]
                                           ["record_bytes_min"]) +
                                       int(summary["prototype_100m"]
                                           ["emit_inline_band0"]["route"]
                                           ["group_bytes_min"]),
            "global_view_100m_oracle": 58_258_522,
            "global_posting_100m_oracle": 115_373_840,
            "band0_local_posting": e["posting_extent"],
            "band0_local_view_bytes": e["local_view_bytes"],
            "band0_view_ratio_vs_global_view":
                e["local_view_bytes"] / 58_258_522,
            "band0_posting_ratio_vs_global_posting":
                e["posting_extent"] / 115_373_840,
            "view_bytes_per_row_measured": e["local_view_bytes_per_row"],
            "view_bytes_per_row_w53_reference": 53.0,
            "view_per_40m_row_band_measured":
                e["local_view_bytes_per_row"] * 40_000_000,
            "view_per_40m_row_band_w53_reference": 53.0 * 40_000_000,
            "view_64_band_window_ram_measured":
                e["local_view_bytes_per_row"] * 40_000_000 * 64,
            "view_64_band_window_ram_w53_reference": 53.0 * 40_000_000 * 64,
            "local_posting_per_40m_row_band_measured":
                e["posting_per_40m_row_band"],
            "local_posting_per_40m_row_band_target":
                e["target_local_posting_per_40m_row_band"],
            "local_posting_ratio_vs_target":
                e["posting_per_40m_row_band"] /
                e["target_local_posting_per_40m_row_band"],
            "lce_page_loads": r["raw_page_loads"],
            "lce_page_bytes": r["raw_page_bytes"],
            "lce_credit_bytes": r["raw_cache_credit_bytes"],
            "lce_plcp_s": r["plcp_s"],
            "w59_closure_total_s": 2.664,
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
            "local_view_ram_64x40m_measured_bytes":
                e["local_view_bytes_per_row"] * 40_000_000 * 64,
            "local_view_ram_64x40m_w53_reference_bytes": 53.0 * 40_000_000 * 64,
            "marks_bytes_100m_band0": e["marks_bytes"],
            "marks_full_universe_bytes_at_100g_projection":
                3_178_000_000 // 8,
            "per_band_type_mask_bytes_100m": r["type_mask_bytes"],
            "per_band_bitsets_bytes_100m": r["base_bits_bytes"] + r["need_bits_bytes"],
            "notes": [
                "local View rank metadata is RAM (53 B/row reference; measured "
                f"{e['local_view_bytes_per_row']:.2f} B/row), not a disk store",
                "per-band need/base bitsets and the global type_mask are O(m) / O(k) "
                "in the prototype; production must chunk them per W61 rank-chunk "
                "or route from the rank/lift stage",
                "finiteemit Marks is O(m) for full-universe tie batches unless the "
                "exact rank window is used; measured band-0 marks_bytes=402632 at "
                "100 MB (m=3170531)",
                "bounded raw LCE page cache costs 8296492 page loads / 33.98 GB "
                "copied / 16.72 s for 12 bands at 100 MB vs 2.66 s mapped-raw W59 "
                "closure; keep a raw window or lift-stream LCE in production",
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
    for k in ("shared_passes", "per_band_independent_passes_w59",
              "shared_events", "per_band_independent_events_w59",
              "shared_stream_bytes", "per_band_independent_stream_bytes_w59",
              "pass_reduction_factor", "stream_reduction_factor",
              "fanout_records_per_event", "closure_min_bytes_total_100m",
              "closure_min_bytes_band0", "global_view_100m_oracle",
              "global_posting_100m_oracle", "band0_local_posting",
              "band0_local_view_bytes", "band0_view_ratio_vs_global_view",
              "band0_posting_ratio_vs_global_posting",
              "view_bytes_per_row_measured", "view_per_40m_row_band_measured",
              "view_64_band_window_ram_measured",
              "local_posting_per_40m_row_band_measured",
              "local_posting_per_40m_row_band_target",
              "local_posting_ratio_vs_target", "lce_page_loads", "lce_page_bytes",
              "lce_credit_bytes", "lce_plcp_s", "w59_closure_total_s"):
        lines.append(f"prototype_100m\t{k}\t-\t{c[k]}")
    Path(path).write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", type=Path, default=RECEIPT / "metrics" / "summary.json")
    ap.add_argument("--w83-ledger", type=Path, default=ROOT / W83_LEDGER)
    ap.add_argument("--out", type=Path, default=RECEIPT / "metrics" / "w86-accounting.json")
    ap.add_argument("--tsv", type=Path, default=RECEIPT / "metrics" / "w86-accounting.tsv")
    a = ap.parse_args()
    led = build(load_json(a.summary), load_json(a.w83_ledger))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(led, indent=1, sort_keys=True))
    write_tsv(led, a.tsv)
    print(f"W86_LEDGER_PASS out={a.out} tsv={a.tsv}")


if __name__ == "__main__":
    main()
