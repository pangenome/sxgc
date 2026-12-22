#!/usr/bin/env python3
"""W119 monitored product build runner (gate-only helper; no product edits).

Runs one `xsa token-build` invocation in its own process group, monitors the
whole process-group RSS/PSS, scratch directory bytes, output .partial bytes,
wall time and loadavg at fixed intervals, enforces the approved A10 caps by
killing the process group of the launched PID on a cap breach (PID-only stop),
and writes a JSON build record plus logs.

This module is imported by gates/token_space_xstk2_w119.py; it can also be run
directly for a single monitored build.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

A10_CAPS = {
    "xstk2_storage_max_bytes": 8_000_000_000,
    "scratch_order_metadata_max_bytes": 32_000_000_000,
    "peak_build_rss_max_gib": 128,
    "peak_build_rss_max_bytes": 128 * (1 << 30),
    "build_wall_max_s": 21600,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_time_v(stderr: str) -> dict:
    out = {}
    for raw in stderr.splitlines():
        line = raw.strip()
        if "Elapsed (wall clock) time" in line:
            tail = line.split("):", 1)[-1].strip()
            parts = tail.split(":")
            try:
                if len(parts) == 3:
                    out["wall_s"] = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                elif len(parts) == 2:
                    out["wall_s"] = int(parts[0]) * 60 + float(parts[1])
                else:
                    out["wall_s"] = float(tail)
            except ValueError:
                out["wall_raw"] = tail
        elif "Maximum resident set size" in line:
            m = re.search(r":\s*(\d+)", line)
            if m:
                out["max_rss_kb"] = int(m.group(1))
        elif line.startswith("User time (seconds):"):
            try:
                out["user_s"] = float(line.split(":", 1)[1])
            except ValueError:
                pass
        elif line.startswith("System time (seconds):"):
            try:
                out["sys_s"] = float(line.split(":", 1)[1])
            except ValueError:
                pass
        elif line.startswith("Percent of CPU this job got:"):
            try:
                out["cpu_pct"] = float(line.split(":", 1)[1].strip().rstrip("%"))
            except ValueError:
                pass
    return out


def parse_kv(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def build_metrics_from_stderr(stderr: str) -> dict:
    out = {"open": {}, "plan": {}, "stats": {}, "direct": {}, "journal_lines": []}
    for line in stderr.splitlines():
        if line.startswith("TOKEN_BUILD_OPEN "):
            out["open"] = parse_kv(line)
        elif line.startswith("TOKEN_BUILD_PLAN "):
            out["plan"] = parse_kv(line)
        elif line.startswith("TOKEN_BUILD_STATS "):
            out["stats"] = parse_kv(line)
        elif line.startswith("TOKEN_BUILD_DIRECT "):
            out["direct"] = parse_kv(line)
        elif line.startswith("TOKEN_BUILD_REFUSAL "):
            out["refusal"] = line
    return out


def loadavg():
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def tree_bytes(path: Path) -> int:
    total = 0
    try:
        stack = [path]
        while stack:
            p = stack.pop()
            try:
                with os.scandir(p) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(Path(e.path))
                            elif e.is_file(follow_symlinks=False):
                                total += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
            except OSError:
                pass
    except Exception:
        pass
    return total


def _scratch_under(path_str: str, root: str) -> bool:
    p = path_str[:-len(" (deleted)")] if path_str.endswith(" (deleted)") else path_str
    return p == root or p.startswith(root + "/")


def _scratch_files_index(scratch_dir: Path) -> dict:
    """Index live regular files under `scratch_dir` by (st_dev, st_ino)."""
    out = {}
    try:
        stack = [scratch_dir]
        while stack:
            p = stack.pop()
            try:
                with os.scandir(p) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(Path(e.path))
                            elif e.is_file(follow_symlinks=False):
                                st = e.stat(follow_symlinks=False)
                                out[(st.st_dev, st.st_ino)] = st.st_size
                        except OSError:
                            pass
            except OSError:
                pass
    except Exception:
        pass
    return out


def proc_group_scratch_extents(pgid: int, scratch_dir: Path) -> dict:
    """Corrected scratch accounting: the union of live scratch extents.

    Counting only the scratch directory walk misses extents that the process
    group keeps open or mapped after unlinking them (the C++ parse unlinks its
    `naming.records` occurrence extent while keeping it mapped, and retires
    other extents).  This takes the union, keyed by (st_dev, st_ino), of:
      * live files under the scratch root (directory walk, true st_size);
      * open file descriptors in the process group that still reference a
        scratch file, including `(deleted)` ones (true st_size);
      * file-backed mappings in the process group whose path is under the
        scratch root, including `(deleted)` mappings (union of the mapped
        byte spans, an exact extent for a whole-file mapping).
    For each extent the largest of those views is charged, so a live file is
    counted once and an unlinked-but-mapped extent is visible to the cap.
    """
    root = str(scratch_dir.resolve()) if scratch_dir.exists() else str(scratch_dir)
    root = root.rstrip("/")
    extents = {}
    walk = _scratch_files_index(scratch_dir) if scratch_dir.exists() else {}
    for key, size in walk.items():
        extents[key] = max(extents.get(key, 0), size)
    mapped = {}
    for pid in proc_group_pids(pgid):
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            fds = []
        for fd in fds:
            link = f"/proc/{pid}/fd/{fd}"
            try:
                target = os.readlink(link)
            except OSError:
                continue
            if not target.startswith("/") or not _scratch_under(target, root):
                continue
            try:
                st = os.stat(link)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            key = (st.st_dev, st.st_ino)
            extents[key] = max(extents.get(key, 0), st.st_size)
        try:
            with open(f"/proc/{pid}/maps", "r") as f:
                maps_txt = f.read()
        except OSError:
            maps_txt = ""
        for line in maps_txt.splitlines():
            parts = line.split(None, 5)
            if len(parts) < 6:
                continue
            rng, _perms, _off, dev_hex, ino_s, pathname = parts
            if not pathname.startswith("/") or not _scratch_under(pathname, root):
                continue
            try:
                lo_s, hi_s = rng.split("-")
                lo, hi = int(lo_s, 16), int(hi_s, 16)
                ino = int(ino_s)
                maj_s, min_s = dev_hex.split(":")
                dev = os.makedev(int(maj_s, 16), int(min_s, 16))
            except (ValueError, OSError):
                continue
            mapped.setdefault((dev, ino), []).append((lo, hi))
    for key, spans in mapped.items():
        spans.sort()
        total = 0
        cur_lo, cur_hi = spans[0]
        for lo, hi in spans[1:]:
            if lo <= cur_hi:
                cur_hi = max(cur_hi, hi)
            else:
                total += cur_hi - cur_lo
                cur_lo, cur_hi = lo, hi
        total += cur_hi - cur_lo
        extents[key] = max(extents.get(key, 0), total)
    dir_walk = sum(walk.values())
    total = sum(extents.values())
    return {
        "total_bytes": total,
        "dir_walk_bytes": dir_walk,
        "unlinked_or_mapped_extra_bytes": max(0, total - dir_walk),
        "extent_count": len(extents),
        "scratch_root": root,
    }


def reported_scratch_ledger_peaks(stderr_text: str) -> dict:
    """Authoritative C++ parse/lift reported scratch ledger peaks and tail stats."""
    out = {"scratch_peak_bytes": 0, "lines": []}
    for line in stderr_text.splitlines():
        if not (line.startswith("PFP_ID_PARSE ") or line.startswith("PFP_PARSE ")
                or line.startswith("PFP_GATHER ") or line.startswith("PFP_LIFT ")):
            continue
        kv = parse_kv(line)
        rec = {"tag": line.split()[0]}
        for k in ("scratch_peak", "scratch_final", "scratch_over", "tail_bytes",
                  "tail_budget", "tail_spill_bytes", "max_residual", "occurrences",
                  "words", "tied_keys", "tied_occurrences"):
            if k in kv:
                try:
                    rec[k] = int(kv[k])
                except ValueError:
                    rec[k] = kv[k]
        if isinstance(rec.get("scratch_peak"), int):
            out["scratch_peak_bytes"] = max(out["scratch_peak_bytes"], rec["scratch_peak"])
        out["lines"].append(rec)
    return out


def proc_group_pids(pgid: int) -> list[int]:
    pids = []
    try:
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open(f"/proc/{name}/stat", "r") as f:
                    data = f.read()
                rp = data.rfind(")")
                if rp < 0:
                    continue
                fields = data[rp + 2:].split()
                # fields[0]=state, [1]=ppid, [2]=pgrp
                if int(fields[2]) == pgid:
                    pids.append(int(name))
            except (OSError, ValueError, IndexError):
                pass
    except OSError:
        pass
    return pids


def proc_status_kb(pid: int, key: str) -> int:
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith(key):
                    parts = line.split()
                    if len(parts) >= 2:
                        return int(parts[1])
    except (OSError, ValueError):
        pass
    return 0


def proc_pss_kb(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        return int(parts[1])
    except (OSError, ValueError):
        pass
    return 0


def proc_cpu_ticks(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/stat") as f:
            data = f.read()
        rp = data.rfind(")")
        if rp < 0:
            return 0
        fields = data[rp + 2:].split()
        # utime field 14, stime 15 (1-based); after state..: index 11,12
        return int(fields[11]) + int(fields[12])
    except (OSError, ValueError, IndexError):
        return 0


def run_build(
    cmd: list[str],
    *,
    out_path: Path,
    scratch_dir: Path,
    logs_dir: Path,
    tag: str,
    caps: dict | None = None,
    poll_s: float = 2.0,
    timeout_margin_s: float = 60.0,
) -> dict:
    caps = dict(A10_CAPS if caps is None else caps)
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdout_log = logs_dir / f"{tag}.stdout.log"
    stderr_log = logs_dir / f"{tag}.stderr.log"
    full = ["/usr/bin/time", "-v"] + [str(x) for x in cmd]
    t0 = time.time()
    load_start = loadavg()
    df_start = subprocess.run(["df", "-B1", "/tmp", "/mnt/nvme2n1"], capture_output=True, text=True).stdout
    with open(stdout_log, "w") as fo, open(stderr_log, "w") as fe:
        proc = subprocess.Popen(full, stdout=fo, stderr=fe, start_new_session=True)
        pgid = proc.pid
        stop_evt = threading.Event()
        breach = {"breached": False, "reason": None, "at_s": None, "killed_pids": []}
        samples = []
        peaks = {
            "tree_rss_kb": 0,
            "tree_pss_kb": 0,
            "max_proc_rss_kb": 0,
            "scratch_bytes": 0,
            "scratch_dir_walk_bytes": 0,
            "scratch_unlinked_or_mapped_bytes": 0,
            "out_partial_bytes": 0,
            "max_concurrent_procs": 0,
            "main_rss_kb": 0,
            "main_pss_kb": 0,
        }
        partial_path = Path(str(out_path) + ".partial")

        def monitor():
            nonlocal peaks
            while not stop_evt.is_set():
                t = time.time() - t0
                pids = proc_group_pids(pgid)
                rss = 0
                pss = 0
                max_rss = 0
                for pid in pids:
                    r = proc_status_kb(pid, "VmRSS:")
                    p = proc_pss_kb(pid)
                    rss += r
                    pss += p
                    if r > max_rss:
                        max_rss = r
                main_rss = proc_status_kb(proc.pid, "VmRSS:")
                main_pss = proc_pss_kb(proc.pid)
                ext = proc_group_scratch_extents(pgid, scratch_dir) if scratch_dir.exists() else {
                    "total_bytes": 0, "dir_walk_bytes": 0, "unlinked_or_mapped_extra_bytes": 0, "extent_count": 0}
                scratch_b = ext["total_bytes"]
                partial_b = partial_path.stat().st_size if partial_path.exists() else 0
                out_b = out_path.stat().st_size if out_path.exists() else 0
                peaks["tree_rss_kb"] = max(peaks["tree_rss_kb"], rss)
                peaks["tree_pss_kb"] = max(peaks["tree_pss_kb"], pss)
                peaks["max_proc_rss_kb"] = max(peaks["max_proc_rss_kb"], max_rss)
                peaks["main_rss_kb"] = max(peaks["main_rss_kb"], main_rss)
                peaks["main_pss_kb"] = max(peaks["main_pss_kb"], main_pss)
                peaks["scratch_bytes"] = max(peaks["scratch_bytes"], scratch_b)
                peaks["scratch_dir_walk_bytes"] = max(peaks["scratch_dir_walk_bytes"], ext["dir_walk_bytes"])
                peaks["scratch_unlinked_or_mapped_bytes"] = max(
                    peaks["scratch_unlinked_or_mapped_bytes"], ext["unlinked_or_mapped_extra_bytes"])
                peaks["out_partial_bytes"] = max(peaks["out_partial_bytes"], partial_b)
                peaks["max_concurrent_procs"] = max(peaks["max_concurrent_procs"], len(pids))
                samples.append({
                    "t_s": round(t, 2),
                    "loadavg": loadavg(),
                    "procs": len(pids),
                    "tree_rss_kb": rss,
                    "tree_pss_kb": pss,
                    "max_proc_rss_kb": max_rss,
                    "main_rss_kb": main_rss,
                    "main_pss_kb": main_pss,
                    "scratch_bytes": scratch_b,
                    "scratch_dir_walk_bytes": ext["dir_walk_bytes"],
                    "scratch_unlinked_or_mapped_bytes": ext["unlinked_or_mapped_extra_bytes"],
                    "scratch_extent_count": ext["extent_count"],
                    "out_partial_bytes": partial_b,
                    "out_bytes": out_b,
                })
                # cap enforcement (kill process group of launched PID)
                reason = None
                if rss * 1024 > caps["peak_build_rss_max_bytes"]:
                    reason = f"peak_build_rss {rss * 1024} B > cap {caps['peak_build_rss_max_bytes']}"
                elif scratch_b > caps["scratch_order_metadata_max_bytes"]:
                    reason = f"scratch {scratch_b} B > cap {caps['scratch_order_metadata_max_bytes']}"
                elif partial_b > caps["xstk2_storage_max_bytes"] or out_b > caps["xstk2_storage_max_bytes"]:
                    reason = f"output {max(partial_b, out_b)} B > cap {caps['xstk2_storage_max_bytes']}"
                elif t > caps["build_wall_max_s"]:
                    reason = f"build wall {t:.1f}s > cap {caps['build_wall_max_s']}s"
                if reason:
                    breach["breached"] = True
                    breach["reason"] = reason
                    breach["at_s"] = round(t, 2)
                    try:
                        os.killpg(pgid, signal.SIGKILL)
                        breach["killed_pids"] = proc_group_pids(pgid)
                    except ProcessLookupError:
                        pass
                    except OSError as e:
                        breach["kill_error"] = str(e)
                    stop_evt.set()
                    break
                stop_evt.wait(poll_s)

        th = threading.Thread(target=monitor, daemon=True)
        th.start()
        try:
            rc = proc.wait(timeout=caps["build_wall_max_s"] + timeout_margin_s)
        except subprocess.TimeoutExpired:
            breach["breached"] = True
            breach["reason"] = "outer timeout"
            breach["at_s"] = round(time.time() - t0, 2)
            try:
                os.killpg(pgid, signal.SIGKILL)
                breach["killed_pids"] = proc_group_pids(pgid)
            except OSError:
                pass
            rc = proc.wait()
        finally:
            stop_evt.set()
            th.join(timeout=5)
    wall_s = time.time() - t0
    stderr_text = stderr_log.read_text(errors="replace")
    stdout_text = stdout_log.read_text(errors="replace")
    time_v = parse_time_v(stderr_text)
    journal = build_metrics_from_stderr(stderr_text)
    out_bytes = out_path.stat().st_size if out_path.exists() else 0
    out_sha = sha256_file(out_path) if out_path.exists() and out_path.is_file() else None
    scratch_final = tree_bytes(scratch_dir) if scratch_dir.exists() else 0
    df_end = subprocess.run(["df", "-B1", "/tmp", "/mnt/nvme2n1"], capture_output=True, text=True).stdout
    ledger = reported_scratch_ledger_peaks(stderr_text)
    caps_eval = {
        "xstk2_storage_limit_bytes": caps["xstk2_storage_max_bytes"],
        "xstk2_storage_bytes": out_bytes,
        "xstk2_storage_ok": out_bytes <= caps["xstk2_storage_max_bytes"],
        "scratch_limit_bytes": caps["scratch_order_metadata_max_bytes"],
        "scratch_accounting": "corrected_union_of_dir_walk_open_fds_and_mapped_extents",
        "scratch_peak_bytes": peaks["scratch_bytes"],
        "scratch_dir_walk_peak_bytes": peaks["scratch_dir_walk_bytes"],
        "scratch_unlinked_or_mapped_peak_bytes": peaks["scratch_unlinked_or_mapped_bytes"],
        "scratch_reported_ledger_peak_bytes": ledger["scratch_peak_bytes"],
        "scratch_final_bytes": scratch_final,
        "scratch_ok": max(peaks["scratch_bytes"], scratch_final) <= caps["scratch_order_metadata_max_bytes"],
        "peak_build_rss_limit_bytes": caps["peak_build_rss_max_bytes"],
        "peak_build_tree_rss_bytes": peaks["tree_rss_kb"] * 1024,
        "peak_build_tree_pss_bytes": peaks["tree_pss_kb"] * 1024,
        "peak_build_max_proc_rss_bytes": peaks["max_proc_rss_kb"] * 1024,
        "peak_build_rss_ok": peaks["tree_rss_kb"] * 1024 <= caps["peak_build_rss_max_bytes"],
        "build_wall_limit_s": caps["build_wall_max_s"],
        "build_wall_s": round(wall_s, 3),
        "build_wall_ok": wall_s <= caps["build_wall_max_s"],
    }
    caps_ok = all([caps_eval["xstk2_storage_ok"], caps_eval["scratch_ok"],
                   caps_eval["peak_build_rss_ok"], caps_eval["build_wall_ok"], not breach["breached"]])
    record = {
        "tag": tag,
        "command": [str(x) for x in cmd],
        "full_command": full,
        "rc": rc,
        "wall_s": round(wall_s, 3),
        "time_v": time_v,
        "journal": journal,
        "out_path": str(out_path),
        "out_bytes": out_bytes,
        "out_sha256": out_sha,
        "scratch_dir": str(scratch_dir),
        "scratch_peak_bytes": peaks["scratch_bytes"],
        "scratch_dir_walk_peak_bytes": peaks["scratch_dir_walk_bytes"],
        "scratch_unlinked_or_mapped_peak_bytes": peaks["scratch_unlinked_or_mapped_bytes"],
        "scratch_reported_ledger_peak_bytes": ledger["scratch_peak_bytes"],
        "scratch_reported_ledger": ledger,
        "scratch_final_bytes": scratch_final,
        "monitor_peaks": peaks,
        "monitor_samples_count": len(samples),
        "monitor_sample_interval_s": poll_s,
        "monitor_samples": samples,
        "cap_breach": breach,
        "caps_eval": caps_eval,
        "caps_ok": caps_ok,
        "loadavg_start": load_start,
        "loadavg_end": loadavg(),
        "df_start": df_start,
        "df_end": df_end,
        "stdout_log": str(stdout_log),
        "stderr_log": str(stderr_log),
        "stdout_tail": stdout_text[-2000:],
        "stderr_tail": stderr_text[-4000:],
        "nproc": os.cpu_count(),
    }
    return record


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--scratch", required=True, type=Path)
    ap.add_argument("--logs-dir", required=True, type=Path)
    ap.add_argument("--record-json", required=True, type=Path)
    ap.add_argument("--tag", default="build")
    ap.add_argument("--poll-s", type=float, default=2.0)
    ap.add_argument("build_args", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    build_args = a.build_args[1:] if a.build_args[:1] == ["--"] else a.build_args
    cmd = [a.xsa, "token-build"] + build_args
    rec = run_build(cmd, out_path=a.out, scratch_dir=a.scratch, logs_dir=a.logs_dir,
                    tag=a.tag, poll_s=a.poll_s)
    a.record_json.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: rec[k] for k in ("tag", "rc", "wall_s", "out_bytes", "out_sha256",
                                         "scratch_peak_bytes", "caps_ok", "cap_breach")}, indent=1))
    return 0 if rec["rc"] == 0 and rec["caps_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
