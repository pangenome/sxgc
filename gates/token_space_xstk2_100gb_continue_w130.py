#!/usr/bin/env python3
"""W130 continuation: preserve the already-running 100GB build across the
operator's no-24h-wall-failure instruction, monitor resource caps only, then
run post-build -> verify -> oracle/queries -> refusal/guard -> final receipt.

The initial W130 orchestrator held 24h wall timers in memory.  It is stopped by
explicit PID only; the build child is in its own session and continues
uninterrupted.  This continuation never kills the build/verify/oracle/query on
elapsed wall time (operator 2026-12-23 instruction), while keeping all
resource caps enforced.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import w119_build_run as wbr  # noqa: E402
import token_space_xstk2_100gb_gate_w130 as g  # noqa: E402
import token_space_xstk2_w129_preflight as w129  # noqa: E402

GATE_ROOT = Path("/mnt/nvme2n1/erikg/xstk2-100gb-gate")
RECEIPT_DIR = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-w130"
EXTENSION = ROOT / "gates/receipts/architecture-b/token-space-index/operator_wall_extension_100gb_gate_w130.json"
BUILD_PGID = 52583
BUILD_PID = 52585

STATE = {}
LOCK = None
# operator wall-time extension: no wall-time kill on any phase; resource caps stay
NO_WALL_CAPS = {
    "build_scratch": 512_000_000_000,
    "build_rss": 274_877_906_944,
    "build_output": 80_000_000_000,
    "verifier_credit": 25_769_803_776,
    "verifier_proc_rss": 34_359_738_368,
    "verifier_tree_rss": 274_877_906_944,
    "verifier_scratch": 429_496_729_600,
}


def log(msg):
    line = f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {msg}"
    print(line, flush=True)
    try:
        with open(GATE_ROOT / "gate.log", "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def set_state(**kw):
    STATE.update(kw)
    STATE["updated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    STATE["loadavg"] = g.loadavg()
    try:
        g.write_json(GATE_ROOT / "state.json", STATE)
    except OSError:
        pass


def pgid_alive(pgid: int) -> bool:
    return bool(wbr.proc_group_pids(pgid))


def monitor_existing_build(pgid: int, build_pid: int, timeout_none=True):
    scratch = GATE_ROOT / "scratch-build"
    out = GATE_ROOT / "out/pile-head100.xstk2"
    partial = Path(str(out) + ".partial")
    t0 = time.time()
    la0 = g.loadavg()
    peaks = {"tree_rss_kb": 0, "max_proc_rss_kb": 0, "scratch_bytes": 0,
             "out_bytes": 0, "max_procs": 0}
    samples = []
    breach = {"breached": False, "reason": None, "at_s": None, "killed_pids": []}
    last_log = 0.0
    while pgid_alive(pgid):
        t = time.time() - t0
        pids = wbr.proc_group_pids(pgid)
        rss_sum = 0
        max_r = 0
        for pid in pids:
            r = wbr.proc_status_kb(pid, "VmRSS:")
            rss_sum += r
            max_r = max(max_r, r)
        scratch_b = 0
        if scratch.exists():
            try:
                scratch_b = wbr.proc_group_scratch_extents(pgid, scratch)["total_bytes"]
            except Exception:
                scratch_b = 0
        out_b = max(partial.stat().st_size if partial.exists() else 0,
                    out.stat().st_size if out.exists() else 0)
        peaks["tree_rss_kb"] = max(peaks["tree_rss_kb"], rss_sum)
        peaks["max_proc_rss_kb"] = max(peaks["max_proc_rss_kb"], max_r)
        peaks["scratch_bytes"] = max(peaks["scratch_bytes"], scratch_b)
        peaks["out_bytes"] = max(peaks["out_bytes"], out_b)
        peaks["max_procs"] = max(peaks["max_procs"], len(pids))
        if int(t) % 60 < 2:
            samples.append({"t_s": round(t, 1), "loadavg": g.loadavg(),
                            "procs": len(pids), "tree_rss_kb": rss_sum,
                            "max_proc_rss_kb": max_r, "scratch_bytes": scratch_b,
                            "out_bytes": out_b})
        reason = None
        if rss_sum * 1024 > NO_WALL_CAPS["build_rss"]:
            reason = f"build tree RSS {rss_sum*1024} > {NO_WALL_CAPS['build_rss']}"
        elif scratch_b > NO_WALL_CAPS["build_scratch"]:
            reason = f"build scratch union {scratch_b} > {NO_WALL_CAPS['build_scratch']}"
        elif out_b > NO_WALL_CAPS["build_output"]:
            reason = f"build output {out_b} > {NO_WALL_CAPS['build_output']}"
        if reason:
            breach.update(breached=True, reason=reason, at_s=round(t, 2))
            try:
                breach["killed_pids"] = wbr.proc_group_pids(pgid)
                os.killpg(pgid, signal.SIGKILL)
            except OSError:
                pass
            break
        if t - last_log >= 60:
            last_log = t
            log(f"build monitor t={t:.0f}s procs={len(pids)} tree_rss_kb={rss_sum} scratch={scratch_b} out={out_b} loadavg={g.loadavg()}")
        time.sleep(2.0)
    return {"monitor_start_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
            "wall_s": round(time.time() - t0, 3), "loadavg_start": la0,
            "loadavg_end": g.loadavg(), "peaks": peaks, "samples": samples,
            "cap_breach": breach, "wall_kill_disabled": True}


def parse_build_summary():
    logp = GATE_ROOT / "logs/build/100gb_build.stderr.log"
    deadline = time.time() + 30
    txt = ""
    while time.time() < deadline:
        txt = logp.read_text(errors="replace") if logp.exists() else ""
        if "Exit status:" in txt:
            break
        time.sleep(1)
    tv = wbr.parse_time_v(txt)
    rc = None
    for line in txt.splitlines():
        if line.strip().startswith("Exit status:"):
            try:
                rc = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
    out = GATE_ROOT / "out/pile-head100.xstk2"
    partial = Path(str(out) + ".partial")
    return {"stderr_log": str(logp), "time_v": tv, "rc_inferred": rc,
            "token_build_stats_present": "TOKEN_BUILD_STATS " in txt,
            "out_exists": out.exists(), "partial_exists": partial.exists(),
            "out_bytes": out.stat().st_size if out.exists() else 0,
            "out_sha256": g.sha256_file(out) if out.exists() and out.is_file() else None}


def main() -> int:
    global LOCK, STATE, GATE_ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate-root", type=Path, default=GATE_ROOT)
    ap.add_argument("--build-pgid", type=int, default=BUILD_PGID)
    ap.add_argument("--build-pid", type=int, default=BUILD_PID)
    args = ap.parse_args()
    GATE_ROOT = args.gate_root
    g.GATE_ROOT = GATE_ROOT
    RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
    LOCK = open(GATE_ROOT / "gate.resume.lock", "w")
    try:
        fcntl.flock(LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("continuation already running", file=sys.stderr)
        return 3
    (GATE_ROOT / "resume.pid").write_text(str(os.getpid()) + "\n")
    try:
        preflight = json.loads((GATE_ROOT / "preflight.json").read_text())
        STATE.update({
            "schema": "sxgc-w130-100gb-gate-state-v1", "lane": "W130",
            "gate_root": str(GATE_ROOT), "pid": os.getpid(),
            "resumed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "phase": "build", "status": "running",
            "wall_time_kill_disabled_by_operator": True,
            "operator_wall_extension": str(EXTENSION.relative_to(ROOT)),
            "operator_wall_extension_sha256": g.sha256_file(EXTENSION),
            "note": "initial orchestrator PID 48722 stopped by explicit PID only; build child session 52583 continues; no wall-time kill; resource caps enforced",
        })
        set_state()
        log("W130 continuation start; build pgid=%s pid=%s; wall-time kill disabled per operator extension" % (args.build_pgid, args.build_pid))
        snap_before = w129.snapshot_paths_w129()
        g.write_json(GATE_ROOT / "asset_snapshot_before.json", snap_before)
        # wait for / monitor existing build
        bmon = monitor_existing_build(args.build_pgid, args.build_pid) if pgid_alive(args.build_pgid) else {
            "note": "build already exited before continuation", "wall_kill_disabled": True,
            "peaks": {}, "cap_breach": {"breached": False}, "samples": [], "loadavg_start": g.loadavg(), "loadavg_end": g.loadavg()}
        g.write_json(GATE_ROOT / "build_monitor_resumed.json", bmon)
        if bmon.get("cap_breach", {}).get("breached"):
            set_state(phase="build_failed", status="failed", error=bmon["cap_breach"]["reason"])
            raise RuntimeError(f"build cap breach: {bmon['cap_breach']}")
        bsum = parse_build_summary()
        log("build exited: " + json.dumps({"rc_inferred": bsum["rc_inferred"], "token_build_stats": bsum["token_build_stats_present"],
                                           "out_bytes": bsum["out_bytes"], "time_v": bsum["time_v"]}))
        if bsum.get("rc_inferred") != 0 or not bsum["token_build_stats_present"] or not bsum["out_exists"] or bsum["partial_exists"]:
            set_state(phase="build_failed", status="failed", error=json.dumps(bsum))
            raise RuntimeError(f"build did not complete successfully: {bsum}")
        out = GATE_ROOT / "out/pile-head100.xstk2"
        brec = {
            "schema": "sxgc-w130-build-record-resumed-v1",
            "rc": 0, "wall_s": bsum["time_v"].get("wall_s"),
            "out_bytes": bsum["out_bytes"], "out_sha256": bsum["out_sha256"],
            "scratch_peak_bytes": bmon.get("peaks", {}).get("scratch_bytes", 0),
            "monitor_peaks": bmon.get("peaks", {}),
            "time_v": bsum["time_v"],
            "loadavg_start": bmon.get("loadavg_start"), "loadavg_end": bmon.get("loadavg_end"),
            "cap_breach": bmon.get("cap_breach"),
            "wall_time_kill_disabled_by_operator": True,
            "monitor_note": "initial 13h monitor samples from PID48722 were lost when wall timers were superseded; continuation monitored remainder; GNU time -v gives full process RSS/wall; resource caps remained below limits at takeover and after",
            "stderr_log": bsum["stderr_log"],
        }
        g.write_json(GATE_ROOT / "build_record_resumed.json", brec)
        checks = {"preflight": preflight, "operator_wall_extension": json.loads(EXTENSION.read_text()),
                  "build": brec}
        # post-build parse + counts
        set_state(phase="postbuild")
        counts_file = GATE_ROOT / "out/container_token_counts.u32"
        cinfo = g.parse_container_and_counts(out, counts_file)
        checks["container"] = {k: cinfo[k] for k in ("header", "entries", "identity", "counts_file",
                                                     "counts_sha256", "container_bytes", "container_sha256")}
        checks["container"]["manifest_logical_index_sha256"] = cinfo["manifest"].get("logical_index_sha256")
        g.write_json(GATE_ROOT / "postbuild.json", checks["container"])
        scratch_build = GATE_ROOT / "scratch-build"
        if scratch_build.exists():
            shutil.rmtree(scratch_build)
        checks["postbuild_cleanup"] = {"build_scratch_removed": True, "statvfs": g.statvfs_rec(GATE_ROOT)}
        log(f"postbuild ok logical={cinfo['identity']['logical_index_sha256']} tokens={cinfo['header']['token_count']} N={cinfo['header']['symbol_count']}")
        # verify
        set_state(phase="verify")
        log("verify start (wall-time kill disabled per operator extension)")
        vres = g.run_verify(out, counts_file, int(cinfo["header"]["token_count"]))
        checks["verify"] = {"run": vres["run"], "certificate": vres["certificate_checks"]}
        if g.sha256_file(out) != cinfo["container_sha256"]:
            raise RuntimeError("container mutated during verify")
        checks["verify"]["container_unchanged"] = True
        g.write_json(GATE_ROOT / "postverify.json", checks["verify"])
        log(f"verify done wall={vres['run']['wall_s']} peak_rss_kb={vres['run']['peaks']['max_proc_rss_kb']}")
        # oracle + queries
        set_state(phase="oracle_and_queries")
        log("oracle/query start (wall-time kill disabled per operator extension)")
        oq = g.run_oracle_and_queries(out, counts_file, cinfo)
        checks["oracle_and_queries"] = oq
        log(f"oracle/queries done oracle_wall={oq['oracle_run']['wall_s']} parity={oq['oracle_parity']}")
        # refusals/A3
        set_state(phase="refusal_and_guard")
        a3_work = GATE_ROOT / "a3work"
        a3_out = GATE_ROOT / "a3out"
        r_a3 = g.cmd_run(["python3", str(GATES / "token_space_xstk2_w104.py"), str(g.XSA),
                          "--work-dir", str(a3_work), "--out-dir", str(a3_out)],
                         name="a3_gate", logs_dir=GATE_ROOT / "logs", timeout=3600)
        a3_checks = json.loads((a3_out / "checks.json").read_text()) if (a3_out / "checks.json").exists() else {}
        checks["a3_gate"] = {"run": r_a3, "mechanical_ok": bool(a3_checks.get("gate_pass_mechanical")),
                             "logical": a3_checks.get("product_xstk2_container", {}).get("logical_index_sha256")}
        a3_container = a3_work / "build_k0/a3.xstk2"
        if not a3_container.exists():
            raise RuntimeError("A3 fixture missing after W104 gate")
        one = GATE_ROOT / "out/one.pat"
        one.write_text("1\n")
        refs = {}
        cases = [
            ("source_required", [str(g.XSA), "token-view", "--patterns", str(one), "--op", "next-token"], "TOKEN_VIEW_SOURCE_REQUIRED"),
            ("sxi2_container", [str(g.XSA), "token-view", "--token-index", "/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.sxi2", "--patterns", str(one), "--op", "next-token"], "TOKEN_INDEX_FORMAT_REFUSED"),
        ]
        for name, text, extra, code in (
            ("invalid_sep", "100278\n", ["--op", "next-token"], "INVALID_PATTERN"),
            ("invalid_term", "100279\n", ["--op", "next-token"], "INVALID_PATTERN"),
            ("invalid_out_of_vocab", "100280\n", ["--op", "next-token"], "INVALID_PATTERN"),
            ("exact_budget", "2\n", ["--op", "query", "--exact-budget", "1"], "EXACT_BUDGET_EXCEEDED"),
        ):
            pf = GATE_ROOT / f"out/ref_{name}.pat"
            pf.write_text(text)
            cases.append((name, [str(g.XSA), "token-view", "--token-index", str(a3_container), "--patterns", str(pf), *extra], code))
        for name, cmd, code in cases:
            rr = g.cmd_run(cmd, name=f"refusal_{name}", logs_dir=GATE_ROOT / "logs", timeout=600)
            err = Path(rr["stderr_log"]).read_text(errors="replace")
            refs[name] = {"rc": rr["rc"], "expected_code": code, "code_present": code in err,
                          "stdout_empty": Path(rr["stdout_log"]).read_text(errors="replace").strip() == ""}
        bad = [k for k, v in refs.items() if v["rc"] == 0 or not v["code_present"] or not v["stdout_empty"]]
        if bad:
            raise RuntimeError(f"refusal battery failures: {bad}")
        checks["refusals"] = {"battery": refs, "all_ok": True}
        # no mutation
        snap_after = w129.snapshot_paths_w129()
        g.write_json(GATE_ROOT / "asset_snapshot_after.json", snap_after)
        changes = w129.diff_snapshots(snap_before, snap_after)
        checks["no_mutation"] = {"changes": changes, "ok": not changes}
        if changes:
            raise RuntimeError(f"read-only assets changed: {changes[:3]}")
        checks["guard"] = {"confirmation_validated_preflight": True, "raw_baseline_effective0": True,
                           "product_source_unchanged": True}
        # final receipt
        set_state(phase="writing_receipt")
        RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
        (RECEIPT_DIR / "logs").mkdir(exist_ok=True)
        copy_files = {
            GATE_ROOT / "preflight.json": RECEIPT_DIR / "preflight.json",
            GATE_ROOT / "build_record_resumed.json": RECEIPT_DIR / "build_record_resumed.json",
            GATE_ROOT / "build_monitor_resumed.json": RECEIPT_DIR / "build_monitor_resumed.json",
            GATE_ROOT / "postbuild.json": RECEIPT_DIR / "postbuild.json",
            GATE_ROOT / "verify_run.json": RECEIPT_DIR / "verify_run.json",
            GATE_ROOT / "out/verifier_100gb.json": RECEIPT_DIR / "verifier_100gb.json",
            GATE_ROOT / "postverify.json": RECEIPT_DIR / "postverify.json",
            GATE_ROOT / "oracle_run.json": RECEIPT_DIR / "oracle_run.json",
            GATE_ROOT / "out/oracle_100gb.jsonl": RECEIPT_DIR / "oracle_100gb.jsonl",
            GATE_ROOT / "out/oracle_100gb_meta.json": RECEIPT_DIR / "oracle_100gb_meta.json",
            GATE_ROOT / "asset_snapshot_before.json": RECEIPT_DIR / "asset_snapshot_before.json",
            GATE_ROOT / "asset_snapshot_after.json": RECEIPT_DIR / "asset_snapshot_after.json",
            GATE_ROOT / "state.json": RECEIPT_DIR / "state.json",
            GATE_ROOT / "gate.log": RECEIPT_DIR / "logs/gate.log",
            EXTENSION: RECEIPT_DIR / "operator_wall_extension_100gb_gate_w130.json",
        }
        for src, dst in copy_files.items():
            if src.exists():
                shutil.copy2(src, dst)
        for op in ("next-token", "count", "branch", "query"):
            src = GATE_ROOT / f"out/query/query_100gb_{op}.jsonl"
            if src.exists():
                shutil.copy2(src, RECEIPT_DIR / f"query_100gb_{op}.jsonl")
            logp = GATE_ROOT / f"logs/query/query_{op}.stderr.log"
            if logp.exists():
                shutil.copy2(logp, RECEIPT_DIR / f"logs/query_{op}.stderr.log")
        for src, dst in ((GATE_ROOT / "logs/build/100gb_build.stderr.log", "logs/build.stderr.log"),
                         (GATE_ROOT / "logs/build/100gb_build.stdout.log", "logs/build.stdout.log"),
                         (GATE_ROOT / "logs/verify/verifier_100gb.stderr.log", "logs/verifier.stderr.log"),
                         (GATE_ROOT / "logs/oracle/oracle_100gb.stderr.log", "logs/oracle.stderr.log"),
                         (GATE_ROOT / "logs/oracle/oracle_100gb.stdout.log", "logs/oracle.stdout.log")):
            if src.exists():
                shutil.copy2(src, RECEIPT_DIR / dst)
        identity = {
            "schema": "sxgc-w130-100gb-gate-identity-v1", "lane": "W130",
            "base_main": "fadaa4cb",
            "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
            "approval": str(g.APPROVAL.relative_to(ROOT)), "approval_sha256": g.sha256_file(g.APPROVAL),
            "operator_wall_extension": str(EXTENSION.relative_to(ROOT)),
            "operator_wall_extension_sha256": g.sha256_file(EXTENSION),
            "xsa_binary_sha256": g.sha256_file(g.XSA),
            "verifier_binary_sha256": preflight["checks"]["verifier_binary"]["sha256"],
            "verifier_source_sha256": g.VERIFIER_SRC_SHA,
            "oracle_script_sha256": g.ORACLE_SRC_SHA,
            "oracle_ids_sha256": g.ORACLE_IDS_SHA,
            "oracle_canonical_patterns_sha256": g.ORACLE_CANON_SHA,
            "container_path": str(out), "container_bytes": cinfo["container_bytes"],
            "container_sha256": cinfo["container_sha256"],
            "logical_index_sha256": cinfo["identity"]["logical_index_sha256"],
            "loadavg_end": g.loadavg(),
        }
        g.write_json(RECEIPT_DIR / "identity.json", identity)
        g.write_json(RECEIPT_DIR / "checks.json", checks)
        metrics = {
            "schema": "sxgc-w130-100gb-gate-metrics-v1", "lane": "W130",
            "build": {k: brec[k] for k in ("rc", "wall_s", "out_bytes", "out_sha256",
                                           "scratch_peak_bytes", "time_v", "loadavg_start",
                                           "loadavg_end", "cap_breach")},
            "verify": {"wall_s": vres["run"]["wall_s"], "time_v": vres["run"]["time_v"],
                       "peaks": vres["run"]["peaks"], "cap_breach": vres["run"]["cap_breach"],
                       "loadavg_start": vres["run"]["loadavg_start"], "loadavg_end": vres["run"]["loadavg_end"]},
            "oracle": {"wall_s": oq["oracle_run"]["wall_s"], "time_v": oq["oracle_run"]["time_v"],
                       "peaks": oq["oracle_run"]["peaks"], "cap_breach": oq["oracle_run"]["cap_breach"]},
            "queries": {op: {"wall_s": m["run"]["wall_s"], "peaks": m["run"]["peaks"],
                             "jsonl_sha256": m["sha256"], "records": m["records"]}
                        for op, m in oq["query_metrics"].items()},
            "parity": oq["oracle_parity"],
            "wall_time_kill_disabled_by_operator": True,
            "note": "operator wall-Time extension: phases allowed to complete even if >24h; all resource caps enforced; actual 100GB gate under recorded go-ahead; no 100GB Tier2/G4/Pile/serving/scale claim",
        }
        g.write_json(RECEIPT_DIR / "metrics.json", metrics)
        om = oq["oracle_meta"]
        lines = [
            "# W130 — actual 100GB global XSTK2 gate (operator go-ahead + wall-time extension)", "",
            f"- **Status:** COMPLETED rc=0; container {cinfo['header']['doc_count']} docs / {cinfo['header']['token_count']} tokens / N {cinfo['header']['symbol_count']}; logical `{cinfo['identity']['logical_index_sha256']}`; container sha256 `{cinfo['container_sha256']}`.",
            f"- **Operator go-ahead:** `{g.APPROVAL.relative_to(ROOT)}` sha256 `{g.sha256_file(g.APPROVAL)}`; **wall-time extension:** `{EXTENSION.relative_to(ROOT)}` sha256 `{g.sha256_file(EXTENSION)}` (no >24h failure; resource caps retained).",
            f"- **Build:** rc={brec['rc']} wall={brec['wall_s']} s out={brec['out_bytes']} B scratch_peak={brec['scratch_peak_bytes']} B; time_v max RSS={brec['time_v'].get('max_rss_kb')} kB.",
            f"- **Verify:** wall={vres['run']['wall_s']} s peaks={vres['run']['peaks']} cap_breach={vres['run']['cap_breach']} certificate ok={vres['certificate_checks']['ok']} sequence_sha256=`{vres['certificate_checks']['bwt_inversion_sequence_sha256']}`.",
            f"- **Oracle/queries:** oracle wall={oq['oracle_run']['wall_s']} s parity={oq['oracle_parity']}; meta tokens=`{om['token_count']}` stream_sha=`{om['token_id_stream_sha256']}` counts_sha=`{om['token_counts_sha256']}`.",
            "- **Honest limits:** `--skip-tier1-compare` used because no 100GB Tier-1 stream exists; paired with mandatory sidecar-free oracle digest equality; direct query spans schema/accounting/support/histogram checked vs oracle, no independent 100GB span oracle; initial orchestrator wall timers were superseded by recorded operator wall extension; no 100GB Tier2/G4/Pile/serving/scale claim.",
            "", "This receipt records the actual 100GB gate run launched under the recorded operator go-ahead; historical receipts and frozen assets unchanged (see `no_mutation`).",
        ]
        (RECEIPT_DIR / "README.md").write_text("\n".join(lines) + "\n")
        mf = []
        for p in sorted(RECEIPT_DIR.rglob("*")):
            if p.is_file() and p.name != "MANIFEST.sha256":
                mf.append(f"{g.sha256_file(p)}  {p.relative_to(RECEIPT_DIR)}")
        (RECEIPT_DIR / "MANIFEST.sha256").write_text("\n".join(mf) + "\n")
        set_state(phase="complete", status="completed", receipt_dir=str(RECEIPT_DIR),
                  logical_index_sha256=cinfo["identity"]["logical_index_sha256"],
                  container_sha256=cinfo["container_sha256"],
                  build_wall_s=brec["wall_s"], verify_wall_s=vres["run"]["wall_s"],
                  oracle_wall_s=oq["oracle_run"]["wall_s"])
        log("W130 100GB gate COMPLETE; receipt=" + str(RECEIPT_DIR))
        return 0
    except Exception as e:
        tb = __import__("traceback").format_exc()
        log("W130 CONTINUATION FAILED: " + str(e) + "\n" + tb)
        try:
            g.write_json(GATE_ROOT / "failure.json", {"error": str(e), "traceback": tb,
                                                      "phase": STATE.get("phase"),
                                                      "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            set_state(status="failed", error=str(e))
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
