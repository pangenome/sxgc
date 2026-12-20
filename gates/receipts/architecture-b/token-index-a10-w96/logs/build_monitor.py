#!/usr/bin/env python3
import json, os, re, subprocess, sys, time
from pathlib import Path

XSA = "/home/erikg/worktrees/sxgc/pi-worktree-33e25906-3228-4ac7-a68a-65f3410cfcb8-s0-0/xsa/target/release/xsa"
MANIFEST = "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json"
OUT = "/mnt/nvme1n1/erikg/xsa-w96-out/a10_mode_b.xstk"
SCRATCH = "/mnt/nvme1n1/erikg/xsa-w96-scratch"
LOGDIR = Path("/mnt/nvme1n1/erikg/xsa-w96-monitor")
STDOUT = LOGDIR / "build_stdout.log"
STDERR = LOGDIR / "build_stderr.log"
SAMPLES = LOGDIR / "samples.jsonl"
SUMMARY = LOGDIR / "build_monitor_summary.json"
LIMIT_KB = 32 * 1024 * 1024  # 32 GiB in kB

cmd = [XSA, "token-build", "--input-mode", "tier1-sidecar",
       "--tokenizer-sidecar", MANIFEST, "-o", OUT, "-T", SCRATCH, "-j", "32"]
t0 = time.time()
out_f = open(STDOUT, "w")
err_f = open(STDERR, "w")
p = subprocess.Popen(cmd, stdout=out_f, stderr=err_f)
# line monitor thread reads stderr file tail
phase = {"current_shard": 0, "last_line_ts": t0}
last_size_check = 0.0
scratch_peak = 0
last_scratch_listing = []
limit_hit = False
killed = False
max_rss_kb = max_hwm_kb = max_pss_kb = 0
max_rss_shard = {}
samples = 0

def read_status(pid):
    try:
        txt = Path(f"/proc/{pid}/status").read_text()
    except Exception:
        return None
    d = {}
    for line in txt.splitlines():
        for key in ("VmRSS", "VmHWM", "VmPeak", "VmSize", "Threads"):
            if line.startswith(key + ":"):
                d[key] = int(line.split()[1])
    return d

def read_pss(pid):
    try:
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
            if line.startswith("Pss:"):
                return int(line.split()[1])
    except Exception:
        return None
    return None

def read_cpu(pid):
    try:
        parts = Path(f"/proc/{pid}/stat").read_text().split()
        utime = int(parts[13]); stime = int(parts[14])
        return utime + stime
    except Exception:
        return None

with open(SAMPLES, "w") as sf:
    while True:
        rc = p.poll()
        st = read_status(p.pid)
        pss = read_pss(p.pid)
        cpu = read_cpu(p.pid)
        now = time.time()
        # parse stderr for shard completion lines and current phase
        try:
            txt = STDERR.read_text(errors="replace")
            for line in txt.splitlines():
                m = re.search(r"TOKEN_BUILD_SHARD shard=(\d+) source=(\w+)", line)
                if m:
                    sid = int(m.group(1))
                    phase["current_shard"] = max(phase["current_shard"], sid + 1)
                if line.startswith("TOKEN_BUILD_OPEN "):
                    phase["open_seen"] = True
                if line.startswith("TOKEN_BUILD_PLAN "):
                    phase["plan_seen"] = True
        except Exception:
            pass
        # scratch size at most every 2s
        if now - last_size_check >= 2.0:
            last_size_check = now
            total = 0
            listing = []
            try:
                for e in os.scandir(SCRATCH):
                    if e.is_file(follow_symlinks=False):
                        sz = e.stat().st_size
                        total += sz
                        listing.append([e.name, sz])
            except FileNotFoundError:
                pass
            last_scratch_listing = sorted(listing)
            if total > scratch_peak:
                scratch_peak = total
        if st:
            rss = st.get("VmRSS", 0); hwm = st.get("VmHWM", 0)
            if rss > max_rss_kb: max_rss_kb = rss
            if hwm > max_hwm_kb: max_hwm_kb = hwm
            if pss is not None and pss > max_pss_kb: max_pss_kb = pss
            sh = phase["current_shard"]
            if rss > max_rss_shard.get(sh, 0): max_rss_shard[sh] = rss
            if rss > LIMIT_KB and not limit_hit:
                limit_hit = True
                try:
                    os.kill(p.pid, 15)
                    time.sleep(0.2)
                    if p.poll() is None:
                        os.kill(p.pid, 9)
                    killed = True
                except Exception:
                    pass
        rec = {
            "t": round(now - t0, 3), "pid": p.pid, "rc": rc,
            "current_shard": phase["current_shard"],
            "rss_kb": None if not st else st.get("VmRSS"),
            "hwm_kb": None if not st else st.get("VmHWM"),
            "vmsize_kb": None if not st else st.get("VmSize"),
            "threads": None if not st else st.get("Threads"),
            "pss_kb": pss, "cpu_ticks": cpu,
            "scratch_bytes": scratch_peak,
            "out_exists": os.path.exists(OUT),
            "out_partial_exists": os.path.exists(OUT + ".partial"),
            "limit_hit": limit_hit,
        }
        sf.write(json.dumps(rec) + "\n"); sf.flush()
        samples += 1
        if rc is not None:
            break
        time.sleep(0.2)

out_f.close(); err_f.close()
wall = time.time() - t0
rc = p.wait()
# final scratch listing
total = 0; listing = []
try:
    for e in os.scandir(SCRATCH):
        if e.is_file(follow_symlinks=False):
            sz = e.stat().st_size; total += sz; listing.append([e.name, sz])
except FileNotFoundError:
    pass
summary = {
    "command": cmd,
    "start_unix": t0, "wall_sec": wall, "returncode": rc,
    "limit_kb": LIMIT_KB, "limit_hit": limit_hit, "killed": killed,
    "max_rss_kb": max_rss_kb, "max_hwm_kb": max_hwm_kb, "max_pss_kb": max_pss_kb,
    "max_rss_by_shard_kb": {str(k): v for k, v in sorted(max_rss_shard.items())},
    "samples": samples,
    "scratch_peak_bytes": scratch_peak,
    "scratch_final_bytes": total, "scratch_final_listing": sorted(listing),
    "out_bytes": os.path.getsize(OUT) if os.path.exists(OUT) else None,
    "out_partial_bytes": os.path.getsize(OUT + ".partial") if os.path.exists(OUT + ".partial") else None,
    "stdout_log": str(STDOUT), "stderr_log": str(STDERR),
    "loadavg_end": Path("/proc/loadavg").read_text().strip(),
}
SUMMARY.write_text(json.dumps(summary, indent=1) + "\n")
print(json.dumps(summary, indent=1))
