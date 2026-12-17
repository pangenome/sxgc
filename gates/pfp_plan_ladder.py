#!/usr/bin/env python3
"""Reproducible fixed-grant plan-only ladder on prebuilt columns.

Runs the existing internal `--range-native-plan` mode (one Engine/View/Route,
then the boundary plan only; no ranges, fragments, chi or assembly) for each
grant in --grants with the same raw/map/columns, workers, lanes and target
request.  Each arm gets a fresh work directory; the helper's stage log is kept
as evidence, and the helper's /proc smaps/status are sampled while it runs.

Example:
  python3 -B gates/pfp_plan_ladder.py \
    --xsa xsa/target/release/xsa \
    --raw /mnt/nvme2n1/erikg/pf-10gb.txt \
    --docs-map /mnt/nvme2n1/erikg/pilemap100 \
    --columns /mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns \
    --outdir /mnt/nvme1n1/erikg/w4/plan10g \
    --label plan10g-w64-L64 --grants 1G,2G,4G
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess as sp
import threading
import time


def parse_size(s):
    m = re.fullmatch(r"(\d+)([KMG]?)", s.strip())
    if not m:
        raise argparse.ArgumentTypeError(f"bad size {s}")
    return int(m.group(1)) * {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30}[m.group(2)]


def parse_args():
    a = argparse.ArgumentParser()
    a.add_argument("--xsa", type=Path, required=True)
    a.add_argument("--raw", type=Path, required=True)
    a.add_argument("--docs-map", dest="docs_map", type=Path, required=True)
    a.add_argument("--columns", type=Path, required=True)
    a.add_argument("--outdir", type=Path, required=True)
    a.add_argument("--label", required=True)
    a.add_argument("--groups", type=int, default=512)
    a.add_argument("--workers", type=int, default=64)
    a.add_argument("--lanes", type=int, default=64)
    a.add_argument("--target", type=int, default=100_000_000)
    a.add_argument("--grants", default="1G,2G,4G")
    a.add_argument("--cpus", default="")
    a.add_argument("--timeout", type=float, default=0.0)
    a.add_argument("--sample", type=float, default=0.25)
    a.add_argument("--overwrite", action="store_true")
    return a.parse_args()


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def find_line(log, prefix, last=False):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    if not lines:
        return {}
    return fields(lines[-1] if last else lines[0])


def parse_time_v(path):
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text(errors="replace").splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        out[key.strip()] = value.strip()
    return out


def parse_elapsed(v):
    parts = v.split(":")
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    return float(parts[0])


def descendants(pid):
    todo, out = [pid], []
    while todo:
        p = todo.pop()
        out.append(p)
        try:
            txt = Path(f"/proc/{p}/task/{p}/children").read_text()
        except OSError:
            continue
        todo.extend(int(x) for x in txt.split())
    return out


def read_smaps(pid):
    out = {}
    try:
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
            if ":" not in line:
                continue
            key, rest = line.split(":", 1)
            bits = rest.split()
            if bits and bits[0].isdigit():
                out[key.strip()] = int(bits[0])
    except OSError:
        pass
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                out["VmHWM"] = int(line.split()[1])
    except OSError:
        pass
    return out


def read_io(pid):
    out = {}
    try:
        for line in Path(f"/proc/{pid}/io").read_text().splitlines():
            if ":" not in line:
                continue
            key, rest = line.split(":", 1)
            if rest.strip().isdigit():
                out[key.strip()] = int(rest.strip())
    except OSError:
        pass
    return out


def du_mb(path):
    if not path.exists():
        return 0.0
    total = 0
    for root, dirs, files in os.walk(path):
        for name in [".", *files]:
            try:
                st = (Path(root) / name).stat()
            except OSError:
                continue
            total += st.st_blocks * 512
    return round(total / (1 << 20), 3)


def loadavg():
    return Path("/proc/loadavg").read_text().strip()


def main():
    a = parse_args()
    xsa = a.xsa.resolve()
    raw = a.raw.resolve()
    docs = a.docs_map.resolve()
    cols = a.columns.resolve()
    outdir = a.outdir.resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    grants = [parse_size(x) for x in a.grants.split(",") if x.strip()]
    results = []

    for grant in grants:
        glabel = next((f"{n}G" for n in (1, 2, 4, 8, 16) if (1 << 30) * n == grant),
                      str(grant))
        arm = outdir / f"{a.label}-g{glabel}"
        if arm.exists() and any(arm.iterdir()):
            if not a.overwrite:
                raise SystemExit(f"arm directory is not empty: {arm}")
            import shutil
            shutil.rmtree(arm)
        arm.mkdir(parents=True, exist_ok=True)
        work = arm / "work"
        work.mkdir()
        cmd = []
        if a.cpus:
            cmd += ["taskset", "-c", a.cpus]
        cmd += ["/usr/bin/time", "-v", "-o", str(arm / "time.txt"),
                str(xsa), "build", "--pfp", str(raw), "--docs-map", str(docs),
                "--range-native-internal", str(cols),
                "--range-native-work", str(work), "--range-native-fragments",
                "--range-native-groups", str(a.groups),
                "--range-native-workers", str(a.workers),
                "--range-native-expand-lanes", str(a.lanes),
                "--range-native-target", str(a.target),
                "--range-native-grant", str(grant), "--range-native-cap", str(grant),
                "--range-native-plan"]
        free_work0 = os.statvfs(work)
        free_cols0 = os.statvfs(cols)
        load0 = loadavg()
        peak = {"Pss_Anon": 0, "Pss_File": 0, "Pss": 0, "Rss": 0, "Anonymous": 0,
                "VmHWM": 0, "read_bytes": 0, "write_bytes": 0, "rchar": 0, "wchar": 0}
        stop = threading.Event()
        root_pid_box = [None]

        def sampler():
            while not stop.is_set():
                root = root_pid_box[0]
                if root is not None:
                    for pid in descendants(root):
                        try:
                            comm = Path(f"/proc/{pid}/comm").read_text().strip()
                        except OSError:
                            continue
                        if comm != "range_fragment":
                            continue
                        sm = read_smaps(pid)
                        for key in ("Pss_Anon", "Pss_File", "Pss", "Rss",
                                    "Anonymous", "VmHWM"):
                            peak[key] = max(peak[key], sm.get(key, 0))
                        io = read_io(pid)
                        for key in ("read_bytes", "write_bytes", "rchar", "wchar"):
                            peak[key] = max(peak[key], io.get(key, 0))
                time.sleep(a.sample)

        th = threading.Thread(target=sampler, daemon=True)
        th.start()
        t0 = time.monotonic()
        with (arm / "command.stdout").open("wb") as so, \
                (arm / "command.stderr").open("wb") as se:
            p = sp.Popen(cmd, stdout=so, stderr=se)
            root_pid_box[0] = p.pid
            timed_out = False
            try:
                rc = p.wait(timeout=a.timeout or None)
            except sp.TimeoutExpired:
                timed_out = True
                p.kill()
                rc = p.wait()
        wall = time.monotonic() - t0
        stop.set()
        th.join(timeout=1)
        load1 = loadavg()
        free_work1 = os.statvfs(work)
        free_cols1 = os.statvfs(cols)
        stages = ""
        stage_path = work / "range-fragment" / "logs" / "stages.stderr"
        if stage_path.is_file():
            stages = stage_path.read_text(errors="replace")
        coord = (arm / "command.stderr").read_text(errors="replace")
        tv = parse_time_v(arm / "time.txt")
        view_ph = find_line(stages, "PFP_VIEW_PHASES")
        view_scratch = find_line(stages, "PFP_VIEW_SCRATCH")
        plan_cap = find_line(stages, "RANGE_NATIVE_PLAN_CAPACITY")
        cap = find_line(stages, "RANGE_NATIVE_CAPACITY")
        refine_line = find_line(stages, "RANGE_NATIVE_PLAN_REFINE")
        radix = find_line(stages, "PFP_RADIX", last=True)
        radix_ph = find_line(stages, "PFP_RADIX_PHASES", last=True)
        route_build = find_line(stages, "RANGE_FRAG_ROUTE_BUILD")
        route_ph = find_line(stages, "RANGE_FRAG_ROUTE_PHASES")
        plan_line = find_line(stages, "RANGE_FRAG_PLAN")
        plan_ph = find_line(stages, "RANGE_FRAG_PLAN_PHASES")
        session_ph = find_line(stages, "RANGE_FRAG_SESSION_PHASES")
        coord_line = find_line(coord, "RANGE_FRAG_COORDINATOR")
        elapsed = None
        if "Elapsed (wall clock) time (h:mm:ss or m:ss)" in tv:
            elapsed = parse_elapsed(tv["Elapsed (wall clock) time (h:mm:ss or m:ss)"])
        rec = {
            "label": f"{a.label}-g{glabel}",
            "grant_per_lane": grant,
            "aggregate_grant": grant * a.lanes,
            "workers": a.workers,
            "lanes": a.lanes,
            "groups_requested": a.groups,
            "target_requested": a.target,
            "rc": rc,
            "timed_out": timed_out,
            "argv": cmd,
            "raw": str(raw), "map": str(docs), "columns": str(cols),
            "work": str(work),
            "work_fs": str(outdir),
            "columns_fs": str(cols.parent),
            "load_start": load0, "load_end": load1,
            "wall_s": wall,
            "time_elapsed_s": elapsed,
            "user_s": float(tv.get("User time (seconds)", 0) or 0),
            "sys_s": float(tv.get("System time (seconds)", 0) or 0),
            "maxrss_kib_time": int(tv.get("Maximum resident set size (kbytes)", 0) or 0),
            "minor_faults_time": int(tv.get("Minor (reclaiming a frame) page faults", 0) or 0),
            "major_faults_time": int(tv.get("Major (requiring I/O) page faults", 0) or 0),
            "fs_inputs_time": int(tv.get("File system inputs", 0) or 0),
            "fs_outputs_time": int(tv.get("File system outputs", 0) or 0),
            "sampled_peak": peak,
            "free_work_before": free_work0.f_bavail * free_work0.f_frsize,
            "free_work_after": free_work1.f_bavail * free_work1.f_frsize,
            "free_cols_before": free_cols0.f_bavail * free_cols0.f_frsize,
            "free_cols_after": free_cols1.f_bavail * free_cols1.f_frsize,
            "work_du_mb": du_mb(work),
            "plan_capacity": plan_cap,
            "capacity": cap,
            "plan_refine": refine_line,
            "radix": radix,
            "radix_phases": radix_ph,
            "route_build": route_build,
            "route_phases": route_ph,
            "view_phases": view_ph,
            "view_scratch": view_scratch,
            "plan": plan_line,
            "plan_phases": plan_ph,
            "session_phases": session_ph,
            "coordinator": coord_line,
        }
        (arm / "result.json").write_text(json.dumps(rec, indent=2) + "\n")
        results.append(rec)
        print(json.dumps({"label": rec["label"], "rc": rc,
                          "wall_s": round(wall, 3),
                          "grant_per_lane": grant, "aggregate_grant": rec["aggregate_grant"],
                          "target_effective": cap.get("target") or plan_cap.get("target"),
                          "slots_final": cap.get("slots"),
                          "w": radix.get("w"), "final_ranges": radix.get("ranges"),
                          "refined_offsets": radix.get("refined_offsets"),
                          "posting_peak": radix.get("posting_peak"),
                          "route_wall_s": route_build.get("wall_s")}))
        if rc != 0:
            raise SystemExit(f"arm failed: {rec['label']} rc={rc}")

    (outdir / "result.json").write_text(json.dumps(results, indent=2) + "\n")
    cols_tsv = ["label", "grant_per_lane", "aggregate_grant", "workers", "lanes",
                "groups_requested", "target_requested", "target_effective",
                "slots_preliminary", "slots_final", "jobs", "final_bands", "max_depth",
                "depth_passes", "root_buckets", "refine_parents", "refine_steps",
                "refine_splits", "refine_unary", "refine_keep", "refine_write_offsets",
                "refined_offsets", "census_bytes", "posting_extent", "posting_peak",
                "view_s", "view_vocab_open_s", "view_columns_open_s", "view_census_s",
                "view_scatter_s", "view_aligned_open_s", "view_plcp_s", "view_rmq_s",
                "route_s", "root_census_s", "root_plan_s", "root_encode_s", "refine_s",
                "refine_decode_s", "refine_encode_s", "refine_space_s", "planner_s",
                "prepare_s", "engine_s", "plan_s", "edge_jobs", "edge_rows", "edge_peeks",
                "route_wall_s", "route_cpu_s", "helper_session_wall_s", "total_wall_s",
                "wall_s", "user_s", "sys_s", "maxrss_kib", "sampled_pss_anon_kib",
                "sampled_pss_file_kib", "sampled_rss_kib", "view_scratch_peak_bytes",
                "posting_read_bytes", "rchar", "wchar", "read_bytes", "write_bytes",
                "minflt", "majflt", "inblock", "oublock", "work_du_mb",
                "free_work_before", "free_work_after", "load_start", "load_end", "rc"]
    rows = []
    for r in results:
        vp = r["view_phases"] or {}
        rp = r["route_phases"] or {}
        rad = r["radix"] or {}
        capp = r["capacity"] or {}
        cap_plan = r["plan_capacity"] or {}
        pp = r["plan_phases"] or {}
        row = {
            "label": r["label"], "grant_per_lane": r["grant_per_lane"],
            "aggregate_grant": r["aggregate_grant"], "workers": r["workers"],
            "lanes": r["lanes"], "groups_requested": r["groups_requested"],
            "target_requested": r["target_requested"],
            "target_effective": capp.get("target") or cap_plan.get("target", ""),
            "slots_preliminary": cap_plan.get("slots", ""),
            "slots_final": capp.get("slots", ""),
            "jobs": r["plan"].get("jobs", ""), "final_bands": rad.get("ranges", ""),
            "max_depth": rad.get("w", ""), "depth_passes": rad.get("depth_passes", ""),
            "root_buckets": rp.get("root_buckets", ""),
            "refine_parents": rp.get("refine_parents", ""),
            "refine_steps": rp.get("refine_steps", ""),
            "refine_splits": rp.get("refine_splits", ""),
            "refine_unary": rp.get("refine_unary", ""),
            "refine_keep": rp.get("refine_keep", ""),
            "refine_write_offsets": rp.get("refine_write_offsets", ""),
            "refined_offsets": rad.get("refined_offsets", ""),
            "census_bytes": rad.get("census_bytes", ""),
            "posting_extent": capp.get("posting_extent", rad.get("posting_extent", "")),
            "posting_peak": rad.get("posting_peak", ""),
            "view_s": rp.get("view_s", ""), "view_vocab_open_s": vp.get("vocab_open_s", ""),
            "view_columns_open_s": vp.get("columns_open_s", ""),
            "view_census_s": vp.get("census_s", ""), "view_scatter_s": vp.get("scatter_s", ""),
            "view_aligned_open_s": vp.get("aligned_open_s", ""),
            "view_plcp_s": vp.get("plcp_s", ""), "view_rmq_s": vp.get("rmq_s", ""),
            "route_s": rp.get("route_s", ""), "root_census_s": rp.get("root_census_s", ""),
            "root_plan_s": rp.get("root_plan_s", ""),
            "root_encode_s": rp.get("root_encode_s", ""),
            "refine_s": rp.get("refine_s", ""), "refine_decode_s": rp.get("refine_decode_s", ""),
            "refine_encode_s": rp.get("refine_encode_s", ""),
            "refine_space_s": rp.get("refine_space_s", ""),
            "planner_s": rp.get("planner_s", ""), "prepare_s": rp.get("prepare_s", ""),
            "engine_s": rp.get("engine_s", ""), "plan_s": pp.get("plan_s", ""),
            "edge_jobs": pp.get("edge_jobs", ""), "edge_rows": pp.get("edge_rows", ""),
            "edge_peeks": pp.get("edge_peeks", ""),
            "route_wall_s": r["route_build"].get("wall_s", ""),
            "route_cpu_s": rp.get("route_cpu_s", ""),
            "helper_session_wall_s": r["coordinator"].get("helper_session_wall_s", ""),
            "total_wall_s": r["coordinator"].get("total_wall_s", ""),
            "wall_s": r["wall_s"], "user_s": r["user_s"], "sys_s": r["sys_s"],
            "maxrss_kib": r["maxrss_kib_time"],
            "sampled_pss_anon_kib": r["sampled_peak"]["Pss_Anon"],
            "sampled_pss_file_kib": r["sampled_peak"]["Pss_File"],
            "sampled_rss_kib": r["sampled_peak"]["Rss"],
            "view_scratch_peak_bytes": (r["view_scratch"] or {}).get("peak_bytes", ""),
            "posting_read_bytes": rad.get("census_posting_bytes", ""),
            "rchar": rp.get("rchar", ""), "wchar": rp.get("wchar", ""),
            "read_bytes": rp.get("read_bytes", ""), "write_bytes": rp.get("write_bytes", ""),
            "minflt": rp.get("minflt", ""), "majflt": rp.get("majflt", ""),
            "inblock": rp.get("inblock", ""), "oublock": rp.get("oublock", ""),
            "work_du_mb": r["work_du_mb"], "free_work_before": r["free_work_before"],
            "free_work_after": r["free_work_after"],
            "load_start": r["load_start"], "load_end": r["load_end"], "rc": r["rc"],
        }
        rows.append(row)
    with (outdir / "metrics.tsv").open("w") as f:
        f.write("\t".join(cols_tsv) + "\n")
        for row in rows:
            f.write("\t".join(str(row.get(c, "")) for c in cols_tsv) + "\n")


if __name__ == "__main__":
    main()
