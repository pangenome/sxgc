#!/usr/bin/env python3
"""Compare W44 full-100g-wide256 arm against the W37 full-100g-combined receipt.

Read-only: parses both receipts' metrics and the retained range-plan.txt files.
"""
import argparse, json
from pathlib import Path


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def first(lines, prefix):
    out = [fields(l) for l in lines if l.startswith(prefix + " ")]
    return out[0] if out else {}


def last(lines, prefix):
    out = [fields(l) for l in lines if l.startswith(prefix + " ")]
    return out[-1] if out else {}


def parse_plan(path):
    lines = path.read_text().splitlines()
    h = lines[1].split()
    head = {"n": h[1], "m": h[2], "jobs": h[3], "ranges": h[4], "target": h[5],
            "workers": h[6], "grant": h[7], "cap": h[8]}
    rs = []
    for l in lines[2:]:
        t = l.split()
        # R g j0 j1 row_base row_end rows first_lo last_hi prev_p prev_len prev_term start_open end_open first_run runs
        rs.append(dict(zip(
            ["g", "j0", "j1", "row_base", "row_end", "rows", "first_lo", "last_hi",
             "prev_p", "prev_len", "prev_term", "start_open", "end_open", "first_run", "runs"],
            t[1:])))
    return head, rs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w37", type=Path, required=True)
    ap.add_argument("--w44", type=Path, required=True)
    a = ap.parse_args()
    w37m = json.loads((a.w37 / "metrics" / "metrics.json").read_text())
    w44m = json.loads((a.w44 / "metrics" / "metrics.json").read_text())

    w37_plan = Path("/mnt/nvme1n1/erikg/w37/100g-combined/work/range-fragment/range-plan.txt")
    w44_plan = Path("/mnt/nvme1n1/erikg/w44/100g-wide256/work/range-fragment/range-plan.txt")
    h37, r37 = parse_plan(w37_plan) if w37_plan.is_file() else ({}, [])
    h44, r44 = parse_plan(w44_plan) if w44_plan.is_file() else ({}, [])

    rows = []

    def add(name, v37, v44, note=""):
        rows.append((name, str(v37), str(v44), note))

    for k in ["slot_cap", "jobs", "bands", "target", "plan_sha", "dir_digest",
              "route_wall_s", "wires_s", "run_wall_s", "closed_runs", "m11_seed",
              "fresh", "open", "order_calls", "order_desc", "chunk_count",
              "chunk_bytes", "chi_raw", "trailer_sha", "wall_s", "cpu_s",
              "avg_cores", "maxrss_kib", "work_disk_bytes", "output_bytes",
              "scan_load_min", "scan_load_max", "construction_mode",
              "construction_bands_in", "construction_bands_out", "dir_pages",
              "plan_adopts", "plan_builds", "rows_floor_route_lines",
              "rows_floor_route_max_anonymous_bytes", "rows_floor_emit_lines",
              "rows_floor_emit_max_anonymous_bytes", "lookahead_parents",
              "lookahead_passes", "lookahead_stops", "parallel_waves",
              "parallel_max_wave", "parallel_splits", "parallel_jobs",
              "parallel_credit_peak", "parallel_extent_reserve_peak"]:
        add(k, w37m.get(k), w44m.get(k))

    # derived from raw lines for W44 vs W37 receipt logs
    rf44 = a.w44 / "logs" / "stages.stderr"
    rf37 = a.w37 / "logs" / "stages.stderr"
    if rf44.is_file() and rf37.is_file():
        l44 = rf44.read_text(errors="replace").splitlines()
        l37 = rf37.read_text(errors="replace").splitlines()
        for tag, prefix, keys in [
            ("pool", "RANGE_NATIVE_POOL", ["lanes", "slot_cap", "total_slot_capacity", "arena_bytes_per_lane",
                                           "total_arena_bytes", "marks_window_bytes_per_lane",
                                           "total_marks_window_bytes", "posting_extent", "posting_ram", "workers"]),
            ("plan_capacity", "RANGE_NATIVE_PLAN_CAPACITY", ["slots", "requested_target", "capacity_target", "target", "action"]),
            ("lookahead", "PFP_ROUTE_LOOKAHEAD", ["parents", "passes", "stops", "open_windows", "gen_fallbacks",
                                                  "digit_fallbacks", "extra_decodes", "max_children", "look_bytes"]),
            ("parallel", "PFP_ROUTE_PARALLEL", ["team", "pool", "credit_budget_min", "credit_configured",
                                                "credit_peak", "waves", "max_wave", "window", "windows",
                                                "max_window", "extent_reserve_peak", "splits", "jobs"]),
            ("directory_final", "PFP_ROUTE_DIRECTORY phase=final", ["bands", "pages", "page_bytes", "file_bytes",
                                                                    "flat_metadata_bytes", "cache_pages",
                                                                    "credit_bytes", "plan_builds", "plan_adopts",
                                                                    "plan_jobs", "digest", "lookups", "page_hits",
                                                                    "page_loads", "evictions"]),
            ("construction_final", "PFP_ROUTE_CONSTRUCTION phase=final", ["mode", "bands_in", "bands_out", "team",
                                                                          "page_bands", "pages_in", "pages_frontier",
                                                                          "pages_out", "page_bytes", "file_extent_bytes",
                                                                          "work_credit_bytes", "bounded_floor_bytes",
                                                                          "lookups", "page_hits", "page_loads",
                                                                          "evictions", "page_read_bytes", "page_write_bytes"]),
            ("shared_plan", "RANGE_NATIVE_SHARED_PLAN", ["jobs", "slots", "decodes", "publishes"]),
            ("wires", "RANGE_FRAG_WIRES", ["runs", "fresh", "open", "wires_s", "order_calls", "order_desc", "expand_rows"]),
            ("retain", "RANGE_FRAG_RETAIN", ["lanes", "slot_cap", "total_slot_capacity", "retained_ranges",
                                             "nonretained_ranges", "replayed", "replay_rows"]),
            ("run", "RANGE_FRAG_RUN", ["rows", "order_calls", "order_desc", "expand_rows", "wall_s"]),
            ("grid", "ONE_EXPANSION_GRID", ["ranges", "checked", "rows", "local_runs", "closed_runs",
                                            "m11_samples_seed", "grid_cpu_s", "cert_cpu_s"]),
            ("session_phases", "RANGE_FRAG_SESSION_PHASES", ["plan_s", "wires_s", "run_s", "session_wall_s"]),
            ("route_phases", "RANGE_FRAG_ROUTE_PHASES", ["view_s", "route_s", "root_census_s", "root_plan_s",
                                                         "root_encode_s", "refine_s", "refine_decode_s",
                                                         "refine_encode_s", "refine_parents", "refine_steps",
                                                         "refine_splits", "final_bands", "max_depth",
                                                         "refined_offsets", "root_offsets", "census_bytes",
                                                         "posting_read_bytes", "posting_extent", "posting_peak"]),
        ]:
            a37 = last(l37, prefix)
            a44 = last(l44, prefix)
            for k in keys:
                add(f"{tag}.{k}", a37.get(k), a44.get(k))

    # layer the per-range plan comparison
    same_rows = 0
    if len(r37) == len(r44) and r37:
        for x, y in zip(r37, r44):
            if x["row_base"] == y["row_base"] and x["row_end"] == y["row_end"] and x["rows"] == y["rows"]:
                same_rows += 1
    add("plan.head", json.dumps(h37), json.dumps(h44))
    add("plan.range_rows_identical", f"{same_rows}/{len(r37)}", f"{same_rows}/{len(r44)}")

    out = ["field\tw37\tw44\tnote"]
    out += ["\t".join(map(str, r)) for r in rows]
    print("\n".join(out))


if __name__ == "__main__":
    main()
