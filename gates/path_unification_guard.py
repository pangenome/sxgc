#!/usr/bin/env python3
"""W99 bounded static path-unification guard prototype (lab-only, not a product gate).

The operator law for W99: after the alphabet front-end there must be exactly one
build code path; the only orthogonal input element may be the symbol alphabet
(plus clearly justified, self-contained artifact/query adapters).  Every
alphabet-size branch, scale threshold, alternate ordering algorithm, fallback,
legacy/compatibility route, env-gated control and input/query mode adapter must
be named and classified in the approved exception register
(`gates/receipts/architecture-b/path-unification-w99/exception_register.json`).

Commands:
  --report [--json PATH]       scan the bounded source roots and print/write a report
  --check [--register PATH]    scan and fail on unregistered or forbidden (class iii) hits
  --check-confirmation PATH    validate the mandatory `path_unification` receipt section
  --self-test                  synthetic detection / allowlist / validator test

This prototype does not modify source, run a build, or touch product data.  It is
deliberately bounded to a curated pattern table over `xsa/src` and `xsa/runtime`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = "sxgc-path-unification-guard-w99-v1"
DEFAULT_REGISTER = (
    Path(__file__).resolve().parent
    / "receipts/architecture-b/path-unification-w99/exception_register.json"
)

# Curated pattern table.  Each pattern is a high-signal textual marker for one
# exception family; the guard is not a general taint analysis.
PATTERNS: dict[str, dict[str, str | list[str]]] = {
    "alphabet_size_branch": {
        "regex": r"\balphabet\s*<",
        "description": "branch on alphabet size/identity",
    },
    "tape_size_threshold": {
        "regex": r"\bn\s*>=\s*16\b|\b8u64\s*<<\s*30\b",
        "description": "hard-coded tape-size / corpus-size threshold",
    },
    "lift_census": {
        "regex": r"\buse_lift\b|\bkernel_fits\b|\bowned\s*\+\s*m\b|\b2\s*\*\s*m\s*<=\s*n\b|\blift_bytes\b",
        "description": "PFP recursive census / lift-vs-direct decision",
    },
    "env_toggle": {
        "regex": r"std::env::var(?:_os)?\s*\(|std::getenv\s*\(",
        "description": "environment-variable control/escape hatch",
    },
    "fallback_path": {
        "regex": r"PFP_WIRES_RUN_FALLBACK|PFP_WIRES_RUN_POLICY|all_oversize|fused_row_planned|fused_single\b|fused_multi\b|fused_oversize_range_supported|oversize_ids|credit_overflow|DirectM1Stream",
        "description": "retained/oversize/fused/direct-m1 fallback or schedule branch",
    },
    "legacy_route": {
        "regex": r"BuildRoute::Legacy|Naming::Typed|Naming::HashSplit|--naming=hash-split|--naming=typed|--shards\b|--bands\b|legacy row|legacy-container",
        "description": "legacy/compatibility build route, naming mode or retired flag",
    },
    "alternate_algorithm": {
        "regex": r"bucket_vocab|vocab-buckets|XSA_M20_LOOKUPS|ONE_EXPANSION_FUSED|PFP_REPAIR_LEDGER|RepairLedgerMode",
        "description": "alternate construction writer / lookup mode / repair ledger / env prototype",
    },
    "compat_alias": {
        "regex": r"--vocab=buckets\b|\"--pfp\"\s*=>",
        "description": "compatibility CLI alias or explicit writer selection flag",
    },
    "input_mode_adapter": {
        "regex": r"--input-mode|InputKind::|INPUT_MODE_TIER1_SIDECAR|INPUT_MODE_BUILTIN_TOKENIZER|--tokenizer-sidecar|--validate-against-tier1",
        "description": "front-end input-mode adapter",
    },
    "query_source_adapter": {
        "regex": r"--container\b|--token-index\b|TOKEN_VIEW_SOURCE_REQUIRED|TOKEN_VIEW_SOURCE_CONFLICT",
        "description": "artifact/query source adapter",
    },
    "shard_cap": {
        "regex": r"\bSHARD_CAP\b|1\s*<<\s*30|1\s*<<\s*30\b",
        "description": "2^30 per-shard symbol cap",
    },
    "internal_env": {
        "regex": r"XSA_PFP_TOOLS|XSA_PFP_KEEP_COLUMNS|XSA_CHECKPOINT_JOURNAL|XSA_CTX_ROWS|XSA_CTX_TAIL|XSA_PFP_CUT_INSIDE_RUN|BOUNDARY_FAST_EDGES|ONE_EXPANSION_VERIFY_WIRES|XSA_SA_STRIDE",
        "description": "internal/operator build environment control",
    },
    "geometry_threshold": {
        "regex": r"RANGE_FRAGMENT_BYTES_PER_GROUP|RANGE_FRAGMENT_MAX_GROUPS|RANGE_FRAGMENT_MAX_LANES|RANGE_FRAGMENT_TARGET_DIVISOR|RANGE_FRAGMENT_GRANT_CAP|PREP_WORKERS_MAX|prep_default_workers|range_fragment_geometry",
        "description": "corpus-size/affinity build geometry threshold",
    },
    "chi_backing": {
        "regex": r"chi_witness::select|sorted_union|WitnessBitmap",
        "description": "chi witness backing/immediate-bitmap vs bucket/external selection",
    },
    "token_direct_sa": {
        "regex": r"build_cyclic_bwt|suffix_array_u32|build_wavelet_member|build_c_table_member|build_sa_samples_member",
        "description": "token direct SA-IS/BWT/wavelet/C/SA-sample construction kernel",
    },
    "legacy_columns": {
        "regex": r"refuse_legacy_columns|XSCIDS01|XSCINV01|legacy u64",
        "description": "legacy column/tape format refusal/permission",
    },
}

ENV_NAME_RE = re.compile(r"[\"']([A-Z][A-Z0-9_]*)[\"']")
MAX_HITS_PER_PATTERN = 400
SCAN_ROOTS = ("xsa/src", "xsa/runtime")
SCAN_EXTS = (".rs", ".cpp", ".hpp", ".h")


@dataclass
class RegisterEntry:
    id: str
    classification: str
    category: str
    guard_patterns: list[str]
    match: str | None = None
    status: str = ""
    action: str = ""
    output_invariance: str = ""
    source_evidence: list[str] = field(default_factory=list)
    notes: str = ""
    _match_re: re.Pattern[str] | None = None

    def matches(self, pattern_id: str, line_text: str, env_name: str | None) -> bool:
        if pattern_id not in self.guard_patterns:
            return False
        if not self.match:
            return True
        haystack = line_text if env_name is None else f"{env_name} {line_text}"
        if self._match_re is None:
            self._match_re = re.compile(self.match)
        return self._match_re.search(haystack) is not None


def load_register(path: Path) -> list[RegisterEntry]:
    data = json.loads(path.read_text())
    entries: list[RegisterEntry] = []
    for raw in data.get("entries", []):
        entries.append(
            RegisterEntry(
                id=raw["id"],
                classification=raw["classification"],
                category=raw.get("category", ""),
                guard_patterns=list(raw.get("guard_patterns", [])),
                match=raw.get("match"),
                status=raw.get("status", ""),
                action=raw.get("action", ""),
                output_invariance=raw.get("output_invariance", ""),
                source_evidence=list(raw.get("source_evidence", [])),
                notes=raw.get("notes", ""),
            )
        )
    return entries


def classify_hit(
    entries: list[RegisterEntry], pattern_id: str, line_text: str, env_name: str | None
) -> RegisterEntry | None:
    # Specific `match` entries win over class-wide defaults regardless of order.
    for want_match in (True, False):
        for entry in entries:
            if bool(entry.match) != want_match:
                continue
            if entry.matches(pattern_id, line_text, env_name):
                return entry
    return None


def scan(root: Path, entries: list[RegisterEntry]) -> dict:
    compiled = {
        pid: re.compile(p["regex"]) for pid, p in PATTERNS.items()
    }
    counts = {pid: 0 for pid in PATTERNS}
    truncated = {pid: False for pid in PATTERNS}
    hits: list[dict] = []
    scanned_files = 0
    for rel in SCAN_ROOTS:
        base = root / rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in SCAN_EXTS:
                continue
            scanned_files += 1
            try:
                lines = path.read_text(errors="replace").splitlines()
            except OSError:
                continue
            relpath = path.relative_to(root).as_posix()
            for lineno, line in enumerate(lines, start=1):
                stripped = line.lstrip()
                if stripped.startswith(("//", "/*", "*", "*/")):
                    continue
                for pid, rx in compiled.items():
                    if not rx.search(line):
                        continue
                    counts[pid] += 1
                    if counts[pid] > MAX_HITS_PER_PATTERN:
                        truncated[pid] = True
                        continue
                    env_name = None
                    if pid in ("env_toggle", "internal_env"):
                        m = ENV_NAME_RE.search(line)
                        if m:
                            env_name = m.group(1)
                    entry = classify_hit(entries, pid, line, env_name)
                    hits.append(
                        {
                            "pattern": pid,
                            "file": relpath,
                            "line": lineno,
                            "text": line.strip()[:240],
                            "env_name": env_name,
                            "register_id": entry.id if entry else None,
                            "classification": entry.classification if entry else None,
                        }
                    )
    # Summaries
    by_pattern = {
        pid: {
            "count": counts[pid],
            "description": PATTERNS[pid]["description"],
            "truncated": truncated[pid],
        }
        for pid in PATTERNS
    }
    unregistered = [h for h in hits if h["register_id"] is None]
    forbidden = [h for h in hits if h["classification"] == "iii"]
    by_class: dict[str, int] = {"i": 0, "ii": 0, "iii": 0, "unregistered": 0}
    for h in hits:
        c = h["classification"]
        if c is None:
            by_class["unregistered"] += 1
        elif c in by_class:
            by_class[c] += 1
    env_names = sorted({h["env_name"] for h in hits if h["env_name"]})
    return {
        "schema": SCHEMA,
        "scanned_roots": list(SCAN_ROOTS),
        "scanned_extensions": list(SCAN_EXTS),
        "scanned_files": scanned_files,
        "patterns": by_pattern,
        "hits_total": len(hits),
        "by_class": by_class,
        "unregistered_count": len(unregistered),
        "forbidden_count": len(forbidden),
        "env_names_seen": env_names,
        "unregistered": unregistered[:100],
        "forbidden": forbidden[:100],
        "hits": hits,
    }


def check_report(report: dict) -> tuple[bool, list[str]]:
    problems: list[str] = []
    if report["unregistered_count"]:
        problems.append(f"unregistered hits: {report['unregistered_count']}")
    if report["forbidden_count"]:
        problems.append(f"class-iii (forbidden) hits: {report['forbidden_count']}")
    return (not problems), problems


REQUIRED_PATH_UNIFICATION = (
    "engine_path",
    "alphabet_params",
    "thresholds",
    "alternate_algorithms",
    "artifact_query_adapters",
    "proof_output_invariance",
    "guard",
)
REQUIRED_ALPHABET_PARAMS = (
    "sigma",
    "content_max",
    "sep_id",
    "term_id",
    "end_code",
    "digit_bits",
    "sep_term_policy",
    "shard_cap",
    "orientation",
)


def validate_path_unification(conf: dict) -> list[str]:
    problems: list[str] = []
    pu = conf.get("path_unification")
    if not isinstance(pu, dict):
        return ["missing mandatory path_unification object"]
    for key in REQUIRED_PATH_UNIFICATION:
        if key not in pu:
            problems.append(f"path_unification.{key} missing")
    if problems:
        return problems
    ap = pu.get("alphabet_params")
    if not isinstance(ap, dict):
        problems.append("path_unification.alphabet_params must be an object")
    else:
        for key in REQUIRED_ALPHABET_PARAMS:
            if key not in ap:
                problems.append(f"path_unification.alphabet_params.{key} missing")
    thresholds = pu.get("thresholds")
    if not isinstance(thresholds, list):
        problems.append("path_unification.thresholds must be a list")
    else:
        for i, t in enumerate(thresholds):
            if not isinstance(t, dict):
                problems.append(f"thresholds[{i}] not an object")
                continue
            for key in ("id", "where", "condition", "classification", "output_invariant"):
                if key not in t:
                    problems.append(f"thresholds[{i}].{key} missing")
            if t.get("classification") not in ("i", "ii", "iii"):
                problems.append(f"thresholds[{i}].classification invalid")
            if t.get("classification") == "iii":
                problems.append(f"thresholds[{i}] is forbidden class iii")
    alts = pu.get("alternate_algorithms")
    if not isinstance(alts, list):
        problems.append("path_unification.alternate_algorithms must be a list")
    else:
        for i, a in enumerate(alts):
            if not isinstance(a, dict):
                problems.append(f"alternate_algorithms[{i}] not an object")
                continue
            for key in ("id", "justification", "scope", "operator_approval_ref", "revisit_trigger"):
                if not a.get(key):
                    problems.append(f"alternate_algorithms[{i}].{key} missing/empty")
    adapters = pu.get("artifact_query_adapters")
    if not isinstance(adapters, list) or not adapters:
        problems.append("path_unification.artifact_query_adapters must be a nonempty list")
    else:
        for i, a in enumerate(adapters):
            if not isinstance(a, dict):
                problems.append(f"artifact_query_adapters[{i}] not an object")
                continue
            for key in ("id", "artifact", "role", "contains_ordering_algorithm", "pin"):
                if key not in a:
                    problems.append(f"artifact_query_adapters[{i}].{key} missing")
            if a.get("contains_ordering_algorithm") is not False:
                problems.append(
                    f"artifact_query_adapters[{i}] must declare contains_ordering_algorithm=false"
                )
            if a.get("thresholds"):
                problems.append(f"artifact_query_adapters[{i}] must declare thresholds=[]")
    guard = pu.get("guard")
    if not isinstance(guard, dict):
        problems.append("path_unification.guard must be an object")
    else:
        if guard.get("unregistered", 0) != 0:
            problems.append("path_unification.guard.unregistered must be 0")
        forbidden = guard.get("forbidden", 0)
        if forbidden != 0:
            # Accepted lanes must be clean.  A design-only confirmation may
            # carry the audited baseline as pending operator decision, but it
            # must say so explicitly and is not an acceptance.
            design_pending = str(conf.get("design_status", "")).startswith("design_only")
            pending_ok = (
                design_pending
                and guard.get("status") == "baseline_violations_pending_operator_decision"
            )
            if not pending_ok:
                problems.append("path_unification.guard.forbidden must be 0")
    return problems


def self_test() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "xsa/src"
        src.mkdir(parents=True)
        (src / "sample.rs").write_text(
            "fn f(alphabet: u64, n: u64) {\n"
            "    if alphabet < n { }\n"
            "    let ok = use_lift && kernel_fits;\n"
            "    let src = \"--container --token-index\";\n"
            "    let s = std::env::var_os(\"XSA_M20_LOOKUPS\");\n"
            "}\n"
        )
        register = {
            "entries": [
                {
                    "id": "T-ALPHABET",
                    "classification": "iii",
                    "category": "threshold",
                    "guard_patterns": ["alphabet_size_branch"],
                },
                {
                    "id": "T-LIFT",
                    "classification": "ii",
                    "category": "census",
                    "guard_patterns": ["lift_census"],
                },
                {
                    "id": "T-QUERY",
                    "classification": "i",
                    "category": "adapter",
                    "guard_patterns": ["query_source_adapter"],
                },
                {
                    "id": "T-M20",
                    "classification": "iii",
                    "category": "env",
                    "guard_patterns": ["env_toggle"],
                    "match": "XSA_M20_LOOKUPS",
                },
                {
                    "id": "T-M20-ALT",
                    "classification": "iii",
                    "category": "env",
                    "guard_patterns": ["alternate_algorithm"],
                    "match": "XSA_M20_LOOKUPS",
                },
            ]
        }
        reg_path = root / "register.json"
        reg_path.write_text(json.dumps(register))
        entries = load_register(reg_path)
        report = scan(root, entries)
        assert report["unregistered_count"] == 0, report["unregistered"]
        assert report["by_class"]["ii"] >= 1, report["by_class"]
        assert report["by_class"]["i"] >= 1, report["by_class"]
        assert report["forbidden_count"] >= 2, report["forbidden_count"]
        ok, problems = check_report(report)
        assert not ok and any("forbidden" in x for x in problems), problems

        # Remove the forbidden entries from the allowlist: now those hits are
        # unregistered and still fail the check.
        register["entries"] = [e for e in register["entries"] if e["classification"] != "iii"]
        reg_path.write_text(json.dumps(register))
        report2 = scan(root, load_register(reg_path))
        assert report2["unregistered_count"] >= 2, report2["unregistered"]
        assert not check_report(report2)[0]

        good = {
            "path_unification": {
                "engine_path": "front-end -> SymbolTape -> generic symbol-PFP/range -> adapter",
                "alphabet_params": {k: 0 for k in REQUIRED_ALPHABET_PARAMS},
                "thresholds": [
                    {
                        "id": "lift",
                        "where": "build_pfp.rs:1621",
                        "condition": "owned+m<n",
                        "classification": "ii",
                        "output_invariant": True,
                    }
                ],
                "alternate_algorithms": [],
                "artifact_query_adapters": [
                    {
                        "id": "sxi2",
                        "artifact": "SXI2 v10",
                        "role": "byte adapter",
                        "contains_ordering_algorithm": False,
                        "thresholds": [],
                        "pin": "253a4e9f",
                    }
                ],
                "proof_output_invariance": ["forced-path parity"],
                "guard": {"registered": 1, "unregistered": 0, "forbidden": 0},
            }
        }
        assert validate_path_unification(good) == [], validate_path_unification(good)
        bad = json.loads(json.dumps(good))
        bad["path_unification"]["alternate_algorithms"] = [{"id": "sa"}]
        bad_problems = validate_path_unification(bad)
        assert any("operator_approval_ref" in p for p in bad_problems), bad_problems
        missing = validate_path_unification({})
        assert missing == ["missing mandatory path_unification object"], missing
    print("SELF_TEST PASS: detection, allowlist, forbidden/unregistered failure, confirmation validator")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=None, help="repo root (default: parent of gates/)")
    ap.add_argument("--register", default=str(DEFAULT_REGISTER))
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", dest="json_path", default=None)
    ap.add_argument("--check-confirmation", default=None)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    if args.check_confirmation:
        conf = json.loads(Path(args.check_confirmation).read_text())
        problems = validate_path_unification(conf)
        if problems:
            print("PATH_UNIFICATION_INVALID:")
            for p in problems:
                print(f"  - {p}")
            return 1
        print("PATH_UNIFICATION_VALID")
        return 0

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    entries = load_register(Path(args.register))
    report = scan(root, entries)
    if args.report or not args.check:
        summary = {k: v for k, v in report.items() if k not in ("hits",)}
        print(json.dumps(summary, indent=2, sort_keys=True))
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if args.check:
        ok, problems = check_report(report)
        if not ok:
            print("PATH_UNIFICATION_GUARD_FAIL: " + "; ".join(problems))
            return 1
        print(
            "PATH_UNIFICATION_GUARD_PASS: "
            f"hits={report['hits_total']} registered(i={report['by_class']['i']},"
            f"ii={report['by_class']['ii']}) unregistered=0 forbidden=0"
        )
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
