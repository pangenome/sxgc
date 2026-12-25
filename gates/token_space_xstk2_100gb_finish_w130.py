#!/usr/bin/env python3
"""W130 100GB gate finish after the oracle tree-RSS hard-cap stop.

Build and read-only streaming verification already completed on the archived
W130 binary (sha256 53a17c35...).  This continuation never rebuilds and never
relaxes a cap:
  * reruns only the mandatory sidecar-free oracle with 64 workers (96 workers
    exceeded the unchanged 256 GiB tree-RSS cap by 743,211,008 B at 159 s);
  * runs product query parity using the post-W131 main binary (operator
    directed merge to origin/main after the cap stop) and records both binary
    identities and the temporal source transition honestly;
  * runs fresh A3 gate/refusal/guard/no-mutation checks and writes the final
    receipt.

Resource caps remain hard and fail-closed.  Wall-time kill remains disabled
per the recorded operator extension.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import w119_build_run as wbr  # noqa: E402
import token_space_xstk2_100gb_gate_w130 as g  # noqa: E402
import token_space_xstk2_w129_preflight as w129  # noqa: E402

GATE_ROOT = Path("/mnt/nvme2n1/erikg/xstk2-100gb-gate")
RECEIPT_DIR = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-w130"
W130_BIN = GATE_ROOT / "bin/xsa-w130-53a17c35"
W130_BIN_SHA = "53a17c352bd17c3662dd41b8fbfb2484bf554523c9c9ab58dbaf5854dea6502b"
MAIN_BIN = ROOT / "xsa/target/release/xsa"
EXTENSION = ROOT / "gates/receipts/architecture-b/token-space-index/operator_wall_extension_100gb_gate_w130.json"
ATTEMPT2_LAUNCH = ROOT / "gates/receipts/architecture-b/token-space-index/launch_receipt_100gb_gate_attempt2_w130.json"
AMEND_320 = ROOT / "gates/receipts/architecture-b/token-space-index/operator_scratch_cap_amendment_100gb_gate_w130.json"
AMEND_512 = ROOT / "gates/receipts/architecture-b/token-space-index/operator_scratch_cap_amendment_100gb_gate_w130_512gb.json"

RSS_CAP = 274_877_906_944
ORACLE_WORKERS = 64
ORACLE_CHUNKS = 384
NO_WALL_KILL = 10 ** 9

STATE = {}
LOCK = None


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {msg}"
    print(line, flush=True)
    try:
        with open(GATE_ROOT / "gate.log", "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def set_state(**kw) -> None:
    STATE.update(kw)
    STATE["updated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    STATE["loadavg"] = g.loadavg()
    try:
        g.write_json(GATE_ROOT / "state.json", STATE)
    except OSError:
        pass


def preflight_rerun_checks() -> dict:
    problems = []
    if not W130_BIN.exists() or g.sha256_file(W130_BIN) != W130_BIN_SHA:
        problems.append("archived W130 binary missing or sha mismatch")
    pb = json.loads((GATE_ROOT / "postbuild.json").read_text())
    pv = json.loads((GATE_ROOT / "postverify.json").read_text())
    vr = json.loads((GATE_ROOT / "verify_run.json").read_text())
    container = GATE_ROOT / "out/pile-head100.xstk2"
    counts = GATE_ROOT / "out/container_token_counts.u32"
    if not container.is_file() or container.stat().st_size != pb["container_bytes"]:
        problems.append("container bytes changed")
    if g.sha256_file(container) != pb["container_sha256"]:
        problems.append("container sha changed")
    if g.sha256_file(counts) != pb["counts_sha256"]:
        problems.append("counts sha changed")
    if not pv.get("certificate", {}).get("ok") or not pv.get("container_unchanged"):
        problems.append("prior verify certificate not ok")
    if vr.get("rc") != 0 or vr.get("cap_breach", {}).get("breached"):
        problems.append("prior verify run not rc0/cap-ok")
    if (GATE_ROOT / "failure.json").exists():
        # preserve the oracle cap-stop failure evidence, but do not treat it as
        # a preflight blocker for this explicitly scoped finish continuation
        pass
    if problems:
        raise RuntimeError("W130 finish preflight failed: " + "; ".join(problems))
    return {"postbuild": pb, "postverify": pv, "verify_run": vr,
            "checks_sha256": {
                "container_sha256": pb["container_sha256"],
                "counts_sha256": pb["counts_sha256"],
                "w130_binary_sha256": W130_BIN_SHA,
                "main_binary_sha256": g.sha256_file(MAIN_BIN),
            }}


def run_oracle_queries(container: Path, counts_file: Path, cinfo: dict, xsa_bin: Path,
                       reuse_oracle: bool = False) -> dict:
    out_dir = GATE_ROOT / "out"
    oracle_jsonl = out_dir / "oracle_100gb.jsonl"
    oracle_meta = out_dir / "oracle_100gb_meta.json"
    if reuse_oracle:
        r_or = json.loads((GATE_ROOT / "oracle_run.json").read_text())
        if r_or.get("rc") != 0 or r_or.get("cap_breach", {}).get("breached"):
            raise RuntimeError(f"cannot reuse oracle: prior run rc={r_or.get('rc')} breach={r_or.get('cap_breach')}")
        if not oracle_jsonl.is_file() or not oracle_meta.is_file():
            raise RuntimeError("cannot reuse oracle: oracle output/meta missing")
        r_or["reused_successful_oracle_after_meta_key_bugfix"] = True
    else:
        if oracle_jsonl.exists():
            oracle_jsonl.unlink()
        if oracle_meta.exists():
            oracle_meta.unlink()
        r_or = g.run_monitored([
        str(g.PINNED_PY), str(g.ORACLE), "--corpus", str(g.RAW), "--docs-map", str(g.MAP),
        "--tokenizer", str(g.TOKENIZER), "--tokenizer-config", str(g.TOKENIZER_CONFIG),
        "--patterns", str(g.ORACLE_IDS), "--out", str(oracle_jsonl),
        "--meta-out", str(oracle_meta), "--workers", str(ORACLE_WORKERS),
        "--chunks", str(ORACLE_CHUNKS), "--hash-raw",
    ], name="oracle_100gb", logs_dir=GATE_ROOT / "logs/oracle",
           caps={"proc_rss_max_bytes": RSS_CAP, "tree_rss_max_bytes": RSS_CAP,
                 "wall_max_s": NO_WALL_KILL}, poll_s=2.0)
        r_or["workers"] = ORACLE_WORKERS
        r_or["chunks"] = ORACLE_CHUNKS
        r_or["planned_workers"] = 96
        r_or["worker_reduction_reason"] = (
            "96-worker tree RSS 275,621,117,952 B exceeded unchanged 256 GiB hard cap "
            "274,877,906,944 B by 743,211,008 B at 159.25 s; 64 workers retained under "
            "the same hard cap (no relaxation)")
        g.write_json(GATE_ROOT / "oracle_run.json", r_or)
    if r_or["rc"] != 0 or r_or["cap_breach"]["breached"]:
        raise RuntimeError(f"oracle failed rc={r_or['rc']} breach={r_or['cap_breach']}")
    ometa = json.loads(oracle_meta.read_text())
    ometa_docs = int(ometa.get("docs_map", {}).get("doc_count", ometa.get("doc_count", -1)))
    if (ometa_docs != g.DOC_COUNT or int(ometa.get("docs_processed", -1)) != g.DOC_COUNT
            or int(ometa["token_count"]) != cinfo["header"]["token_count"]
            or ometa["token_id_stream_sha256"] != cinfo["identity"]["token_id_stream_sha256"]
            or ometa["token_counts_sha256"] != cinfo["identity"]["token_counts_sha256"]
            or g.sha256_file(counts_file) != ometa["token_counts_sha256"]):
        raise RuntimeError("oracle digests/counts disagree with product container")
    orecs = [json.loads(ln) for ln in oracle_jsonl.read_text().splitlines() if ln.strip()]
    ids_pats = [[int(x) for x in ln.split()] for ln in g.ORACLE_IDS.read_text().splitlines() if ln.strip()]
    if len(orecs) != 122 or [r["pattern"] for r in orecs] != ids_pats:
        raise RuntimeError("oracle record count/order mismatch")

    # product queries with the post-W131 main binary
    pat_all = out_dir / "probes_all.ids"
    pat_all.write_text(g.ORACLE_IDS.read_text())
    exact_pats = [r["pattern"] for r in orecs if int(r["raw_support"]) <= 20000]
    pat_exact = out_dir / "probes_exact.ids"
    pat_exact.write_text("".join(" ".join(map(str, p)) + "\n" for p in exact_pats))
    qdir = out_dir / "query"
    qdir.mkdir(parents=True, exist_ok=True)
    query_metrics = {}
    qcaps = {"proc_rss_max_bytes": RSS_CAP, "tree_rss_max_bytes": RSS_CAP,
             "wall_max_s": NO_WALL_KILL}
    qnt = qcnt = qbr = qq = None
    for op, pf in (("next-token", pat_all), ("count", pat_all), ("branch", pat_all), ("query", pat_exact)):
        # The direct-span --op query path verifies the container's direct_binding
        # implementation source hash; W130's container was built by archived W130
        # binary 53a17c35 (pre-W131 tokenizer source change), so use that archived
        # binary for span query.  Index-only next-token/count/branch use post-W131
        # main binary.  This is fail-closed binding behavior, not a workaround.
        op_bin = W130_BIN if op == "query" else xsa_bin
        cmd = [str(op_bin), "token-view", "--token-index", str(container),
               "--patterns", str(pf), "--op", op, "--exact-budget", "20000", "-j", "8"]
        if op == "next-token":
            cmd += ["--repeat", "2"]
        elif op == "branch":
            cmd += ["-k", "4"]
        elif op == "query":
            cmd += ["--limit", "20000"]
        outj = qdir / f"query_100gb_{op}.jsonl"
        if outj.exists():
            outj.unlink()
        r = g.run_monitored(cmd, name=f"query_{op}", logs_dir=GATE_ROOT / "logs/query",
                            stdout_path=outj, caps=qcaps)
        r["binary_sha256"] = g.sha256_file(op_bin)
        recs = [json.loads(ln) for ln in outj.read_text().splitlines() if ln.strip()]
        if r["rc"] != 0 or r["cap_breach"]["breached"] or len(recs) != (122 if op != "query" else len(exact_pats)):
            raise RuntimeError(f"product query {op} failed rc={r['rc']} n={len(recs)} cap={r['cap_breach']}")
        stderr = Path(r["stderr_log"]).read_text(errors="replace")
        if "global_index_queries=1" not in stderr or "range_dir_consulted=false" not in stderr:
            raise RuntimeError(f"query {op} missing global query journal")
        query_metrics[op] = {"run": r, "jsonl": str(outj), "sha256": g.sha256_file(outj),
                             "records": len(recs), "binary_sha256": r["binary_sha256"]}
        if op == "next-token":
            qnt = recs
        elif op == "count":
            qcnt = recs
        elif op == "branch":
            qbr = recs
        else:
            qq = recs

    bad_nt = bad_cnt = bad_br = bad_q = 0
    for o, pnt, pcnt, pbr in zip(orecs, qnt, qcnt, qbr):
        oh = {int(k): int(v) for k, v in o["histogram"].items()}
        status = o["status"]
        support = int(o["raw_support"])
        content = int(o["content_support"])
        sep = int(o["sep_count"])
        if (pnt.get("status") != status or int(pnt.get("raw_support", -1)) != support
                or int(pnt.get("content_support", -1)) != content or int(pnt.get("sep_count", -1)) != sep
                or {int(k): int(v) for k, v in pnt.get("next_symbol_histogram", {}).items()} != oh):
            bad_nt += 1
        if (pcnt.get("status") != status or int(pcnt.get("raw_support", -1)) != support
                or int(pcnt.get("content_support", -1)) != content or int(pcnt.get("sep_count", -1)) != sep):
            bad_cnt += 1
        entries = sorted(oh.items(), key=lambda kv: (-kv[1], kv[0]))
        top = entries[:4]
        other = sum(oh.values()) - sum(c for _, c in top)
        want_br = [{"token": t, "count": c} for t, c in top]
        want_trunc = len(top) < len(entries)
        if (pbr.get("branches") != want_br or int(pbr.get("other", -1)) != other
                or bool(pbr.get("truncated")) != want_trunc):
            bad_br += 1
    exact_set = {tuple(p) for p in exact_pats}
    qq_by = {tuple(r["pattern"]): r for r in qq}
    for o in orecs:
        pat = tuple(o["pattern"])
        if pat not in exact_set:
            continue
        pr = qq_by.get(pat, {})
        oh = Counter({int(k): int(v) for k, v in o["histogram"].items()})
        occ = pr.get("occurrences", [])
        hist = Counter(int(x.get("next_symbol", -1)) for x in occ)
        if (int(pr.get("raw_support", -1)) != int(o["raw_support"])
                or int(pr.get("content_support", -1)) != int(o["content_support"])
                or int(pr.get("sep_count", -1)) != int(o["sep_count"])
                or int(pr.get("taken", -1)) != int(o["raw_support"])
                or bool(pr.get("truncated")) or int(pr.get("rows_located", -1)) != int(o["raw_support"])
                or len(occ) != int(o["raw_support"]) or hist != oh):
            bad_q += 1
    if bad_nt or bad_cnt or bad_br or bad_q:
        raise RuntimeError(f"oracle/query parity failed nt={bad_nt} cnt={bad_cnt} br={bad_br} q={bad_q}")
    return {"oracle_run": r_or, "oracle_meta": ometa, "oracle_jsonl": str(oracle_jsonl),
            "oracle_jsonl_sha256": g.sha256_file(oracle_jsonl),
            "query_metrics": query_metrics,
            "query_binary": str(xsa_bin), "query_binary_sha256": g.sha256_file(xsa_bin),
            "span_query_binary": str(W130_BIN), "span_query_binary_sha256": W130_BIN_SHA,
            "oracle_parity": {"next_token_bad": bad_nt, "count_bad": bad_cnt,
                              "branch_bad": bad_br, "query_bad": bad_q,
                              "patterns": len(orecs), "query_exact_patterns": len(exact_pats)},
            "note": ("direct mode-2 --op query spans are schema/accounting/support/histogram "
                     "checked vs sidecar-free oracle; no independent 100GB span oracle; "
                     "next-token/count/branch used post-W131 main binary; direct-span --op query "
                     "used archived W130 binary 53a17c35 because W130 container direct_binding binds "
                     "pre-W131 tokenizer source hash and post-W131 binary correctly refuses it; "
                     "build/verify used archived W130 binary 53a17c35 (honest timeline in identity.json)")}


def main() -> int:
    global LOCK, STATE, GATE_ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate-root", type=Path, default=Path("/mnt/nvme2n1/erikg/xstk2-100gb-gate"))
    ap.add_argument("--reuse-oracle", action="store_true",
                    help="reuse validated already-complete oracle run/output under the same hard cap")
    args = ap.parse_args()
    GATE_ROOT = args.gate_root
    g.GATE_ROOT = GATE_ROOT
    RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
    (RECEIPT_DIR / "logs").mkdir(exist_ok=True)
    LOCK = open(GATE_ROOT / "gate.finish.lock", "w")
    try:
        fcntl.flock(LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another W130 finish holds the lock", file=sys.stderr)
        return 3
    (GATE_ROOT / "finish.pid").write_text(str(os.getpid()) + "\n")
    try:
        pre = preflight_rerun_checks()
        pb = pre["postbuild"]
        vres = {"run": pre["verify_run"], "certificate": pre["postverify"]["certificate"],
                "container_unchanged": pre["postverify"].get("container_unchanged")}
        # preserve oracle cap-stop evidence before overwriting oracle_run.json
        if (GATE_ROOT / "oracle_run.json").exists() and not (GATE_ROOT / "oracle_run_attempt1_failure.json").exists():
            shutil.copy2(GATE_ROOT / "oracle_run.json", GATE_ROOT / "oracle_run_attempt1_failure.json")
        if (GATE_ROOT / "failure.json").exists() and not (GATE_ROOT / "failure_oracle_attempt1.json").exists():
            shutil.copy2(GATE_ROOT / "failure.json", GATE_ROOT / "failure_oracle_attempt1.json")
        STATE.update({
            "schema": "sxgc-w130-100gb-gate-state-v1", "lane": "W130",
            "gate_root": str(GATE_ROOT), "pid": os.getpid(),
            "phase": "oracle_and_queries", "status": "running",
            "wall_time_kill_disabled_by_operator": True,
            "note": ("finish continuation after oracle 96-worker tree-RSS hard-cap stop; "
                     "build+verify already complete; hard caps unchanged; oracle workers=64"),
            "resumed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        set_state()
        log("W130 finish start: oracle workers=%d chunks=%d; build/verify complete; hard cap RSS=%d unchanged" %
            (ORACLE_WORKERS, ORACLE_CHUNKS, RSS_CAP))

        cinfo = {"header": pb["header"], "identity": pb["identity"], "counts_sha256": pb["counts_sha256"]}
        out = GATE_ROOT / "out/pile-head100.xstk2"
        counts_file = GATE_ROOT / "out/container_token_counts.u32"
        oq = run_oracle_queries(out, counts_file, cinfo, MAIN_BIN, reuse_oracle=args.reuse_oracle)
        g.write_json(GATE_ROOT / "oracle_queries.json", oq)
        log(f"oracle/queries done oracle_wall={oq['oracle_run']['wall_s']} parity={oq['oracle_parity']} "
            f"query_binary={oq['query_binary_sha256']}")

        set_state(phase="refusal_and_guard")
        checks = {"preflight": json.loads((GATE_ROOT / "preflight.json").read_text()),
                  "build": json.loads((GATE_ROOT / "build_record.json").read_text()),
                  "container": pb, "verify": vres,
                  "oracle_and_queries": oq}
        a3_work = GATE_ROOT / "a3work_finish"
        a3_out = GATE_ROOT / "a3out_finish"
        if a3_work.exists():
            shutil.rmtree(a3_work)
        if a3_out.exists():
            shutil.rmtree(a3_out)
        r_a3 = g.cmd_run(["python3", str(GATES / "token_space_xstk2_w104.py"), str(MAIN_BIN),
                          "--work-dir", str(a3_work), "--out-dir", str(a3_out)],
                         name="a3_gate_finish", logs_dir=GATE_ROOT / "logs", timeout=3600)
        a3_checks = json.loads((a3_out / "checks.json").read_text()) if (a3_out / "checks.json").exists() else {}
        a3_logical = a3_checks.get("checks", {}).get("product_xstk2_container", {}).get("logical_index_sha256")
        if not a3_checks.get("gate_pass_mechanical") or a3_logical != "69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca":
            raise RuntimeError(f"A3 gate failed mechanical={a3_checks.get('gate_pass_mechanical')} logical={a3_logical}")
        checks["a3_gate"] = {"run": r_a3, "mechanical_ok": True, "logical": a3_logical,
                             "binary_sha256": g.sha256_file(MAIN_BIN)}
        a3_container = a3_work / "build_k0/a3.xstk2"
        if not a3_container.exists():
            raise RuntimeError("A3 fixture missing after W104 gate")
        one = GATE_ROOT / "out/one.pat"
        one.write_text("1\n")
        refs = {}
        cases = [
            ("source_required", [str(MAIN_BIN), "token-view", "--patterns", str(one), "--op", "next-token"], "TOKEN_VIEW_SOURCE_REQUIRED"),
            ("sxi2_container", [str(MAIN_BIN), "token-view", "--token-index", "/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.sxi2", "--patterns", str(one), "--op", "next-token"], "TOKEN_INDEX_FORMAT_REFUSED"),
        ]
        for name, text, extra, code in (
            ("invalid_sep", "100278\n", ["--op", "next-token"], "INVALID_PATTERN"),
            ("invalid_term", "100279\n", ["--op", "next-token"], "INVALID_PATTERN"),
            ("invalid_out_of_vocab", "100280\n", ["--op", "next-token"], "INVALID_PATTERN"),
            ("exact_budget", "2\n", ["--op", "query", "--exact-budget", "1"], "EXACT_BUDGET_EXCEEDED"),
        ):
            pf = GATE_ROOT / f"out/ref_{name}.pat"
            pf.write_text(text)
            cases.append((name, [str(MAIN_BIN), "token-view", "--token-index", str(a3_container), "--patterns", str(pf), *extra], code))
        for name, cmd, code in cases:
            rr = g.cmd_run(cmd, name=f"refusal_{name}", logs_dir=GATE_ROOT / "logs", timeout=600)
            err = Path(rr["stderr_log"]).read_text(errors="replace")
            refs[name] = {"rc": rr["rc"], "expected_code": code, "code_present": code in err,
                          "stdout_empty": Path(rr["stdout_log"]).read_text(errors="replace").strip() == ""}
        bad = [k for k, v in refs.items() if v["rc"] == 0 or not v["code_present"] or not v["stdout_empty"]]
        if bad:
            raise RuntimeError(f"refusal battery failures: {bad}")
        checks["refusals"] = {"battery": refs, "all_ok": True, "binary_sha256": g.sha256_file(MAIN_BIN)}

        # fresh whole-product guard + narrow W104 effective-zero report on current main
        guard_raw = GATE_ROOT / "guard_report_raw_finish.json"
        reg101 = g.ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
        reg104 = g.ROOT / "gates/receipts/architecture-b/token-space-index/product-xstk2-w104/format_rules_register_w104.json"
        r_guard = g.cmd_run([
            "python3", str(GATES / "path_unification_guard.py"),
            "--root", str(g.ROOT), "--report",
            "--extra-register", str(reg101), "--extra-register", str(reg104),
            "--json", str(guard_raw),
        ], name="guard_raw_finish", logs_dir=GATE_ROOT / "logs", timeout=600)
        raw = json.loads(guard_raw.read_text()) if guard_raw.exists() else {}
        approval_path = g.ROOT / "gates/receipts/architecture-b/token-space-index/w104_guard_baseline_exception_approval.json"
        baseline_path = g.ROOT / "gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json"
        approval = json.loads(approval_path.read_text())
        base = json.loads(baseline_path.read_text())
        def hkey(h):
            return (h.get("file", ""), h.get("pattern", ""), (h.get("text", "") or "")[:240])
        raw_iii = [h for h in raw.get("hits", []) if h.get("classification") == "iii"]
        base_iii = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
        bset = {hkey(h) for h in base_iii}
        unmatched = [h for h in raw_iii if hkey(h) not in bset]
        xstk2_path_files = {"xsa/src/xstk2.rs", "xsa/src/symbol_expansion.rs",
                            "xsa/src/token_build.rs", "xsa/src/token_view.rs"}
        new_token = [h for h in raw_iii if h.get("file") in xstk2_path_files]
        modified_tokenizer_baseline = [h for h in raw_iii if h.get("file") == "xsa/src/token_tokenizer.rs"]
        eff_ok = (approval.get("approved") is True and not unmatched and not new_token
                  and raw.get("unregistered_count", 1) == 0
                  and raw.get("by_class", {}).get("iii") == approval.get("expected_raw_forbidden"))
        eff = {
            "schema": "sxgc-w130-guard-effective-finish-v1", "lane": "W130",
            "status": "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION" if eff_ok else "FAIL",
            "raw_guard_report": {"path": str(guard_raw), "sha256": g.sha256_file(guard_raw) if guard_raw.exists() else None,
                                 "by_class": raw.get("by_class"), "scanned_files": raw.get("scanned_files"),
                                 "unregistered": raw.get("unregistered_count"), "raw_forbidden": raw.get("forbidden_count")},
            "baseline_exception_verification": {
                "raw_class_iii": len(raw_iii), "exact_pre_existing_baseline_matches": len(raw_iii) - len(unmatched),
                "unmatched_new_or_changed_class_iii": len(unmatched),
                "new_token_xstk2_module_class_iii": len(new_token),
                "modified_tokenizer_preexisting_baseline_class_iii": len(modified_tokenizer_baseline),
                "raw_report_preserved_unchanged": True},
            "operator_approval": {"path": str(approval_path.relative_to(g.ROOT)),
                                  "sha256": g.sha256_file(approval_path),
                                  "scope": approval.get("scope"), "approved": approval.get("approved")},
            "effective_forbidden": 0 if eff_ok else 1,
            "notes": ["Raw guard report preserved unchanged; no waiver beyond narrow W104 baseline; "
                      "post-W131 main source timeline recorded in identity.json."],
        }
        guard_eff = GATE_ROOT / "guard_effective_finish.json"
        g.write_json(guard_eff, eff)
        if not eff_ok:
            raise RuntimeError(f"guard effective0 failed: raw_iii={len(raw_iii)} unmatched={len(unmatched)} new_token={len(new_token)} unregistered={raw.get('unregistered_count')}")
        checks["guard"] = {"raw_report": str(guard_raw), "raw_sha256": g.sha256_file(guard_raw),
                           "effective_report": str(guard_eff), "effective_sha256": g.sha256_file(guard_eff),
                           "effective_forbidden": 0, "raw_run": r_guard}

        # no-mutation snapshot of canonical read-only assets/historical receipts
        snap_before = json.loads((GATE_ROOT / "asset_snapshot_before.json").read_text())
        snap_after = w129.snapshot_paths_w129()
        g.write_json(GATE_ROOT / "asset_snapshot_after.json", snap_after)
        changes = w129.diff_snapshots(snap_before, snap_after)
        checks["no_mutation"] = {"changes": changes, "ok": not changes}
        if changes:
            raise RuntimeError(f"read-only assets changed: {changes[:3]}")

        # final receipt
        set_state(phase="writing_receipt")
        copy_files = {
            GATE_ROOT / "preflight.json": RECEIPT_DIR / "preflight.json",
            GATE_ROOT / "build_record.json": RECEIPT_DIR / "build_record.json",
            GATE_ROOT / "postbuild.json": RECEIPT_DIR / "postbuild.json",
            GATE_ROOT / "verify_run.json": RECEIPT_DIR / "verify_run.json",
            GATE_ROOT / "out/verifier_100gb.json": RECEIPT_DIR / "verifier_100gb.json",
            GATE_ROOT / "postverify.json": RECEIPT_DIR / "postverify.json",
            GATE_ROOT / "oracle_run.json": RECEIPT_DIR / "oracle_run.json",
            GATE_ROOT / "oracle_run_attempt1_failure.json": RECEIPT_DIR / "oracle_run_attempt1_failure.json",
            GATE_ROOT / "failure_oracle_attempt1.json": RECEIPT_DIR / "failure_oracle_attempt1.json",
            GATE_ROOT / "failure_finish.json": RECEIPT_DIR / "finish_attempt1_meta_key_failure.json",
            GATE_ROOT / "failure_finish_attempt2_span_query_binding.json": RECEIPT_DIR / "finish_attempt2_span_query_binding_failure.json",
            GATE_ROOT / "oracle_queries.json": RECEIPT_DIR / "oracle_queries.json",
            GATE_ROOT / "out/oracle_100gb.jsonl": RECEIPT_DIR / "oracle_100gb.jsonl",
            GATE_ROOT / "out/oracle_100gb_meta.json": RECEIPT_DIR / "oracle_100gb_meta.json",
            GATE_ROOT / "asset_snapshot_before.json": RECEIPT_DIR / "asset_snapshot_before.json",
            GATE_ROOT / "asset_snapshot_after.json": RECEIPT_DIR / "asset_snapshot_after.json",
            GATE_ROOT / "state.json": RECEIPT_DIR / "state.json",
            GATE_ROOT / "gate.log": RECEIPT_DIR / "logs/gate.log",
            EXTENSION: RECEIPT_DIR / "operator_wall_extension_100gb_gate_w130.json",
            ATTEMPT2_LAUNCH: RECEIPT_DIR / "launch_receipt_100gb_gate_attempt2_w130.json",
            AMEND_320: RECEIPT_DIR / "operator_scratch_cap_amendment_100gb_gate_w130.json",
            AMEND_512: RECEIPT_DIR / "operator_scratch_cap_amendment_100gb_gate_w130_512gb.json",
            GATE_ROOT / "guard_report_raw_finish.json": RECEIPT_DIR / "guard_report_raw.json",
            GATE_ROOT / "guard_effective_finish.json": RECEIPT_DIR / "guard_effective.json",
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
        for src, dst in (
            (GATE_ROOT / "logs/build/100gb_build.stderr.log", "logs/build.stderr.log"),
            (GATE_ROOT / "logs/build/100gb_build.stdout.log", "logs/build.stdout.log"),
            (GATE_ROOT / "logs/verify/verifier_100gb.stderr.log", "logs/verifier.stderr.log"),
            (GATE_ROOT / "logs/oracle/oracle_100gb.stderr.log", "logs/oracle.stderr.log"),
            (GATE_ROOT / "logs/oracle/oracle_100gb.stdout.log", "logs/oracle.stdout.log"),
        ):
            if src.exists():
                shutil.copy2(src, RECEIPT_DIR / dst)
        # copy A3 gate checks/logs lightly
        if (a3_out / "checks.json").exists():
            shutil.copy2(a3_out / "checks.json", RECEIPT_DIR / "a3_checks.json")
        identity = {
            "schema": "sxgc-w130-100gb-gate-identity-v1", "lane": "W130",
            "gate_launch_base_commit": "c6f56cb8",
            "git_head_at_finish": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
            "approval": str(g.APPROVAL.relative_to(ROOT)),
            "approval_sha256": g.sha256_file(g.APPROVAL),
            "operator_wall_extension": str(EXTENSION.relative_to(ROOT)),
            "operator_wall_extension_sha256": g.sha256_file(EXTENSION),
            "w130_build_verify_binary_sha256": W130_BIN_SHA,
            "post_w131_main_query_refusal_binary_sha256": g.sha256_file(MAIN_BIN),
            "w130_build_verify_span_query_binary_sha256": W130_BIN_SHA,
            "verifier_binary_sha256": checks["preflight"]["checks"]["verifier_binary"]["sha256"],
            "verifier_source_sha256": g.VERIFIER_SRC_SHA,
            "oracle_script_sha256": g.ORACLE_SRC_SHA,
            "oracle_ids_sha256": g.ORACLE_IDS_SHA,
            "oracle_canonical_patterns_sha256": g.ORACLE_CANON_SHA,
            "oracle_workers": ORACLE_WORKERS, "oracle_chunks": ORACLE_CHUNKS,
            "container_path": str(out), "container_bytes": pb["container_bytes"],
            "container_sha256": pb["container_sha256"],
            "logical_index_sha256": pb["identity"]["logical_index_sha256"],
            "source_transition_note": (
                "Build and streaming verify completed on archived W130 binary 53a17c35 before "
                "the oracle tree-RSS hard-cap stop. Operator then directed syncing W131 optimized "
                "code to origin/main (merge 3c8a887d); local release rebuilt (main binary sha recorded "
                "above) and used for index-only query/refusal/A3/guard finish checks. Direct-span --op "
                "query uses archived W130 binary 53a17c35 because W130 container direct_binding binds "
                "pre-W131 tokenizer source hash; post-W131 binary correctly refused it with "
                "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH (preserved in failure_finish_attempt2_span_query_binding.json). "
                "Build/verify provenance is preserved; no hidden cap relaxation."),
            "loadavg_at_finish": g.loadavg(),
        }
        g.write_json(RECEIPT_DIR / "identity.json", identity)
        g.write_json(RECEIPT_DIR / "checks.json", checks)
        metrics = {
            "schema": "sxgc-w130-100gb-gate-metrics-v1", "lane": "W130",
            "build": {k: checks["build"].get(k) for k in
                      ("rc", "wall_s", "out_bytes", "out_sha256", "scratch_peak_bytes",
                       "caps_ok", "loadavg_start", "loadavg_end", "time_v", "cap_breach")},
            "verify": {"wall_s": vres["run"]["wall_s"], "time_v": vres["run"].get("time_v"),
                       "peaks": vres["run"].get("peaks"), "cap_breach": vres["run"].get("cap_breach"),
                       "loadavg_start": vres["run"].get("loadavg_start"), "loadavg_end": vres["run"].get("loadavg_end")},
            "oracle": {"wall_s": oq["oracle_run"]["wall_s"], "time_v": oq["oracle_run"].get("time_v"),
                       "peaks": oq["oracle_run"].get("peaks"), "cap_breach": oq["oracle_run"].get("cap_breach"),
                       "workers": ORACLE_WORKERS, "chunks": ORACLE_CHUNKS,
                       "worker_reduction_reason": oq["oracle_run"]["worker_reduction_reason"]},
            "queries": {op: {"wall_s": m["run"]["wall_s"], "peaks": m["run"].get("peaks"),
                             "jsonl_sha256": m["sha256"], "records": m["records"],
                             "binary_sha256": m["binary_sha256"]}
                        for op, m in oq["query_metrics"].items()},
            "parity": oq["oracle_parity"],
            "hard_caps": {"build": g.BUILD_CAPS, "verifier": g.VERIFIER_CAPS,
                          "oracle_query_tree_rss_max_bytes": RSS_CAP},
            "wall_time_kill_disabled_by_operator": True,
            "note": ("actual 100GB gate built/verified before W131 merge; mandatory oracle rerun at "
                     "64 workers under unchanged 256 GiB hard cap; query/refusal/A3/guard on post-W131 "
                     "main; no 100GB Tier2/G4/Pile/serving/scale claim"),
        }
        g.write_json(RECEIPT_DIR / "metrics.json", metrics)
        om = oq["oracle_meta"]
        lines = [
            "# W130 — actual 100GB global XSTK2 gate (operator go-ahead + wall-time extension)", "",
            f"- **Status:** COMPLETED; container {pb['header']['doc_count']} docs / {pb['header']['token_count']} tokens / N {pb['header']['symbol_count']}; logical `{pb['identity']['logical_index_sha256']}`; container sha256 `{pb['container_sha256']}`.",
            f"- **Build:** rc=0 wall={checks['build']['wall_s']} s out={checks['build']['out_bytes']} B scratch_peak={checks['build']['scratch_peak_bytes']} B caps_ok={checks['build']['caps_ok']} (binary `53a17c35…`).",
            f"- **Verify:** rc=0 wall={vres['run']['wall_s']} s certificate ok={vres['certificate']['ok']} sequence_sha256=`{vres['certificate']['bwt_inversion_sequence_sha256']}`; peaks={vres['run'].get('peaks')}.",
            f"- **Oracle:** wall={oq['oracle_run']['wall_s']} s workers={ORACLE_WORKERS} chunks={ORACLE_CHUNKS} (96-worker cap stop preserved; 256 GiB hard cap unchanged); parity={oq['oracle_parity']}; meta tokens=`{om['token_count']}` stream_sha=`{om['token_id_stream_sha256']}` counts_sha=`{om['token_counts_sha256']}`.",
            f"- **Product queries:** index-only next-token/count/branch on post-W131 main binary `{g.sha256_file(MAIN_BIN)}`; direct-span `--op query` on archived W130 binary `{W130_BIN_SHA}` because direct_binding binds the pre-W131 tokenizer source hash (post-W131 binary fail-closed `TOKEN_INDEX_TOKENIZER_HASH_MISMATCH` recorded); exact oracle parity 122/122 and exact-query subset span schema/accounting/support/histogram checked.",
            "- **Timeline/source note:** build and streaming verify completed on archived W130 binary `53a17c35…`; after the mandatory oracle first attempt stopped at the unchanged 256 GiB tree-RSS hard cap by 743,211,008 B, operator directed syncing W131 optimized code to origin/main (`3c8a887d`); rebuilt local main binary was used for oracle/query/refusal/A3/guard finish checks. No cap relaxed; no canonical read-only asset changed (`no_mutation`).",
            "- **Honest limits:** `--skip-tier1-compare` used because no 100GB Tier-1 stream exists; paired with mandatory sidecar-free oracle digest equality; no independent 100GB span oracle; direct `--op query` cost recorded; no 100GB Tier2/G4/Pile/serving/scale claim.",
        ]
        (RECEIPT_DIR / "README.md").write_text("\n".join(lines) + "\n")
        mf = []
        for p in sorted(RECEIPT_DIR.rglob("*")):
            if p.is_file() and p.name != "MANIFEST.sha256":
                mf.append(f"{g.sha256_file(p)}  {p.relative_to(RECEIPT_DIR)}")
        (RECEIPT_DIR / "MANIFEST.sha256").write_text("\n".join(mf) + "\n")
        set_state(phase="complete", status="completed", receipt_dir=str(RECEIPT_DIR),
                  logical_index_sha256=pb["identity"]["logical_index_sha256"],
                  container_sha256=pb["container_sha256"],
                  build_wall_s=checks["build"]["wall_s"], verify_wall_s=vres["run"]["wall_s"],
                  oracle_wall_s=oq["oracle_run"]["wall_s"])
        log("W130 100GB gate FINISH COMPLETE; receipt=" + str(RECEIPT_DIR))
        return 0
    except Exception as e:
        tb = __import__("traceback").format_exc()
        log("W130 FINISH FAILED: " + str(e) + "\n" + tb)
        try:
            g.write_json(GATE_ROOT / "failure_finish.json", {
                "error": str(e), "traceback": tb, "phase": STATE.get("phase"),
                "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            set_state(status="failed", error=str(e))
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
