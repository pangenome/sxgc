#!/usr/bin/env python3
"""Sample a command's process tree while it runs, with phase markers.

Test-only instrumentation for range-native proofs.  The command is wrapped in
/usr/bin/time -v; stdout/stderr go to --log.  RANGE_NATIVE_STAGE markers in the
log delimit phases.  The sampler records process-tree CPU/RSS, process states,
active context/writer counts, and helper thread states without changing the
command's behavior.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time

CLK = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
PAGE = os.sysconf("SC_PAGE_SIZE")


def descendants(root):
    out = []
    stack = [root]
    seen = set()
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        out.append(pid)
        try:
            for task in Path(f"/proc/{pid}/task").iterdir():
                try:
                    text = (task / "children").read_text()
                except (FileNotFoundError, ProcessLookupError, PermissionError):
                    continue
                stack.extend(int(x) for x in text.split())
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
    return out


def proc_stat(pid):
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        end = text.rfind(")")
        comm = text[text.find("(") + 1:end]
        f = text[end + 2:].split()
        return {"comm": comm, "state": f[0], "utime": int(f[11]) / CLK,
                "stime": int(f[12]) / CLK, "threads": int(f[17]),
                "rss_kib": int(f[21]) * PAGE // 1024}
    except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError, ValueError):
        return None


def cmdline(pid):
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return ""


def thread_states(pid, wanted):
    counts = {}
    try:
        tasks = list(Path(f"/proc/{pid}/task").iterdir())
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return counts
    for task in tasks:
        st = proc_stat(int(task.name))
        if not st:
            continue
        name = ""
        try:
            name = (task / "comm").read_text().strip()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
        if wanted and name not in wanted:
            continue
        counts[st["state"]] = counts.get(st["state"], 0) + 1
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--time", type=Path, required=True)
    ap.add_argument("--samples", type=Path, required=True)
    ap.add_argument("--summary", type=Path, required=True)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.cmd and a.cmd[0] == "--":
        a.cmd = a.cmd[1:]
    assert a.cmd, "command required"
    a.log.parent.mkdir(parents=True, exist_ok=True)
    out = open(a.log, "wb")
    timed = ["/usr/bin/time", "-v", "-o", str(a.time), *a.cmd]
    proc = sp.Popen(timed, stdout=out, stderr=sp.STDOUT)
    start = time.monotonic()
    log_offset = 0
    phase_order = ["plan", "wires", "carries", "final_groups", "fold", "assemble_or_adopt"]
    phase = phase_order[0]
    transitions = []
    samples = []
    with open(a.samples, "w") as sink:
        while proc.poll() is None:
            now = time.monotonic()
            try:
                with open(a.log, "rb") as f:
                    f.seek(log_offset)
                    chunk = f.read()
                    log_offset = f.tell()
                for line in chunk.decode(errors="replace").splitlines():
                    m = re.match(r"RANGE_NATIVE_STAGE (\S+) wall_s=([0-9.]+) child_cpu_s=([0-9.]+).*child_read_bytes=(\d+) child_write_bytes=(\d+)", line)
                    if m:
                        transitions.append({"stage": m.group(1), "at_s": now - start,
                                            "wall_s": float(m.group(2)), "cpu_s": float(m.group(3)),
                                            "read_bytes": int(m.group(4)), "write_bytes": int(m.group(5))})
                        if m.group(1) in phase_order:
                            idx = phase_order.index(m.group(1))
                            phase = phase_order[idx + 1] if idx + 1 < len(phase_order) else "done"
            except FileNotFoundError:
                pass
            pids = descendants(proc.pid)
            procs = []
            total_cpu = 0.0
            total_rss = 0
            contexts = []
            writers = 0
            thread_state_counts = {}
            for pid in pids:
                st = proc_stat(pid)
                if not st:
                    continue
                total_cpu += st["utime"] + st["stime"]
                total_rss += st["rss_kib"]
                cmd = cmdline(pid)
                if "stream-context" in cmd:
                    contexts.append(cmd)
                if "xsa_finish" in cmd and "--from-rows" in cmd:
                    writers += 1
                procs.append({"pid": pid, "comm": st["comm"], "state": st["state"],
                              "cpu_s": round(st["utime"] + st["stime"], 6),
                              "rss_kib": st["rss_kib"], "threads": st["threads"]})
                if st["comm"] in {"xsa", "range_native"}:
                    for state, count in thread_states(pid, {"rn-expand", "rn-mux-lane", "rn-mux-control", "range_native", "xsa"}).items():
                        thread_state_counts[state] = thread_state_counts.get(state, 0) + count
            sample = {"t_s": round(now - start, 3), "phase": phase,
                      "tree_cpu_s": round(total_cpu, 6), "tree_rss_kib": total_rss,
                      "tree_processes": len(procs), "contexts": len(contexts),
                      "writers": writers, "thread_states": thread_state_counts,
                      "context_ranges": [c for c in contexts],
                      "processes": procs}
            sink.write(json.dumps(sample, separators=(",", ":")) + "\n")
            time.sleep(a.interval)
    rc = proc.wait()
    out.close()
    summary = {"returncode": rc, "wall_s": time.monotonic() - start,
               "transitions": transitions}
    a.summary.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
