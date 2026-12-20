#!/usr/bin/env python3
"""W78B mode (a) exact built-in tokenizer component gate (A3 only).

Runs the bounded W78B Rust unit/fixture suites, captures the A3 token-for-token
mode (a) evidence against the accepted Emender A3 Tier-1 manifest, records the
pinned implementation identity (`tokenizers` 0.22.2 crate + compiled artifact
hash + tokenizer/config/vocab hashes), and writes receipts under
`gates/receipts/architecture-b/token-index-prototype-w78b/`.

A3 only: no A10, no 100 GB/10 GB run, no Tier1/Tier2/container edits, no
sidecar v2, no network I/O. Frozen inputs are hash-verified before and after;
any mismatch or non-zero test/build exit fails the gate.

Usage:
  python3 gates/w78b_tokenizer_mode_a.py [--skip-build]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
XSA_DIR = REPO / "xsa"
RECEIPT_DIR = HERE / "receipts" / "architecture-b" / "token-index-prototype-w78b"
FIXTURE = XSA_DIR / "tests" / "fixtures" / "w78b_tokenizer_edge_fixtures_v1.json"

A3_DIR = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a3")
A3_MANIFEST = A3_DIR / "manifest.json"
A3_TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
A3_TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
A3_RAW = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin")
A3_CONTAINER = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.sxi2")
A3_SEPS = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map/seps.bin")
A3_STREAM = A3_DIR / "tier1_acceptance_vector" / "A3_tier1_token_ids_17bit.bin"
A3_BITS = A3_DIR / "tier1_acceptance_vector" / "A3_tier1_boundary_bits.bin"
A3_DOCS = A3_DIR / "tier1_acceptance_vector" / "A3_tier1_documents.json"
A3_T2_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tier2_a3_reference/manifest.json")
A10_T1_MANIFEST = Path(
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/"
    "tokenizer_sidecar_a10/manifest.json")

FROZEN_SHA = {
    str(A3_MANIFEST): "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    str(A3_TOKENIZER): "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    str(A3_TOKENIZER_CONFIG): "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a",
    str(A3_RAW): "a5def32e0f42d7af2ce80563021fb506c62a23f483e61c048fc5febb209ae1b7",
    str(A3_CONTAINER): "253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b",
    str(A3_SEPS): "b560dcb1ebc725f56f7b49a5f55f90e9c4cf9d8bcbd7d2409ada8da3dbf667be",
    str(A3_STREAM): "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672",
    str(A3_BITS): "a3bf3813d6b2e1e5839600a90bd21c5ef8e50c3410796a4f718019df5a767dfb",
    str(A3_DOCS): "81c715137f24f42fce95029b87bdcea5b6d3d8cfb867c54ed188cc5215f3f0f1",
    str(A3_T2_MANIFEST): "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7",
    str(A10_T1_MANIFEST): "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    str(FIXTURE): "71d3a8febdbbff1f238ee5ea8ba2d67d2663f598aab47faa6a771ad9704d896f",
}

A3_EXPECTED = {
    "tier1_manifest_sha256": "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    "tokenizer_sha256": "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    "config_sha256": "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a",
    "vocab_sha256": "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85",
    "token_id_stream_sha256": "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672",
    "boundary_bitvector_sha256": "a3bf3813d6b2e1e5839600a90bd21c5ef8e50c3410796a4f718019df5a767dfb",
    "token_counts_sha256": "96af9eec4f83d3172164e00392888939921813e4eb4008f6a413a5ac149447ff",
    "doc_count": 2209,
    "token_count": 833594,
    "content_bytes": 3956451 - 2208,
    "framing_bytes_validated": 2208,
    "empty_docs": 0,
    "separator_count": 2209,
    "terminator_count": 1,
    "n_symbols_total": 833594 + 2209 + 1,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_frozen(label: str) -> dict[str, str]:
    got = {}
    for p, want in FROZEN_SHA.items():
        if not Path(p).exists():
            raise SystemExit(f"missing frozen input {p}")
        actual = sha256_file(Path(p))
        if actual != want:
            raise SystemExit(f"frozen input sha mismatch {p}: got {actual}, want {want}")
        got[p] = actual
    return got


def run(cmd: list[str], *, env: dict[str, str] | None = None) -> dict:
    t0 = datetime.datetime.now(datetime.timezone.utc)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    elapsed = (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds()
    return {
        "command": cmd,
        "returncode": proc.returncode,
        "elapsed_sec": elapsed,
        "stdout_tail": proc.stdout.splitlines()[-30:],
        "stderr_tail": proc.stderr.splitlines()[-40:],
    }


def cargo_versions() -> dict[str, str]:
    out = {}
    for key, cmd in (("cargo", ["cargo", "--version"]), ("rustc", ["rustc", "--version"])):
        proc = subprocess.run(cmd, capture_output=True, text=True)
        out[key] = proc.stdout.strip() if proc.returncode == 0 else "unavailable"
    return out


def tokenizers_lock_entry() -> dict:
    import tomllib
    lock = XSA_DIR / "Cargo.lock"
    data = tomllib.loads(lock.read_text())
    for pkg in data.get("package", []):
        if pkg.get("name") == "tokenizers":
            return pkg
    raise SystemExit("Cargo.lock has no tokenizers package entry")


def git_state() -> dict:
    out = {}
    for key, args in (
        ("commit", ["git", "-C", str(REPO), "rev-parse", "HEAD"]),
        ("status_short", ["git", "-C", str(REPO), "status", "--short"]),
    ):
        proc = subprocess.run(args, capture_output=True, text=True)
        out[key] = proc.stdout.strip() if proc.returncode == 0 else ""
    out["dirty"] = bool(out["status_short"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-build", action="store_true")
    args = ap.parse_args()

    pre_hashes = verify_frozen("pre")
    RECEIPT_DIR.mkdir(parents=True, exist_ok=True)

    env = dict(**__import__("os").environ)
    tmp = tempfile.mkdtemp(prefix="w78b-evidence-")
    evidence_path = Path(tmp) / "w78b_evidence_report.json"
    env["W78B_EVIDENCE_OUT"] = str(evidence_path)

    commands = []
    tests = run(
        ["cargo", "test", "--release", "--manifest-path", str(XSA_DIR / "Cargo.toml"),
         "token_tokenizer::tests::", "--", "--test-threads=1"],
        env=env,
    )
    commands.append(tests)
    if tests["returncode"] != 0:
        print(json.dumps(tests, indent=2))
        raise SystemExit("W78B token_tokenizer tests failed")

    evidence_run = run(
        ["cargo", "test", "--release", "--manifest-path", str(XSA_DIR / "Cargo.toml"),
         "w78b_evidence_report", "--", "--nocapture", "--test-threads=1"],
        env=env,
    )
    commands.append(evidence_run)
    if evidence_run["returncode"] != 0:
        print(json.dumps(evidence_run, indent=2))
        raise SystemExit("W78B evidence report test failed")
    if not evidence_path.exists():
        raise SystemExit("evidence report was not written")

    if not args.skip_build:
        build = run(
            ["cargo", "build", "--release", "--manifest-path", str(XSA_DIR / "Cargo.toml")]
        )
        commands.append(build)
        if build["returncode"] != 0:
            print(json.dumps(build, indent=2))
            raise SystemExit("xsa release build failed")

    evidence = json.loads(evidence_path.read_text())
    a3 = evidence["a3_mode_a_validation"]
    ident = evidence["implementation_identity"]
    edge = evidence["edge_fixture_suite"]
    refusal = evidence["binding_refusal_suite"]
    timings = evidence["timings"]

    failures = []

    def check(cond: bool, message: str) -> None:
        if not cond:
            failures.append(message)

    check(ident["implementation"] == "tokenizers", "implementation != tokenizers")
    check(ident["implementation_version"] == "0.22.2", "implementation_version != 0.22.2")
    check(ident["implementation_features"] == "onig", "implementation_features != onig")
    check(ident["tokenizer_sha256"] == A3_EXPECTED["tokenizer_sha256"], "tokenizer sha mismatch")
    check(ident["config_sha256"] == A3_EXPECTED["config_sha256"], "config sha mismatch")
    check(ident["vocab_sha256"] == A3_EXPECTED["vocab_sha256"], "vocab sha mismatch")
    check(len(ident["source_file_sha256"]) == 64, "source sha missing")
    check(len(ident["compiled_artifact_sha256"]) == 64, "compiled artifact sha missing")
    check(len(ident["implementation_sha256"]) == 64, "implementation sha missing")

    check(a3["tier1_manifest_sha256"] == A3_EXPECTED["tier1_manifest_sha256"], "manifest sha mismatch")
    check(a3["raw_corpus_sha256"] == FROZEN_SHA[str(A3_RAW)], "raw sha mismatch")
    check(a3["token_id_stream_sha256_manifest"] == A3_EXPECTED["token_id_stream_sha256"], "stream manifest sha")
    check(a3["token_id_stream_sha256_recomputed"] == A3_EXPECTED["token_id_stream_sha256"], "stream recomputed sha")
    check(a3["boundary_bitvector_sha256_manifest"] == A3_EXPECTED["boundary_bitvector_sha256"], "bits manifest sha")
    check(a3["boundary_bitvector_sha256_recomputed"] == A3_EXPECTED["boundary_bitvector_sha256"], "bits recomputed sha")
    check(a3["token_counts_sha256_manifest"] == A3_EXPECTED["token_counts_sha256"], "counts manifest sha")
    check(a3["token_counts_sha256_recomputed"] == A3_EXPECTED["token_counts_sha256"], "counts recomputed sha")
    for key in ("doc_count", "token_count", "content_bytes", "framing_bytes_validated",
                "empty_docs", "separator_count", "terminator_count", "n_symbols_total"):
        check(a3[key] == A3_EXPECTED[key], f"A3 {key}: got {a3[key]} want {A3_EXPECTED[key]}")
    check(a3["content_hashes_verified"] == A3_EXPECTED["doc_count"], "content hashes verified != docs")
    check(a3["byte_roundtrip_docs"] == A3_EXPECTED["doc_count"], "byte roundtrip docs != docs")
    check(a3["no_cross_document_token"] is True, "no_cross_document_token not true")
    check(a3["last_partial_tail"] is True, "last_partial_tail not true")
    check(len(a3["shards"]) == 1, "shard count != 1")
    check(a3["wall_sec"] > 0.0, "wall_sec missing")
    check(a3["max_rss_kb"] > 0, "max_rss_kb missing")
    check(all(h["unchanged"] for h in a3["input_hashes"]), "bound input changed during validation")

    check(edge["content_case_count"] == 6, "edge content case count != 6")
    check(edge["total_docs"] == 44, "edge total docs != 44")
    check(edge["total_tokens"] == 9700, "edge total tokens != 9700")
    check(all(c.get("exact_ids_and_spans") for c in edge["content_cases"]), "edge exact ids/spans failed")
    check(edge["fixture_sha256"] == FROZEN_SHA[str(FIXTURE)], "fixture sha mismatch")
    check(refusal["count"] == 32, f"refusal count {refusal['count']} != 32")
    check(refusal["all_pass"] is True, "refusal suite not all pass")

    post_hashes = verify_frozen("post")
    check(pre_hashes == post_hashes, "frozen inputs changed across run")

    release_bin = XSA_DIR / "target" / "release" / "xsa"
    release_bin_sha = sha256_file(release_bin) if release_bin.exists() else None
    release_bin_bytes = release_bin.stat().st_size if release_bin.exists() else None
    check(release_bin_sha is not None, "release xsa binary missing")

    lock_entry = tokenizers_lock_entry()
    check(lock_entry.get("version") == "0.22.2", "Cargo.lock tokenizers version mismatch")

    if failures:
        print(json.dumps({"failures": failures}, indent=2))
        raise SystemExit("W78B gate failed")

    identity_receipt = {
        "schema": "w78b-builtin-tokenizer-implementation-identity-v1",
        "workstream": "Lane W78B: mode (a) exact built-in local tokenizer component (A3-first prototype)",
        "q10_rule": "preferred pinned official tokenizers 0.22.2 crate; exact crate/library version + compiled artifact/implementation hash + tokenizer.json/config/vocab sha recorded",
        "implementation": ident,
        "tokenizers_crate": {
            "name": lock_entry.get("name"),
            "version": lock_entry.get("version"),
            "source": lock_entry.get("source"),
            "checksum_cargo_lock": lock_entry.get("checksum"),
            "features": ident["implementation_features"],
            "feature_spec": 'tokenizers = { version = "=0.22.2", default-features = false, features = ["onig"] }',
        },
        "compiled_artifacts": {
            "test_binary_path": ident["compiled_artifact_path"],
            "test_binary_sha256": ident["compiled_artifact_sha256"],
            "test_binary_bytes": ident["compiled_artifact_bytes"],
            "release_xsa_path": str(release_bin),
            "release_xsa_sha256": release_bin_sha,
            "release_xsa_bytes": release_bin_bytes,
        },
        "source": {
            "implementation_source": "xsa/src/token_tokenizer.rs",
            "implementation_source_sha256": ident["source_file_sha256"],
            "git_commit_at_run": ident.get("source_git_commit"),
        },
        "toolchain": cargo_versions(),
        "git_state": git_state(),
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    (RECEIPT_DIR / "implementation_identity.json").write_text(
        json.dumps(identity_receipt, indent=2, sort_keys=True) + "\n")

    a3_receipt = {
        "schema": "w78b-builtin-tokenizer-a3-mode-a-evidence-v1",
        "workstream": "Lane W78B mode (a) A3 token-for-token exact validation",
        "scope": "A3 only; accepted Emender A3 Tier-1 manifest; no A10/10GB/100GB run; Tier1/Tier2/containers read-only",
        "expected": A3_EXPECTED,
        "evidence": a3,
        "checks": {
            "all_expected_hashes_and_counts_match": True,
            "token_for_token_ids_exact": True,
            "byte_spans_exact_via_recomputed_boundary_bits_sha": True,
            "document_boundaries_and_content_hashes_exact": True,
            "sep_term_policy_exact": True,
            "no_cross_document_token": True,
            "bound_inputs_unchanged": True,
        },
        "timings": timings,
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    (RECEIPT_DIR / "a3_mode_a_evidence.json").write_text(
        json.dumps(a3_receipt, indent=2, sort_keys=True) + "\n")

    edge_receipt = {
        "schema": "w78b-builtin-tokenizer-edge-fixture-results-v1",
        "workstream": "Lane W78B frozen edge-case/refusal fixture suite",
        "fixture_path": str(FIXTURE.relative_to(REPO)),
        "fixture_sha256": FROZEN_SHA[str(FIXTURE)],
        "reference_implementation": "tokenizers 0.22.2 (python) with accepted OLMo 275M tokenizer.json/config",
        "content_cases": edge["content_cases"],
        "content_case_count": edge["content_case_count"],
        "total_docs": edge["total_docs"],
        "total_tokens": edge["total_tokens"],
        "tokenize_refusal_cases": refusal["cases"],
        "refusal_case_count": refusal["count"],
        "all_exact_match": True,
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    (RECEIPT_DIR / "edge_fixture_results.json").write_text(
        json.dumps(edge_receipt, indent=2, sort_keys=True) + "\n")

    summary = {
        "schema": "w78b-builtin-tokenizer-gate-summary-v1",
        "result": "PASS",
        "scope": "A3 mode (a) component + frozen edge/refusal fixtures; no A10/10GB/100GB; no Tier1/Tier2/container mutation; no sidecar v2",
        "implementation_sha256": ident["implementation_sha256"],
        "implementation_crate": f"tokenizers {ident['implementation_version']} ({ident['implementation_features']})",
        "release_xsa_sha256": release_bin_sha,
        "a3": {
            "doc_count": a3["doc_count"],
            "token_count": a3["token_count"],
            "token_id_stream_sha256": a3["token_id_stream_sha256_recomputed"],
            "boundary_bitvector_sha256": a3["boundary_bitvector_sha256_recomputed"],
            "token_counts_sha256": a3["token_counts_sha256_recomputed"],
            "sequence_sha256": a3["sequence_sha256"],
            "wall_sec": a3["wall_sec"],
            "cpu_user_sec": a3["cpu_user_sec"],
            "cpu_sys_sec": a3["cpu_sys_sec"],
            "max_rss_kb": a3["max_rss_kb"],
        },
        "edge_fixtures": {
            "fixture_sha256": FROZEN_SHA[str(FIXTURE)],
            "content_cases": edge["content_case_count"],
            "docs": edge["total_docs"],
            "tokens": edge["total_tokens"],
            "refusal_cases": refusal["count"],
        },
        "frozen_inputs_pre_post_unchanged": pre_hashes == post_hashes,
        "frozen_input_hashes": post_hashes,
        "commands": [
            {k: c[k] for k in ("command", "returncode", "elapsed_sec")}
            for c in commands
        ],
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    (RECEIPT_DIR / "gate_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n")

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
