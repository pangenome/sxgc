#!/usr/bin/env python3
"""Recompute the W31 100 GB / 1.31 TB Pile working-disk and one-day math.

Every input carries a measured/projected label.  Measured values come from the
accepted receipts named in capacity-inputs.json and this W31 run's
metrics/metrics.json; projected values are linear ratios or the W21/W24
synthetic store geometry, and are labelled projected.  The script never reads
or writes accepted M5 artifacts.
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
GB = 1e9
TB = 1e12


def load(name):
    return json.loads((HERE / name).read_text())


def dir_geometry(bands, w24):
    pages = math.ceil(bands / w24["dir_page_bands"])
    file_bytes = w24["dir_header_bytes"] + pages * w24["dir_page_bytes"]
    extent_bytes = file_bytes + w24["construction_frontier_reserved_pages"] * w24["dir_page_bytes"]
    return {
        "bands": bands,
        "pages": pages,
        "file_bytes": file_bytes,
        "extent_bytes": extent_bytes,
        "pinned_window_bytes": w24["construction_window_bytes"],
        "bounded_credits_bytes": w24["ten_gb_one_gib_bounded_credits_bytes"],
        "construction_bounded_floor_bytes": w24["construction_bounded_floor_bytes"],
    }


def main():
    inp = load("capacity-inputs.json")
    w23 = inp["w23_10g_measured"]
    w15 = inp["w15_w18_measured"]
    w19 = inp["w19_measured"]
    w24 = inp["w21_w22_w24_measured"]
    m5 = inp["m5_100g_measured"]
    m5gb = m5["components_gb"]
    pile = inp["pile"]
    ratio = pile["ratio_vs_100g"]
    one_day = pile["one_day_s"]
    w26_in = inp["w26_100g_plan_measured"]
    mp = HERE / "metrics" / "metrics.json"
    w31 = json.loads(mp.read_text()) if mp.is_file() else None

    # W23 measured per-byte ratios (10 GB -> arbitrary input size).
    r = {
        "chi_chunk_per_input": w23["chi_chunk_bytes"] / w23["input_bytes"],
        "chi_raw_per_input": w23["chi_raw_u64_bytes"] / w23["input_bytes"],
        "fragments_per_input": w23["fragments_bytes"] / w23["input_bytes"],
        "tails_per_input": w23["tails_bytes"] / w23["input_bytes"],
        "wires_per_input": w23["wires_bytes"] / w23["input_bytes"],
        "trailer_per_input": w23["trailer_bytes"] / w23["input_bytes"],
        "output_per_input": w23["index_output_bytes"] / w23["input_bytes"],
        "carries_per_input": (w23["carries_dir_bytes"] + w23["full_bytes"]
                              - w23["chi_chunk_bytes"] - w23["tails_bytes"]) / w23["input_bytes"],
    }
    r["chi_ratio"] = w23["chi_raw_u64_bytes"] / w23["chi_chunk_bytes"]
    r["chi_bits_per_witness"] = w23["chi_chunk_bytes"] * 8 / w23["chi_distinct_witnesses"]
    r["one_gb_chi_ratio"] = w15["one_gb_raw_chi_bytes"] / w15["one_gb_chunk_bytes"]
    r["one_gb_chi_bits_per_witness"] = w15["one_gb_chunk_bytes"] * 8 / w15["one_gb_distinct"]
    r["hundred_mb_chi_ratio"] = w15["hundred_mb_raw_chi_bytes"] / w15["hundred_mb_chunk_bytes"]
    r["hundred_mb_chi_bits_per_witness"] = w15["hundred_mb_chunk_bytes"] * 8 / w15["hundred_mb_distinct"]

    chi_chunk_100_w23_ratio = r["chi_chunk_per_input"] * 100.0
    chi_chunk_100_m5raw_div_w23ratio = m5gb["chi_raw"] / r["chi_ratio"]
    chi_chunk_100_m5raw_div_w15ratio = m5gb["chi_raw"] / r["one_gb_chi_ratio"]
    proj100 = {
        "chi_chunk_gb": {
            "projected_w23_ratio": chi_chunk_100_w23_ratio,
            "projected_m5_raw_div_w23_ratio": chi_chunk_100_m5raw_div_w23ratio,
            "projected_m5_raw_div_w15_ratio": chi_chunk_100_m5raw_div_w15ratio,
            "measured_m5_raw_gb": m5gb["chi_raw"],
        },
        "fragments_gb": {
            "projected_w23_ratio": r["fragments_per_input"] * 100.0,
            "measured_m5_gb": m5gb["boundary_fragments"],
        },
        "writer_groups_gb": {
            "measured_w23_chi_only_gb": 0.0,
            "measured_m5_legacy_gb": m5gb["writer_groups"],
        },
        "tails_gb": {
            "projected_w23_ratio": r["tails_per_input"] * 100.0,
            "projected_m5_m20_measured": m5gb["context_tails_m20_partials"],
            "measured_m5_legacy_gb": m5gb["context_tails"],
            "removed_repeated_m15_gb": m5gb["context_tails_repeated_m15"],
        },
        "carries_local_logs_gb": {
            "projected_w23_ratio": r["carries_per_input"] * 100.0,
            "projected_w19_compact_512ranges": w19["projection_512ranges_compact_gb"],
            "measured_m5_legacy_gb": m5gb["carries_local_logs"],
        },
        "wires_gb": {"projected_w23_ratio": r["wires_per_input"] * 100.0},
        "trailer_gb": {"projected_w23_ratio": r["trailer_per_input"] * 100.0},
        "output_gb": {
            "projected_w23_ratio": r["output_per_input"] * 100.0,
            "measured_m5_gb": m5gb["output"],
        },
    }

    w31_bands = (w31 or {}).get("final_bands")
    band_counts = {
        "w31_observed_bands": w31_bands,
        "w26_observed_bands": w26_in["final_bands"],
        "w23_plan100g_4g_bands": 2944,
        "w24_100g_ideal_6210": 6210,
        "w24_100g_plausible_12420": 12420,
        "w24_pile_sensitivity_162696": 162696,
    }
    directories = {}
    for name, bands in band_counts.items():
        if bands:
            d = dir_geometry(int(bands), w24)
            d["source"] = "measured W31" if name.startswith("w31") else (
                "measured W26" if name.startswith("w26") else "projected")
            directories[name] = d

    inputs_100 = m5gb["input_columns"]
    view_100 = (float(((w31 or {}).get("view_scratch") or {}).get("peak_bytes", 0))
                or float(w26_in["view_scratch_peak_bytes"])) / GB
    posting_100 = (float((w31 or {}).get("posting_extent") or w26_in["posting_extent"])) / GB
    paged_final = (w31 or {}).get("paged_directory_final") or {}
    dir_100 = float(paged_final.get("file_bytes") or w26_in["paged_file_bytes"]) / GB
    updated_100 = {
        "inputs_gb": inputs_100,
        "view_scratch_gb": view_100,
        "posting_extent_gb": posting_100,
        "directory_extent_gb": dir_100,
    }
    artifact_low = {
        "chi_chunk_gb": chi_chunk_100_m5raw_div_w23ratio,
        "fragments_gb": m5gb["boundary_fragments"],
        "writer_groups_gb": 0.0,
        "tails_gb": m5gb["context_tails_m20_partials"],
        "carries_gb": w19["projection_512ranges_compact_gb"],
        "wires_gb": proj100["wires_gb"]["projected_w23_ratio"],
        "trailer_gb": proj100["trailer_gb"]["projected_w23_ratio"],
    }
    artifact_high = {
        "chi_chunk_gb": chi_chunk_100_w23_ratio,
        "fragments_gb": proj100["fragments_gb"]["projected_w23_ratio"],
        "writer_groups_gb": 0.0,
        "tails_gb": proj100["tails_gb"]["projected_w23_ratio"],
        "carries_gb": proj100["carries_local_logs_gb"]["projected_w23_ratio"],
        "wires_gb": proj100["wires_gb"]["projected_w23_ratio"],
        "trailer_gb": proj100["trailer_gb"]["projected_w23_ratio"],
    }
    output_low = m5gb["output"]
    output_high = proj100["output_gb"]["projected_w23_ratio"]
    total_low = (inputs_100 + view_100 + posting_100 + dir_100 + sum(artifact_low.values()) + output_low)
    total_high = (inputs_100 + view_100 + posting_100 + dir_100 + sum(artifact_high.values()) + output_high)
    construction_extent_gb = float(((w31 or {}).get("construction_file_extent_bytes") or 0)) / GB
    updated_100.update({
        "construction_store_extent_gb": construction_extent_gb,
        "route_metadata_peak_gb": dir_100 + construction_extent_gb,
        "total_including_construction_low_gb": total_low + construction_extent_gb,
        "total_including_construction_high_gb": total_high + construction_extent_gb,
        "artifact_low_gb": artifact_low,
        "artifact_high_gb": artifact_high,
        "artifact_low_sum_gb": sum(artifact_low.values()),
        "artifact_high_sum_gb": sum(artifact_high.values()),
        "output_low_measured_m5_gb": output_low,
        "output_high_projected_w23_gb": output_high,
        "total_including_output_low_gb": total_low,
        "total_including_output_high_gb": total_high,
        "total_excluding_output_high_gb": total_high - output_high,
        "measured_m5_helper_subtotal_gb": m5gb["helper_subtotal"],
        "reduction_vs_m5_subtotal_high_gb": m5gb["helper_subtotal"] - (total_high - output_high),
    })

    # W25/W27 paged construction at the measured 100 GB 1 GiB geometry.
    construction = {
        "applicable": bool(w31 and w31.get("construction_applicable")),
        "mode": (w31 or {}).get("construction_mode"),
        "bands_in": (w31 or {}).get("construction_bands_in"),
        "bands_out": (w31 or {}).get("construction_bands_out"),
        "pages_in": (w31 or {}).get("construction_pages_in"),
        "pages_frontier": (w31 or {}).get("construction_pages_frontier"),
        "pages_out": (w31 or {}).get("construction_pages_out"),
        "page_bytes": (w31 or {}).get("construction_page_bytes"),
        "file_extent_bytes": (w31 or {}).get("construction_file_extent_bytes"),
        "touched_bytes": (w31 or {}).get("construction_touched_bytes"),
        "cache_pages": (w31 or {}).get("construction_cache_pages"),
        "credit_bytes": (w31 or {}).get("construction_credit_bytes"),
        "window_credit_bytes": (w31 or {}).get("construction_window_credit_bytes"),
        "work_credit_bytes": (w31 or {}).get("construction_work_credit_bytes"),
        "work_required_bytes": (w31 or {}).get("construction_work_required_bytes"),
        "bounded_floor_bytes": (w31 or {}).get("construction_bounded_floor_bytes"),
        "frontier_reserved": (w31 or {}).get("construction_frontier_reserved"),
        "frontier_peak": (w31 or {}).get("construction_frontier_peak"),
        "lookups": (w31 or {}).get("construction_lookups"),
        "page_hits": (w31 or {}).get("construction_page_hits"),
        "page_loads": (w31 or {}).get("construction_page_loads"),
        "evictions": (w31 or {}).get("construction_evictions"),
        "page_read_bytes": (w31 or {}).get("construction_page_read_bytes"),
        "page_write_bytes": (w31 or {}).get("construction_page_write_bytes"),
        "pages_written": (w31 or {}).get("construction_pages_written"),
        "max_cached_pages": (w31 or {}).get("construction_max_cached_pages"),
        "cached_peak_bytes": (w31 or {}).get("construction_cached_peak_bytes"),
        "pinned_peak_bytes": (w31 or {}).get("construction_pinned_peak_bytes"),
        "input_digest": (w31 or {}).get("construction_input_digest"),
        "output_digest": (w31 or {}).get("construction_output_digest"),
        "order_digest": (w31 or {}).get("construction_order_digest"),
        "route_floor_max_anonymous_bytes_w31": (w31 or {}).get("rows_floor_route_max_anonymous_bytes"),
        "route_floor_max_anonymous_bytes_w26": w26_in["rows_floor_route_max_anonymous_bytes"],
        "route_floor_w26_flat_metadata_bytes": w26_in["paged_flat_metadata_bytes"],
        "route_floor_reduction_vs_w26_bytes": (
            None if not w31 else w26_in["rows_floor_route_max_anonymous_bytes"]
            - (w31.get("rows_floor_route_max_anonymous_bytes") or 0)),
    }

    # Pile projections (TB decimal).
    floors = inp["stocktake_floors_pile_tb"]
    pile_art_low = {k: v * ratio / 1000.0 for k, v in artifact_low.items()}
    pile_art_high = {k: v * ratio / 1000.0 for k, v in artifact_high.items()}
    pile_output_low = output_low * ratio / 1000.0
    pile_output_high = output_high * ratio / 1000.0
    pile_dir = (directories["w24_pile_sensitivity_162696"]["extent_bytes"] / GB) * ratio / 1000.0
    pile_fixed = floors["input_columns"] + floors["view_scratch"] + floors["posting_extent"]
    pile_total_low = pile_fixed + pile_dir + sum(pile_art_low.values()) + pile_output_low
    pile_total_high = pile_fixed + pile_dir + sum(pile_art_high.values()) + pile_output_high
    free = inp.get("host_free_space_bytes_measured_at_w31_start",
                   inp["host_free_space_bytes_measured_at_start"])
    updated_pile = {
        "fixed_input_view_posting_tb": pile_fixed,
        "input_columns_tb": floors["input_columns"],
        "view_scratch_tb": floors["view_scratch"],
        "posting_extent_tb": floors["posting_extent"],
        "page_locator_upper_tb": floors["page_locator_upper"],
        "directory_extent_tb": pile_dir,
        "artifact_low_tb": pile_art_low,
        "artifact_high_tb": pile_art_high,
        "output_low_tb": pile_output_low,
        "output_high_tb": pile_output_high,
        "total_projected_low_tb": pile_total_low,
        "total_projected_high_tb": pile_total_high,
        "total_excluding_output_high_tb": pile_total_high - pile_output_high,
        "stocktake_legacy_artifacts_total_tb": floors["legacy_artifacts_total"],
        "stocktake_conservative_listed_sum_tb": floors["conservative_listed_sum"],
        "helper_target_tb": floors["helper_target_tb"],
        "hard_preflight_envelope_tb": floors["hard_preflight_envelope_tb"],
        "free_nvme1n1_tb": free["nvme1n1_available"] / TB,
        "free_nvme2n1_tb": free["nvme2n1_available"] / TB,
        "free_total_two_volumes_tb": (free["nvme1n1_available"]
                                      + free["nvme2n1_available"]) / TB,
    }

    budget_100g = one_day / ratio
    required_rate = pile["input_bytes"] / one_day
    wall = {
        "one_day_s": one_day,
        "pile_ratio": ratio,
        "one_day_100g_equivalent_budget_s": budget_100g,
        "required_pile_positions_per_s": required_rate,
        "m5_100g_full_wall_s": m5["wall_s"],
        "m5_100g_full_x_budget": m5["wall_s"] / budget_100g,
        "m5_100g_full_positions_per_s": m5["input_bytes"] / m5["wall_s"],
        "m5_100g_full_pile_linear_days": m5["wall_s"] * ratio / one_day,
        "m5_100g_helper_wall_s": m5["helper_wall_s"],
        "m5_100g_helper_x_budget": m5["helper_wall_s"] / budget_100g,
        "m5_100g_helper_pile_linear_days": m5["helper_wall_s"] * ratio / one_day,
        "m5_100g_route_s": m5["route_s"],
        "m5_100g_route_x_budget": m5["route_s"] / budget_100g,
        "m5_100g_route_pile_linear_days": m5["route_s"] * ratio / one_day,
        "w23_10g_combined_wall_s": w23["wall_s"],
        "w23_10g_combined_100g_linear_s": w23["wall_s"] * 10.0,
        "w23_10g_combined_100g_linear_x_budget": w23["wall_s"] * 10.0 / budget_100g,
        "w23_10g_combined_pile_linear_days": w23["wall_s"] * ratio * 10.0 / one_day,
        "w23_10g_combined_positions_per_s": w23["input_bytes"] / w23["wall_s"],
        "w23_10g_route_s": w23["route_build_wall_s"],
        "w23_plan100g_4g_wall_s": 4276.87,
        "w23_plan100g_4g_x_budget": 4276.87 / budget_100g,
        "w23_plan100g_4g_pile_linear_days": 4276.87 * ratio / one_day,
        "w26_100g_1g_plan_wall_s": w26_in["wall_s"],
        "w26_100g_1g_plan_x_budget": w26_in["wall_s"] / budget_100g,
        "w26_100g_1g_plan_pile_linear_days": w26_in["wall_s"] * ratio / one_day,
        "w26_100g_1g_route_wall_s": w26_in["route_wall_s"],
        "w26_100g_1g_route_x_budget": w26_in["route_wall_s"] / budget_100g,
        "w26_100g_1g_route_pile_linear_days": w26_in["route_wall_s"] * ratio / one_day,
        "w26_100g_1g_plan_positions_per_s": 100e9 / w26_in["wall_s"],
        "w26_100g_1g_refine_s": w26_in["refine_s"],
    }
    if w31:
        w31_wall = float(w31["wall_s"])
        route_wall = float((w31.get("route_build") or {}).get("wall_s"))
        refine = float((w31.get("route_phases") or {}).get("refine_s"))
        decode = float((w31.get("route_phases") or {}).get("refine_decode_s"))
        encode = float((w31.get("route_phases") or {}).get("refine_encode_s"))
        route_cpu = float((w31.get("route_build") or {}).get("cpu_s"))
        wall.update({
            "w31_100g_1g_plan_wall_s": w31_wall,
            "w31_100g_1g_plan_x_budget": w31_wall / budget_100g,
            "w31_100g_1g_plan_pile_linear_days": w31_wall * ratio / one_day,
            "w31_100g_1g_route_wall_s": route_wall,
            "w31_100g_1g_route_x_budget": route_wall / budget_100g,
            "w31_100g_1g_route_pile_linear_days": route_wall * ratio / one_day,
            "w31_100g_1g_plan_positions_per_s": 100e9 / w31_wall if w31_wall else None,
            "w31_100g_1g_route_avg_cores": route_cpu / route_wall if route_wall else None,
            "w31_100g_1g_refine_s": refine,
            "w31_100g_1g_refine_decode_s": decode,
            "w31_100g_1g_refine_encode_s": encode,
            "w31_vs_w26_wall_ratio": w26_in["wall_s"] / w31_wall,
            "w31_vs_w26_route_ratio": w26_in["route_wall_s"] / route_wall,
            "w31_vs_w26_refine_ratio": w26_in["refine_s"] / refine,
            "w31_vs_w26_decode_ratio": w26_in["refine_decode_s"] / decode,
            "w31_vs_w26_encode_ratio": w26_in["refine_encode_s"] / encode,
            "w31_vs_w26_route_delta_s": route_wall - w26_in["route_wall_s"],
            "w26_host_load_start": w26_in["host_load_start"],
            "w26_host_load_end": w26_in["host_load_end"],
            "w31_host_load_start": w31.get("load_start"),
            "w31_host_load_end": w31.get("load_end"),
            "w26_sampled_load1_peak": w26_in["sampled_load1_peak"],
            "w31_sampled_load1_peak": w31.get("sampled_load1_peak"),
        })

    out = {
        "labels": {
            "measured": "directly observed in the named accepted receipt or the W31 run",
            "projected": "linear ratio, M5 raw count divided by measured ratio, or W21/W24 synthetic store geometry; not a 100 GB/Pile run with all gates",
        },
        "ratios_measured": r,
        "projected_100g": proj100,
        "paged_directory_geometry": directories,
        "updated_100g_working_disk_gb": updated_100,
        "construction_paged_measured": construction,
        "updated_pile_working_disk_tb": updated_pile,
        "one_day_wall_math": wall,
        "w31_measured": w31,
    }
    (HERE / "capacity-estimate.json").write_text(json.dumps(out, indent=2) + "\n")

    rows = [
        ("W23 10GB chi chunk bytes / 10GB input", f"{r['chi_chunk_per_input']*100:.4f} GB per 100GB", "measured W23 10GB", "3,230,872,590 B / 10,000,000,000 B"),
        ("W23 10GB chi compression ratio", f"{r['chi_ratio']:.3f}x", "measured W23 10GB", "21,415,400,048 B raw u64 / 3,230,872,590 B chunk"),
        ("W23 10GB chi bits/witness", f"{r['chi_bits_per_witness']:.3f}", "measured W23 10GB", "2,676,925,006 distinct, 40,877 chunks"),
        ("W23 10GB fragments ratio", f"{r['fragments_per_input']*100:.4f} GB per 100GB", "measured W23 10GB", "7,498,698,125 B"),
        ("W23 10GB tails ratio", f"{r['tails_per_input']*100:.4f} GB per 100GB", "measured W23 10GB", "693,357,024 B"),
        ("W23 10GB carries ratio", f"{r['carries_per_input']*100:.4f} GB per 100GB", "measured W23 10GB", "36,726,275 B total"),
        ("W23 10GB output ratio", f"{r['output_per_input']*100:.4f} GB per 100GB", "measured W23 10GB", "7,780,454,408 B"),
        ("100GB chi chunk projection W23 linear", f"{chi_chunk_100_w23_ratio:.3f} GB", "projected", "W23 3.2309 GB/10GB x 10"),
        ("100GB chi chunk projection M5 raw / W23 ratio", f"{chi_chunk_100_m5raw_div_w23ratio:.3f} GB", "projected", "M5 measured raw 193.483 GB / 6.628"),
        ("100GB fragments projection W23 linear", f"{proj100['fragments_gb']['projected_w23_ratio']:.3f} GB", "projected", "W23 7.4987 GB/10GB x 10"),
        ("100GB fragments measured M5", f"{m5gb['boundary_fragments']:.3f} GB", "measured M5", "accepted M5 100GB"),
        ("100GB writer groups", "0 measured W23 chi-only; M5 legacy 54.651 GB", "measured", "chi-only writer emits no group artifacts"),
        ("100GB tails M5 m20 partials measured", f"{m5gb['context_tails_m20_partials']:.3f} GB", "measured M5", "legacy M5 tails 22.770 GB including 18.517 GB repeated m15"),
        ("100GB carries compact W19 projection", f"{w19['projection_512ranges_compact_gb']:.3f} GB", "projected", "W19 512-range projection; legacy M5 measured 2.541 GB"),
        ("100GB updated live total (low/high)", f"{total_low:.3f} / {total_high:.3f} GB", "projected", "inputs+View+posting+directory+artifacts+output"),
        ("100GB updated helper excluding output (high)", f"{total_high-output_high:.3f} GB", "projected", "vs M5 measured helper subtotal 799.754 GB"),
        ("Pile chi chunk projection", f"{pile_art_high['chi_chunk_gb']*1000:.1f} GB", "projected", "updated 100GB high x 13.0791"),
        ("Pile fixed inputs+View+postings", f"{pile_fixed:.3f} TB", "projected stocktake sensitivity", "2.861 + 1.183 + 2.181 TB, before locator/overhead"),
        ("Pile updated working disk total", f"{pile_total_low:.3f} / {pile_total_high:.3f} TB", "projected", f"target <= {floors['helper_target_tb']} TB helper, hard {floors['hard_preflight_envelope_tb']} TB"),
        ("Pile free space nvme1n1 / nvme2n1", f"{updated_pile['free_nvme1n1_tb']:.3f} / {updated_pile['free_nvme2n1_tb']:.3f} TB", "measured at W31 start", "single volume cannot hold projected Pile total"),
        ("One-day 100GB equivalent budget", f"{budget_100g:.1f} s", "derived", "86400 s / 13.0791"),
        ("One-day Pile required rate", f"{required_rate/1e6:.2f} M positions/s", "derived", "1.30791 TB / 86400 s"),
        ("M5 100GB full wall x budget", f"{wall['m5_100g_full_wall_s']:.0f} s = {wall['m5_100g_full_x_budget']:.2f}x", "measured M5", f"linear Pile {wall['m5_100g_full_pile_linear_days']:.2f} days"),
        ("M5 100GB helper wall x budget", f"{wall['m5_100g_helper_wall_s']:.0f} s = {wall['m5_100g_helper_x_budget']:.2f}x", "measured M5", f"linear Pile {wall['m5_100g_helper_pile_linear_days']:.2f} days"),
        ("M5 100GB Route wall x budget", f"{wall['m5_100g_route_s']:.0f} s = {wall['m5_100g_route_x_budget']:.2f}x", "measured M5", f"linear Pile {wall['m5_100g_route_pile_linear_days']:.2f} days"),
        ("W23 10GB combined wall x budget (100GB linear)", f"{wall['w23_10g_combined_100g_linear_s']:.0f} s = {wall['w23_10g_combined_100g_linear_x_budget']:.2f}x", "measured W23 10GB, linear projected", f"Pile linear {wall['w23_10g_combined_pile_linear_days']:.2f} days"),
        ("W23 100GB 4G plan-only wall", f"{wall['w23_plan100g_4g_wall_s']:.0f} s = {wall['w23_plan100g_4g_x_budget']:.2f}x budget", "measured W23", "plan/Route only, no full build"),
        ("W26 100GB 1G plan-only wall", f"{wall['w26_100g_1g_plan_wall_s']:.1f} s = {wall['w26_100g_1g_plan_x_budget']:.2f}x budget", "measured W26", f"plan/Route only; Pile linear {wall['w26_100g_1g_plan_pile_linear_days']:.2f} days"),
        ("W26 100GB 1G Route wall", f"{wall['w26_100g_1g_route_wall_s']:.1f} s = {wall['w26_100g_1g_route_x_budget']:.2f}x budget", "measured W26", "shared-host observation"),
    ]
    if w31:
        rows += [
            ("W31 100GB 1G plan-only wall", f"{wall['w31_100g_1g_plan_wall_s']:.1f} s = {wall['w31_100g_1g_plan_x_budget']:.2f}x budget", "measured W31", f"plan/Route only; Pile linear {wall['w31_100g_1g_plan_pile_linear_days']:.2f} days"),
            ("W31 100GB 1G Route wall", f"{wall['w31_100g_1g_route_wall_s']:.1f} s = {wall['w31_100g_1g_route_x_budget']:.2f}x budget", "measured W31", f"avg cores {wall['w31_100g_1g_route_avg_cores']:.2f}; shared-host observation"),
            ("W31 vs W26 wall ratio", f"{wall['w31_vs_w26_wall_ratio']:.3f}x", "measured W26/W31", f"W31 load start {wall['w31_host_load_start']} end {wall['w31_host_load_end']}; W26 load start {wall['w26_host_load_start']} end {wall['w26_host_load_end']}"),
            ("W31 vs W26 Route ratio", f"{wall['w31_vs_w26_route_ratio']:.3f}x", "measured W26/W31", f"Route delta {wall['w31_vs_w26_route_delta_s']:.1f} s"),
            ("W31 vs W26 refine ratio", f"{wall['w31_vs_w26_refine_ratio']:.3f}x", "measured W26/W31", f"decode {wall['w31_vs_w26_decode_ratio']:.3f}x, encode {wall['w31_vs_w26_encode_ratio']:.3f}x"),
            ("W31 paged construction route floor (max anon)", f"{construction['route_floor_max_anonymous_bytes_w31']} B", "measured W31", f"W26 flat max anon {construction['route_floor_max_anonymous_bytes_w26']} B; reduction {construction['route_floor_reduction_vs_w26_bytes']} B"),
            ("W31 paged construction store extent", f"{construction['file_extent_bytes']} B ({construction_extent_gb:.3f} GB)", "measured W31", f"directory file {dir_100:.3f} GB -> Route metadata peak {dir_100+construction_extent_gb:.3f} GB"),
            ("100GB updated total + construction store (low/high)", f"{total_low+construction_extent_gb:.3f} / {total_high+construction_extent_gb:.3f} GB", "projected", "adds measured 77,971,456 B transient construction store to the updated total"),
            ("W31 paged construction bounded floor/credits", f"{construction['bounded_floor_bytes']} / {construction['work_credit_bytes']} / {construction['window_credit_bytes']} B", "measured W31", f"bands {construction['bands_in']}->{construction['bands_out']}, pages in/frontier/out {construction['pages_in']}/{construction['pages_frontier']}/{construction['pages_out']}"),
            ("W31 construction lookups/loads/evictions", f"{construction['lookups']} / {construction['page_loads']} / {construction['evictions']}", "measured W31", f"page_hits {construction['page_hits']}, page_read {construction['page_read_bytes']} B, page_write {construction['page_write_bytes']} B"),
        ]
    with (HERE / "capacity-estimate.tsv").open("w") as f:
        f.write("item\tvalue\tlabel\tbasis\n")
        for row in rows:
            f.write("\t".join(str(x) for x in row) + "\n")

    print(json.dumps({
        "updated_100g_total_gb": [total_low, total_high],
        "updated_100g_excl_output_gb": total_high - output_high,
        "pile_total_tb": [pile_total_low, pile_total_high],
        "one_day_100g_budget_s": budget_100g,
        "w26_plan_x_budget": wall["w26_100g_1g_plan_x_budget"],
        "w31_plan_x_budget": wall.get("w31_100g_1g_plan_x_budget"),
        "w31_vs_w26_route_ratio": wall.get("w31_vs_w26_route_ratio"),
        "w31_vs_w26_refine_ratio": wall.get("w31_vs_w26_refine_ratio"),
    }, indent=2))


if __name__ == "__main__":
    main()
