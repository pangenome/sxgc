#!/usr/bin/env python3
"""Compare W45 full-100g-wide256-with-controls against the W37 full-100g-combined receipt.

Read-only: parses both receipts' metrics, logs and retained range-plan files.
"""
import argparse, json
from pathlib import Path


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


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
        if not t or t[0] != "R":
            continue
        rs.append(dict(zip(
            ["g", "j0", "j1", "row_base", "row_end", "rows", "first_lo", "last_hi",
             "prev_p", "prev_len", "prev_term", "start_open", "end_open", "first_run", "runs"],
            t[1:])))
    return head, rs


def read_plan_trailer_sha(receipt):
    p = receipt / "logs" / "plan-trailer.sha256"
    out = {}
    if p.is_file():
        for line in p.read_text().splitlines():
            t = line.split()
            if len(t) >= 2:
                out[Path(t[1]).name] = t[0]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w37", type=Path, required=True)
    ap.add_argument("--w45", type=Path, required=True)
    ap.add_argument("--w37-arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w37/100g-combined"))
    ap.add_argument("--w45-arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w45/100g-wide256"))
    a = ap.parse_args()
    m37 = json.loads((a.w37 / "metrics" / "metrics.json").read_text())
    m45 = json.loads((a.w45 / "metrics" / "metrics.json").read_text())
    pt37 = read_plan_trailer_sha(a.w37)
    pt45 = read_plan_trailer_sha(a.w45)
    plan37 = a.w37_arm / "work" / "range-fragment" / "range-plan.txt"
    plan45 = a.w45_arm / "work" / "range-fragment" / "range-plan.txt"
    h37, r37 = parse_plan(plan37) if plan37.is_file() else ({}, [])
    h45, r45 = parse_plan(plan45) if plan45.is_file() else ({}, [])
    l37 = (a.w37 / "logs" / "stages.stderr").read_text(errors="replace").splitlines()
    l45 = (a.w45 / "logs" / "stages.stderr").read_text(errors="replace").splitlines()

    rows = []
    def add(name, v37, v45, note=""):
        rows.append((name, str(v37), str(v45), note))

    def pick(m, *paths):
        for path in paths:
            cur = m
            ok = True
            for part in path.split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    ok = False
                    break
            if ok and cur is not None:
                return cur
        return None

    def wd(m):
        return pick(m, "work_disk.work_total", "work_disk_bytes")

    def pickpair(label, *paths):
        add(label, pick(m37, *paths), pick(m45, *paths))

    pickpair("slot_cap", "pool.slot_cap")
    pickpair("jobs", "shared_plan.jobs", "plan.jobs")
    pickpair("target", "plan_capacity.target")
    pickpair("dir_digest", "route_directory_final.digest")
    pickpair("route_wall_s", "route_build.wall_s", "route_phases.route_wall_s")
    pickpair("wires_s", "wires.wires_s")
    pickpair("run_wall_s", "run.wall_s")
    pickpair("closed_runs", "one_expansion_grid.closed_runs")
    pickpair("m11_seed", "one_expansion_grid.m11_samples_seed")
    pickpair("fresh", "wires.fresh")
    pickpair("open", "wires.open")
    pickpair("order_calls", "wires.order_calls")
    pickpair("order_desc", "wires.order_desc")
    pickpair("chunk_count", "chunk_count_sum")
    pickpair("chunk_bytes", "chunk_bytes_sum")
    pickpair("chi_raw", "chunk_header_raw_sum")
    pickpair("wall_s", "wall_s")
    pickpair("cpu_s", "cpu_s")
    pickpair("avg_cores", "avg_cores")
    pickpair("maxrss_kib", "maxrss_kib")
    def work_of(arm, m):
        w = pick(m, "work_disk.work_total")
        o = pick(m, "work_disk.output_index")
        r = pick(m, "work_disk.retained_work_output")
        if w is None:
            rf = arm / "work" / "range-fragment"
            def fb(p):
                return p.stat().st_size if p.is_file() else 0
            if rf.is_dir():
                w = sum(fb(x) for x in rf.rglob("*") if x.is_file())
                o = fb(arm / "out" / "index")
                r = (w or 0) + (o or 0)
        return w, o, r
    w37w, w37o, w37r = work_of(a.w37_arm, m37)
    w45w, w45o, w45r = work_of(a.w45_arm, m45)
    add("work_disk_bytes", w37w, w45w)
    add("output_bytes", w37o, w45o)
    add("retained_work_output_bytes", w37r, w45r)
    pickpair("scan_load_min", "scan_load_min")
    pickpair("scan_load_max", "scan_load_max")
    pickpair("construction_mode", "construction_final.mode")
    pickpair("construction_bands_in", "construction_final.bands_in")
    pickpair("construction_bands_out", "construction_final.bands_out")
    pickpair("dir_pages", "route_directory_final.pages")
    pickpair("plan_adopts", "route_directory_final.plan_adopts")
    pickpair("plan_builds", "route_directory_final.plan_builds")
    pickpair("rows_floor_route_lines", "rows_floor_route_lines")
    pickpair("rows_floor_route_max_anonymous_bytes", "rows_floor_route_max_anonymous_bytes")
    pickpair("rows_floor_emit_lines", "rows_floor_emit_lines")
    pickpair("rows_floor_emit_max_anonymous_bytes", "rows_floor_emit_max_anonymous_bytes")
    pickpair("lookahead_parents", "lookahead.parents")
    pickpair("lookahead_passes", "lookahead.passes")
    pickpair("lookahead_stops", "lookahead.stops")
    pickpair("parallel_waves", "parallel.waves")
    pickpair("parallel_max_wave", "parallel.max_wave")
    pickpair("parallel_splits", "parallel.splits")
    pickpair("parallel_jobs", "parallel.jobs")
    pickpair("parallel_credit_peak", "parallel.credit_peak")
    pickpair("parallel_extent_reserve_peak", "parallel.extent_reserve_peak")
    pickpair("contexts_text_at_zero", "contexts_text_at_zero")
    pickpair("chunk_count_sum", "chunk_count_sum")
    pickpair("chunk_bytes_sum", "chunk_bytes_sum")
    pickpair("chunk_header_raw_sum", "chunk_header_raw_sum")
    pickpair("chunk_header_mismatches", "chunk_header_mismatches")

    add("plan_sha.receipt", pt37.get("range-plan.txt"), pt45.get("range-plan.txt"))
    add("trailer_sha.receipt", pt37.get("trailer"), pt45.get("trailer"))
    add("plan.head.w37", json.dumps(h37), "")
    add("plan.head.w45", "", json.dumps(h45))
    same_rows = same_bound = 0
    if len(r37) == len(r45) and r37:
        for x, y in zip(r37, r45):
            if x["row_base"] == y["row_base"] and x["row_end"] == y["row_end"] and x["rows"] == y["rows"]:
                same_rows += 1
                same_bound += 1
    add("plan.range_rows_identical", f"{same_rows}/{len(r37)}", f"{same_rows}/{len(r45)}")
    add("plan.range_boundary_identical", f"{same_bound}/{len(r37)}", f"{same_bound}/{len(r45)}")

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
                                                                      "frontier_reserved", "frontier_peak", "wave_peak",
                                                                      "work_credit_bytes", "window_credit_bytes",
                                                                      "bounded_floor_bytes", "lookups", "page_hits",
                                                                      "page_loads", "evictions", "page_read_bytes",
                                                                      "page_write_bytes"]),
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
        a45 = last(l45, prefix)
        for k in keys:
            add(f"{tag}.{k}", a37.get(k), a45.get(k))

    # one-day budget ratios (same W31/W37 6,606 s 100 GB-equivalent budget)
    def ratio(v, base):
        try:
            return round(float(v) / base, 4)
        except Exception:
            return None
    add("budget.vs_w37_wall", "", ratio(m45.get("wall_s"), m37.get("wall_s")), "W45/W37")
    add("budget.vs_6606s", ratio(m37.get("wall_s"), 6606), ratio(m45.get("wall_s"), 6606), "one-day 100 GB-equivalent budget")
    wr37 = float(pick(m37, "wires.wires_s") or 0) + float(pick(m37, "run.wall_s") or 0)
    wr45 = float(pick(m45, "wires.wires_s") or 0) + float(pick(m45, "run.wall_s") or 0)
    add("budget.wires_run_vs_6606s", ratio(wr37, 6606), ratio(wr45, 6606), "wires+run vs budget")

    out = ["field\tw37\tw45\tnote"]
    out += ["\t".join(map(str, r)) for r in rows]
    print("\n".join(out))


if __name__ == "__main__":
    main()
