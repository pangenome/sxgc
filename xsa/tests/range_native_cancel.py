#!/usr/bin/env python3
"""Cancellation proof for private range-native: killing the mux producer must
terminate xsa and reap every context/writer descendant.

Usage: range_native_cancel.py XSA [--raw RAW --map MAP --columns DIR]
"""
import argparse
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import tempfile
import time


def descendants(root):
    out, stack, seen = [], [root], set()
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        out.append(pid)
        try:
            for task in Path(f"/proc/{pid}/task").iterdir():
                try:
                    kids = (task / "children").read_text().split()
                except (FileNotFoundError, ProcessLookupError, PermissionError):
                    continue
                stack.extend(int(x) for x in kids)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
    return out


def cmdline(pid):
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--raw", type=Path,
                    default=Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw"))
    ap.add_argument("--map", dest="docs_map", type=Path,
                    default=Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map"))
    ap.add_argument("--columns", type=Path, default=Path("/tmp/range-summary-100m/columns"))
    ap.add_argument("--timeout", type=int, default=90)
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    tmp = Path(tempfile.mkdtemp(prefix="xsa-range-native-cancel-"))
    work = tmp / "work"
    stdout = open(tmp / "stdout", "wb")
    stderr = open(tmp / "stderr", "wb")
    cmd = [xsa, "build", "--pfp", a.raw, "--docs-map", a.docs_map,
           "--range-native-internal", a.columns, "--range-native-work", work,
           "--range-native-groups", "4", "--range-native-workers", "8",
           "--range-native-grant", "1G", "--range-native-cap", "1G",
           "--range-native-stage-concurrency", "2", "--range-native-expand-lanes", "16",
           "--expected-sha", "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
           "--expected-size", "91598584"]
    p = sp.Popen([str(x) for x in cmd], stdout=stdout, stderr=stderr)
    helper = None
    contexts = []
    writers = []
    deadline = time.monotonic() + a.timeout
    try:
        while time.monotonic() < deadline:
            if p.poll() is not None:
                raise AssertionError(f"xsa exited before producer kill: {p.returncode}")
            pids = descendants(p.pid)
            helpers = [pid for pid in pids if "range_native exec-mux" in cmdline(pid)]
            contexts = [pid for pid in pids if "stream-context" in cmdline(pid)]
            writers = [pid for pid in pids if "xsa_finish" in cmdline(pid) and "--from-rows" in cmdline(pid)]
            if helpers and contexts and writers:
                helper = helpers[0]
                break
            time.sleep(0.05)
        assert helper, "timed out waiting for helper and active group processes"
        victims = set(descendants(p.pid))
        os.kill(helper, signal.SIGKILL)
        try:
            rc = p.wait(timeout=20)
        except sp.TimeoutExpired:
            raise AssertionError("xsa did not exit after its mux producer was killed")
        deadline = time.monotonic() + 5
        survivors = []
        while time.monotonic() < deadline:
            survivors = [pid for pid in victims if Path(f"/proc/{pid}").exists()]
            if not survivors:
                break
            time.sleep(0.05)
        assert not survivors, f"context/writer/helper processes survived cancellation: {survivors}"
        assert rc != 0, rc
        (tmp / "result.json").write_text(
            '{"result":"pass","killed_helper":%d,"contexts_seen":%d,"writers_seen":%d,"xsa_rc":%d}\n'
            % (helper, len(contexts), len(writers), rc))
        print((tmp / "result.json").read_text(), end="")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        # Never leave test processes behind.
        for pid in descendants(p.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
