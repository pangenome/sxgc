#!/usr/bin/env python3
"""Run one W49 measurement arm with host/load/RSS/PSS sampling.

Records GNU time, command/env, UTC/load/free snapshots, a smaps_rollup sampler
for the helper process tree (RSS/PSS/anon/file/threads), and copies the stage
logs + journal/plan summaries into the receipt arm directory.  The heavy work
tree stays under the caller-supplied scratch path.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess as sp
import threading
import time
from pathlib import Path

BASE_ENV = {
    "ONE_EXPANSION_PROTOTYPE": "1",
    "PFP_COMPRESSED_CHI_CHUNKS": "1",
    "PFP_PARALLEL_ROUTE_REFINE": "1",
    "PFP_ROUTE_LOOKAHEAD": "128",
    "PFP_PAGED_ROUTE_DIRECTORY": "1",
    "PFP_WIDE_LANE_ACCOUNTING": "1",
}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_int(path, key):
    try:
        for line in Path(path).read_text().splitlines():
            if line.startswith(key + ":"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


def find_helper(work):
    needle = str(work).encode()
    for ent in Path("/proc").iterdir():
        if not ent.name.isdigit():
            continue
        try:
            comm = (ent / "comm").read_text().strip()
            if comm != "range_fragment":
                continue
            cmd = (ent / "cmdline").read_bytes()
            if needle in cmd:
                return int(ent.name)
        except OSError:
            continue
    return None


def sample_loop(work, out, stop, interval, xsa_pid_box):
    header = ("utc\tload\tfree_nvme1n1\tfree_nvme2n1\thelper_pid\tthreads\t"
              "vmrss_kib\tvmhwm_kib\tpss_kib\tpss_anon_kib\tpss_file_kib\t"
              "children\tsum_children_rss_kib\n")
    with open(out, "w") as f:
        f.write(header)
        while not stop.is_set():
            ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            load = " ".join(Path("/proc/loadavg").read_text().split()[:3])
            f1 = shutil.disk_usage("/mnt/nvme1n1").free
            f2 = shutil.disk_usage("/mnt/nvme2n1").free
            hp = find_helper(work)
            if hp:
                base = Path("/proc") / str(hp)
                roll = base / "smaps_rollup"
                rows = [
                    ts, load, f1, f2, hp,
                    read_int(base / "status", "Threads"),
                    read_int(base / "status", "VmRSS"),
                    read_int(base / "status", "VmHWM"),
                    read_int(roll, "Pss"),
                    read_int(roll, "Pss_Anon"),
                    read_int(roll, "Pss_File"),
                ]
                cn = csum = 0
                try:
                    for child in os.listdir("/proc"):
                        if not child.isdigit():
                            continue
                        try:
                            stat = (Path("/proc") / child / "stat").read_text()
                            fields = stat.rsplit(")", 1)[1].split()
                            if int(fields[1]) == hp:
                                cn += 1
                                csum += read_int(Path("/proc") / child / "status", "VmRSS")
                        except (OSError, IndexError, ValueError):
                            continue
                except OSError:
                    pass
                rows += [cn, csum]
                f.write("\t".join(str(x) for x in rows) + "\n")
            f.flush()
            stop.wait(interval)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", type=Path, required=True)
    ap.add_argument("--arm", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--columns", required=True)
    ap.add_argument("--groups", type=int, required=True)
    ap.add_argument("--workers", type=int, required=True)
    ap.add_argument("--lanes", type=int, required=True)
    ap.add_argument("--target", type=int, required=True)
    ap.add_argument("--grant", default="1073741824")
    ap.add_argument("--cap", default="1073741824")
    ap.add_argument("--sha", required=True)
    ap.add_argument("--size", type=int, required=True)
    ap.add_argument("--cpus", default="0-255")
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--timeout", type=int, default=7200)
    ap.add_argument("--label", default=None)
    a = ap.parse_args()

    arm = a.arm
    if arm.exists():
        shutil.rmtree(arm)
    arm.mkdir(parents=True)
    if a.work.exists():
        shutil.rmtree(a.work)
    a.work.mkdir(parents=True)
    out_index = a.work / "range-fragment" / "index"
    cmd = ["taskset", "-c", a.cpus, "/usr/bin/time", "-v", "-o", str(arm / "time.txt"),
           str(a.xsa), "build", "--pfp", a.raw, "--docs-map", a.map,
           "--range-native-internal", a.columns, "--range-native-work", str(a.work),
           "--range-native-fragments", "--range-native-groups", str(a.groups),
           "--range-native-workers", str(a.workers),
           "--range-native-expand-lanes", str(a.lanes),
           "--range-native-target", str(a.target),
           "--range-native-grant", str(a.grant), "--range-native-cap", str(a.cap),
           "--expected-sha", a.sha, "--expected-size", str(a.size),
           "-o", str(out_index)]
    (arm / "command.sh").write_text(
        "env " + " ".join(f"{k}={v}" for k, v in BASE_ENV.items()) + "\n" + " ".join(map(str, cmd)) + "\n")
    (arm / "load-before.txt").write_text(Path("/proc/loadavg").read_text())
    (arm / "utc-before.txt").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    env = dict(os.environ, **BASE_ENV)
    for key in ("ONE_EXPANSION_FUSED_OVERSIZE", "ONE_EXPANSION_FUSED_MULTIRANGE",
                "PFP_ROUTE_POOL", "PFP_ROUTE_CONSTRUCTION_FRONTIER",
                "PFP_ROUTE_CONSTRUCTION_PAGES", "PFP_ROUTE_CONSTRUCTION_CREDIT",
                "PFP_ROUTE_CONSTRUCTION_WORK_CREDIT"):
        env.pop(key, None)
    stop = threading.Event()
    pid_box = {}
    sampler = threading.Thread(target=sample_loop, args=(a.work, arm / "samples.tsv", stop, a.interval, pid_box), daemon=True)
    sampler.start()
    t0 = time.monotonic()
    p = sp.run(cmd, capture_output=True, text=True, env=env, timeout=a.timeout)
    wall = time.monotonic() - t0
    stop.set()
    sampler.join(timeout=30)
    (arm / "utc-after.txt").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    (arm / "load-after.txt").write_text(Path("/proc/loadavg").read_text())
    (arm / "stdout.log").write_text(p.stdout)
    (arm / "stderr.log").write_text(p.stderr)
    (arm / "rc.txt").write_text(str(p.returncode) + "\n")
    base = a.work / "range-fragment"
    for name in ("logs/stages.stderr", "logs/stages.stdout", "logs/assemble.stderr",
                 "logs/assemble.stdout", "logs/fold.stderr", "logs/fold.stdout",
                 "journal.json", "range-plan.txt", "groups.ndjson"):
        src = base / name
        if src.is_file():
            dst = arm / ("stages.stderr" if name == "logs/stages.stderr" else Path(name).name)
            shutil.copyfile(src, dst)
    sha_actual = sha(out_index) if out_index.is_file() else None
    size_actual = out_index.stat().st_size if out_index.is_file() else None
    (arm / "index.sha256").write_text(f"{sha_actual}  {out_index}\n" if sha_actual else "")
    (arm / "size.txt").write_text(f"{size_actual}\n" if size_actual else "")
    time_txt = (arm / "time.txt").read_text(errors="replace") if (arm / "time.txt").is_file() else ""
    def tfield(prefix):
        for line in time_txt.splitlines():
            if prefix in line:
                return line.split(":", 1)[1].strip()
        return ""
    rec = {
        "label": a.label or arm.name,
        "xsa": str(a.xsa),
        "xsa_sha256": sha(a.xsa),
        "groups": a.groups, "workers": a.workers, "lanes": a.lanes,
        "target": a.target, "grant": a.grant, "cap": a.cap,
        "rc": p.returncode, "wall_s": round(wall, 3),
        "pin_ok": sha_actual == a.sha and size_actual == a.size,
        "index_sha256": sha_actual, "index_size": size_actual,
        "gnu_elapsed": tfield("Elapsed (wall clock)"),
        "gnu_user_s": tfield("User time"),
        "gnu_sys_s": tfield("System time"),
        "gnu_maxrss_kib": tfield("Maximum resident set size"),
        "gnu_percent_cpu": tfield("Percent of CPU"),
        "load_before": (arm / "load-before.txt").read_text().strip(),
        "load_after": (arm / "load-after.txt").read_text().strip(),
    }
    # smaps sampler peaks
    samples = arm / "samples.tsv"
    if samples.is_file():
        rows = [line.split("\t") for line in samples.read_text().splitlines()[1:] if line.strip()]
        def mx(col):
            return max((int(r[col]) for r in rows if len(r) > col and r[col].isdigit()), default=0)
        rec["pss_peak_kib"] = mx(8)
        rec["pss_anon_peak_kib"] = mx(9)
        rec["pss_file_peak_kib"] = mx(10)
        rec["vmrss_peak_kib"] = mx(6)
        rec["vmhwm_peak_kib"] = mx(7)
        rec["threads_peak"] = mx(5)
        rec["samples"] = len(rows)
    (arm / "summary.json").write_text(json.dumps(rec, indent=2) + "\n")
    print(json.dumps(rec, indent=2))
    if p.returncode != 0 or not rec["pin_ok"]:
        print(p.stderr[-4000:])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
