#!/usr/bin/env python3
"""Refresh 1GB token-space XSTK2 index with current W131 main binary.

New path/hash only; old 1GB asset unchanged. Verifies exact logical identity
against the old 1GB pin and that current-binary direct-span --op query works.
"""
from __future__ import annotations

import hashlib
import json
import argparse
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import w119_build_run as wbr  # noqa: E402
import token_space_xstk2_100gb_gate_w130 as g  # noqa: E402

GATE_ROOT = Path("/mnt/nvme2n1/erikg/xstk2-1gb-w131")
OLD = Path("/mnt/nvme2n1/erikg/w131-p3-run/final_1g/out.xstk2")
RAW = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw")
MAP = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
XSA = ROOT / "xsa/target/release/xsa"
PATTERNS = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids"
OLD_LOGICAL = "bd051d5aa95b6093c7c584fd65d264e2e8aafe234ae9277a3df42d994a736ae5"
OLD_BYTES = 619998856
OLD_SHA = "8adf24dac9db5826962cf625ad811d2bb222602f4b5a6d4ec727c8e040dcc620"
CAPS = {
    "xstk2_storage_max_bytes": 8_000_000_000,
    "scratch_order_metadata_max_bytes": 32_000_000_000,
    "peak_build_rss_max_bytes": 128 * (1 << 30),
    "build_wall_max_s": 10 ** 9,
}


def sha(p: Path) -> str:
    return g.sha256_file(p)


def run_mon(cmd, name, stdout_path, caps):
    return g.run_monitored(cmd, name=name, logs_dir=GATE_ROOT / "logs", stdout_path=stdout_path,
                           caps=caps)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse-existing", action="store_true", help="reuse an existing exact new 1GB build and rerun postchecks")
    args = ap.parse_args()
    GATE_ROOT.mkdir(parents=True, exist_ok=True)
    (GATE_ROOT / "out").mkdir(exist_ok=True)
    (GATE_ROOT / "logs/build").mkdir(parents=True, exist_ok=True)
    old_stat = {"path": str(OLD), "bytes": OLD.stat().st_size, "mtime_ns": OLD.stat().st_mtime_ns,
                "sha256": sha(OLD)}
    out = GATE_ROOT / "out/1gb.xstk2"
    scratch = GATE_ROOT / "scratch-build"
    if not args.reuse_existing and (out.exists() or Path(str(out) + ".partial").exists()):
        raise SystemExit(f"refusing existing output {out}")
    if not args.reuse_existing and scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"refusing non-empty scratch {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    state = {"schema": "sxgc-w131-1gb-refresh-state-v1", "lane": "W131-1GB-REFRESH",
             "phase": "build", "status": "running",
             "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "binary_sha256": sha(XSA), "git_head": os.popen("git -C %s rev-parse HEAD" % ROOT).read().strip(),
             "old_asset_before": old_stat, "caps": CAPS, "loadavg": g.loadavg()}
    (GATE_ROOT / "state.json").write_text(json.dumps(state, indent=1) + "\n")
    try:
        if args.reuse_existing:
            if not out.exists() or not (GATE_ROOT / "build_record.json").exists():
                raise RuntimeError("--reuse-existing requires existing output and build_record.json")
            rec = json.loads((GATE_ROOT / "build_record.json").read_text())
            rec["reused_existing_exact_build"] = True
        else:
            cmd = [str(XSA), "token-build", "--input-mode", "builtin-tokenizer",
                   "--tokenizer", str(TOKENIZER), "--tokenizer-config", str(TOKENIZER_CONFIG),
                   "--corpus", str(RAW), "--docs-map", str(MAP),
                   "-o", str(out), "-T", str(scratch), "-j", "16", "--exec-range-ranks", "0"]
            rec = wbr.run_build(cmd, out_path=out, scratch_dir=scratch,
                                logs_dir=GATE_ROOT / "logs/build", tag="w131_1gb_build",
                                caps=CAPS, poll_s=1.0)
            (GATE_ROOT / "build_record.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        if rec["rc"] != 0 or not rec["caps_ok"] or rec["cap_breach"].get("breached"):
            raise RuntimeError(f"build failed rc={rec['rc']} caps={rec['caps_ok']} breach={rec['cap_breach']}")
        stats = rec.get("journal", {}).get("stats", {})
        if not stats:
            stderr = Path(rec["stderr_log"]).read_text(errors="replace")
            for line in stderr.splitlines():
                if line.startswith("TOKEN_BUILD_STATS "):
                    stats = dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)
        checks = {
            "logical_exact_vs_old": stats.get("logical_index_sha256") == OLD_LOGICAL,
            "out_bytes_exact_vs_old": rec["out_bytes"] == OLD_BYTES,
            "docs_exact": stats.get("docs") == "165626",
            "tokens_exact": stats.get("tokens") == "243864412",
            "symbols_exact": stats.get("symbol_count") == "244030039",
            "caps_ok": rec["caps_ok"],
        }
        state.update(phase="query_smoke", build_wall_s=rec["wall_s"],
                     build_out_bytes=rec["out_bytes"], build_out_sha256=rec["out_sha256"],
                     build_stats=stats, checks=checks)
        (GATE_ROOT / "state.json").write_text(json.dumps(state, indent=1) + "\n")
        # run current-binary count on old and new + direct-span query on new
        caps_q = {"proc_rss_max_bytes": 128 * (1 << 30), "tree_rss_max_bytes": 128 * (1 << 30),
                  "wall_max_s": 10 ** 9}
        qdir = GATE_ROOT / "out/query"; qdir.mkdir(parents=True, exist_ok=True)
        old_count = qdir / "old_count.jsonl"
        new_count = qdir / "new_count.jsonl"
        r_old = run_mon([str(XSA), "token-view", "--token-index", str(OLD),
                         "--patterns", str(PATTERNS), "--op", "count",
                         "--exact-budget", "20000", "-j", "8"], "old_count", old_count, caps_q)
        r_new = run_mon([str(XSA), "token-view", "--token-index", str(out),
                         "--patterns", str(PATTERNS), "--op", "count",
                         "--exact-budget", "20000", "-j", "8"], "new_count", new_count, caps_q)
        old_records = [json.loads(l) for l in old_count.read_text().splitlines() if l.strip()]
        new_records = [json.loads(l) for l in new_count.read_text().splitlines() if l.strip()]
        def semantic(r):
            return {k: v for k, v in r.items() if not k.startswith("query_us_")}
        old_stderr = Path(r_old["stderr_log"]).read_text(errors="replace")
        new_stderr = Path(r_new["stderr_log"]).read_text(errors="replace")
        exact_pats = [rec["pattern"] for rec in new_records if int(rec.get("raw_support", 10**18)) <= 20000]
        exact_file = qdir / "exact_patterns.ids"
        exact_file.write_text("".join(" ".join(map(str, p)) + "\n" for p in exact_pats))
        new_query = qdir / "new_query.jsonl"
        r_query = run_mon([str(XSA), "token-view", "--token-index", str(out),
                           "--patterns", str(exact_file), "--op", "query",
                           "--exact-budget", "20000", "-j", "8", "--limit", "20000"],
                          "new_query", new_query, caps_q)
        q_records = [json.loads(l) for l in new_query.read_text().splitlines() if l.strip()]
        q_stderr = Path(r_query["stderr_log"]).read_text(errors="replace")
        old_after = {"path": str(OLD), "bytes": OLD.stat().st_size, "mtime_ns": OLD.stat().st_mtime_ns,
                     "sha256": sha(OLD)}
        checks.update({
            "old_asset_unchanged": old_after == old_stat,
            "old_count_rc0": r_old["rc"] == 0 and not r_old["cap_breach"]["breached"],
            "new_count_rc0": r_new["rc"] == 0 and not r_new["cap_breach"]["breached"],
            "count_records_equal": [semantic(r) for r in old_records] == [semantic(r) for r in new_records],
            "new_query_rc0": r_query["rc"] == 0 and not r_query["cap_breach"]["breached"],
            "new_query_direct_span": "span_source=direct_tokenizer" in q_stderr,
            "new_query_records": len(q_records),
        })
        result = {
            "schema": "sxgc-w131-1gb-refresh-result-v1", "lane": "W131-1GB-REFRESH",
            "old_asset": old_stat, "old_asset_after": old_after,
            "new_container": str(out), "new_out_bytes": rec["out_bytes"],
            "new_out_sha256": rec["out_sha256"],
            "logical_index_sha256": stats.get("logical_index_sha256"),
            "old_logical_index_sha256": OLD_LOGICAL,
            "build_wall_s": rec["wall_s"], "build_scratch_peak_bytes": rec["scratch_peak_bytes"],
            "build_tree_rss_kb": rec["monitor_peaks"]["tree_rss_kb"],
            "stats": stats, "checks": checks,
            "count_old": {"wall_s": r_old["wall_s"], "records": len(old_records),
                          "max_rss_kb": r_old["peaks"]["max_proc_rss_kb"]},
            "count_new": {"wall_s": r_new["wall_s"], "records": len(new_records),
                          "max_rss_kb": r_new["peaks"]["max_proc_rss_kb"]},
            "direct_query_new": {"wall_s": r_query["wall_s"], "records": len(q_records),
                                 "max_rss_kb": r_query["peaks"]["max_proc_rss_kb"],
                                 "exact_patterns": len(exact_pats),
                                 "span_source_direct": "span_source=direct_tokenizer" in q_stderr},
        }
        (GATE_ROOT / "refresh_result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
        if not all(checks.values()):
            raise RuntimeError("refresh checks failed: " + json.dumps(checks))
        if scratch.exists():
            shutil.rmtree(scratch)
        state.update(phase="complete", status="completed", checks=checks,
                     updated_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        (GATE_ROOT / "state.json").write_text(json.dumps(state, indent=1) + "\n")
        print("W131 1GB REFRESH COMPLETE " + json.dumps({
            "path": str(out), "bytes": rec["out_bytes"], "sha256": rec["out_sha256"],
            "logical": stats.get("logical_index_sha256"), "wall_s": rec["wall_s"],
            "query_wall_s": r_query["wall_s"], "checks": checks}), flush=True)
        return 0
    except Exception as e:
        tb = __import__("traceback").format_exc()
        state.update(phase="failed", status="failed", error=str(e),
                     updated_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        (GATE_ROOT / "state.json").write_text(json.dumps(state, indent=1) + "\n")
        (GATE_ROOT / "failure.json").write_text(json.dumps(
            {"error": str(e), "traceback": tb, "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=1) + "\n")
        print(f"W131 1GB REFRESH FAILED: {e}\n{tb}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
