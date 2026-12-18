#!/usr/bin/env python3
"""Build W31 plan100g-1g metrics.json/metrics.tsv from the arm logs.

Reads the arm result.json, GNU time, stages.stderr, journal and host samples.
Makes no changes to the run directories or accepted M5 artifacts.
"""
import argparse
import json
import re
from pathlib import Path


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)


def find_lines(text, prefix):
    return [s for s in text.splitlines() if s.startswith(prefix + " ")]


def last(text, prefix):
    ls = find_lines(text, prefix)
    return fields(ls[-1]) if ls else {}


def parse_time_v(path):
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text(errors="replace").splitlines():
        if ": " not in line:
            continue
        k, v = line.rsplit(": ", 1)
        out[k.strip()] = v.strip()
    return out


def parse_elapsed(v):
    parts = v.split(":")
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    return float(parts[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, required=True)
    ap.add_argument("--logs", type=Path, required=True)
    ap.add_argument("--outdir", type=Path, required=True)
    a = ap.parse_args()
    a.outdir.mkdir(parents=True, exist_ok=True)
    rec = json.loads((a.arm / "result.json").read_text())
    stages_path = a.arm / "work" / "range-fragment" / "logs" / "stages.stderr"
    stages = stages_path.read_text(errors="replace") if stages_path.is_file() else ""
    tv = parse_time_v(a.arm / "time.txt")
    rc = rec["rc"]
    plan = last(stages, "RANGE_FRAG_PLAN")
    plan_cap = last(stages, "RANGE_NATIVE_PLAN_CAPACITY")
    capacity = last(stages, "RANGE_NATIVE_CAPACITY")
    lane_budget = last(stages, "RANGE_NATIVE_LANE_BUDGET")
    plan_refine = last(stages, "RANGE_NATIVE_PLAN_REFINE")
    radix = last(stages, "PFP_RADIX")
    radix_ph = last(stages, "PFP_RADIX_PHASES")
    route_build = last(stages, "RANGE_FRAG_ROUTE_BUILD")
    route_ph = last(stages, "RANGE_FRAG_ROUTE_PHASES")
    view_ph = last(stages, "PFP_VIEW_PHASES")
    view_scratch = last(stages, "PFP_VIEW_SCRATCH")
    plan_ph = last(stages, "RANGE_FRAG_PLAN_PHASES")
    session_ph = last(stages, "RANGE_FRAG_SESSION_PHASES")
    lookahead = last(stages, "PFP_ROUTE_LOOKAHEAD")
    parallel = last(stages, "PFP_ROUTE_PARALLEL")
    shared_plan = last(stages, "RANGE_NATIVE_SHARED_PLAN")
    payload = last(stages, "PFP_PAYLOAD")
    posting_note = last(stages, "PFP_POSTING_NOTE")
    dir_publish = {}
    dir_final = {}
    for line in find_lines(stages, "PFP_ROUTE_DIRECTORY"):
        f = fields(line)
        if f.get("phase") == "publish":
            dir_publish = f
        elif f.get("phase") == "final":
            dir_final = f
    construction_lines = find_lines(stages, "PFP_ROUTE_CONSTRUCTION")
    construction = fields(construction_lines[-1]) if construction_lines else {}
    construction_refused_lines = find_lines(stages, "PFP_ROUTE_CONSTRUCTION_REFUSED")
    refusal_or_fallback_lines = [
        x for x in stages.splitlines()
        if x.startswith("PFP_ROUTE_PARALLEL_FALLBACK ") or x.startswith("PFP_ROUTE_REFINE_REFUSED ")
        or x.startswith("PFP_ROUTE_DIRECTORY_REFUSED ") or x.startswith("PFP_ROUTE_CONSTRUCTION_REFUSED ")
        or x.startswith("PFP_ROUTE_LOOKAHEAD_REFUSED ")]
    route_build_lines = find_lines(stages, "RANGE_FRAG_ROUTE_BUILD")
    rows_floor = find_lines(stages, "PFP_ROWS_FLOOR")
    floor_routes = [fields(x) for x in rows_floor if " phase=route " in x]
    max_floor_anon = max((int(f.get("anonymous_bytes", "0")) for f in floor_routes), default=0)
    elapsed = None
    for k, v in tv.items():
        if k.startswith("Elapsed (wall clock)") and re.match(r"^[0-9:.]+$", v):
            elapsed = parse_elapsed(v)
    journal = {}
    jp = a.arm / "work" / "range-fragment" / "journal.json"
    if jp.is_file():
        journal = json.loads(jp.read_text())

    def load_text(p):
        return Path(p).read_text(errors="replace").strip() if Path(p).is_file() else ""

    free_before = load_text(a.logs / "free-before.txt")
    free_after = load_text(a.logs / "free-after.txt")
    load_start = load_text(a.logs / "load-start.txt")
    load_end = load_text(a.logs / "load-end.txt")
    concurrent_end = load_text(a.logs / "concurrent-end.txt")
    samples = []
    sp = a.logs / "samples.tsv"
    if sp.is_file():
        lines = sp.read_text().splitlines()
        if lines:
            hdr = lines[0].split("\t")
            for ln in lines[1:]:
                vals = ln.split("\t")
                if len(vals) == len(hdr):
                    samples.append(dict(zip(hdr, vals)))
    rf_samples = [int(s["rf_rss_kib"]) for s in samples if s.get("rf_rss_kib", "").strip().isdigit()]
    load_samples = []
    for s in samples:
        load_field = s.get("load") or s.get("load1")
        if load_field:
            try:
                load_samples.append(float(load_field.split()[0]))
            except (ValueError, IndexError):
                pass

    m = {
        "arm": rec["label"],
        "base_git": "213148842108320a137f0102f9ccb5607a642cda",
        "compile_gates": "XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1 XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1",
        "runtime_env": "PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1",
        "geometry": "groups=512 workers=64 lanes=64 target=100000000 grant=1073741824 cap=1073741824",
        "inputs": {
            "raw": rec["raw"], "map": rec["map"], "columns": rec["columns"],
            "work": rec["work"],
        },
        "rc": rc,
        "plan_sha256": None,
        "plan": plan,
        "plan_capacity": plan_cap,
        "capacity": capacity,
        "lane_budget": lane_budget,
        "plan_refine": plan_refine,
        "slots_final": capacity.get("slots"),
        "target_effective": capacity.get("target") or plan_cap.get("target"),
        "slots_preliminary": plan_cap.get("slots"),
        "final_bands": radix.get("ranges"),
        "max_depth": radix.get("w"),
        "depth_passes": radix.get("depth_passes"),
        "refined_offsets": radix.get("refined_offsets"),
        "root_offsets": radix.get("root_offsets"),
        "census_bytes": radix.get("census_bytes"),
        "posting_extent": capacity.get("posting_extent") or radix.get("posting_extent"),
        "posting_peak": radix.get("posting_peak"),
        "posting_read_bytes": radix.get("census_posting_bytes"),
        "payload_extent": payload.get("extent"),
        "posting_note": posting_note,
        "radix": radix,
        "radix_phases": radix_ph,
        "route_build": route_build,
        "route_build_wall_s": route_build.get("wall_s"),
        "route_build_cpu_s": route_build.get("cpu_s"),
        "route_phases": route_ph,
        "view_phases": view_ph,
        "view_scratch": view_scratch,
        "plan_phases": plan_ph,
        "session_phases": session_ph,
        "shared_plan": shared_plan,
        "lookahead": lookahead,
        "parallel": parallel,
        "paged_directory_publish": dir_publish,
        "paged_directory_final": dir_final,
        "paged_digest": dir_final.get("digest"),
        "paged_pages": dir_final.get("pages"),
        "paged_file_bytes": dir_final.get("file_bytes"),
        "paged_flat_metadata_bytes": dir_final.get("flat_metadata_bytes"),
        "paged_pinned_peak_bytes": dir_final.get("pinned_peak_bytes"),
        "construction_lines": construction_lines,
        "construction_refused_lines": construction_refused_lines,
        "route_build_lines": route_build_lines,
        "refusal_or_fallback_lines": refusal_or_fallback_lines,
        "refusal_or_fallback_count": len(refusal_or_fallback_lines),
        "stages_lines": len(stages.splitlines()),
        "rows_floor_route_lines": len(floor_routes),
        "rows_floor_emit_lines": len([x for x in rows_floor if " phase=emit " in x]),
        "construction": construction,
        "construction_applicable": bool(construction_lines),
        "construction_mode": construction.get("mode"),
        "construction_bands_in": construction.get("bands_in"),
        "construction_bands_out": construction.get("bands_out"),
        "construction_pages_in": construction.get("pages_in"),
        "construction_pages_frontier": construction.get("pages_frontier"),
        "construction_pages_out": construction.get("pages_out"),
        "construction_page_bytes": construction.get("page_bytes"),
        "construction_file_extent_bytes": construction.get("file_extent_bytes"),
        "construction_touched_bytes": construction.get("touched_bytes"),
        "construction_cache_pages": construction.get("cache_pages"),
        "construction_credit_bytes": construction.get("credit_bytes"),
        "construction_window_credit_bytes": construction.get("window_credit_bytes"),
        "construction_work_credit_bytes": construction.get("work_credit_bytes"),
        "construction_work_required_bytes": construction.get("work_required_bytes"),
        "construction_frontier_reserved": construction.get("frontier_reserved"),
        "construction_frontier_peak": construction.get("frontier_peak"),
        "construction_wave_peak": construction.get("wave_peak"),
        "construction_lookups": construction.get("lookups"),
        "construction_page_hits": construction.get("page_hits"),
        "construction_page_loads": construction.get("page_loads"),
        "construction_evictions": construction.get("evictions"),
        "construction_page_read_bytes": construction.get("page_read_bytes"),
        "construction_page_write_bytes": construction.get("page_write_bytes"),
        "construction_pages_written": construction.get("pages_written"),
        "construction_max_cached_pages": construction.get("max_cached_pages"),
        "construction_cached_peak_bytes": construction.get("cached_peak_bytes"),
        "construction_pinned_peak_bytes": construction.get("pinned_peak_bytes"),
        "construction_input_digest": construction.get("input_digest"),
        "construction_output_digest": construction.get("output_digest"),
        "construction_order_digest": construction.get("order_digest"),
        "construction_bounded_floor_bytes": construction.get("bounded_floor_bytes"),
        "construction_note": "W25 construction paging is wired into the parallel/lookahead refinement path behind PFP_PAGED_ROUTE_DIRECTORY=1 + PFP_PARALLEL_ROUTE_REFINE=1; this arm runs lookahead L=128 with the paged construction backend.",
        "rows_floor_route_max_anonymous_bytes": max_floor_anon,
        "wall_s": rec["wall_s"],
        "gnu_elapsed_s": elapsed,
        "user_s": rec["user_s"],
        "sys_s": rec["sys_s"],
        "cpu_s": rec["user_s"] + rec["sys_s"],
        "avg_cores": (rec["user_s"] + rec["sys_s"]) / rec["wall_s"] if rec["wall_s"] else None,
        "maxrss_kib": rec["maxrss_kib_time"],
        "sampled_peak": rec["sampled_peak"],
        "sampled_rf_rss_peak_kib": max(rf_samples) if rf_samples else None,
        "sampled_load1_peak": max(load_samples) if load_samples else None,
        "load_start": rec["load_start"],
        "load_end": rec["load_end"],
        "free_work_before": rec["free_work_before"],
        "free_work_after": rec["free_work_after"],
        "free_cols_before": rec["free_cols_before"],
        "free_cols_after": rec["free_cols_after"],
        "free_before_txt": free_before,
        "free_after_txt": free_after,
        "concurrent_end": concurrent_end,
        "work_du_mb": rec["work_du_mb"],
        "minor_faults_time": rec["minor_faults_time"],
        "major_faults_time": rec["major_faults_time"],
        "fs_inputs_time": rec["fs_inputs_time"],
        "fs_outputs_time": rec["fs_outputs_time"],
        "journal_state": journal.get("state"),
        "journal_format": journal.get("format"),
        "journal_ranges": journal.get("ranges"),
        "journal_plan_sha256": (journal.get("plan") or {}).get("sha256"),
        "journal_plan_bytes": (journal.get("plan") or {}).get("bytes"),
        "journal_identity": journal.get("identity"),
        "journal_tail_contract": journal.get("tail_contract"),
        "journal_writer_mode": journal.get("writer_mode"),
    }
    plan_path = a.arm / "work" / "range-fragment" / "range-plan.txt"
    if plan_path.is_file():
        import hashlib
        m["plan_sha256"] = hashlib.sha256(plan_path.read_bytes()).hexdigest()
        m["plan_bytes"] = plan_path.stat().st_size
    (a.outdir / "metrics.json").write_text(json.dumps(m, indent=2) + "\n")

    cols = [
        "arm", "rc", "plan_sha256", "plan_bytes", "slots_preliminary", "slots_final",
        "target_effective", "final_bands", "max_depth", "depth_passes",
        "refined_offsets", "root_offsets", "census_bytes", "posting_extent",
        "posting_peak", "posting_read_bytes", "view_s", "view_scratch_peak_bytes",
        "route_build_wall_s", "route_build_cpu_s", "route_build_maxrss_kib",
        "helper_session_wall_s", "wall_s", "gnu_elapsed_s", "user_s", "sys_s",
        "cpu_s", "avg_cores", "maxrss_kib", "sampled_pss_anon_kib",
        "sampled_pss_file_kib", "sampled_rss_kib", "sampled_vmhwm_kib",
        "sampled_rf_rss_peak_kib", "sampled_load1_peak", "load_start", "load_end",
        "free_work_before", "free_work_after", "free_cols_before", "free_cols_after",
        "work_du_mb", "paged_bands", "paged_pages", "paged_page_bytes",
        "paged_file_bytes", "paged_flat_metadata_bytes", "paged_pinned_peak_bytes",
        "paged_credit_bytes", "paged_lookups", "paged_page_hits", "paged_page_loads",
        "paged_evictions", "paged_page_read_bytes", "paged_max_cached_pages",
        "paged_plan_builds", "paged_plan_adopts", "paged_plan_jobs",
        "paged_plan_resident_bytes", "paged_publish_s", "paged_digest",
        "lookahead_parents", "lookahead_passes", "lookahead_stops",
        "lookahead_open_windows", "lookahead_gen_fallbacks",
        "lookahead_digit_fallbacks", "lookahead_extra_decodes",
        "lookahead_max_children", "lookahead_look_bytes",
        "parallel_waves", "parallel_max_wave", "parallel_windows",
        "parallel_max_window", "parallel_extent_reserve_peak", "parallel_splits",
        "parallel_jobs", "parallel_fallback", "construction_lines",
        "construction_refused_lines", "refusal_or_fallback_count",
        "route_build_lines", "construction_applicable",
        "construction_mode", "construction_bands_in", "construction_bands_out",
        "construction_pages_in", "construction_pages_frontier",
        "construction_pages_out", "construction_page_bytes",
        "construction_file_extent_bytes", "construction_touched_bytes",
        "construction_cache_pages", "construction_credit_bytes",
        "construction_window_credit_bytes", "construction_work_credit_bytes",
        "construction_work_required_bytes", "construction_frontier_reserved",
        "construction_frontier_peak", "construction_wave_peak",
        "construction_lookups", "construction_page_hits",
        "construction_page_loads", "construction_evictions",
        "construction_page_read_bytes", "construction_page_write_bytes",
        "construction_pages_written", "construction_max_cached_pages",
        "construction_cached_peak_bytes", "construction_pinned_peak_bytes",
        "construction_input_digest", "construction_output_digest",
        "construction_order_digest", "construction_bounded_floor_bytes",
    ]
    row = {
        "arm": m["arm"], "rc": m["rc"], "plan_sha256": m.get("plan_sha256"),
        "plan_bytes": m.get("plan_bytes"),
        "slots_preliminary": m["slots_preliminary"], "slots_final": m["slots_final"],
        "target_effective": m["target_effective"], "final_bands": m["final_bands"],
        "max_depth": m["max_depth"], "depth_passes": m["depth_passes"],
        "refined_offsets": m["refined_offsets"], "root_offsets": m["root_offsets"],
        "census_bytes": m["census_bytes"], "posting_extent": m["posting_extent"],
        "posting_peak": m["posting_peak"], "posting_read_bytes": m["posting_read_bytes"],
        "view_s": route_ph.get("view_s"), "view_scratch_peak_bytes": view_scratch.get("peak_bytes"),
        "route_build_wall_s": route_build.get("wall_s"),
        "route_build_cpu_s": route_build.get("cpu_s"),
        "route_build_maxrss_kib": route_build.get("maxrss_kib"),
        "helper_session_wall_s": rec["coordinator"].get("helper_session_wall_s"),
        "wall_s": m["wall_s"], "gnu_elapsed_s": m["gnu_elapsed_s"],
        "user_s": m["user_s"], "sys_s": m["sys_s"], "cpu_s": m["cpu_s"],
        "avg_cores": m["avg_cores"], "maxrss_kib": m["maxrss_kib"],
        "sampled_pss_anon_kib": rec["sampled_peak"]["Pss_Anon"],
        "sampled_pss_file_kib": rec["sampled_peak"]["Pss_File"],
        "sampled_rss_kib": rec["sampled_peak"]["Rss"],
        "sampled_vmhwm_kib": rec["sampled_peak"]["VmHWM"],
        "sampled_rf_rss_peak_kib": m["sampled_rf_rss_peak_kib"],
        "sampled_load1_peak": m["sampled_load1_peak"],
        "load_start": rec["load_start"], "load_end": rec["load_end"],
        "free_work_before": rec["free_work_before"], "free_work_after": rec["free_work_after"],
        "free_cols_before": rec["free_cols_before"], "free_cols_after": rec["free_cols_after"],
        "work_du_mb": rec["work_du_mb"],
        "paged_bands": dir_final.get("bands"), "paged_pages": dir_final.get("pages"),
        "paged_page_bytes": dir_final.get("page_bytes"),
        "paged_file_bytes": dir_final.get("file_bytes"),
        "paged_flat_metadata_bytes": dir_final.get("flat_metadata_bytes"),
        "paged_pinned_peak_bytes": dir_final.get("pinned_peak_bytes"),
        "paged_credit_bytes": dir_final.get("credit_bytes"),
        "paged_lookups": dir_final.get("lookups"), "paged_page_hits": dir_final.get("page_hits"),
        "paged_page_loads": dir_final.get("page_loads"), "paged_evictions": dir_final.get("evictions"),
        "paged_page_read_bytes": dir_final.get("page_read_bytes"),
        "paged_max_cached_pages": dir_final.get("max_cached_pages"),
        "paged_plan_builds": dir_final.get("plan_builds"),
        "paged_plan_adopts": dir_final.get("plan_adopts"),
        "paged_plan_jobs": dir_final.get("plan_jobs"),
        "paged_plan_resident_bytes": dir_final.get("plan_resident_bytes"),
        "paged_publish_s": dir_publish.get("publish_s"),
        "paged_digest": dir_final.get("digest"),
        "lookahead_parents": lookahead.get("parents"), "lookahead_passes": lookahead.get("passes"),
        "lookahead_stops": lookahead.get("stops"),
        "lookahead_open_windows": lookahead.get("open_windows"),
        "lookahead_gen_fallbacks": lookahead.get("gen_fallbacks"),
        "lookahead_digit_fallbacks": lookahead.get("digit_fallbacks"),
        "lookahead_extra_decodes": lookahead.get("extra_decodes"),
        "lookahead_max_children": lookahead.get("max_children"),
        "lookahead_look_bytes": lookahead.get("look_bytes"),
        "parallel_waves": parallel.get("waves"), "parallel_max_wave": parallel.get("max_wave"),
        "parallel_windows": parallel.get("windows"), "parallel_max_window": parallel.get("max_window"),
        "parallel_extent_reserve_peak": parallel.get("extent_reserve_peak"),
        "parallel_splits": parallel.get("splits"), "parallel_jobs": parallel.get("jobs"),
        "parallel_fallback": parallel.get("fallback"),
        "construction_lines": len(construction_lines),
        "construction_refused_lines": len(construction_refused_lines),
        "refusal_or_fallback_count": len(refusal_or_fallback_lines),
        "route_build_lines": len(route_build_lines),
        "construction_applicable": m["construction_applicable"],
        "construction_mode": construction.get("mode"),
        "construction_bands_in": construction.get("bands_in"),
        "construction_bands_out": construction.get("bands_out"),
        "construction_pages_in": construction.get("pages_in"),
        "construction_pages_frontier": construction.get("pages_frontier"),
        "construction_pages_out": construction.get("pages_out"),
        "construction_page_bytes": construction.get("page_bytes"),
        "construction_file_extent_bytes": construction.get("file_extent_bytes"),
        "construction_touched_bytes": construction.get("touched_bytes"),
        "construction_cache_pages": construction.get("cache_pages"),
        "construction_credit_bytes": construction.get("credit_bytes"),
        "construction_window_credit_bytes": construction.get("window_credit_bytes"),
        "construction_work_credit_bytes": construction.get("work_credit_bytes"),
        "construction_work_required_bytes": construction.get("work_required_bytes"),
        "construction_frontier_reserved": construction.get("frontier_reserved"),
        "construction_frontier_peak": construction.get("frontier_peak"),
        "construction_wave_peak": construction.get("wave_peak"),
        "construction_lookups": construction.get("lookups"),
        "construction_page_hits": construction.get("page_hits"),
        "construction_page_loads": construction.get("page_loads"),
        "construction_evictions": construction.get("evictions"),
        "construction_page_read_bytes": construction.get("page_read_bytes"),
        "construction_page_write_bytes": construction.get("page_write_bytes"),
        "construction_pages_written": construction.get("pages_written"),
        "construction_max_cached_pages": construction.get("max_cached_pages"),
        "construction_cached_peak_bytes": construction.get("cached_peak_bytes"),
        "construction_pinned_peak_bytes": construction.get("pinned_peak_bytes"),
        "construction_input_digest": construction.get("input_digest"),
        "construction_output_digest": construction.get("output_digest"),
        "construction_order_digest": construction.get("order_digest"),
        "construction_bounded_floor_bytes": construction.get("bounded_floor_bytes"),
    }
    with (a.outdir / "metrics.tsv").open("w") as f:
        f.write("\t".join(cols) + "\n")
        f.write("\t".join("" if row.get(c) is None else str(row.get(c)) for c in cols) + "\n")
    print(json.dumps({"plan_sha256": m.get("plan_sha256"), "rc": rc,
                      "wall_s": m["wall_s"], "maxrss_kib": m["maxrss_kib"],
                      "final_bands": m["final_bands"], "slots_final": m["slots_final"]}, indent=2))


if __name__ == "__main__":
    main()
