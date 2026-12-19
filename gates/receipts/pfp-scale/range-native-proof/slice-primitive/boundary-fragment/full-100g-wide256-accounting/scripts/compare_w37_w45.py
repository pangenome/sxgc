#!/usr/bin/env python3
"""Compare W47 full-100g-wide256-accounting against W37 (64-wide) and W45 (wide256+controls).

Read-only: parses the three receipts' metrics, logs and retained range-plan files.
"""
import argparse, json, re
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


def read_plan_trailer_sha(receipt, arm):
    for p in (receipt / "logs" / "plan-trailer.sha256",
              receipt / "logs" / "verify" / "plan-trailer.sha256",
              arm / "logs" / "verify" / "plan-trailer.sha256"):
        out = {}
        if p.is_file():
            for line in p.read_text().splitlines():
                t = line.split()
                if len(t) >= 2:
                    out[Path(t[1]).name] = t[0]
            if out:
                return out
    return {}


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


def arm_work(arm):
    rf = arm / "work" / "range-fragment"
    def fb(p):
        return p.stat().st_size if p.is_file() else 0
    if not rf.is_dir():
        return None, None, None
    w = sum(fb(x) for x in rf.rglob("*") if x.is_file())
    o = fb(arm / "out" / "index")
    return w, o, w + o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w37", type=Path, required=True)
    ap.add_argument("--w45", type=Path, required=True)
    ap.add_argument("--w47", type=Path, required=True)
    ap.add_argument("--w37-arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w37/100g-combined"))
    ap.add_argument("--w45-arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w45/100g-wide256"))
    ap.add_argument("--w47-arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w47/100g-wide256"))
    a = ap.parse_args()
    rec = {"w37": a.w37, "w45": a.w45, "w47": a.w47}
    arms = {"w37": a.w37_arm, "w45": a.w45_arm, "w47": a.w47_arm}
    ms = {}
    ls = {}
    def read_lines(path):
        return path.read_text(errors="replace").splitlines() if path.is_file() else []
    for k in rec:
        mp = rec[k] / "metrics" / "metrics.json"
        ms[k] = json.loads(mp.read_text()) if mp.is_file() else {}
        lines = []
        for name in ("stages.stderr", "fold.stderr", "assemble.stderr", "arm-stderr.log"):
            lines += read_lines(rec[k] / "logs" / name)
        ls[k] = lines
    plan_heads, plan_rows, pts = {}, {}, {}
    same = {}
    for k in rec:
        pts[k] = read_plan_trailer_sha(rec[k], arms[k])
        pp = arms[k] / "work" / "range-fragment" / "range-plan.txt"
        if pp.is_file():
            plan_heads[k], plan_rows[k] = parse_plan(pp)
        else:
            plan_heads[k], plan_rows[k] = {}, []
        same[k] = {}
    for x, y in (("w37", "w47"), ("w45", "w47"), ("w37", "w45")):
        rows_x, rows_y = plan_rows[x], plan_rows[y]
        sr = sb = 0
        if rows_x and len(rows_x) == len(rows_y):
            for r1, r2 in zip(rows_x, rows_y):
                if r1["rows"] == r2["rows"] and r1["row_base"] == r2["row_base"] and r1["row_end"] == r2["row_end"]:
                    sr += 1
            for r1, r2 in zip(rows_x, rows_y):
                if r1["row_base"] == r2["row_base"] and r1["row_end"] == r2["row_end"]:
                    sb += 1
        same[(x, y)] = (sr, sb, len(rows_x), len(rows_y))

    rows = []
    def add(name, vals, note=""):
        rows.append((name, vals.get("w37", ""), vals.get("w45", ""), vals.get("w47", ""), note))

    def from_m(key, default=None):
        return {k: pick(ms[k], key) if pick(ms[k], key) is not None else default for k in rec}

    def from_line(prefix, key):
        out = {}
        for k in rec:
            vals = [fields(l)[key] for l in ls[k]
                    if l.startswith(prefix + " ") and key in fields(l)]
            out[k] = vals[-1] if vals else None
        return out

    def from_stages(prefix, key, default=None):
        return {k: last(ls[k], prefix).get(key, default) for k in rec}

    add("plan_sha", {k: pts[k].get("range-plan.txt") for k in rec})
    add("trailer_sha", {k: pts[k].get("trailer") for k in rec})
    add("plan_bytes", {k: (arms[k] / "work" / "range-fragment" / "range-plan.txt").stat().st_size
                       if (arms[k] / "work" / "range-fragment" / "range-plan.txt").is_file() else None for k in rec})
    add("trailer_bytes", {k: (arms[k] / "work" / "range-fragment" / "trailer").stat().st_size
                          if (arms[k] / "work" / "range-fragment" / "trailer").is_file() else None for k in rec})
    add("plan_head", {k: json.dumps(plan_heads[k]) if plan_heads[k] else "" for k in rec})
    add("plan.range_rows_identical_vs_w47", {
        "w37": f"{same[('w37','w47')][0]}/{same[('w37','w47')][2]}",
        "w45": f"{same[('w45','w47')][0]}/{same[('w45','w47')][2]}",
        "w47": f"{len(plan_rows['w47'])}"})
    add("plan.range_boundary_identical_vs_w47", {
        "w37": f"{same[('w37','w47')][1]}/{same[('w37','w47')][2]}",
        "w45": f"{same[('w45','w47')][1]}/{same[('w45','w47')][2]}",
        "w47": f"{len(plan_rows['w47'])}"})
    add("plan.range_boundary_identical_w37_vs_w45", {"w37": f"{same[('w37','w45')][1]}/{same[('w37','w45')][2]}", "w45": f"{same[('w37','w45')][3]}", "w47": ""})

    add("pool.lanes", from_line("RANGE_NATIVE_POOL", "lanes"))
    add("pool.slot_cap", from_line("RANGE_NATIVE_POOL", "slot_cap"))
    add("pool.total_slot_capacity", from_line("RANGE_NATIVE_POOL", "total_slot_capacity"))
    add("pool.arena_bytes_per_lane", from_line("RANGE_NATIVE_POOL", "arena_bytes_per_lane"))
    add("pool.total_arena_bytes", from_line("RANGE_NATIVE_POOL", "total_arena_bytes"))
    add("pool.marks_window_bytes_per_lane", from_line("RANGE_NATIVE_POOL", "marks_window_bytes_per_lane"))
    add("pool.total_marks_window_bytes", from_line("RANGE_NATIVE_POOL", "total_marks_window_bytes"))
    add("pool.posting_extent", from_line("RANGE_NATIVE_POOL", "posting_extent"))
    add("pool.posting_ram", from_line("RANGE_NATIVE_POOL", "posting_ram"))
    add("pool.workers", from_line("RANGE_NATIVE_POOL", "workers"))
    add("plan_capacity.slots", from_line("RANGE_NATIVE_PLAN_CAPACITY", "slots"))
    add("plan_capacity.requested_target", from_line("RANGE_NATIVE_PLAN_CAPACITY", "requested_target"))
    add("plan_capacity.capacity_target", from_line("RANGE_NATIVE_PLAN_CAPACITY", "capacity_target"))
    add("plan_capacity.target", from_line("RANGE_NATIVE_PLAN_CAPACITY", "target"))
    add("plan_capacity.action", from_line("RANGE_NATIVE_PLAN_CAPACITY", "action"))
    add("jobs", from_line("RANGE_FRAG_PLAN", "jobs"))
    add("ranges", from_line("RANGE_FRAG_PLAN", "ranges"))
    add("requested", from_line("RANGE_FRAG_PLAN", "requested"))
    add("plan.target", from_line("RANGE_FRAG_PLAN", "target"))
    add("route_build.builds", from_line("RANGE_FRAG_ROUTE_BUILD", "builds"))
    add("route_build.wall_s", from_line("RANGE_FRAG_ROUTE_BUILD", "wall_s"))
    add("route_build.cpu_s", from_line("RANGE_FRAG_ROUTE_BUILD", "cpu_s"))
    add("route_build.maxrss_kib", from_line("RANGE_FRAG_ROUTE_BUILD", "maxrss_kib"))
    for k in ["view_s", "route_s", "root_census_s", "root_plan_s", "root_encode_s", "refine_s",
              "refine_decode_s", "refine_encode_s", "refine_parents", "refine_steps", "refine_splits",
              "final_bands", "max_depth", "refined_offsets", "root_offsets", "census_bytes",
              "posting_read_bytes", "posting_extent", "posting_peak", "route_cpu_s", "workers"]:
        add(f"route_phases.{k}", from_line("RANGE_FRAG_ROUTE_PHASES", k))
    add("radix.ranges", from_line("PFP_RADIX", "ranges"))
    add("radix.buckets", from_line("PFP_RADIX", "buckets"))
    add("radix.max_bucket", from_line("PFP_RADIX", "max_bucket"))
    add("radix.depth_passes", from_line("PFP_RADIX", "depth_passes"))
    add("lookahead.mode", from_line("PFP_ROUTE_LOOKAHEAD", "mode"))
    add("lookahead.L", from_line("PFP_ROUTE_LOOKAHEAD", "L"))
    add("lookahead.generations", from_line("PFP_ROUTE_LOOKAHEAD", "generations"))
    add("lookahead.bin_cap", from_line("PFP_ROUTE_LOOKAHEAD", "bin_cap"))
    for k in ["parents", "passes", "stops", "open_windows", "gen_fallbacks", "digit_fallbacks",
              "extra_decodes", "max_children", "look_bytes"]:
        add(f"lookahead.{k}", from_line("PFP_ROUTE_LOOKAHEAD", k))
    add("parallel.mode", from_line("PFP_ROUTE_PARALLEL", "mode"))
    for k in ["team", "pool", "credit_budget_min", "credit_configured", "credit_peak", "waves",
              "max_wave", "window", "windows", "max_window", "extent_reserve_peak", "extent_credit",
              "splits", "jobs", "fallback"]:
        add(f"parallel.{k}", from_line("PFP_ROUTE_PARALLEL", k))
    add("directory_publish.bands", from_line("PFP_ROUTE_DIRECTORY phase=publish", "bands"))
    for k in ["version", "magic", "bands", "team", "page_bands", "pages", "page_bytes", "file_bytes",
              "flat_band_bytes", "flat_layout_bytes", "flat_metadata_bytes", "cache_pages", "credit_bytes",
              "plan_cache_jobs", "fd_used", "fd_peak", "digest", "publish_s", "released_bytes"]:
        add(f"directory_publish.{k}", from_line("PFP_ROUTE_DIRECTORY phase=publish", k))
    for k in ["version", "magic", "bands", "pages", "page_bytes", "file_bytes", "flat_metadata_bytes",
              "cache_pages", "credit_bytes", "lookups", "page_hits", "page_loads", "evictions",
              "page_read_bytes", "max_cached_pages", "pinned_peak_bytes", "verify_pages", "fd_used",
              "fd_peak", "plan_builds", "plan_adopts", "plan_jobs", "plan_resident_bytes",
              "plan_from_bands", "digest"]:
        add(f"directory_final.{k}", from_line("PFP_ROUTE_DIRECTORY phase=final", k))
    for k in ["version", "magic", "mode", "bands_in", "bands_out", "team", "page_bands", "pages_in",
              "pages_frontier", "pages_out", "page_bytes", "payload_bytes", "file_extent_bytes",
              "touched_bytes", "cache_pages", "credit_bytes", "window_credit_bytes", "work_credit_bytes",
              "work_required_bytes", "frontier_reserved", "frontier_peak", "wave_peak", "lookups",
              "page_hits", "page_loads", "evictions", "page_read_bytes", "page_write_bytes",
              "pages_written", "max_cached_pages", "cached_peak_bytes", "pinned_peak_bytes", "fd_used",
              "fd_peak", "input_digest", "output_digest", "order_digest", "bounded_floor_bytes",
              "lexical_order"]:
        add(f"construction_final.{k}", from_line("PFP_ROUTE_CONSTRUCTION phase=final", k))
    add("wide_lane_policy.lines", {k: sum(1 for l in ls[k] if l.startswith("PFP_WIDE_LANE_POLICY ")) for k in rec})
    for k in ["version", "mode", "lane_threads", "pool_lanes", "default_activation"]:
        add(f"wide_lane_policy.{k}", from_line("PFP_WIDE_LANE_POLICY", k))
    add("construction_policy.lines", {k: sum(1 for l in ls[k] if l.startswith("PFP_ROUTE_CONSTRUCTION_POLICY ")) for k in rec})
    for k in ["version", "wide_lane", "root_bands", "team", "wave_mode", "max_children", "frontier_source",
              "frontier_frames", "page_source", "cache_pages", "page_bytes", "window_credit_bytes",
              "work_required_bytes", "frontier_root_mult", "frontier_child_mult", "frontier_team_mult",
              "page_credit_cap_bytes"]:
        add(f"construction_policy.{k}", from_line("PFP_ROUTE_CONSTRUCTION_POLICY", k))
    for k in ["mode", "source", "jobs", "resident_bytes", "plan_cache_jobs", "plan_cache_credit",
              "plan_tail_credit", "plan_tail_bytes", "slots", "scans", "exact", "decodes", "publishes"]:
        add(f"shared_plan.{k}", from_line("RANGE_NATIVE_SHARED_PLAN", k))
    add("rows_floor.route_lines", {k: sum(1 for l in ls[k] if l.startswith("PFP_ROWS_FLOOR phase=route ")) for k in rec})
    add("rows_floor.route_bounded", {k: sum(1 for l in ls[k] if l.startswith("PFP_ROWS_FLOOR phase=route ") and "construction_window=" in l) for k in rec})
    add("rows_floor.emit_lines", {k: sum(1 for l in ls[k] if l.startswith("PFP_ROWS_FLOOR phase=emit ")) for k in rec})
    add("rows_floor.route_max_anonymous_bytes", {k: max((int(fields(l).get("anonymous_bytes", 0)) for l in ls[k] if l.startswith("PFP_ROWS_FLOOR phase=route ")), default=0) for k in rec})
    add("rows_floor.emit_max_anonymous_bytes", {k: max((int(fields(l).get("anonymous_bytes", 0)) for l in ls[k] if l.startswith("PFP_ROWS_FLOOR phase=emit ")), default=0) for k in rec})
    for k in ["enabled", "ranges", "checked", "fallback", "primary_wires", "exact_jobs", "exact_desc",
              "exact_mass", "rows", "local_runs", "closed_runs", "ownership", "m11_samples_seed",
              "position_reads", "cache_verify_mismatches", "grid_cpu_s", "cert_ops", "cert_bytes",
              "cert_cpu_s", "order_desc"]:
        add(f"grid.{k}", from_line("ONE_EXPANSION_GRID", k))
    for k in ["ranges", "runs", "fresh", "open", "wires_s", "order_calls", "order_desc", "expand_rows",
              "order_s", "expand_s"]:
        add(f"wires.{k}", from_line("RANGE_FRAG_WIRES", k))
    add("wires_phases.oversize_scan_s", from_line("RANGE_FRAG_WIRES_PHASES", "oversize_scan_s"))
    add("wires_phases.lanes", from_line("RANGE_FRAG_WIRES_PHASES", "lanes"))
    for k in ["lanes", "slot_cap", "total_slot_capacity", "retained_ranges", "nonretained_ranges",
              "replayed", "replay_rows"]:
        add(f"retain.{k}", from_line("RANGE_FRAG_RETAIN", k))
    for k in ["ranges", "lanes", "rows", "adopted_retained", "order_calls", "order_desc", "expand_rows",
              "order_s", "expand_s", "wall_s"]:
        add(f"run.{k}", from_line("RANGE_FRAG_RUN", k))
    for k in ["plan_s", "wires_s", "run_s", "session_wall_s"]:
        add(f"session_phases.{k}", from_line("RANGE_FRAG_SESSION_PHASES", k))
    add("fold.tails", from_line("RANGE_FOLD", "tails"))
    add("fold.bytes", from_line("RANGE_FOLD", "bytes"))
    add("fold.contract", from_line("RANGE_FOLD", "contract"))
    for k in ["assemble_s", "ranges", "bytes"]:
        add(f"assemble_phases.{k}", from_line("RANGE_FRAG_ASSEMBLE_PHASES", k))
    for k in ["assemble_wall_s", "hash_wall_s", "bytes"]:
        add(f"assemble_hash.{k}", from_line("RANGE_FRAG_ASSEMBLE_HASH", k))
    for k in ["helper_ran", "helper_session_wall_s", "helper_exit_s", "post_helper_tail_s", "total_wall_s",
              "group_hash_wall_s", "group_commit_wall_s", "group_hash_files", "group_hash_bytes",
              "fold_wall_s", "assemble_wall_s", "hash_wall_s"]:
        add(f"coordinator.{k}", from_line("RANGE_FRAG_COORDINATOR", k))
    for k in ["total_s", "ingest_s", "encode_sum_s", "chi_generate_s", "chi_count_s", "chi_encode_s",
              "payload_bytes", "directory_bytes", "blocks", "m11", "m12", "m13", "chi_raw",
              "chi_distinct", "chi_overlaps", "chi_runs", "lanes"]:
        add(f"assemble_profile.{k}", from_line("BOUNDARY_ASSEMBLE_PROFILE", k))
    for k in ["ops", "after_head", "bytes", "cpu_s"]:
        add(f"grid_cert.{k}", from_line("ONE_EXPANSION_GRID_CERT", k))

    # host metrics from receipt metrics or samples/arm-time
    add("wall_s", from_m("wall_s"))
    add("cpu_s", from_m("cpu_s"))
    add("avg_cores", from_m("avg_cores"))
    add("user_s", from_m("user_s"))
    add("sys_s", from_m("sys_s"))
    add("maxrss_kib", from_m("maxrss_kib"))
    add("pss_peak_kib", {k: pick(ms[k], "pss_peak_kib") for k in rec})
    add("pss_anon_peak_kib", {k: pick(ms[k], "pss_anon_peak_kib") for k in rec})
    add("pss_file_peak_kib", {k: pick(ms[k], "pss_file_peak_kib") for k in rec})
    add("pss_threads_peak", {k: pick(ms[k], "pss_threads_peak") for k in rec})
    add("pss_children_peak", {k: pick(ms[k], "pss_children_peak") for k in rec})
    add("sample_load1_peak", {k: pick(ms[k], "sample_load1_peak") for k in rec})
    add("free_nvme1n1_min_sample", {k: pick(ms[k], "free_nvme1n1_min_sample") for k in rec})
    wd = {}
    for k in rec:
        w, o, r = pick(ms[k], "work_disk.work_total"), pick(ms[k], "work_disk.output_index"), pick(ms[k], "work_disk.retained_work_output")
        if w is None:
            w, o, r = arm_work(arms[k])
        wd[k] = (w, o, r)
    add("work_disk_bytes", {k: wd[k][0] for k in rec})
    add("output_bytes", {k: wd[k][1] for k in rec})
    add("retained_work_output_bytes", {k: wd[k][2] for k in rec})
    add("chunk_count_sum", from_m("chunk_count_sum"))
    add("chunk_bytes_sum", from_m("chunk_bytes_sum"))
    add("chunk_header_raw_sum", from_m("chunk_header_raw_sum"))
    add("chunk_header_mismatches", from_m("chunk_header_mismatches"))
    add("contexts_text_at_zero", from_m("contexts_text_at_zero"))
    add("one_expansion_totals.events", {k: pick(ms[k], "one_expansion_totals.events") for k in rec})

    # one-day budget ratios (W31/W37 6,606 s 100 GB-equivalent budget)
    def ratio(v, base):
        try:
            return round(float(v) / base, 4)
        except Exception:
            return None
    wall = {k: pick(ms[k], "wall_s") for k in rec}
    add("budget.vs_6606s", {k: ratio(wall[k], 6606) for k in rec}, "one-day 100 GB-equivalent budget")
    add("budget.vs_w37_wall", {k: ratio(wall[k], wall["w37"]) for k in rec}, "wall / W37 wall")
    add("budget.vs_w45_wall", {k: ratio(wall[k], wall["w45"]) for k in rec}, "wall / W45 wall")
    def wr(k):
        w = last(ls[k], "RANGE_FRAG_WIRES").get("wires_s")
        r = last(ls[k], "RANGE_FRAG_RUN").get("wall_s")
        try:
            return float(w) + float(r)
        except Exception:
            return None
    add("budget.wires_run_s", {k: wr(k) for k in rec})
    add("budget.wires_run_vs_6606s", {k: ratio(wr(k), 6606) for k in rec}, "wires+run vs budget")

    out = ["field\tw37\tw45\tw47\tnote"]
    for r in rows:
        out.append("\t".join("" if v is None else str(v) for v in r))
    print("\n".join(out))


if __name__ == "__main__":
    main()
