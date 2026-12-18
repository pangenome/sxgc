#!/usr/bin/env python3
"""Build W45 wide256-controls preflight metrics from the receipt preflight logs."""
import argparse, json, re
from pathlib import Path


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def last(lines, prefix):
    out = [fields(l) for l in lines if l.startswith(prefix + " ")]
    return out[-1] if out else {}


def parse_time(path):
    tv = {}
    for line in path.read_text(errors="replace").splitlines():
        if ": " in line:
            k, v = line.rsplit(": ", 1)
            tv[k.strip()] = v.strip()
    return tv


def elapsed_s(v):
    parts = v.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt", type=Path, required=True)
    ap.add_argument("--outdir", type=Path, required=True)
    a = ap.parse_args()
    R = a.receipt
    a.outdir.mkdir(parents=True, exist_ok=True)
    w44p = R.parent / "full-100g-wide256" / "metrics" / "preflights.json"
    w44 = {}
    if w44p.is_file():
        w44 = {p["arm"]: p for p in json.loads(w44p.read_text())["preflights"]}
    out = []
    for name, pin, size, target in [
        ("preflight-100m", "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c", 91598584, 400000),
        ("preflight-1g", "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b", 846903896, 4000000),
    ]:
        tag = name.split("-", 1)[1]
        d = R / "logs" / name
        tv = parse_time(d / "time.txt")
        near = len(tv)
        wall = elapsed_s(tv.get("Elapsed (wall clock) time (h:mm:ss or m:ss)", "0"))
        user = float(tv.get("User time (seconds)", 0))
        sys_ = float(tv.get("System time (seconds)", 0))
        stages = (d / "stages.stderr").read_text(errors="replace").splitlines()
        pcap = last(stages, "RANGE_NATIVE_PLAN_CAPACITY")
        pool = last(stages, "RANGE_NATIVE_POOL")
        plan = last(stages, "RANGE_FRAG_PLAN")
        pph = last(stages, "RANGE_FRAG_PLAN_PHASES")
        par = last(stages, "PFP_ROUTE_PARALLEL")
        cons = last(stages, "PFP_ROUTE_CONSTRUCTION phase=final")
        rb = last(stages, "RANGE_FRAG_ROUTE_BUILD")
        dirf = last(stages, "PFP_ROUTE_DIRECTORY phase=final")
        shared = last(stages, "RANGE_NATIVE_SHARED_PLAN")
        idx_sha = (d / "index.sha256").read_text().split()[0]
        ptrail = {}
        for line in (d / "plan-trailer.sha256").read_text().splitlines():
            t = line.split()
            if len(t) >= 2:
                ptrail[Path(t[1]).name] = t[0]
        ch = (d / "chunks.txt").read_text().splitlines()
        ctx = (d / "contexts.txt").read_text().splitlines()
        chunk_rows = [fields(l.replace("range", "range_id", 1)) for l in ch]
        ctx_ok = sum(1 for l in ctx if "text_at_calls=0" in l and "ok=1" in l)
        j = json.loads((d / "journal.json").read_text())
        fallback = [l for l in stages if l.startswith("PFP_ROUTE_PARALLEL_FALLBACK")]
        cap = 1073741824
        grant = 1073741824
        cmd = (d / "command.sh").read_text(errors="replace")
        mi = re.search(r"--pfp (\S+)", cmd)
        mc = re.search(r"--range-native-internal (\S+)", cmd)
        p = {
            "arm": name,
            "input": mi.group(1) if mi else None,
            "columns": mc.group(1) if mc else None,
            "workers": 256,
            "lanes": int(pool.get("lanes", 0)),
            "grant": grant,
            "cap": cap,
            "groups_requested": 512,
            "ranges_requested": int(plan.get("requested", 0)),
            "target_requested": target,
            "target_effective": int(pcap.get("target", 0)),
            "capacity_target": int(pcap.get("capacity_target", 0)),
            "slots_prelim": int(pcap.get("slots", 0)),
            "slots_final": int(pool.get("slot_cap", 0)),
            "plan_jobs": int(plan.get("jobs", 0)),
            "plan_ranges": int(plan.get("ranges", 0)),
            "plan_sha": ptrail.get("range-plan.txt"),
            "trailer_sha": ptrail.get("trailer"),
            "pin": idx_sha,
            "expected_pin": pin,
            "size": int((d / "size.txt").read_text().strip()) if (d / "size.txt").is_file() else None,
            "expected_size": size,
            "pin_exact": idx_sha == pin and int((d / "size.txt").read_text().strip()) == size,
            "rc": int((d / "rc.txt").read_text().strip()),
            "wall_s": round(wall, 2),
            "user_s": user,
            "sys_s": sys_,
            "cpu_s": round(user + sys_, 2),
            "avg_cores": round((user + sys_) / wall, 2) if wall else None,
            "maxrss_kib": int(tv.get("Maximum resident set size (kbytes)", 0)),
            "route_build_wall_s": float(rb.get("wall_s", 0)),
            "route_build_maxrss_kib": int(rb.get("maxrss_kib", 0)),
            "construction_mode": cons.get("mode"),
            "construction_bands_in": int(cons.get("bands_in", 0)),
            "construction_bands_out": int(cons.get("bands_out", 0)),
            "construction_frontier_reserved": int(cons.get("frontier_reserved", 0)),
            "construction_frontier_peak": int(cons.get("frontier_peak", 0)),
            "construction_work_credit_bytes": int(cons.get("work_credit_bytes", 0)),
            "construction_file_extent_bytes": int(cons.get("file_extent_bytes", 0)),
            "parallel_pool": par.get("pool"),
            "parallel_fallback": bool(fallback),
            "parallel_fallback_line": fallback[-1] if fallback else None,
            "dir_digest": dirf.get("digest"),
            "dir_pages": int(dirf.get("pages", 0)),
            "dir_plan_builds": int(dirf.get("plan_builds", 0)),
            "dir_plan_adopts": int(dirf.get("plan_adopts", 0)),
            "shared_plan_publishes": int(shared.get("publishes", 0)),
            "journal_format": j.get("format"),
            "journal_state": j.get("state"),
            "journal_ranges": j.get("ranges"),
            "journal_writer_mode": j.get("writer_mode"),
            "journal_tail_contract": j.get("tail_contract"),
            "journal_groups_count": j.get("groups", {}).get("count"),
            "contexts_total": len(ctx),
            "contexts_text_at_zero": ctx_ok,
            "chunk_count_sum": sum(int(x.get("chunks", 0)) for x in chunk_rows),
            "chunk_bytes_sum": sum(int(x.get("bytes", 0)) for x in chunk_rows),
            "chunk_header_raw_sum": sum(int(x.get("raw", 0)) for x in chunk_rows),
            "chunk_header_unique_sum": sum(int(x.get("unique", 0)) for x in chunk_rows),
            "grid_checked": int(last(stages, "ONE_EXPANSION_GRID").get("checked", 0)),
            "grid_closed_runs": int(last(stages, "ONE_EXPANSION_GRID").get("closed_runs", 0)),
        }
        w44e = w44.get(name, {})
        if w44e:
            base = {k: w44e.get(k) for k in
                ("pin", "plan_sha", "slots_prelim", "slots_final", "target_effective",
                 "construction_frontier_peak", "rc", "wall_s")}
            base["construction_frontier_reserved"] = 1024
            base["parallel_pool"] = 64
            p["w44_baseline"] = base
        out.append(p)
    (a.outdir / "preflights.json").write_text(json.dumps({"preflights": out}, indent=2, sort_keys=True) + "\n")
    keys = sorted(k for k in out[0].keys() if k != "arm")
    with open(a.outdir / "preflights.tsv", "w") as f:
        f.write("arm\t" + "\t".join(keys) + "\n")
        for p in out:
            f.write(p["arm"] + "\t" + "\t".join(json.dumps(p.get(k), sort_keys=True) if isinstance(p.get(k), (dict, list)) else str(p.get(k)) for k in keys) + "\n")


if __name__ == "__main__":
    main()
