#!/usr/bin/env python3
"""Compare the accepted W26 100 GB 1 GiB plan arm with the fresh W31 arm.

Reads both receipt metrics.json files; writes compare-w26-w31.tsv/json into
this receipt's metrics/ directory.  Honest shared-host observations: the two
runs overlapped different host loads, so ratios are observations, not a
controlled speedup claim.
"""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def nested(d, *keys):
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w26", type=Path, default=Path(
        "gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/plan100g-1g-parity/metrics/metrics.json"))
    ap.add_argument("--w31", type=Path, default=HERE / "metrics" / "metrics.json")
    ap.add_argument("--w26-arm", type=Path, default=Path(
        "/mnt/nvme1n1/erikg/w26/plan100g-1g/plan100g-paged-g1G/result.json"))
    ap.add_argument("--w31-arm", type=Path, default=Path(
        "/mnt/nvme1n1/erikg/w31/plan100g-1g/plan100g-w27paged-g1G/result.json"))
    ap.add_argument("--outdir", type=Path, default=HERE / "metrics")
    a = ap.parse_args()
    a.outdir.mkdir(parents=True, exist_ok=True)
    w26 = json.loads(a.w26.read_text())
    w31 = json.loads(a.w31.read_text())
    r26 = json.loads(a.w26_arm.read_text()) if a.w26_arm.is_file() else {}
    r31 = json.loads(a.w31_arm.read_text()) if a.w31_arm.is_file() else {}

    def v(name, getter):
        return (name, getter(w26), getter(w31))

    rows = [
        v("wall_s", lambda m: m.get("wall_s")),
        v("gnu_elapsed_s", lambda m: m.get("gnu_elapsed_s")),
        v("user_s", lambda m: m.get("user_s")),
        v("sys_s", lambda m: m.get("sys_s")),
        v("cpu_s", lambda m: m.get("cpu_s")),
        v("avg_cores", lambda m: m.get("avg_cores")),
        v("maxrss_kib", lambda m: m.get("maxrss_kib")),
        v("sampled_pss_anon_kib", lambda m: nested(m, "sampled_peak", "Pss_Anon")),
        v("sampled_pss_file_kib", lambda m: nested(m, "sampled_peak", "Pss_File")),
        v("sampled_rss_kib", lambda m: nested(m, "sampled_peak", "Rss")),
        v("sampled_vmhwm_kib", lambda m: nested(m, "sampled_peak", "VmHWM")),
        v("sampled_rf_rss_peak_kib", lambda m: m.get("sampled_rf_rss_peak_kib")),
        v("sampled_load1_peak", lambda m: m.get("sampled_load1_peak")),
        v("load_start", lambda m: m.get("load_start")),
        v("load_end", lambda m: m.get("load_end")),
        v("helper_session_wall_s", lambda m: None),
        v("helper_exit_s", lambda m: None),
        v("route_build_wall_s", lambda m: nested(m, "route_build", "wall_s")),
        v("route_build_cpu_s", lambda m: nested(m, "route_build", "cpu_s")),
        v("route_build_maxrss_kib", lambda m: nested(m, "route_build", "maxrss_kib")),
        v("view_s", lambda m: nested(m, "route_phases", "view_s")),
        v("route_s", lambda m: nested(m, "route_phases", "route_s")),
        v("root_census_s", lambda m: nested(m, "route_phases", "root_census_s")),
        v("root_plan_s", lambda m: nested(m, "route_phases", "root_plan_s")),
        v("root_encode_s", lambda m: nested(m, "route_phases", "root_encode_s")),
        v("refine_s", lambda m: nested(m, "route_phases", "refine_s")),
        v("refine_decode_s", lambda m: nested(m, "route_phases", "refine_decode_s")),
        v("refine_encode_s", lambda m: nested(m, "route_phases", "refine_encode_s")),
        v("refine_space_s", lambda m: nested(m, "route_phases", "refine_space_s")),
        v("refine_parents", lambda m: nested(m, "route_phases", "refine_parents")),
        v("refine_steps", lambda m: nested(m, "route_phases", "refine_steps")),
        v("refine_splits", lambda m: nested(m, "route_phases", "refine_splits")),
        v("plan_s", lambda m: nested(m, "plan_phases", "plan_s")),
        v("edge_peeks", lambda m: nested(m, "plan_phases", "edge_peeks")),
        v("session_wall_s", lambda m: nested(m, "session_phases", "session_wall_s")),
        v("view_scratch_peak_bytes", lambda m: nested(m, "view_scratch", "peak_bytes")),
        v("slots_preliminary", lambda m: m.get("slots_preliminary")),
        v("slots_final", lambda m: m.get("slots_final")),
        v("target_effective", lambda m: m.get("target_effective")),
        v("final_bands", lambda m: m.get("final_bands")),
        v("max_depth", lambda m: m.get("max_depth")),
        v("depth_passes", lambda m: m.get("depth_passes")),
        v("refined_offsets", lambda m: m.get("refined_offsets")),
        v("root_offsets", lambda m: m.get("root_offsets")),
        v("census_bytes", lambda m: m.get("census_bytes")),
        v("posting_extent", lambda m: m.get("posting_extent")),
        v("posting_peak", lambda m: m.get("posting_peak")),
        v("posting_read_bytes", lambda m: m.get("posting_read_bytes")),
        v("rows_floor_route_max_anonymous_bytes", lambda m: m.get("rows_floor_route_max_anonymous_bytes")),
        v("paged_pages", lambda m: m.get("paged_pages")),
        v("paged_file_bytes", lambda m: m.get("paged_file_bytes")),
        v("paged_flat_metadata_bytes", lambda m: m.get("paged_flat_metadata_bytes")),
        v("paged_pinned_peak_bytes", lambda m: m.get("paged_pinned_peak_bytes")),
        v("paged_credit_bytes", lambda m: nested(m, "paged_directory_final", "credit_bytes")),
        v("paged_lookups", lambda m: nested(m, "paged_directory_final", "lookups")),
        v("paged_page_hits", lambda m: nested(m, "paged_directory_final", "page_hits")),
        v("paged_page_loads", lambda m: nested(m, "paged_directory_final", "page_loads")),
        v("paged_evictions", lambda m: nested(m, "paged_directory_final", "evictions")),
        v("paged_page_read_bytes", lambda m: nested(m, "paged_directory_final", "page_read_bytes")),
        v("paged_plan_builds", lambda m: nested(m, "paged_directory_final", "plan_builds")),
        v("paged_plan_adopts", lambda m: nested(m, "paged_directory_final", "plan_adopts")),
        v("paged_digest", lambda m: m.get("paged_digest")),
        v("paged_publish_s", lambda m: nested(m, "paged_directory_publish", "publish_s")),
        v("lookahead_parents", lambda m: nested(m, "lookahead", "parents")),
        v("lookahead_passes", lambda m: nested(m, "lookahead", "passes")),
        v("lookahead_stops", lambda m: nested(m, "lookahead", "stops")),
        v("lookahead_open_windows", lambda m: nested(m, "lookahead", "open_windows")),
        v("lookahead_gen_fallbacks", lambda m: nested(m, "lookahead", "gen_fallbacks")),
        v("lookahead_digit_fallbacks", lambda m: nested(m, "lookahead", "digit_fallbacks")),
        v("lookahead_extra_decodes", lambda m: nested(m, "lookahead", "extra_decodes")),
        v("lookahead_max_children", lambda m: nested(m, "lookahead", "max_children")),
        v("parallel_waves", lambda m: nested(m, "parallel", "waves")),
        v("parallel_max_wave", lambda m: nested(m, "parallel", "max_wave")),
        v("parallel_windows", lambda m: nested(m, "parallel", "windows")),
        v("parallel_max_window", lambda m: nested(m, "parallel", "max_window")),
        v("parallel_extent_reserve_peak", lambda m: nested(m, "parallel", "extent_reserve_peak")),
        v("parallel_splits", lambda m: nested(m, "parallel", "splits")),
        v("parallel_jobs", lambda m: nested(m, "parallel", "jobs")),
        v("parallel_fallback", lambda m: nested(m, "parallel", "fallback")),
        v("construction_lines", lambda m: len(m.get("construction_lines") or [])),
        v("construction_mode", lambda m: m.get("construction_mode")),
        v("construction_bands_in", lambda m: m.get("construction_bands_in")),
        v("construction_bands_out", lambda m: m.get("construction_bands_out")),
        v("construction_pages_in", lambda m: m.get("construction_pages_in")),
        v("construction_pages_frontier", lambda m: m.get("construction_pages_frontier")),
        v("construction_pages_out", lambda m: m.get("construction_pages_out")),
        v("construction_file_extent_bytes", lambda m: m.get("construction_file_extent_bytes")),
        v("construction_window_credit_bytes", lambda m: m.get("construction_window_credit_bytes")),
        v("construction_work_credit_bytes", lambda m: m.get("construction_work_credit_bytes")),
        v("construction_work_required_bytes", lambda m: m.get("construction_work_required_bytes")),
        v("construction_bounded_floor_bytes", lambda m: m.get("construction_bounded_floor_bytes")),
        v("construction_frontier_peak", lambda m: m.get("construction_frontier_peak")),
        v("construction_lookups", lambda m: m.get("construction_lookups")),
        v("construction_page_hits", lambda m: m.get("construction_page_hits")),
        v("construction_page_loads", lambda m: m.get("construction_page_loads")),
        v("construction_evictions", lambda m: m.get("construction_evictions")),
        v("construction_page_read_bytes", lambda m: m.get("construction_page_read_bytes")),
        v("construction_page_write_bytes", lambda m: m.get("construction_page_write_bytes")),
        v("construction_output_digest", lambda m: m.get("construction_output_digest")),
        v("construction_order_digest", lambda m: m.get("construction_order_digest")),
        v("plan_sha256", lambda m: m.get("plan_sha256")),
        v("plan_bytes", lambda m: m.get("plan_bytes")),
        v("rc", lambda m: m.get("rc")),
        v("refusal_or_fallback_count", lambda m: m.get("refusal_or_fallback_count")),
    ]
    for name, getter in (
        ("helper_session_wall_s", lambda m: nested(m, "coordinator", "helper_session_wall_s")),
        ("helper_exit_s", lambda m: nested(m, "coordinator", "helper_exit_s")),
        ("total_wall_s", lambda m: nested(m, "coordinator", "total_wall_s")),
    ):
        rows = [r for r in rows if r[0] != name]
        rows.append((name, getter(r26), getter(r31)))
    def num(v):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
        if isinstance(v, str):
            try:
                return int(v)
            except ValueError:
                try:
                    return float(v)
                except ValueError:
                    return None
        return None

    out = []
    for name, a26, a31 in rows:
        delta = ratio = ""
        n26, n31 = num(a26), num(a31)
        if n26 is not None and n31 is not None:
            delta = n31 - n26
            ratio = (n26 / n31) if n31 else ""
        out.append({"metric": name, "w26": a26, "w31": a31,
                    "delta_w31_minus_w26": delta, "ratio_w26_over_w31": ratio})
    with (a.outdir / "compare-w26-w31.tsv").open("w") as f:
        f.write("metric\tw26\tw31\tdelta_w31_minus_w26\tratio_w26_over_w31\n")
        for r in out:
            f.write(f"{r['metric']}\t{r['w26']}\t{r['w31']}\t{r['delta_w31_minus_w26']}\t{r['ratio_w26_over_w31']}\n")
    (a.outdir / "compare-w26-w31.json").write_text(json.dumps(out, indent=2) + "\n")
    key = {r["metric"]: r for r in out}
    print(json.dumps({k: {kk: key[k][kk] for kk in ("w26", "w31", "ratio_w26_over_w31")}
                      for k in ("wall_s", "route_build_wall_s", "refine_s",
                                "refine_decode_s", "refine_encode_s", "plan_s",
                                "avg_cores", "maxrss_kib", "final_bands",
                                "rows_floor_route_max_anonymous_bytes",
                                "construction_lines", "construction_bounded_floor_bytes",
                                "plan_sha256")}, indent=2))


if __name__ == "__main__":
    main()
