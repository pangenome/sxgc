#!/usr/bin/env python3
"""W9 100 GB XSTK2 S3-LAYERFLAT build gate (operator-authorized 2026-12-28).

Runs the current production `xsa token-build` on the canonical 100 GB Pile
prefix under an explicit 512 GiB cgroup v2 memory.max / no-swap scope plus
RLIMIT backstops, with no fixed product caps.  Records sparse-aware scratch
(logical st_size and allocated st_blocks*512), tree/xsa RSS, cgroup memory
telemetry, wall time and exact W130/W131 logical/member digest pins.
No 1 TB run is implied.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import token_space_xstk2_100gb_gate_w130 as w130  # noqa: E402

XSA = ROOT / "xsa/target/release/xsa"
RAW = Path("/mnt/nvme2n1/erikg/pile-head100.txt")
MAP = Path("/mnt/nvme2n1/erikg/pilemap100")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
GATE_ROOT_DEFAULT = Path("/mnt/nvme2n1/erikg/xstk2-100gb-w9-layerflat")
RAW_BYTES = 100_000_000_000
RAW_SHA = "de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd"
W130_LOGICAL = "12928f050edffa9493339f4c05999333ce1d6993e829f2eb908496b4dac73802"
W130_TOKEN_STREAM = "41f9c78da019df5db27cf9d1944f14c19b66db0abb07fda9dba01074237f54d6"
W130_TOKEN_COUNTS = "e37036f266e4b460fc8f33931a1c15065955b2354af228e7ffd11cdae1aae55b"
W131_OUT_BYTES = 62_178_216_096
EXPECTED_DOCS = 16_119_767
EXPECTED_TOKENS = 24_495_312_919
EXPECTED_SYMBOLS = 24_511_432_687
SMOKE_PATTERN = "220 3113 22627\n"
CGROUP_MEMORY_MAX = 549_755_813_888
CGROUP_MEMORY_HIGH = 515_396_075_520
RLIMIT_AS = 4_398_046_511_104
RLIMIT_DATA = 549_755_813_888


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(8 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
    tmp.replace(p)


def loadavg() -> list[float]:
    return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]


def proc_tree(root_pid: int) -> list[int]:
    children: dict[int, list[int]] = {}
    for ent in os.listdir("/proc"):
        if not ent.isdigit():
            continue
        pid = int(ent)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except Exception:
            continue
        children.setdefault(ppid, []).append(pid)
    out = []
    stack = [root_pid]
    while stack:
        p = stack.pop()
        out.append(p)
        stack.extend(children.get(p, []))
    return out


def rss_kb(pid: int) -> int:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except Exception:
        pass
    return 0


def cmdline(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except Exception:
        return ""


def scratch_sizes(root: Path) -> tuple[int, int, int]:
    logical = 0
    alloc = 0
    files = 0
    if not root.exists():
        return 0, 0, 0
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.is_file(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            logical += st.st_size
                            alloc += st.st_blocks * 512
                            files += 1
                    except FileNotFoundError:
                        continue
        except FileNotFoundError:
            continue
    return logical, alloc, files


def read_cgroup(pid: int) -> dict:
    out = {}
    try:
        cg = None
        for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                cg = line.split("::", 1)[1]
        out["path"] = cg
        if cg:
            base = Path("/sys/fs/cgroup") / cg.lstrip("/")
            for name in ("memory.current", "memory.peak", "memory.max", "memory.high", "memory.swap.max"):
                p = base / name
                if p.exists():
                    out[name] = p.read_text().strip()
            p = base / "memory.events"
            if p.exists():
                out["memory.events"] = p.read_text().strip().replace("\n", ";")
            p = base / "memory.pressure"
            if p.exists():
                out["memory.pressure"] = p.read_text().strip().replace("\n", ";")
            p = base / "memory.stat"
            if p.exists():
                selected = {}
                for ln in p.read_text().splitlines():
                    k, _, v = ln.partition(" ")
                    if k in {"anon", "file", "workingset_refault_file", "workingset_refault_anon",
                             "pgmajfault", "pgfault"}:
                        selected[k] = v
                out["memory.stat_selected"] = selected
    except Exception as e:
        out["error"] = str(e)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate-root", type=Path, default=GATE_ROOT_DEFAULT)
    ap.add_argument("--skip-raw-hash", action="store_true")
    ap.add_argument("--preflight-only", action="store_true")
    args = ap.parse_args()
    root = args.gate_root
    root.mkdir(parents=True, exist_ok=True)
    (root / "out").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    out = root / "out/pile-head100.xstk2"
    scratch = root / "scratch-build"
    if out.exists() or Path(str(out) + ".partial").exists():
        raise SystemExit(f"refusing existing output {out}")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"refusing non-empty scratch {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    state = {
        "schema": "sxgc-w9-100gb-layerflat-state-v1",
        "gate_root": str(root),
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "phase": "preflight",
        "status": "running",
        "policy": "operator-resource-policy-v1 (no fixed caps; 512GiB cgroup attempt control)",
    }
    write_json(root / "state.json", state)
    try:
        st = w130.statvfs_rec(root)
        if st.get("avail_bytes", 0) < 650_000_000_000:
            raise RuntimeError(f"insufficient free space: {st}")
        if RAW.stat().st_size != RAW_BYTES:
            raise RuntimeError(f"raw size mismatch: {RAW.stat().st_size} != {RAW_BYTES}")
        raw_sha = None if args.skip_raw_hash else sha256_file(RAW)
        if raw_sha is not None and raw_sha != RAW_SHA:
            raise RuntimeError(f"raw sha mismatch: {raw_sha}")
        pre = {
            "binary": str(XSA), "binary_sha256": sha256_file(XSA),
            "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
            "raw": str(RAW), "raw_bytes": RAW.stat().st_size, "raw_sha256": raw_sha,
            "docs_map": str(MAP),
            "map_files": {n: {"bytes": (MAP / n).stat().st_size, "sha256": sha256_file(MAP / n)} for n in ("seps.bin", "meta.bin", "MANIFEST.json")},
            "tokenizer": str(TOKENIZER), "tokenizer_sha256": sha256_file(TOKENIZER),
            "tokenizer_config": str(TOKENIZER_CONFIG), "tokenizer_config_sha256": sha256_file(TOKENIZER_CONFIG),
            "expected": {
                "logical_index_sha256": W130_LOGICAL,
                "token_id_stream_sha256": W130_TOKEN_STREAM,
                "token_counts_sha256": W130_TOKEN_COUNTS,
                "tokens": EXPECTED_TOKENS, "symbols": EXPECTED_SYMBOLS, "docs": EXPECTED_DOCS,
            },
            "attempt_controls": {
                "systemd_scope": "dedicated --user --scope",
                "memory.max": CGROUP_MEMORY_MAX, "memory.high": CGROUP_MEMORY_HIGH,
                "memory.swap.max": 0, "RLIMIT_AS": RLIMIT_AS, "RLIMIT_DATA": RLIMIT_DATA,
                "fixed_output_cap_bytes": None, "fixed_scratch_cap_bytes": None,
                "fixed_wall_cap_s": None,
            },
            "statvfs": st, "loadavg": loadavg(),
        }
        write_json(root / "preflight.json", pre)
        if args.preflight_only:
            state.update(phase="preflight_only", status="ok")
            write_json(root / "state.json", state)
            print(json.dumps(pre, indent=1, sort_keys=True))
            return 0

        time_v_path = root / "logs/time_v.txt"
        stdout_path = root / "logs/build.stdout.log"
        stderr_path = root / "logs/build.stderr.log"
        unit = f"xstk2-100gb-w9-{os.getpid()}-{int(time.time())}"
        cmd = [
            "systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit", unit,
            "-p", f"MemoryMax={CGROUP_MEMORY_MAX}",
            "-p", f"MemoryHigh={CGROUP_MEMORY_HIGH}",
            "-p", "MemorySwapMax=0", "--",
            "prlimit", f"--as={RLIMIT_AS}", f"--data={RLIMIT_DATA}", "--",
            "/usr/bin/time", "-v", "-o", str(time_v_path),
            str(XSA), "token-build", "--input-mode", "builtin-tokenizer",
            "--tokenizer", str(TOKENIZER), "--tokenizer-config", str(TOKENIZER_CONFIG),
            "--corpus", str(RAW), "--docs-map", str(MAP),
            "-o", str(out), "-T", str(scratch), "-j", "16", "--exec-range-ranks", "0",
        ]
        write_json(root / "command.json", {"cmd": cmd, "unit": unit})
        t0 = time.monotonic()
        with open(stdout_path, "w") as fo, open(stderr_path, "w") as fe:
            proc = subprocess.Popen(cmd, stdout=fo, stderr=fe, start_new_session=True)
        state.update(phase="build", unit=unit, launcher_pid=proc.pid)
        write_json(root / "state.json", state)
        peaks = {
            "tree_rss_kb": 0, "max_proc_rss_kb": 0, "xsa_rss_kb": 0,
            "scratch_logical_bytes": 0, "scratch_allocated_bytes": 0,
            "scratch_files": 0, "out_partial_bytes": 0, "out_bytes_during": 0,
        }
        cgroup_info = {}
        last_report = 0.0
        start_load = loadavg()
        while True:
            rc = proc.poll()
            elapsed = time.monotonic() - t0
            tree = proc_tree(proc.pid)
            tree_kb = 0
            max_kb = 0
            xsa_pid = None
            xsa_kb = 0
            for pid in tree:
                kb = rss_kb(pid)
                tree_kb += kb
                max_kb = max(max_kb, kb)
                cl = cmdline(pid)
                if " token-build " in cl and "/xsa" in cl:
                    if xsa_pid is None or kb > xsa_kb:
                        xsa_pid = pid
                        xsa_kb = kb
            if xsa_pid is not None:
                cg = read_cgroup(xsa_pid)
                if cg:
                    cgroup_info = cg
                    try:
                        cgdir = Path("/sys/fs/cgroup") / str(cg.get("path", "")).lstrip("/")
                        p = cgdir / "memory.oom.group"
                        if p.exists() and p.read_text().strip() != "1":
                            p.write_text("1\n")
                    except Exception:
                        pass
            logical, alloc, nfiles = scratch_sizes(scratch)
            partial = Path(str(out) + ".partial")
            pb = partial.stat().st_size if partial.exists() else 0
            ob = out.stat().st_size if out.exists() else 0
            peaks["tree_rss_kb"] = max(peaks["tree_rss_kb"], tree_kb)
            peaks["max_proc_rss_kb"] = max(peaks["max_proc_rss_kb"], max_kb)
            peaks["xsa_rss_kb"] = max(peaks["xsa_rss_kb"], xsa_kb)
            peaks["scratch_logical_bytes"] = max(peaks["scratch_logical_bytes"], logical)
            peaks["scratch_allocated_bytes"] = max(peaks["scratch_allocated_bytes"], alloc)
            peaks["scratch_files"] = max(peaks["scratch_files"], nfiles)
            peaks["out_partial_bytes"] = max(peaks["out_partial_bytes"], pb)
            peaks["out_bytes_during"] = max(peaks["out_bytes_during"], ob)
            if elapsed - last_report >= 60 or rc is not None:
                last_report = elapsed
                rec = {
                    "t_s": round(elapsed, 1), "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "tree_rss_kb": tree_kb, "max_proc_rss_kb": max_kb, "xsa_rss_kb": xsa_kb,
                    "scratch_logical_bytes": logical, "scratch_allocated_bytes": alloc,
                    "scratch_files": nfiles, "loadavg": loadavg(), "peaks": dict(peaks),
                    "cgroup": {k: v for k, v in cgroup_info.items() if k in ("path", "memory.current", "memory.peak", "memory.max", "memory.events")},
                }
                with open(root / "monitor.jsonl", "a") as mf:
                    mf.write(json.dumps(rec, sort_keys=True) + "\n")
                print(f"[{rec['utc']}] t={rec['t_s']}s tree_rss={tree_kb}kB scratch_alloc={alloc} logical={logical} files={nfiles} load={rec['loadavg'][0]:.1f}", flush=True)
            if rc is not None:
                break
            time.sleep(5)
        wall = time.monotonic() - t0
        end_load = loadavg()
        # final cgroup snapshot while scope still exists if possible
        events_after = cgroup_info
        build = {
            "rc": proc.returncode, "wall_s": wall, "loadavg_start": start_load, "loadavg_end": end_load,
            "peaks": peaks, "cgroup_final": events_after,
            "stdout_log": str(stdout_path), "stderr_log": str(stderr_path), "time_v": str(time_v_path),
        }
        write_json(root / "build_record.json", build)
        if proc.returncode != 0:
            state.update(phase="build_failed", status="failed", rc=proc.returncode, wall_s=wall)
            write_json(root / "state.json", state)
            raise RuntimeError(f"build failed rc={proc.returncode} wall={wall:.1f}s; see {stderr_path}")
        if not out.exists():
            raise RuntimeError(f"build rc0 but output missing {out}")
        state.update(phase="postbuild", status="running", build_wall_s=wall,
                     out_bytes=out.stat().st_size)
        write_json(root / "state.json", state)
        # remove scratch (large) after recording peaks
        if scratch.exists():
            shutil.rmtree(scratch)
        counts_file = root / "out/container_token_counts.u32"
        cinfo = w130.parse_container_and_counts(out, counts_file)
        identity = cinfo["identity"]
        checks = {
            "logical_index_exact_vs_w130": identity["logical_index_sha256"] == W130_LOGICAL,
            "token_id_stream_exact_vs_w130": identity["token_id_stream_sha256"] == W130_TOKEN_STREAM,
            "token_counts_exact_vs_w130": identity["token_counts_sha256"] == W130_TOKEN_COUNTS,
            "token_count_exact": cinfo["header"]["token_count"] == EXPECTED_TOKENS,
            "symbol_count_exact": cinfo["header"]["symbol_count"] == EXPECTED_SYMBOLS,
            "doc_count_exact": cinfo["header"]["doc_count"] == EXPECTED_DOCS,
            "header_file_bytes_exact": cinfo["header"]["file_bytes"] == out.stat().st_size,
        }
        # identity query (single pattern, direct span)
        pat = root / "smoke_one.ids"
        pat.write_text(SMOKE_PATTERN)
        qcmd = [str(XSA), "token-view", "--token-index", str(out), "--patterns", str(pat),
                "--op", "query", "--exact-budget", "20000", "-j", "8", "--limit", "20000"]
        qt0 = time.monotonic()
        q = subprocess.run(qcmd, capture_output=True, text=True)
        (root / "logs/identity_query.stdout.log").write_text(q.stdout)
        (root / "logs/identity_query.stderr.log").write_text(q.stderr)
        qrec = {
            "cmd": qcmd, "rc": q.returncode, "wall_s": time.monotonic() - qt0,
            "stdout": q.stdout[-4000:], "stderr": q.stderr[-4000:],
        }
        checks["identity_query_rc0"] = q.returncode == 0
        checks["identity_logic_present"] = W130_LOGICAL in (q.stdout + q.stderr)
        post = {
            "header": cinfo["header"], "identity": identity,
            "container_bytes": cinfo["container_bytes"], "container_sha256": cinfo["container_sha256"],
            "counts_sha256": cinfo["counts_sha256"], "checks": checks,
            "all_exact": all(checks.values()), "identity_query": qrec,
            "build": build, "statvfs_after": w130.statvfs_rec(root),
        }
        write_json(root / "postbuild.json", post)
        if not post["all_exact"]:
            state.update(phase="postbuild_failed", status="failed", checks=checks)
            write_json(root / "state.json", state)
            raise RuntimeError(f"postbuild exactness failed: {checks}")
        state.update(phase="complete", status="completed", wall_s=wall,
                     out_bytes=cinfo["container_bytes"], container_sha256=cinfo["container_sha256"],
                     logical_index_sha256=identity["logical_index_sha256"],
                     tokens=cinfo["header"]["token_count"], symbols=cinfo["header"]["symbol_count"],
                     docs=cinfo["header"]["doc_count"], checks=checks)
        write_json(root / "state.json", state)
        line = (f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] "
                f"W9 100GB LAYERFLAT BUILD COMPLETE rc0 wall={wall:.3f}s out={cinfo['container_bytes']} "
                f"logical={identity['logical_index_sha256']} scratch_alloc_peak={peaks['scratch_allocated_bytes']}")
        print(line, flush=True)
        with open(root / "gate.log", "a") as f:
            f.write(line + "\n")
        return 0
    except Exception as e:
        state.update(phase=state.get("phase", "error") + "_error", status="failed", error=str(e))
        write_json(root / "state.json", state)
        print(f"W9 100GB LAYERFLAT FAILED: {e}", file=sys.stderr, flush=True)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
