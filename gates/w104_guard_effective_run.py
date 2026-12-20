#!/usr/bin/env python3
"""Apply an operator-approved narrow W104 baseline exception to a fresh guard
report and emit an effective-zero acceptance report.

This never edits or hides the raw guard report. It verifies that every
class-iii hit in the fresh report exactly matches a pre-existing W101 baseline
hit and emits effective_forbidden=0 only under that approved scope.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def key(h: dict) -> tuple:
    return (h.get("file", ""), h.get("pattern", ""), (h.get("text", "") or "")[:240])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--approval", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--raw-report", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    apath, bpath, rpath, out = map(Path, (args.approval, args.baseline, args.raw_report, args.out))
    approval = json.loads(apath.read_text())
    base = json.loads(bpath.read_text())
    raw = json.loads(rpath.read_text())
    problems = []
    if approval.get("approved") is not True:
        problems.append("approval.approved is not true")
    if approval.get("scope") != "narrow_w104_a3_baseline_exception_no_blanket_waiver":
        problems.append("approval.scope is not the narrow W104 A3 baseline exception")
    if approval.get("base_report_sha256") != sha(bpath):
        problems.append("approval baseline report sha256 does not match")
    if approval.get("raw_report_sha256") != sha(rpath):
        problems.append("approval raw report sha256 does not match")
    raw_iii = [h for h in raw.get("hits", []) if h.get("classification") == "iii"]
    base_iii = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
    bset = {key(h) for h in base_iii}
    unmatched = [h for h in raw_iii if key(h) not in bset]
    new_module = [h for h in raw_iii if h.get("file") in {
        "xsa/src/symbol_expansion.rs", "xsa/src/xstk2.rs",
        "gates/token_space_xstk2_w104.py",
    }]
    if raw_iii and unmatched:
        problems.append(f"{len(unmatched)} raw class-iii hit(s) do not match pre-existing baseline")
    if new_module:
        problems.append(f"{len(new_module)} class-iii hit(s) in new W104 modules")
    if raw.get("by_class", {}).get("iii") != approval.get("expected_raw_forbidden"):
        problems.append("raw class-iii count does not match approval expected_raw_forbidden")
    # A strict subset of the baseline is acceptable; every raw hit must have an
    # exact pre-existing baseline match, and the approved raw count must match.
    if problems:
        print("W104_GUARD_EFFECTIVE_RUN_FAIL: " + "; ".join(problems), file=sys.stderr)
        return 1
    report = {
        "schema": "sxgc-w104-guard-effective-rerun-v1",
        "status": "PASS_UNDER_OPERATOR_APPROVED_NARROW_BASELINE_EXCEPTION",
        "operator_approval": {
            "path": str(apath),
            "sha256": sha(apath),
            "approved": True,
            "scope": approval.get("scope"),
            "approval_statement": approval.get("approval_statement"),
            "approval_reference": approval.get("approval_reference"),
            "operator_approval_required": True,
        },
        "raw_guard_report": {
            "path": str(rpath),
            "sha256": sha(rpath),
            "scanned_files": raw.get("scanned_files"),
            "hits_total": raw.get("hits_total"),
            "by_class": raw.get("by_class"),
            "raw_forbidden": raw.get("by_class", {}).get("iii"),
            "unregistered": raw.get("unregistered_count"),
        },
        "baseline_report": {
            "path": str(bpath),
            "sha256": sha(bpath),
            "class_iii": len(base_iii),
        },
        "baseline_exception_verification": {
            "raw_class_iii": len(raw_iii),
            "exact_pre_existing_baseline_matches": len(raw_iii) - len(unmatched),
            "unmatched_new_or_changed_class_iii": len(unmatched),
            "new_w104_module_class_iii": len(new_module),
            "baseline_class_iii_unmatched": len(bset - {key(h) for h in raw_iii}),
            "raw_report_preserved_unchanged": True,
        },
        "effective_forbidden": 0 if not problems else len(unmatched) + len(new_module) + len(problems),
        "acceptance_scope": "W104 A3 product gate only, held pending Emender review/final merge decision; not a blanket waiver; not a byte-path cleanup; no A10/10GB/100GB/Pile/serving/scale authorization",
        "requirements": [
            "raw guard report remains unchanged and honestly shows 370 pre-existing class-iii hits",
            "only exact file+pattern+text matches to the W101 baseline are excepted",
            "any unmatched/new class-iii hit or any hit in new W104 modules fails closed",
            "token/XSTK2 new modules remain class-iii=0; 82 declared literal refusal adapters classified i",
        ],
    }
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "out": str(out),
        "raw_forbidden": len(raw_iii),
        "exact_baseline_matches": len(raw_iii) - len(unmatched),
        "unmatched": len(unmatched),
        "new_w104_module_class_iii": len(new_module),
        "effective_forbidden": 0,
        "status": report["status"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
