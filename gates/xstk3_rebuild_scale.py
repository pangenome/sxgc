#!/usr/bin/env python3
"""XSTK3 rebuild ladder runner (1g / 10g / 100g): fresh virtual-END token tables.

Runs one scale at a time under the operator resource policy (no arbitrary fixed
caps; monitor records wall/RSS/scratch/load and output identity). Output and
scratch live under the nvme2 gate root. The build command is the normal product
`xsa token-build`; no hidden flags or alternate path. For 100 GB invoke this
script under the recorded 512 GiB systemd scope/cgroup limits.

Post-build checks:
  * XSTK3 magic/header invariants: N = token_count + 1, virtual_end_count = 1,
    stored separator/terminator counts derive zero (not in header), identity
    hashes present;
  * content identity (tokenizer/raw/seps/meta/token_id_stream/token_counts)
    equals the old XSTK2 container built from the same inputs;
  * docs/tokens counts equal old; logical/container pins recorded fresh;
  * optional token-view smoke query on the known pattern.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import w119_build_run as wbr  # noqa: E402

TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
DEFAULT_ROOT = Path("/mnt/nvme2n1/erikg/xstk3-rebuild")
OLD_ROOT = Path("/mnt/nvme2n1/erikg")

SCALES = {
    "1g": {
        "raw": Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw"),
        "map": Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map"),
        "raw_bytes": 1_000_000_665,
        "docs": 165_626,
        "tokens": 243_864_412,
        "old_container": OLD_ROOT / "w8-ladder/1gb/out/1gb.xstk2",
        "old_container_bytes": 619_998_856,
    },
    "10g": {
        "raw": Path("/mnt/nvme2n1/erikg/pf-10gb.txt"),
        "map": Path("/mnt/nvme2n1/erikg/emend/real/qa/pilemap10"),
        "raw_bytes": 10_000_000_000,
        "docs": 1_606_585,
        "tokens": 2_454_373_233,
        "old_container": OLD_ROOT / "w8-ladder/10gb/out/10gb.xstk2",
        "old_container_bytes": 6_230_545_696,
    },
    "100g": {
        "raw": Path("/mnt/nvme2n1/erikg/pile-head100.txt"),
        "map": Path("/mnt/nvme2n1/erikg/pilemap100"),
        "raw_bytes": 100_000_000_000,
        "docs": 16_119_767,
        "tokens": 24_495_312_919,
        "old_container": OLD_ROOT / "xstk2-100gb-w9-layerflat/out/pile-head100.xstk2",
        "old_container_bytes": 62_178_216_088,
    },
}

IDENTITY_NAMES = [
    "tier1_manifest_sha256", "tokenizer_sha256", "container_sha256", "raw_sha256",
    "m15_sha256", "seps_sha256", "meta_sha256", "token_id_stream_sha256",
    "docs_sha256", "token_counts_sha256", "logical_index_sha256",
]
CONTENT_KEYS = ["tokenizer_sha256", "raw_sha256", "seps_sha256", "meta_sha256",
                "token_id_stream_sha256", "token_counts_sha256"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def parse_xstk3_header(path: Path) -> dict:
    with open(path, "rb") as f:
        b = f.read(560)
    if len(b) != 560 or b[:8] != b"XSTK3\x00\x00\x00":
        raise RuntimeError(f"{path}: bad XSTK3 header magic {b[:8]!r}")
    u32 = lambda off: struct.unpack_from("<I", b, off)[0]
    u64 = lambda off: struct.unpack_from("<Q", b, off)[0]
    h = {
        "magic": b[:8].decode("ascii"),
        "format_version": u32(8),
        "flags": u32(12),
        "header_bytes": u32(16),
        "member_entry_bytes": u32(20),
        "file_bytes": u64(24),
        "member_directory_offset": u64(32),
        "member_count": u32(40),
        "public_token_space": u32(44),
        "vocab_size": u32(48),
        "content_min": u32(52),
        "content_max": u32(56),
        "public_sep_id": u32(60),
        "internal_end_code": u32(64),
        "internal_symbol_bias": u32(68),
        "internal_sigma": u32(72),
        "internal_content_max": u32(76),
        "wavelet_levels": u32(80),
        "rank_block_bits": u32(84),
        "sa_stride": u32(88),
        "policy_id": u32(92),
        "orientation_id": u32(96),
        "hash_id": u32(100),
        "input_mode_id": u32(104),
        "global_suffix_codec_id": u32(108),
        "boundary_policy_id": u32(112),
        "doc_count": u64(116),
        "token_count": u64(124),
        "symbol_count": u64(132),
        "virtual_end_count": u64(140),
        "execution_range_count": u64(148),
        "manifest_member_offset": u64(508),
        "manifest_member_bytes": u64(516),
        "word_bits": u32(556),
    }
    for i, name in enumerate(IDENTITY_NAMES):
        h[name] = b[156 + 32 * i:156 + 32 * (i + 1)].hex()
    return h


def parse_xstk2_identity(path: Path) -> dict:
    with open(path, "rb") as f:
        b = f.read(560)
    if len(b) != 560 or b[:8] != b"XSTK2\x00\x00\x00":
        raise RuntimeError(f"{path}: bad XSTK2 header magic")
    u64 = lambda off: struct.unpack_from("<Q", b, off)[0]
    out = {"doc_count": u64(100), "token_count": u64(108), "symbol_count": u64(116)}
    for i, name in enumerate(IDENTITY_NAMES):
        out[name] = b[148 + 32 * i:148 + 32 * (i + 1)].hex()
    return out


def setup_cgroup_oom_group() -> None:
    """Best-effort memory.oom.group=1 for the active dedicated user scope."""
    try:
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                base = Path("/sys/fs/cgroup") / line.split("::", 1)[1].lstrip("/")
                p = base / "memory.oom.group"
                if p.exists() and p.read_text().strip() != "1":
                    p.write_text("1\n")
                break
    except Exception:
        pass


def cgroup_stats() -> dict:
    out = {"cgroup": None}
    try:
        rel = None
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                rel = line.split("::", 1)[1]
                break
        if not rel:
            return out
        base = Path("/sys/fs/cgroup") / rel.lstrip("/")
        out["cgroup"] = str(base)
        for name in ("memory.max", "memory.high", "memory.peak", "memory.current"):
            p = base / name
            if p.exists():
                out[name.replace(".", "_")] = p.read_text().strip()
        ev = base / "memory.events"
        if ev.exists():
            out["memory_events"] = ev.read_text().strip().splitlines()
    except Exception as e:  # telemetry is best-effort
        out["error"] = str(e)
    return out


def du_sample(scratch: Path) -> tuple[int, int]:
    """Return (logical_bytes, allocated_bytes) via du."""
    try:
        r = subprocess.run(["du", "-s", "--block-size=1", str(scratch)],
                           capture_output=True, text=True, timeout=120)
        alloc = int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout.split() else 0
    except Exception:
        alloc = 0
    try:
        r = subprocess.run(["du", "-sb", str(scratch)], capture_output=True, text=True, timeout=120)
        logical = int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout.split() else 0
    except Exception:
        logical = 0
    return logical, alloc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", required=True, choices=sorted(SCALES))
    ap.add_argument("--xsa", type=Path, default=ROOT / "xsa/target/release/xsa")
    ap.add_argument("--gate-root", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--j", type=int, default=16)
    ap.add_argument("--poll-s", type=float, default=2.0)
    ap.add_argument("--skip-query", action="store_true")
    ap.add_argument("--query-pattern", default="220 3113 22627")
    args = ap.parse_args()
    cfg = SCALES[args.scale]
    raw, mapd = cfg["raw"], cfg["map"]
    for p in (raw, mapd, TOKENIZER, TOKENIZER_CONFIG, args.xsa):
        if not p.exists():
            raise SystemExit(f"missing required path: {p}")
    if raw.stat().st_size != cfg["raw_bytes"]:
        raise SystemExit(f"raw size mismatch {raw.stat().st_size} != {cfg['raw_bytes']}")
    setup_cgroup_oom_group()
    old = parse_xstk2_identity(cfg["old_container"])
    if cfg["old_container"].stat().st_size != cfg["old_container_bytes"]:
        raise SystemExit("old container size mismatch")
    root = args.gate_root / args.scale
    out_dir, scratch, logs = root / "out", root / "scratch-build", root / "logs/build"
    out = out_dir / f"{args.scale}.xstk3"
    if out.exists() or Path(str(out) + ".partial").exists():
        raise SystemExit(f"refusing existing output {out}")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"refusing non-empty scratch {scratch}")
    for d in (out_dir, scratch, logs):
        d.mkdir(parents=True, exist_ok=True)
    smoke = root / "smoke.ids"
    smoke.write_text(args.query_pattern + "\n")
    state_path = root / "state.json"
    state = {
        "schema": "sxgc-xstk3-rebuild-state-v1",
        "scale": args.scale,
        "phase": "build",
        "status": "running",
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "binary_sha256": sha256_file(args.xsa),
        "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                   capture_output=True, text=True).stdout.strip(),
        "raw": str(raw), "raw_bytes": cfg["raw_bytes"], "docs_map": str(mapd),
        "tokenizer": str(TOKENIZER), "tokenizer_config": str(TOKENIZER_CONFIG),
        "old_container": str(cfg["old_container"]),
        "old_identity": {k: old[k] for k in IDENTITY_NAMES + ["doc_count", "token_count", "symbol_count"]},
        "caps": "operator-resource-policy-v1: no arbitrary product caps; 100g runs under 512GiB systemd cgroup",
        "cgroup_start": cgroup_stats(),
        "loadavg_start": wbr.loadavg(),
    }
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")

    # Periodic allocated/logical scratch sample (independent of w119 extent monitor)
    peaks = {"logical": 0, "alloc": 0, "samples": 0}
    stop = threading.Event()

    def du_monitor():
        while not stop.is_set():
            l, a = du_sample(scratch)
            peaks["logical"] = max(peaks["logical"], l)
            peaks["alloc"] = max(peaks["alloc"], a)
            peaks["samples"] += 1
            stop.wait(60.0)

    th = threading.Thread(target=du_monitor, daemon=True)
    th.start()
    cmd = [
        str(args.xsa), "token-build", "--input-mode", "builtin-tokenizer",
        "--tokenizer", str(TOKENIZER), "--tokenizer-config", str(TOKENIZER_CONFIG),
        "--corpus", str(raw), "--docs-map", str(mapd),
        "-o", str(out), "-T", str(scratch), "-j", str(args.j),
        "--exec-range-ranks", "0",
    ]
    caps = {
        "xstk2_storage_max_bytes": 1 << 60,
        "scratch_order_metadata_max_bytes": 1 << 60,
        "peak_build_rss_max_bytes": 1 << 60,
        "build_wall_max_s": 10 ** 9,
    }
    try:
        rec = wbr.run_build(cmd, out_path=out, scratch_dir=scratch, logs_dir=logs,
                            tag=f"xstk3_rebuild_{args.scale}", caps=caps, poll_s=args.poll_s)
    finally:
        stop.set()
        th.join(timeout=5)
    (root / "build_record.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    state["build"] = {k: rec[k] for k in (
        "rc", "wall_s", "out_bytes", "out_sha256", "scratch_peak_bytes",
        "scratch_dir_walk_peak_bytes", "scratch_final_bytes",
        "monitor_peaks", "caps_ok", "cap_breach", "loadavg_start", "loadavg_end",
        "df_start", "df_end")}
    state["build"]["time_v"] = rec.get("time_v")
    state["build"]["journal_stats"] = rec.get("journal", {}).get("stats", {})
    state["du_scratch_peak"] = peaks
    if rec["rc"] != 0 or not rec["caps_ok"] or not out.exists():
        state.update(phase="failed", status="build_failed")
        state_path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
        raise SystemExit(f"build failed rc={rec['rc']} caps_ok={rec['caps_ok']}")

    h = parse_xstk3_header(out)
    state["header"] = h
    checks = {
        "magic_xstk3": h["magic"] == "XSTK3\x00\x00\x00",
        "format_version_3": h["format_version"] == 3,
        "header_560": h["header_bytes"] == 560,
        "word_bits_17": h["word_bits"] == 17,
        "internal_sigma_100279": h["internal_sigma"] == 100279,
        "internal_end_code_0": h["internal_end_code"] == 0,
        "internal_symbol_bias_1": h["internal_symbol_bias"] == 1,
        "boundary_policy_1": h["boundary_policy_id"] == 1,
        "orientation_id_3": h["orientation_id"] == 3,
        "docs_exact_old": h["doc_count"] == cfg["docs"] == old["doc_count"],
        "tokens_exact_old": h["token_count"] == cfg["tokens"] == old["token_count"],
        "symbols_is_tokens_plus_1": h["symbol_count"] == h["token_count"] + 1,
        "virtual_end_count_1": h["virtual_end_count"] == 1,
        "file_bytes_match": h["file_bytes"] == out.stat().st_size,
        "content_identity_matches_old_xstk2": all(h[k] == old[k] for k in CONTENT_KEYS),
    }
    state["checks"] = checks
    state["identity_compare"] = {k: {"old": old[k], "new": h[k]} for k in CONTENT_KEYS}
    state["loadavg_after_build"] = wbr.loadavg()
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")

    qrec = None
    if not args.skip_query:
        state.update(phase="query_smoke")
        state_path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
        qdir = root / "query"
        qdir.mkdir(exist_ok=True)
        qout = qdir / "next_token.jsonl"
        qerr = qdir / "next_token.stderr"
        t0 = time.time()
        with open(qout, "w") as fo, open(qerr, "w") as fe:
            r = subprocess.run([
                str(args.xsa), "token-view", "--token-index", str(out),
                "--patterns", str(smoke), "--op", "next-token",
                "--exact-budget", "20000", "-j", "8",
            ], stdout=fo, stderr=fe)
        qrec = {
            "rc": r.returncode,
            "wall_s": round(time.time() - t0, 3),
            "stdout_path": str(qout),
            "stderr_path": str(qerr),
            "records": sum(1 for l in qout.read_text().splitlines() if l.strip()),
            "stderr_tail": qerr.read_text(errors="replace")[-2000:],
        }
        state["query_smoke"] = qrec
    state["cgroup_end"] = cgroup_stats()
    state["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    ok = all(checks.values()) and (qrec is None or qrec["rc"] == 0)
    state["status"] = "completed" if ok else "failed"
    state["phase"] = "complete" if ok else "failed"
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    (root / "summary.json").write_text(json.dumps({
        "scale": args.scale, "status": state["status"], "ok": ok,
        "out": str(out), "out_bytes": h["file_bytes"],
        "out_sha256": rec["out_sha256"],
        "logical_index_sha256": h["logical_index_sha256"],
        "wall_s": rec["wall_s"], "checks": checks,
        "query_rc": qrec["rc"] if qrec else None,
        "du_scratch_peak": peaks,
        "cgroup_peak": state.get("cgroup_end", {}).get("memory_peak"),
    }, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"scale": args.scale, "ok": ok, "out_bytes": h["file_bytes"],
                      "logical_index_sha256": h["logical_index_sha256"],
                      "out_sha256": rec["out_sha256"], "wall_s": rec["wall_s"],
                      "query_rc": qrec["rc"] if qrec else None}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
