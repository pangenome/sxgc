#!/usr/bin/env python3
"""W131 100GB fresh container: fast product query parity under hard caps.

Runs next-token/count/branch/query with the rebuilt W131 main binary on the
fresh W131 container and checks semantic parity against the accepted W130
sidecar-free oracle (same exact token stream/counts as fresh container).
No verifier/oracle rerun; read-only container/raw/map/tokenizer.
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import token_space_xstk2_100gb_gate_w130 as g  # noqa: E402

GATE_ROOT = Path("/mnt/nvme2n1/erikg/xstk2-100gb-w131")
XSA = ROOT / "xsa/target/release/xsa"
W130_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-w130"
ORACLE_JSONL = W130_RECEIPT / "oracle_100gb.jsonl"
ORACLE_IDS = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids"
CONTAINER = GATE_ROOT / "out/pile-head100.xstk2"
RSS_CAP = 274_877_906_944
NO_WALL_KILL = 10 ** 9


def sha(p: Path) -> str:
    return g.sha256_file(p)


def main() -> int:
    out_dir = GATE_ROOT / "out/query_w131"
    out_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = GATE_ROOT / "logs/query_w131"
    logs_dir.mkdir(parents=True, exist_ok=True)
    state = {"schema": "sxgc-w131-100gb-query-validation-v1", "lane": "W131-100GB",
             "phase": "query", "status": "running",
             "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "binary_sha256": sha(XSA), "container_sha256": sha(CONTAINER)}
    (GATE_ROOT / "query_state.json").write_text(json.dumps(state, indent=1) + "\n")
    try:
        orecs = [json.loads(ln) for ln in ORACLE_JSONL.read_text().splitlines() if ln.strip()]
        ids_pats = [[int(x) for x in ln.split()] for ln in ORACLE_IDS.read_text().splitlines() if ln.strip()]
        if len(orecs) != 122 or [r["pattern"] for r in orecs] != ids_pats:
            raise RuntimeError("oracle record count/order mismatch")
        pat_all = out_dir / "probes_all.ids"
        pat_all.write_text(ORACLE_IDS.read_text())
        exact_pats = [r["pattern"] for r in orecs if int(r["raw_support"]) <= 20000]
        pat_exact = out_dir / "probes_exact.ids"
        pat_exact.write_text("".join(" ".join(map(str, p)) + "\n" for p in exact_pats))
        qcaps = {"proc_rss_max_bytes": RSS_CAP, "tree_rss_max_bytes": RSS_CAP,
                 "wall_max_s": NO_WALL_KILL}
        metrics = {}
        qnt = qcnt = qbr = qq = None
        for op, pf in (("next-token", pat_all), ("count", pat_all), ("branch", pat_all), ("query", pat_exact)):
            cmd = [str(XSA), "token-view", "--token-index", str(CONTAINER),
                   "--patterns", str(pf), "--op", op, "--exact-budget", "20000", "-j", "8"]
            if op == "next-token":
                cmd += ["--repeat", "2"]
            elif op == "branch":
                cmd += ["-k", "4"]
            elif op == "query":
                cmd += ["--limit", "20000"]
            outj = out_dir / f"query_100gb_{op}.jsonl"
            if outj.exists():
                outj.unlink()
            r = g.run_monitored(cmd, name=f"query_{op}", logs_dir=logs_dir,
                                stdout_path=outj, caps=qcaps)
            recs = [json.loads(ln) for ln in outj.read_text().splitlines() if ln.strip()]
            if r["rc"] != 0 or r["cap_breach"]["breached"] or len(recs) != (122 if op != "query" else len(exact_pats)):
                raise RuntimeError(f"query {op} failed rc={r['rc']} n={len(recs)} cap={r['cap_breach']}")
            stderr = Path(r["stderr_log"]).read_text(errors="replace")
            if "global_index_queries=1" not in stderr or "range_dir_consulted=false" not in stderr:
                raise RuntimeError(f"query {op} missing global journal")
            if op == "query" and "span_source=direct_tokenizer" not in stderr:
                raise RuntimeError("query did not use direct_tokenizer span source")
            metrics[op] = {"run": r, "jsonl": str(outj), "sha256": sha(outj), "records": len(recs)}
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
            status = o["status"]; support = int(o["raw_support"])
            content = int(o["content_support"]); sep = int(o["sep_count"])
            if (pnt.get("status") != status or int(pnt.get("raw_support", -1)) != support
                    or int(pnt.get("content_support", -1)) != content or int(pnt.get("sep_count", -1)) != sep
                    or {int(k): int(v) for k, v in pnt.get("next_symbol_histogram", {}).items()} != oh):
                bad_nt += 1
            if (pcnt.get("status") != status or int(pcnt.get("raw_support", -1)) != support
                    or int(pcnt.get("content_support", -1)) != content or int(pcnt.get("sep_count", -1)) != sep):
                bad_cnt += 1
            entries = sorted(oh.items(), key=lambda kv: (-kv[1], kv[0]))
            top = entries[:4]; other = sum(oh.values()) - sum(c for _, c in top)
            want_br = [{"token": t, "count": c} for t, c in top]
            if (pbr.get("branches") != want_br or int(pbr.get("other", -1)) != other
                    or bool(pbr.get("truncated")) != (len(top) < len(entries))):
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
                    or bool(pr.get("truncated"))
                    or int(pr.get("rows_located", -1)) != int(o["raw_support"])
                    or len(occ) != int(o["raw_support"]) or hist != oh):
                bad_q += 1
        if bad_nt or bad_cnt or bad_br or bad_q:
            raise RuntimeError(f"parity failed nt={bad_nt} cnt={bad_cnt} br={bad_br} q={bad_q}")
        out = {"schema": "sxgc-w131-100gb-query-validation-result-v1",
               "binary_sha256": sha(XSA), "container_sha256": sha(CONTAINER),
               "queries": {op: {"wall_s": m["run"]["wall_s"],
                                "max_rss_kb": m["run"]["peaks"]["max_proc_rss_kb"],
                                "tree_rss_kb": m["run"]["peaks"]["tree_rss_kb"],
                                "records": m["records"], "sha256": m["sha256"]}
                           for op, m in metrics.items()},
               "parity": {"next_token_bad": bad_nt, "count_bad": bad_cnt,
                          "branch_bad": bad_br, "query_bad": bad_q,
                          "patterns": len(orecs), "query_exact_patterns": len(exact_pats)},
               "all_ok": True}
        (GATE_ROOT / "queries_validation.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
        state.update(phase="complete", status="completed", parity=out["parity"],
                     updated_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        (GATE_ROOT / "query_state.json").write_text(json.dumps(state, indent=1) + "\n")
        print("W131 100GB QUERIES COMPLETE " + json.dumps(out["parity"]), flush=True)
        return 0
    except Exception as e:
        tb = __import__("traceback").format_exc()
        state.update(status="failed", error=str(e),
                     updated_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        (GATE_ROOT / "query_state.json").write_text(json.dumps(state, indent=1) + "\n")
        print(f"W131 100GB QUERIES FAILED: {e}\n{tb}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
