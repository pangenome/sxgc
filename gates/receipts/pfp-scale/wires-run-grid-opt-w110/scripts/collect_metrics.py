#!/usr/bin/env python3
"""Collect W110 base/candidate default-pin and job-pipeline-arm metrics."""
import hashlib, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
W = Path("/mnt/nvme1n1/erikg/w110")
PF = {"100m": 91598584, "1g": 846903896, "10g": 7780454408}

def kv(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)

def find_line(lines, prefix):
    found = [kv(l) for l in lines if l.startswith(prefix + " ")]
    return found[0] if len(found) == 1 else (found[0] if found else None)

def parse_time(p):
    txt = p.read_text() if p.exists() else ""
    def g(pat, cast=float):
        m = re.search(pat, txt)
        return cast(m.group(1)) if m else None
    el = g(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)", str)
    secs = None
    if el:
        secs = 0.0
        for part in el.split(":"):
            secs = secs * 60 + float(part)
    return {
        "elapsed": el,
        "elapsed_s": secs,
        "user_s": g(r"User time \(seconds\): ([\d.]+)"),
        "sys_s": g(r"System time \(seconds\): ([\d.]+)"),
        "maxrss_kib": g(r"Maximum resident set size \(kbytes\): (\d+)", int),
        "exit_status": g(r"Exit status: (\d+)", int),
    }

def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(1 << 22)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def child_sums(rf):
    w, c = [], []
    if not rf or not rf.exists():
        return {}
    for ws in rf.glob("full/range.*/writer.stderr"):
        for line in ws.read_text(errors="replace").splitlines():
            if line.startswith("XSA_FINISH_TIME "):
                w.append(kv(line))
    for cs in rf.glob("full/range.*/context.stderr"):
        for line in cs.read_text(errors="replace").splitlines():
            if line.startswith("SIDEBAND_TIME "):
                c.append(kv(line))
    def agg(rows, keys):
        return {k: round(sum(float(r.get(k, 0)) for r in rows), 3) for k in keys} if rows else {}
    return {
        "writer_ranges": len(w),
        "writer_sum": agg(w, ["total", "read", "rows", "chi", "runs", "rows_n"]),
        "ctx_ranges": len(c),
        "ctx_sum": agg(c, ["rows", "bytes", "read", "feed", "write"]),
    }

def parse_run(d, fam, kind):
    out = {"kind": kind, "family": fam, "dir": str(d)}
    if not d.exists():
        return out
    out["time"] = parse_time(d / "time.txt")
    if (d / "load-before.txt").exists():
        out["load_before"] = (d / "load-before.txt").read_text().strip().split("load average: ")[-1]
    if (d / "load-after.txt").exists():
        out["load_after"] = (d / "load-after.txt").read_text().strip().split("load average: ")[-1]
    if (d / "index.sha256").exists() and (d / "index.sha256").read_text().strip():
        out["pin"] = (d / "index.sha256").read_text().split()[0]
    if (d / "index-size.txt").exists():
        out["size"] = int((d / "index-size.txt").read_text().strip())
    if (d / "cmp-rc.txt").exists():
        out["cmp_rc"] = int((d / "cmp-rc.txt").read_text().strip())
    if (d / "scratch-bytes.txt").exists():
        out["scratch_bytes"] = int((d / "scratch-bytes.txt").read_text().split()[0])
    rf = d / "range-fragment"
    if not rf.exists():
        for cand in d.glob("scratch/.xsa-pfp-*/range-fragment-work/range-fragment"):
            rf = cand
            break
    out["rf_dir"] = str(rf)
    if "pin" not in out and (rf / "index").is_file():
        out["pin"] = sha_file(rf / "index")
        out["size"] = (rf / "index").stat().st_size
    if (d / "rc.txt").exists():
        out["rc"] = (d / "rc.txt").read_text().strip()
    lines = []
    for p in [rf / "logs" / "stages.stderr", d / "stages.stderr"]:
        if p.exists():
            lines += p.read_text(errors="replace").splitlines()
    for key, prefix in [("session", "RANGE_FRAG_SESSION_PHASES"), ("wires_phases", "RANGE_FRAG_WIRES_PHASES"),
                        ("wires", "RANGE_FRAG_WIRES"), ("run", "RANGE_FRAG_RUN"),
                        ("job_pipeline", "RANGE_FRAG_JOB_PIPELINE"),
                        ("overlap_phases", "RANGE_FRAG_OVERLAP_PHASES"),
                        ("retain", "RANGE_FRAG_RETAIN"), ("grid", "ONE_EXPANSION_GRID"),
                        ("route_build", "RANGE_FRAG_ROUTE_BUILD")]:
        out[key] = find_line(lines, prefix)
    out["children"] = child_sums(rf)
    return out

def ratio(a, b):
    return round(b / a, 4) if a not in (None, 0) and b is not None else None

def main():
    m = {"pins": {}, "sizes": PF, "pairs": {}}
    def add(key, d, fam, kind):
        r = parse_run(Path(d), fam, kind)
        m["pins"][key] = r
        t = r.get("time") or {}
        s = r.get("session") or {}
        wr = None
        if s and "wires_s" in s and "run_s" in s:
            wr = round(float(s["wires_s"]) + float(s["run_s"]), 3)
        stream = (r.get("overlap_phases") or {}).get("stream_wall_s")
        print(f"{key:20s} elapsed={t.get('elapsed_s')} cpu={None if t.get('user_s') is None else round(t['user_s']+t['sys_s'],2)} "
              f"rss={t.get('maxrss_kib')} pin={(r.get('pin') or '')[:8]} cmp={r.get('cmp_rc')} "
              f"wires_run={wr} stream={stream}")

    for fam in ("100m", "1g", "10g"):
        add(f"base-{fam}", W / f"base-{fam}", fam, "default")
        add(f"cand-{fam}", W / f"cand-{fam}", fam, "default")
        b, c = m["pins"][f"base-{fam}"], m["pins"][f"cand-{fam}"]
        def pair_metrics(b, c):
            pm = {}
            for k in ("elapsed_s", "maxrss_kib"):
                av = (b.get("time") or {}).get(k)
                cv = (c.get("time") or {}).get(k)
                pm[k] = {"base": av, "cand": cv, "ratio": ratio(av, cv)}
            bu = (b.get("time") or {}).get("user_s") or 0
            bs = (b.get("time") or {}).get("sys_s") or 0
            cu = (c.get("time") or {}).get("user_s") or 0
            cs = (c.get("time") or {}).get("sys_s") or 0
            pm["total_cpu_s"] = {"base": round(bu + bs, 2), "cand": round(cu + cs, 2), "ratio": ratio(bu + bs, cu + cs)}
            for key in ("session", "overlap_phases", "job_pipeline", "grid", "wires_phases", "run"):
                bd, cd = b.get(key) or {}, c.get(key) or {}
                for f in sorted(set(bd) & set(cd)):
                    if f in ("grid_cpu_s", "cert_ops", "cert_bytes", "cert_cpu_s"):
                        continue
                    try:
                        av, cv = float(bd[f]), float(cd[f])
                    except Exception:
                        continue
                    if f in ("plan_s", "wires_s", "run_s", "session_wall_s", "stream_wall_s",
                             "order_s", "grid_s", "tile_plan_s", "expand_s", "sink_s",
                             "drain_wait_s", "pipe_block_s", "cat_wait_s", "proc_cpu_s",
                             "child_cpu_s", "total_cpu_s", "avg_cores", "lane_occupancy",
                             "scan_wall_sum", "emit_wall_sum", "merge_s", "tiles",
                             "peak_retained_slots", "run_s"):
                        pm[f"{key}.{f}"] = {"base": av, "cand": cv, "ratio": ratio(av, cv)}
            bc, cc = b.get("children") or {}, c.get("children") or {}
            for which in ("writer_sum", "ctx_sum"):
                for f in sorted(set(bc.get(which, {})) & set(cc.get(which, {}))):
                    av, cv = bc[which][f], cc[which][f]
                    pm[f"child.{which}.{f}"] = {"base": av, "cand": cv, "ratio": ratio(av, cv)}
            return pm
        m["pairs"][fam] = pair_metrics(b, c)
    for suffix in ("", "-b"):
        add(f"base-wires-1g{suffix}", W / f"base-wires-1g{suffix}", "1g", "wires_arm")
        add(f"cand-wires-1g{suffix}", W / f"cand-wires-1g{suffix}", "1g", "wires_arm")
        m["pairs"][f"wires-1g{suffix}"] = {}
        b, c = m["pins"][f"base-wires-1g{suffix}"], m["pins"][f"cand-wires-1g{suffix}"]
        for key in ("overlap_phases", "job_pipeline", "grid"):
            bd, cd = b.get(key) or {}, c.get(key) or {}
            for f in sorted(set(bd) & set(cd)):
                if f in ("grid_cpu_s", "cert_ops", "cert_bytes", "cert_cpu_s"):
                    continue
                try:
                    av, cv = float(bd[f]), float(cd[f])
                except Exception:
                    continue
                if f not in ("order_desc", "expand_rows", "rows", "tiles", "phase_jobs",
                             "phase_m11", "jobs", "ranges", "order_calls", "pool_cap",
                             "boundary_probes", "boundary_desc"):
                    m["pairs"][f"wires-1g{suffix}"][f"{key}.{f}"] = {"base": av, "cand": cv, "ratio": ratio(av, cv)}
        bu = (b.get("time") or {}).get("user_s") or 0
        bs = (b.get("time") or {}).get("sys_s") or 0
        cu = (c.get("time") or {}).get("user_s") or 0
        cs = (c.get("time") or {}).get("sys_s") or 0
        m["pairs"][f"wires-1g{suffix}"]["arm_total_cpu_s"] = {"base": round(bu + bs, 2), "cand": round(cu + cs, 2), "ratio": ratio(bu + bs, cu + cs)}
        m["pairs"][f"wires-1g{suffix}"]["arm_elapsed_s"] = {"base": (b.get("time") or {}).get("elapsed_s"), "cand": (c.get("time") or {}).get("elapsed_s"), "ratio": ratio((b.get("time") or {}).get("elapsed_s"), (c.get("time") or {}).get("elapsed_s"))}
        m["pairs"][f"wires-1g{suffix}"]["arm_maxrss_kib"] = {"base": (b.get("time") or {}).get("maxrss_kib"), "cand": (c.get("time") or {}).get("maxrss_kib"), "ratio": ratio((b.get("time") or {}).get("maxrss_kib"), (c.get("time") or {}).get("maxrss_kib"))}
    (ROOT / "metrics" / "metrics.json").write_text(json.dumps(m, indent=2, sort_keys=True))

if __name__ == "__main__":
    main()
