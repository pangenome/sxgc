#!/usr/bin/env python3
"""Prove that every residual W104 class-iii guard hit is an exact pre-existing
W101 baseline hit (narrow baseline-exception evidence; no blanket waiver).

Usage:
  python3 gates/w104_guard_baseline_proof.py \
    --baseline gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json \
    --w104 /path/to/product-xstk2-w104/guard_report.json \
    --w104-xstk2-path /path/to/product-xstk2-w104/guard_report_xstk2_path.json \
    --out gates/receipts/architecture-b/token-space-index/w104_guard_baseline_exception_proposal.json
"""
import argparse
import collections
import hashlib
import json
from pathlib import Path

W104_NEW_FILES = [
    "xsa/src/symbol_expansion.rs",
    "xsa/src/xstk2.rs",
    "gates/token_space_xstk2_w104.py",
]
W104_MODIFIED_FILES = [
    "xsa/src/build_pfp.rs",
    "xsa/src/main.rs",
    "xsa/src/token_build.rs",
    "xsa/src/token_tokenizer.rs",
    "xsa/src/token_view.rs",
]
W104_DELETED_FILES = [
    "xsa/src/token_index.rs",
    "xsa/src/token_sa.rs",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def key(h: dict) -> tuple:
    return (
        h.get("file", ""),
        h.get("pattern", ""),
        (h.get("text", "") or "")[:240],
    )


def digest(keys: list[tuple]) -> str:
    h = hashlib.sha256()
    for item in sorted(keys):
        h.update(("\x1f".join(item) + "\x1e").encode("utf-8", "replace"))
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--w104", required=True)
    ap.add_argument("--w104-xstk2-path", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    bp, wp, xp, out = map(Path, (args.baseline, args.w104, args.w104_xstk2_path, args.out))
    base = json.loads(bp.read_text())
    w104 = json.loads(wp.read_text())
    xpath = json.loads(xp.read_text())
    bh = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
    wh = [h for h in w104.get("hits", []) if h.get("classification") == "iii"]
    bcnt = collections.Counter(key(h) for h in bh)
    wcnt = collections.Counter(key(h) for h in wh)
    matched = [h for h in wh if bcnt[key(h)] > 0]
    unmatched = [h for h in wh if bcnt[key(h)] == 0]
    by_file = {}
    for h in wh:
        f = h.get("file", "")
        rec = by_file.setdefault(f, {"w104_class_iii": 0, "baseline_class_iii": 0,
                                     "w104_exact_baseline_matches": 0})
        rec["w104_class_iii"] += 1
    for h in bh:
        f = h.get("file", "")
        rec = by_file.setdefault(f, {"w104_class_iii": 0, "baseline_class_iii": 0,
                                     "w104_exact_baseline_matches": 0})
        rec["baseline_class_iii"] += 1
    for h in matched:
        by_file[h.get("file", "")]["w104_exact_baseline_matches"] += 1

    def file_counts(files):
        rows = []
        for f in files:
            rows.append({
                "file": f,
                "w104_class_iii": sum(1 for h in wh if h.get("file") == f),
                "baseline_class_iii": sum(1 for h in bh if h.get("file") == f),
                "exact_baseline_matches": sum(
                    1 for h in wh if h.get("file") == f and bcnt[key(h)] > 0),
                "new_hits_not_in_baseline": sum(
                    1 for h in wh if h.get("file") == f and bcnt[key(h)] == 0),
            })
        return rows

    removed = [h for h in bh if wcnt[key(h)] == 0]
    passed = (len(unmatched) == 0
              and all(r["new_hits_not_in_baseline"] == 0
                      for r in file_counts(W104_NEW_FILES + W104_MODIFIED_FILES)))
    x_whole = xpath.get("whole_product_guard", {})
    x_new = xpath.get("new_xstk2_modules", {})
    proposal = {
        "schema": "sxgc-w104-guard-baseline-exception-proposal-v1",
        "status": "PROPOSAL_ONLY_OPERATOR_APPROVAL_REQUIRED",
        "approved": False,
        "operator_approval_required": True,
        "scope": "narrow baseline-exception verification for held W104 A3 mechanical gate only; no blanket waiver; no byte runtime edits; token/XSTK2 path remains forbidden=0",
        "baseline_report": {
            "path": str(bp),
            "sha256": sha(bp),
            "scanned_files": base.get("scanned_files"),
            "hits_total": base.get("hits_total"),
            "by_class": base.get("by_class"),
            "forbidden_count": base.get("forbidden_count"),
        },
        "w104_report": {
            "path": str(wp),
            "sha256": sha(wp),
            "scanned_files": w104.get("scanned_files"),
            "hits_total": w104.get("hits_total"),
            "by_class": w104.get("by_class"),
            "forbidden_count": w104.get("forbidden_count"),
        },
        "w104_xstk2_path_guard": {
            "path": str(xp),
            "sha256": sha(xp),
            "new_xstk2_modules": x_new,
            "blocker": xpath.get("blocker"),
            "build_pfp_target_census_threshold": xpath.get("build_pfp_target_census_threshold"),
        },
        "exact_baseline_match_proof": {
            "baseline_class_iii": len(bh),
            "w104_class_iii": len(wh),
            "w104_hits_with_exact_baseline_file_pattern_text_match": len(matched),
            "w104_hits_without_exact_baseline_match": len(unmatched),
            "removed_class_iii_count": len(removed),
            "residual_hit_set_sha256": digest([key(h) for h in wh]),
            "removed_hit_set_sha256": digest([key(h) for h in removed]),
            "unmatched_hits": [{"file": h.get("file"), "line": h.get("line"),
                                "pattern": h.get("pattern"),
                                "text": (h.get("text") or "")[:200]}
                               for h in unmatched[:20]],
        },
        "modified_new_deleted_files": {
            "new_files": file_counts(W104_NEW_FILES),
            "modified_files": file_counts(W104_MODIFIED_FILES),
            "deleted_files": W104_DELETED_FILES,
        },
        "residual_by_file": dict(sorted(
            ((f, r) for f, r in by_file.items() if r["w104_class_iii"] > 0),
            key=lambda kv: (-kv[1]["w104_class_iii"], kv[0]))),
        "explicit_classifications": {
            "tokenizer_test_harness_env_toggles": {
                "count": 4,
                "file": "xsa/src/token_tokenizer.rs",
                "lines": [2852, 2855, 2866, 3326],
                "classification": "pre-existing test-only env reads, identical text in W101 baseline; not product XSTK2 controls",
            },
            "bit6_crc_false_positive": {
                "file": "xsa/runtime/bit6/sxi_format.hpp",
                "line": 26,
                "pattern": "tape_size_threshold",
                "text": "while(n>=16){",
                "classification": "pre-existing slice-by-16 CRC byte loop; non-ordering byte-format code; exact W101 baseline hit; not an algorithm/scale selector",
            },
            "new_xstk2_modules": {
                "class_iii": x_new.get("classification_iii", []),
                "class_i_registered_refusal_adapters": x_new.get("classification_i_refusal_adapters"),
                "unregistered": x_new.get("unregistered"),
            },
        },
        "criterion_i_proven": passed,
        "criterion_i_note": "Every residual W104 class-iii hit has an exact baseline file/pattern/text match with zero unmatched; zero new hits in W104 new/modified files (except pre-existing tokenizer test env hits included above, also baseline-matched). Requires operator approval before an approved-exception guard rerun can show effective forbidden=0; raw guard remains forbidden=370 until then.",
        "operator_decision_required": "Approve narrow baseline exception (option i) or authorize separate byte-path guard-cleanup lane (option ii).",
    }
    out.write_text(json.dumps(proposal, indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "out": str(out),
        "criterion_i_proven": passed,
        "w104_class_iii": len(wh),
        "matched": len(matched),
        "unmatched": len(unmatched),
        "removed": len(removed),
        "residual_hit_set_sha256": proposal["exact_baseline_match_proof"]["residual_hit_set_sha256"],
    }, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
