#!/usr/bin/env python3
"""Fresh W131 100GB global XSTK2 build under hard caps (operator go-ahead).

Uses the merged/rebuilt W131 main binary (faster S1/S2/S3/S4 + parallel query).
Runs one `xsa token-build` under hard caps:
  output <= 80,000,000,000 B
  corrected scratch extent union <= 512,000,000,000 B (operator ceiling family)
  peak tree RSS <= 256 GiB
  wall kill disabled per recorded operator extension (hard resource caps stay)
Post-build compares the logical index/counts/stream digests to the accepted
development W130 container. No verifier/oracle is launched by this script.
"""
from __future__ import annotations

import argparse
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
import w119_build_run as wbr  # noqa: E402
import token_space_xstk2_100gb_gate_w130 as w130  # noqa: E402

GATE_ROOT = Path("/mnt/nvme2n1/erikg/xstk2-100gb-w131")
XSA = ROOT / "xsa/target/release/xsa"
RAW = Path("/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt")
MAP = Path("/mnt/nvme2n1/erikg/pilemap100")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
W130_LOGICAL = "12928f050edffa9493339f4c05999333ce1d6993e829f2eb908496b4dac73802"
W130_TOKEN_STREAM = "41f9c78da019df5db27cf9d1944f14c19b66db0abb07fda9dba01074237f54d6"
W130_TOKEN_COUNTS = "e37036f266e4b460fc8f33931a1c15065955b2354af228e7ffd11cdae1aae55b"

CAPS = {
    "xstk2_storage_max_bytes": 80_000_000_000,
    "scratch_order_metadata_max_bytes": 512_000_000_000,
    "peak_build_rss_max_bytes": 274_877_906_944,
    "build_wall_max_s": 10 ** 9,
}
STATE = {}


def sha256_file(p: Path) -> str:
    return w130.sha256_file(p)


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
    tmp.replace(p)


def set_state(**kw) -> None:
    STATE.update(kw)
    STATE["updated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    STATE["loadavg"] = w130.loadavg()
    write_json(GATE_ROOT / "state.json", STATE)


def main() -> int:
    global STATE
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate-root", type=Path, default=GATE_ROOT)
    args = ap.parse_args()
    root = args.gate_root
    root.mkdir(parents=True, exist_ok=True)
    (root / "logs/build").mkdir(parents=True, exist_ok=True)
    (root / "out").mkdir(parents=True, exist_ok=True)
    out = root / "out/pile-head100.xstk2"
    scratch = root / "scratch-build"
    if out.exists() or Path(str(out) + ".partial").exists():
        raise SystemExit(f"refusing to overwrite existing output {out}")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"refusing non-empty scratch {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    STATE = {
        "schema": "sxgc-w131-100gb-build-state-v1", "lane": "W131-100GB",
        "gate_root": str(root), "pid": os.getpid(),
        "phase": "preflight", "status": "running",
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "wall_time_kill_disabled_by_operator": True,
        "caps": CAPS,
    }
    set_state()
    try:
        st = w130.statvfs_rec(root)
        if st.get("avail_bytes", 0) < 650_000_000_000:
            raise RuntimeError(f"insufficient free space: {st}")
        preflight = {
            "binary": str(XSA), "binary_sha256": sha256_file(XSA),
            "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                       capture_output=True, text=True).stdout.strip(),
            "raw": str(RAW), "raw_bytes": RAW.stat().st_size,
            "docs_map": str(MAP), "tokenizer": str(TOKENIZER),
            "tokenizer_config": str(TOKENIZER_CONFIG),
            "caps": CAPS, "statvfs": st, "loadavg": w130.loadavg(),
            "w130_expected": {
                "logical_index_sha256": W130_LOGICAL,
                "token_id_stream_sha256": W130_TOKEN_STREAM,
                "token_counts_sha256": W130_TOKEN_COUNTS,
            },
        }
        write_json(root / "preflight.json", preflight)
        cmd = [
            str(XSA), "token-build", "--input-mode", "builtin-tokenizer",
            "--tokenizer", str(TOKENIZER), "--tokenizer-config", str(TOKENIZER_CONFIG),
            "--corpus", str(RAW), "--docs-map", str(MAP),
            "-o", str(out), "-T", str(scratch), "-j", "16", "--exec-range-ranks", "0",
        ]
        set_state(phase="build")
        rec = wbr.run_build(cmd, out_path=out, scratch_dir=scratch,
                            logs_dir=root / "logs/build", tag="w131_100gb_build",
                            caps=CAPS, poll_s=2.0)
        write_json(root / "build_record.json", rec)
        if rec["rc"] != 0 or not rec["caps_ok"] or rec["cap_breach"].get("breached"):
            set_state(phase="build_failed", status="failed",
                      error=json.dumps({"rc": rec["rc"], "caps_ok": rec["caps_ok"],
                                        "breach": rec["cap_breach"]}))
            raise RuntimeError(f"build failed/refused: rc={rec['rc']} caps_ok={rec['caps_ok']} breach={rec['cap_breach']}")
        set_state(phase="postbuild", build_wall_s=rec["wall_s"], out_bytes=rec["out_bytes"],
                  scratch_peak_bytes=rec["scratch_peak_bytes"],
                  tree_rss_kb=rec["monitor_peaks"]["tree_rss_kb"])
        counts_file = root / "out/container_token_counts.u32"
        cinfo = w130.parse_container_and_counts(out, counts_file)
        identity = cinfo["identity"]
        checks = {
            "logical_index_exact_vs_w130": identity["logical_index_sha256"] == W130_LOGICAL,
            "token_id_stream_exact_vs_w130": identity["token_id_stream_sha256"] == W130_TOKEN_STREAM,
            "token_counts_exact_vs_w130": identity["token_counts_sha256"] == W130_TOKEN_COUNTS,
            "token_count_exact": cinfo["header"]["token_count"] == 24495312919,
            "symbol_count_exact": cinfo["header"]["symbol_count"] == 24511432687,
            "doc_count_exact": cinfo["header"]["doc_count"] == 16119767,
            "output_under_cap": rec["out_bytes"] <= CAPS["xstk2_storage_max_bytes"],
            "scratch_under_cap": rec["scratch_peak_bytes"] <= CAPS["scratch_order_metadata_max_bytes"],
            "rss_under_cap": rec["monitor_peaks"]["tree_rss_kb"] * 1024 <= CAPS["peak_build_rss_max_bytes"],
        }
        post = {
            "header": cinfo["header"], "identity": identity,
            "container_bytes": cinfo["container_bytes"],
            "container_sha256": cinfo["container_sha256"],
            "counts_sha256": cinfo["counts_sha256"],
            "manifest_logical_index_sha256": cinfo["manifest"].get("logical_index_sha256"),
            "checks": checks,
            "all_exact": all(checks.values()),
            "build": {k: rec[k] for k in ("rc", "wall_s", "out_bytes", "out_sha256",
                                           "scratch_peak_bytes", "scratch_dir_walk_peak_bytes",
                                           "scratch_unlinked_or_mapped_peak_bytes",
                                           "caps_ok", "cap_breach", "loadavg_start", "loadavg_end",
                                           "time_v", "monitor_peaks", "caps_eval")},
            "statvfs_after": w130.statvfs_rec(root),
        }
        write_json(root / "postbuild.json", post)
        if scratch.exists():
            shutil.rmtree(scratch)
        if not post["all_exact"]:
            set_state(phase="postbuild_failed", status="failed", checks=checks)
            raise RuntimeError(f"postbuild exactness failed: {checks}")
        set_state(phase="complete", status="completed",
                  logical_index_sha256=identity["logical_index_sha256"],
                  container_sha256=cinfo["container_sha256"],
                  container_bytes=cinfo["container_bytes"],
                  tokens=cinfo["header"]["token_count"],
                  symbols=cinfo["header"]["symbol_count"],
                  checks=checks)
        line = (f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] "
                f"W131 100GB BUILD COMPLETE rc0 wall={rec['wall_s']}s out={rec['out_bytes']} "
                f"scratch_peak={rec['scratch_peak_bytes']} logical={identity['logical_index_sha256']}")
        print(line, flush=True)
        with open(root / "gate.log", "a") as f:
            f.write(line + "\n")
        return 0
    except Exception as e:
        tb = __import__("traceback").format_exc()
        try:
            write_json(root / "failure.json", {
                "error": str(e), "traceback": tb, "phase": STATE.get("phase"),
                "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            set_state(status="failed", error=str(e))
        except OSError:
            pass
        print(f"W131 100GB BUILD FAILED: {e}\n{tb}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
