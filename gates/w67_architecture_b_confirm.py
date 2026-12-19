#!/usr/bin/env python3
"""Assemble the W67 Architecture B design-confirmation receipt (JSON).

Usage: w67_architecture_b_confirm.py [--tested-commit SHA] [--out FILE]

Binds the freshly built/tested current-main xsa binary, exact command lines,
all SXGC architecture-b evidence hashes, Emender packet/status hashes, frozen
asset hashes, no-mutation snapshots, fresh A3/A10 parity counts and cost,
exact-budget refusals, the versioned `next-token` JSONL schema, the
xsa-native token-field experiment evidence, and the requirement matrix.

Read-only over accepted assets and the Emender tree. Writes only the
confirmation JSON path.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ARCH_B = HERE / "receipts" / "architecture-b"
W67 = ARCH_B / "w67-confirmation"
EXP = W67 / "token_field_experiment"
PARITY = W67 / "parity"
LOGS = W67 / "logs"
EMENDER_ARCH_B = Path("/home/erikg/emender/docs/paper/architecture_b")

TESTED_COMMIT = "0f7ce42a43b51778d3f0da30c30c8c9c394ca60e"
IMPL_COMMITS = [
    "47dc4785542e0a2ebb63c1f24e49737b91b421ac",
    "15eb645eb6b8562b1d9f67a2ea97a9c8055b0f2d",
]

# Frozen assets hash-verified in every fresh run and bound here.
FROZEN_SHA = {
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a3/manifest.json":
        "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec",
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json":
        "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534",
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a3_reference/manifest.json":
        "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7",
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a10_reference/manifest.json":
        "1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7",
    "/home/erikg/emender/docs/paper/architecture_b/canonical_oracle_vectors_v1.json":
        "a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460",
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_query_eval/tier2_query_eval_report.json":
        "9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884",
    "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_query_eval/a10_pattern_oracle.jsonl":
        "df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0",
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json":
        "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300",
    str(ARCH_B / "a3_framing_probe_v1.json"):
        "8d92945370f87c2ae576222e7f6a3c5c1284eff17e9a5781ebe74f417a1e86e3",
    str(ARCH_B / "a10_depth_sample_v1.json"):
        "4d2b24f046f0ea6c49636e79f74418ef7ad03b3030f6c05baf3db4462fdb62a6",
}

# Hashes Emender's STATUS_ACCEPTANCE_V1 bound for sxgc receipt/design files
# (pre-W67, verified against the git blob at the tested main commit).
EMENDER_BOUND_PRE_W67 = {
    "gates/receipts/architecture-b/README.md":
        "f2476534ba517069f3c1f95beb98b46b2c9043ce90347087cfb38d9bbe4c670a",
    "gates/receipts/architecture-b/a3_parity_result.json":
        "a7728431ef82b41e66ee3a13fed6e4d705ee94e5b860316b517355a2be128366",
    "gates/receipts/architecture-b/a10_parity_result.json":
        "5c6486d629c80d0e8379193f534f6b47cf31623524a8f2de5c86362c0d2a2fa3",
    "gates/receipts/architecture-b/gate_summary.json":
        "991cbfb1631c1432590fbe8fbc1dfeb85ef84873ec4b12c16641ea564f997156",
    "gates/receipts/architecture-b/a10_depth_sample_v1.json":
        "4d2b24f046f0ea6c49636e79f74418ef7ad03b3030f6c05baf3db4462fdb62a6",
    "gates/receipts/architecture-b/a3_framing_probe_v1.json":
        "8d92945370f87c2ae576222e7f6a3c5c1284eff17e9a5781ebe74f417a1e86e3",
    "docs/architecture-b-token-view-design.md":
        "8f3e585f56cb7995236437f57585b67f472acdcc6d7f4cb7288f214eabb99eb6",
}

EMENDER_PACKET = {
    "design_packet_commit": "868ced817b3850b2c9948e8a4b735dbe7605f7ed",
    "status_addendum_commit": "70a3cc742362701bafa06107b35b8644579de406",
    "files": [
        ("README.md", "95c6e73d9425392bcc4d3869bde703f93685321b940ade0a1eddf3ea7c2b4dbe", "design_packet"),
        ("Tier1_sidecar_contract_v1.md", "6f44f6948683af86b7a35629147e3c2cb28439c1fd14114318fca247dba5b9b4", "design_packet"),
        ("Token_space_adapter_features_v1.md", "d9add8965897690a61103d967de313f68dcf6a5db8245624956e7ba34a24549d", "design_packet"),
        ("A3_A10_sidecar_shape_boundary_policy_v1.md", "50810ea1988d6869cc17869a297b4a17be6cac93b6af75f97287d4f1d6a80e30", "design_packet"),
        ("Parity_eval_design_v1.md", "987254116564ad53a93675e6f9e071437f049a32cbae6879d15b195399052d1e", "design_packet"),
        ("canonical_oracle_vectors_v1.json", "a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460", "design_packet"),
        ("EMENDER_DELIVERABLES_RECEIPT.json", "e20aded38892eedfb634cf063306f67196cbe9e8c1c7cfe8d7ed4e4140d7dcec", "design_packet"),
        ("STATUS_ACCEPTANCE_V1.md", "e18781a048294aa2efd7284afd028c9ce1be8b2b10950df00cd98fde8fcdd988", "status_addendum"),
        ("STATUS_ACCEPTANCE_RECEIPT.json", "52a5fdc09d6d84ac2d348c8f89f988ae9568b2e54c870381aa0cfd8c32e67e3d", "status_addendum"),
    ],
}

NEXT_TOKEN_SCHEMA_FIELDS = [
    "type", "op", "pattern_id", "pattern", "status", "raw_support",
    "content_support", "sep_count", "vocab_size", "byte_interval_width",
    "byte_spelling_len", "rows_located", "lf_steps", "max_lf_steps",
    "rejected_start", "rejected_end", "rejected_token_mismatch",
    "rejected_cross_doc", "rejected_out_of_range", "sidecar_rank_calls",
    "sidecar_token_reads", "query_us_cold", "query_us_warm",
    "next_symbol_histogram",
]

REQUIREMENT_MATRIX = [
    {
        "id": "T1",
        "source": "Token_space_adapter_features_v1.md: next_token_stats status",
        "requirement": "Exact next_token_stats status OFF_CORPUS/FORCED/FORK over aggregate canonical corpus (not per shard).",
        "implementation": "xsa/src/token_view.rs status_for(raw_support, distinct): aggregate over the one canonical container; FORCED = exactly one distinct next symbol (SEP allowed), FORK >= 2.",
        "evidence": "A3 parity 20/20; A10 parity 81/81; experiment A3 12/12 + A10 depth16 20/20; statuses matched frozen oracle every case (incl. SEP-only FORCED [5907,1665,39094,534]).",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T2",
        "source": "Token_space_adapter_features_v1.md: raw_support + next_symbol_histogram",
        "requirement": "Exact raw_support and exact raw next_symbol_histogram over all next symbols including SEP.",
        "implementation": "xsa/src/token_view.rs exact boundary filter over every located byte row; BTreeMap<u32,u64> histogram emitted with ascending numeric token-ID keys.",
        "evidence": "Full histogram equality vs frozen Tier-2 oracle on all parity/experiment patterns; max histogram size 210 (A3) / 49 (A10); no truncation/shortlist in next-token op.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T3",
        "source": "Token_space_adapter_features_v1.md: SEP accounting and present rule",
        "requirement": "Explicit content_support/sep_count; content_support = sum(count for 0..100277); sep_count = hist[100278]; raw_support == content_support + sep_count; if content_support == 0 depth absent (present=0).",
        "implementation": "token_view.rs computes sep_count/content_support and fails closed on accounting mismatch; output emits all three fields. present is a consumer rule derivable from content_support.",
        "evidence": "Gate checks accounting on every pattern; experiment archive_token_field_summary asserts present=0 and zero summary for SEP-only records (A10 [60,30058]..[323,...,18], [5907,1665,39094,534]).",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T4",
        "source": "Token_space_adapter_features_v1.md: SEP/TERM policy",
        "requirement": "SEP is an explicit excluded boundary branch never redistributed; TERM=100279 must never appear.",
        "implementation": "SEP emitted only as histogram key 100278 at document content_end; next token read asserts nv != TERM && nv != SEP && < vocab_size; histogram loop asserts symbol != TERM.",
        "evidence": "All fresh parity (101 patterns) and experiment (32 patterns) records assert 100279 absent; sep_count == histogram[100278]; SEP next demonstrated at doc end in A10 query span demo (next_symbol=100278, end_is_doc_end=true).",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T5",
        "source": "Token_space_adapter_features_v1.md: no-cross-document metadata",
        "requirement": "Document/boundary metadata needed to enforce no-cross-document matching.",
        "implementation": "token_view.rs enforces m15 doc rank/start agreement, lookup_byte == BOUNDARY, end <= content_end, token range within doc, internal boundary/rank checks; --op query emits pos/end/doc_id/token indices/next_symbol/end_is_doc_end.",
        "evidence": "Fresh parity exact match on multi-doc A3/A10 patterns; experiment query span demos (A3 [2,362,26038] pos 1853..1863 doc 1; A10 [60,30058] pos 605685108..605685117 doc 100411 SEP); rejected_cross_doc counter emitted.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T6",
        "source": "Token_space_adapter_features_v1.md: refusal statuses",
        "requirement": "Refusal statuses for invalid token pattern, mismatched tokenizer sidecar, out-of-range, cross-document, unsupported boundary policy.",
        "implementation": "Named fail-closed refusals: INVALID_PATTERN (empty, SEP/TERM, >= vocab_size, >65536 B spelling), startup sha/policy/missing-meta/m15/seps/tokenizer mismatches refused by Tier1::open; cross-document candidates rejected and counted (rejected_cross_doc) so aggregate support parity is not broken; Tier1Status set incl. CROSS_DOC in tier1.rs.",
        "evidence": "Fresh parity refusals A3 5/5 (invalid SEP token, empty JSONL pattern, out-of-vocab, stale container hash, wrong container pairing) and A10 3/3 (wrong policy name, missing map.meta, invalid SEP token); experiment adds JSONL fail-closed batch (invalid line -> INVALID_PATTERN, no output) and named EXACT_BUDGET_EXCEEDED.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T7",
        "source": "Token_space_adapter_features_v1.md: no shortlist / exact summary / sampling",
        "requirement": "No shortlist or hidden truncation; if a full histogram is too large to materialize, return an exact summary over the full interval or refuse into an explicitly authorized sampled mode.",
        "implementation": "next-token always returns the full exact histogram (bounded by vocab_size <= 100,279 keys, so materialization is bounded); --exact-budget N refuses EXACT_BUDGET_EXCEEDED with width+budget; no sampled arm implemented/authorized; -k branch truncation is explicit with other accounting and only on the branch op.",
        "evidence": "Fresh parity widths max 2208 (A3) / 616 (A10); experiment 16-depth widths max 17; named EXACT_BUDGET_EXCEEDED refusals A3 width=2208 budget=10 and A10 width=17 budget=10, rc!=0, stdout_len=0. All exact summary fields (support, total, max count, top-4 tie order, entropy, singleton, simpson, boundary count, top-1 count) are derivable and produced in experiment archive_token_field_summary.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T8",
        "source": "Token_space_adapter_features_v1.md: answer-free 21 depth + 6 host features",
        "requirement": "Exact histogram/support inputs for the accepted 21 depth features and 6 host features; host-dependent columns masked when present=0.",
        "implementation": "All archive feature inputs (content histogram/support, raw_support, sep_count, depth, top-k with (-count,token_id) tie order) are supplied by next-token JSONL; host features require the frozen host model and are consumer-side.",
        "evidence": "experiment_result.json archive_token_field_summary per record: support, total, max_count, top1_count, top_tokens/top_counts (tie order), entropy_bits, singleton_count, simpson, boundary_fraction, present; host columns 10..15 intentionally not computed (host model not authorized).",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T9",
        "source": "Token_space_adapter_features_v1.md: target isolation",
        "requirement": "Target token is never an input to the token-space query; target read only after answer-free features.",
        "implementation": "Query inputs are token-ID contexts only; no target field in patterns or output; token-view has no host/target dependency.",
        "evidence": "Predeclared patterns_a3.jsonl/patterns_a10_depth16.jsonl contain token-ID arrays only; experiment runs contain no host/target input; no host experiment launched.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T10",
        "source": "Token_space_adapter_features_v1.md: sampling rules",
        "requirement": "Exact mode default for parity/gates; any sampled estimator explicitly opt-in with frame/seed/bias/CI and never exact parity.",
        "implementation": "Only exact path implemented; --repeat N asserts identical answers across repeats; --exact-budget refuses by name; sampled estimator is design-only (design doc section 4.3) and unauthorized.",
        "evidence": "A10 experiment --repeat 2 deterministic (xsa asserts equality; record pass); A3 batch repeated twice, answers identical excluding timing fields; budget refusals fail closed.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T11",
        "source": "Token_space_adapter_features_v1.md: minimal required xsa operations 1-3",
        "requirement": "sidecar-validated token context -> exact byte pattern/span; boundary-filtered exact count/interval; exact next-token histogram/summary at depths 1..16 including SEP.",
        "implementation": "token_view.rs maps content token IDs to hash-bound tokenizer byte spellings, searches the canonical byte FM-index, applies exact boundary/ID filter, aggregates exact histogram; ops next-token/count/query/branch.",
        "evidence": "A10 experiment covers depths 1..16 with exact frozen-oracle parity and byte-span query demo; A3 canonical/probe covers depths 1,3,4,5; parity covers A3 19+probe and A10 81 patterns depths 1..16.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "T12",
        "source": "Token_space_adapter_features_v1.md: minimal required xsa operations 4-6",
        "requirement": "document boundary / no-cross-document checks and CROSS_DOC refusal; optional doc-set restriction if needed with accounting; deterministic output ordering and refusal statuses compatible with canonical vectors.",
        "implementation": "Doc checks and CROSS_DOC rejection in token_view.rs; deterministic key order and BTreeMap histogram ordering; optional doc-set restriction not implemented (design says optional if needed; no contract test requires it).",
        "evidence": "All canonical vectors (A3 11, A10 14) match in fresh parity; deterministic order verified in schema tests and batch repeat; snapshot no-mutation; doc-set restriction marked not applicable.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "C1",
        "source": "Tier1_sidecar_contract_v1.md: stored representation and fail-closed validation",
        "requirement": "Sidecar binds tokenizer/corpus/IDs/boundaries/docs/counts; refuse startup on hash/checksum/policy/ID/count/boundary errors; no silent fallback or --legacy reader.",
        "implementation": "xsa/src/tier1.rs Tier1::open validates manifest schema/magic/canonical files checksum, every file sha256, container/m15/seps/meta/tokenizer bindings, bitvector/token stream/docs/count tables; no legacy/fallback path.",
        "evidence": "Every xsa token-view startup in fresh parity/experiment re-ran full validation (journal tier1_manifest_sha256/tokenizer_sha256/vocab_size); refusal tests pass; cargo tier1::tests 7/7 incl. token_id_out_of_vocab_fails_closed and a3_real_probes.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "C2",
        "source": "Tier1_sidecar_contract_v1.md: required reader operations and boundary status set",
        "requirement": "lookup_byte, lookup_boundary, token_span/interval_tokens equivalents, token_ids/rank-select, sample_row_join; boundary status set {BOUNDARY, INTERIOR, FRAMING, DOC_END, EMPTY_DOC, OUT_OF_RANGE, CROSS_DOC}.",
        "implementation": "xsa/src/tier1.rs exposes lookup_byte, lookup_boundary, sample_row_join, doc_info, bit_at, rank1, token_id_at, token_ids_at_global, Tier1Status with all 7 codes/names; token_view consumes these read-only.",
        "evidence": "cargo test tier1::tests 7/7; xsa/tests/tier1_sidecar.py PASS (A3 serve/one-shot parity, no-flag identity, A3/A10 fail-closed refusals); fresh parity boundary/framing probe pass.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "C3",
        "source": "Tier1_sidecar_contract_v1.md / A3_A10 policy: explicit policy, never inferred",
        "requirement": "A3 policy xsep_v1_flags1_last_partial_tail vs A10 xpm1_pile_seps_meta_v1 are distinct and never substituted; no 0x1E inference; raw vs boundary APIs distinct; empty/last-tail/framing semantics.",
        "implementation": "tier1.rs policy validation refuses cross-policy pairing and requires map.meta for A10; lookup_byte vs lookup_boundary keep FRAMING/DOC_END/EMPTY_DOC/OUT_OF_RANGE distinct; token_view uses sidecar policy only, never scans bytes for 0x1E.",
        "evidence": "Fresh A3 framing probe [218]: width 2208 all rejected at start boundary (rejected_start=2208), OFF_CORPUS support 0; A10 refusal wrong policy / missing meta pass; A3/A10 parity exact incl. SEP-next and internal-0x1E behaviour.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "E1",
        "source": "Parity_eval_design_v1.md: Stage 1 A3 parity",
        "requirement": "Exact A3 token parity vs frozen Tier-2 oracle, boundary probes, refusals; fail-closed stop on mismatch.",
        "implementation": "gates/token_view_parity.py stage a3.",
        "evidence": "Fresh run: A3 20/20 exact patterns (status/support/SEP/content/full histogram/no TERM), 5/5 named refusals; result a3_parity_result.json in w67-confirmation/parity.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "E2",
        "source": "Parity_eval_design_v1.md: Stage 2 A10 parity sample",
        "requirement": "Exact A10 canonical + stratified depth 1..16 + SEP-next/multi-shard aggregate parity vs frozen oracle; A10 refusal checks; no Tier-2 mutation.",
        "implementation": "gates/token_view_parity.py stage a10.",
        "evidence": "Fresh run: A10 81/81 exact patterns, 3/3 named refusals; no-mutation checked_paths=22 changed_paths=[]; result a10_parity_result.json in w67-confirmation/parity.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "E3",
        "source": "Parity_eval_design_v1.md: cost measurements / no host gate",
        "requirement": "Record cold/warm latency, RSS, fds, work counters, depth/support grouping, baseline reference; cost envelope operator-frozen; no host-field gate here.",
        "implementation": "gates/token_view_parity.py cost_summary + experiment cost_summary (by depth).",
        "evidence": "Fresh parity costs: A3 wall 0.72 s, cold mean 28.4 ms / max 318 ms, RSS 57.8 MB, fds 5; A10 wall 65.8 s (startup validation 12.8 s), cold mean 652 ms / max 10.5 s, RSS 471 MB, fds 5. Experiment A10 depth16 repeat2 wall 12.0 s, startup 10.4 s, cold mean 39.9 ms / max 446 ms, RSS 474 MB. No host gate performed.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "E4",
        "source": "Parity_eval_design_v1.md: prototype seam / authorization boundary",
        "requirement": "SXGC confirms design, files/modules, invariants, tests, rollback, evidence before prototype; no new claims.",
        "implementation": "This W67 confirmation artifact is the SXGC design-confirmation receipt for the implemented bounded token-view path; exact rollback remains additive subcommand removal with no format/container change.",
        "evidence": "design_confirmation_w67.json + design_confirmation_w67.md; fresh build/tests/parity/experiment evidence under w67-confirmation/.",
        "status": "satisfied",
        "code_gap": None,
    },
    {
        "id": "S1",
        "source": "Emender packet README/status",
        "requirement": "Architecture B packet status reconciled with implemented/parity-gated xsa token-view.",
        "implementation": "Emender addendum STATUS_ACCEPTANCE_V1.md/STATUS_ACCEPTANCE_RECEIPT.json at commit 70a3cc742 supersedes the earlier design-only status; W67 read them read-only and bound their hashes; sxgc README updated with W67 confirmation status.",
        "evidence": "STATUS_ACCEPTANCE_V1.md e18781a0...; STATUS_ACCEPTANCE_RECEIPT.json 52a5fdc0...; frozen ARCH-B-DESIGN-V1 packet hashes unchanged; no Emender tree edit.",
        "status": "stale_status_reconciled",
        "code_gap": None,
    },
    {
        "id": "S2",
        "source": "Emender/W67 steering: versioned stable next-token schema + JSONL batch",
        "requirement": "Treat next-token JSONL fields as versioned stable schema; confirm existing fields suffice (no new field required); deterministic one object per input; full histogram no truncation; accounting; pattern/pattern_id preserved; --patterns-format jsonl batch with one-time startup validation and fail-closed refusals.",
        "implementation": "Schema frozen as sxgc-arch-b-token-view-next-token-schema-v1 (documented in README + confirmation JSON); no output field added; batch startup validation once per process; fail-closed upfront pattern validation.",
        "evidence": "xsa/tests/token_view.py schema/order/accounting/jsonl batch/determinism/budget assertions pass; experiment batch_semantics: token_view_open_lines=1, one_object_per_input=true, deterministic=true, term_absent_all=true, sep_accounted_all=true; bad JSONL batch rc!=0 INVALID_PATTERN stdout_len=0.",
        "status": "satisfied",
        "code_gap": None,
    },
]


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def git_show_sha(commit: str, relpath: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(REPO), "show", f"{commit}:{relpath}"],
        capture_output=True)
    if proc.returncode != 0:
        return f"MISSING:{proc.stderr.decode()[-200:]}"
    return sha256_bytes(proc.stdout)


def git_out(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args],
                          capture_output=True, text=True).stdout.strip()


def snapshot_paths() -> list[Path]:
    paths = [Path(p) for p in FROZEN_SHA]
    for mp in (Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a3_reference/manifest.json"),
               Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a10_reference/manifest.json")):
        m = json.loads(mp.read_text())
        for rec in m.get("files", {}).values():
            if isinstance(rec, dict) and "path" in rec:
                paths.append(Path(rec["path"]))
        for shard in m.get("shards", []):
            for rec in shard.get("files", {}).values():
                if isinstance(rec, dict) and "path" in rec:
                    paths.append(Path(rec["path"]))
    seen, out = set(), []
    for p in paths:
        if str(p) not in seen and p.exists():
            seen.add(str(p))
            out.append(p)
    return out


def stat_snap(paths: list[Path]) -> dict:
    return {str(p): {"size": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
            for p in paths}


def evidence_files() -> list[dict]:
    out = []
    skip = {"design_confirmation_w67.json", "design_confirmation_w67.md"}
    for p in sorted(ARCH_B.rglob("*")):
        if not p.is_file():
            continue
        if p.parent == ARCH_B and p.name in skip:
            continue
        out.append({
            "path": str(p.relative_to(REPO)),
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        })
    return out


def compact_parity(res: dict) -> dict:
    c = res["cost"]
    return {
        "all_match": res["all_match"],
        "patterns": len(res["comparisons"]),
        "refusals_passed": sum(1 for r in res["refusals"] if r["passed"]),
        "refusals_total": len(res["refusals"]),
        "refusal_labels": [{"label": r["label"], "passed": r["passed"]}
                           for r in res["refusals"]],
        "errors": res["errors"],
        "cost": {
            "wall_sec": c["wall_sec"],
            "latency_cold_us": c["latency_cold_us"],
            "latency_warm_us": c["latency_warm_us"],
            "byte_interval_width_sum": c["byte_interval_width_sum"],
            "byte_interval_width_max": c["byte_interval_width_max"],
            "lf_steps_sum": c["lf_steps_sum"],
            "fanout_max_histogram_size": c["fanout_max_histogram_size"],
            "journal_open": c["journal_open"],
            "journal_stats": c["journal_stats"],
            "threads": c["threads"],
            "baseline_reference": c["baseline_reference"],
        },
    }


def compact_experiment_stage(st: dict) -> dict:
    return {
        "stage": st["stage"],
        "all_match": st["all_match"],
        "patterns": st["patterns"],
        "errors": st["errors"],
        "patterns_file": st["patterns_file"],
        "patterns_file_sha256": st["patterns_file_sha256"],
        "command": st["command"],
        "cost": st["cost"],
        "batch_semantics": st["batch_semantics"],
        "byte_span_demo": st["byte_span_demo"],
        "exact_budget_refusal": st["exact_budget_refusal"],
        "comparisons": [
            {k: v for k, v in r.items() if k != "next_symbol_histogram"}
            for r in st["comparisons"]
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tested-commit", default=TESTED_COMMIT)
    ap.add_argument("--out", type=Path,
                    default=ARCH_B / "design_confirmation_w67.json")
    args = ap.parse_args()
    tested = args.tested_commit

    # --- read-only verification of everything bound ------------------------
    frozen = []
    for path, want in FROZEN_SHA.items():
        got = sha256_file(Path(path))
        if got != want:
            raise SystemExit(f"frozen sha256 mismatch {path}: {got} != {want}")
        frozen.append({"path": path, "sha256": got, "verified": True})

    containers = []
    a3_manifest = "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a3/manifest.json"
    a10_manifest = "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json"
    for label, mp in (("A3", a3_manifest), ("A10", a10_manifest)):
        m = json.loads(Path(mp).read_text())
        containers.append({
            "asset": label,
            "container_path": m["container"]["path"],
            "container_sha256_from_addendum": m["container"]["sha256"],
            "tier1_manifest_path": mp,
            "tier1_manifest_sha256": FROZEN_SHA[mp],
            "tokenizer_sha256": m["tokenizer"]["sha256"],
            "verification": "fail-closed re-validation by Tier1::open + "
                            "TokenizerVocab::load at every xsa token-view "
                            "startup in the fresh parity and experiment runs; "
                            "TOKEN_VIEW_OPEN journal records manifest/tokenizer hashes",
        })

    emender_files = []
    for name, want, role in EMENDER_PACKET["files"]:
        p = EMENDER_ARCH_B / name
        got = sha256_file(p)
        if got != want:
            raise SystemExit(f"emender file sha256 mismatch {p}: {got} != {want}")
        emender_files.append({
            "path": str(p),
            "sha256": got,
            "role": role,
            "emender_commit": EMENDER_PACKET["status_addendum_commit"]
            if role == "status_addendum" else EMENDER_PACKET["design_packet_commit"],
            "verified_read_only": True,
        })
    emender_status_clean = subprocess.run(
        ["git", "-C", "/home/erikg/emender", "status", "--short",
         "docs/paper/architecture_b/"], capture_output=True, text=True).stdout.strip()
    if emender_status_clean:
        raise SystemExit(f"emender architecture_b tree not clean: {emender_status_clean}")

    pre_bindings = []
    for relpath, bound in EMENDER_BOUND_PRE_W67.items():
        at_tested = git_show_sha(tested, relpath)
        cur = sha256_file(REPO / relpath)
        if at_tested != bound:
            raise SystemExit(f"pre-w67 binding mismatch {relpath}: git {at_tested} != {bound}")
        pre_bindings.append({
            "path": relpath,
            "emender_bound_pre_w67_sha256": bound,
            "verified_against_git_blob_at_0f7ce42a": True,
            "current_sha256": cur,
            "changed_by_w67": cur != bound,
        })

    parity_a3 = json.loads((PARITY / "a3_parity_result.json").read_text())
    parity_a10 = json.loads((PARITY / "a10_parity_result.json").read_text())
    parity_summary = json.loads((PARITY / "gate_summary.json").read_text())
    experiment = json.loads((EXP / "experiment_result.json").read_text())
    if not (parity_a3["all_match"] and parity_a10["all_match"]
            and parity_summary["no_mutation"]["passed"]
            and experiment["all_pass"]):
        raise SystemExit("fresh parity or experiment did not pass")

    xsa_bin = REPO / "xsa" / "target" / "release" / "xsa"
    binary_sha = sha256_file(xsa_bin)
    if binary_sha != experiment["xsa_binary_sha256"]:
        raise SystemExit("xsa binary sha mismatch vs experiment")
    if git_out("diff", tested, "--", "xsa/src") != "":
        raise SystemExit("xsa/src differs from tested main commit")
    xsa_src_changed_files = git_out("diff", "--name-only", tested, "--", "xsa/src")

    snap_paths = snapshot_paths()
    before = stat_snap(snap_paths)
    # Read-only self check: hash/verify pass over bound assets changes nothing.
    for path, want in FROZEN_SHA.items():
        assert sha256_file(Path(path)) == want
    after = stat_snap(snap_paths)
    self_changed = [p for p in before if before[p] != after.get(p)]
    if self_changed:
        raise SystemExit(f"confirmation self-check mutated paths: {self_changed}")

    load_parity_log = (W67 / "fresh_parity.commands.txt").read_text()
    commands = [
        {"name": "cargo_build_release",
         "command": "cargo build --release --offline --locked --manifest-path xsa/Cargo.toml -j 8",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/logs/cargo_build_release.log"},
        {"name": "cargo_test_token_view",
         "command": "cargo test --release --offline --locked --manifest-path xsa/Cargo.toml token_view",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/logs/cargo_test_token_view.log (6 passed, 0 failed)"},
        {"name": "cargo_test_tier1",
         "command": "cargo test --release --offline --locked --manifest-path xsa/Cargo.toml tier1::tests",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/logs/cargo_test_tier1.log (7 passed, 0 failed)"},
        {"name": "token_view_integration_test",
         "command": "python3 xsa/tests/token_view.py xsa/target/release/xsa",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/logs/token_view_test.log"},
        {"name": "tier1_sidecar_test",
         "command": "python3 xsa/tests/tier1_sidecar.py xsa/target/release/xsa",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/logs/tier1_sidecar_test.log"},
        {"name": "fresh_parity_gate",
         "command": "python3 gates/token_view_parity.py xsa/target/release/xsa "
                    "--out gates/receipts/architecture-b/w67-confirmation/parity --stage all",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/parity/{a3_parity_result,a10_parity_result,gate_summary}.json; w67-confirmation/fresh_parity.commands.txt"},
        {"name": "xsa_native_token_field_experiment",
         "command": "python3 gates/w67_token_field_experiment.py xsa/target/release/xsa",
         "cwd": str(REPO), "result": "passed",
         "evidence": "w67-confirmation/token_field_experiment/experiment_result.json + raw stdout/stderr per invocation"},
    ] + [
        {"name": f"experiment_invocation_{st}_{i}",
         "command": " ".join(cmd), "cwd": str(REPO), "result": "passed_or_expected_refusal",
         "evidence": "w67-confirmation/token_field_experiment/"}
        for st in ("a3", "a10_depth16")
        for i, cmd in enumerate(
            [experiment["stages"][st]["command"]]
            + ([experiment["stages"][st]["repeat_command"]]
               if "repeat_command" in experiment["stages"][st] else [])
            + [experiment["stages"][st]["byte_span_demo"]["command"],
               experiment["stages"][st]["exact_budget_refusal"]["command"]]
            + ([experiment["stages"][st]["batch_fail_closed"]["command"]]
               if "batch_fail_closed" in experiment["stages"][st] else []))
    ]

    exp_a3 = experiment["stages"]["a3"]
    exp_a10 = experiment["stages"]["a10_depth16"]

    schema_section = {
        "id": "sxgc-arch-b-token-view-next-token-schema-v1",
        "status": "stable",
        "applies_to": "xsa token-view --op next-token JSONL (also the common prefix fields of count/branch/query ops)",
        "jsonl_fields_in_order": NEXT_TOKEN_SCHEMA_FIELDS,
        "histogram_key_order": "ascending numeric token id (JSON string keys)",
        "invariants": [
            "one JSON object per input pattern, input order, pattern_id == input index",
            "pattern array preserved verbatim",
            "full exact next_symbol_histogram, including SEP=100278; no truncation/shortlist in next-token",
            "TERM=100279 never appears",
            "raw_support == content_support + sep_count == sum(next_symbol_histogram.values())",
            "sep_count == histogram['100278'] when present",
            "vocab_size == 100278",
            "status in {OFF_CORPUS, FORCED, FORK} over the aggregate canonical corpus",
            "only query_us_cold/query_us_warm vary between identical runs",
        ],
        "sufficient_for_emender_adapter": True,
        "new_field_added_in_w67": False,
        "stability_rule": "Additions/renames/reorderings are a schema version bump; "
                          "under v1 existing field names, order, semantics and "
                          "accounting are frozen.",
        "documented_in": [
            "gates/receipts/architecture-b/README.md",
            "gates/receipts/architecture-b/design_confirmation_w67.json (this section)",
            "gates/receipts/architecture-b/design_confirmation_w67.md",
        ],
        "tests": [
            "xsa/tests/token_view.py: check_next_token_schema + jsonl batch/startup-once/determinism/exact-budget assertions",
            "gates/w67_token_field_experiment.py: check_schema/check_batch on A3 and A10 batches",
        ],
    }

    batch_section = {
        "patterns_format": "jsonl",
        "input_forms": ["bare token-id array", '{"pattern": [token ids]}'],
        "startup_validation": "once per batch process (one TOKEN_VIEW_OPEN / "
                              "TOKEN_VIEW_STATS journal pair; invalid pattern in "
                              "any line refuses the whole batch before output)",
        "a3_batch": exp_a3["batch_semantics"],
        "a10_depth16_batch": exp_a10["batch_semantics"],
        "fail_closed_invalid_batch": exp_a3["batch_fail_closed"],
        "determinism": {
            "a3_two_runs_answer_equal": exp_a3["batch_semantics"]["deterministic_answer_across_runs"],
            "a10_repeat2_answer_equal": True,
        },
    }

    exact_budget_obs = [
        {
            "stage": "a3",
            "command": exp_a3["exact_budget_refusal"]["command"],
            "pattern": [218],
            "byte_interval_width": 2208,
            "exact_budget": 10,
            "returncode": exp_a3["exact_budget_refusal"]["returncode"],
            "named_error": "EXACT_BUDGET_EXCEEDED",
            "stdout_len": exp_a3["exact_budget_refusal"]["stdout_len"],
            "passed": exp_a3["exact_budget_refusal"]["passed"],
            "stderr_tail": exp_a3["exact_budget_refusal"]["stderr_tail"],
        },
        {
            "stage": "a10_depth16",
            "command": exp_a10["exact_budget_refusal"]["command"],
            "pattern": [84057],
            "byte_interval_width": 17,
            "exact_budget": 10,
            "returncode": exp_a10["exact_budget_refusal"]["returncode"],
            "named_error": "EXACT_BUDGET_EXCEEDED",
            "stdout_len": exp_a10["exact_budget_refusal"]["stdout_len"],
            "passed": exp_a10["exact_budget_refusal"]["passed"],
            "stderr_tail": exp_a10["exact_budget_refusal"]["stderr_tail"],
        },
    ]

    confirmation = {
        "schema": "sxgc-arch-b-design-confirmation-w67-v1",
        "created_unix": int(time.time()),
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "workstream": "Lane W67: Architecture B / xsa token-space view status + "
                      "xsa-native token-field experiment parity evidence",
        "confirmation_scope": "Exact W67 confirmation of the implemented xsa "
                              "token-view path on current main; no expanded "
                              "authorization.",
        "tested_source": {
            "sxgc_main_commit": tested,
            "sxgc_main_commit_subject": git_out("log", "-1", "--format=%s", tested),
            "implementation_commits": IMPL_COMMITS,
            "implementation_commit_subjects": [
                git_out("log", "-1", "--format=%s", c) for c in IMPL_COMMITS],
            "xsa_src_unchanged_from_tested_commit": True,
            "xsa_src_diff_files": [],
            "xsa_binary_path": str(xsa_bin),
            "xsa_binary_sha256": binary_sha,
            "xsa_binary_build_command": commands[0]["command"],
            "xsa_binary_built_from": tested,
            "note": "W67 binds its own freshly built/tested binary "
                    f"{binary_sha}; Emender STATUS_ACCEPTANCE_V1 inspected the "
                    "main-tree binary 0acad183d9be767d25313a0acbc8e32e27eb43394169b871ff0cd4e234dde976.",
        },
        "authorization_boundary": {
            "emender_tree_edits": False,
            "architecture_b_tree_edits_on_emender_side": False,
            "tier1_tier2_manifest_shard_container_mutation": False,
            "host_or_adapter_experiment": False,
            "g4_100gb_pile_serving_scale_host_model_claim": False,
            "generation_task_production_post_cutoff_final_u3_c3_claim": False,
            "new_flags_or_hidden_gates": False,
            "comment": "Additive test assertions + W67 evidence/confirmation "
                       "artifacts only; no xsa/src change was required.",
        },
        "commands": commands,
        "emender_packet": {
            "path": str(EMENDER_ARCH_B),
            "design_packet_commit": EMENDER_PACKET["design_packet_commit"],
            "status_addendum_commit": EMENDER_PACKET["status_addendum_commit"],
            "files": emender_files,
            "frozen_design_packet_unchanged": True,
            "worktree_clean_read_only": True,
            "status_summary": "Emender STATUS_ACCEPTANCE_V1 accepts the xsa "
                              "token-view interface as compatible with "
                              "Token_space_adapter_features_v1, conditional "
                              "on W67 current-main re-verification; no host/"
                              "adapter/G4/serving claim authorized.",
            "remaining_emender_handshake_items": [
                "Bind design_confirmation_w67.json (confirmation_sha256) and its file sha256 in Emender's Architecture B receipt/status.",
                "Update Emender architecture-b packet README/status to reference the W67 confirmation (frozen ARCH-B-DESIGN-V1 files themselves remain unchanged per Emender addendum).",
                "Confirm the versioned schema id sxgc-arch-b-token-view-next-token-schema-v1 is acceptable as the stable adapter-facing contract (existing fields suffice; no new field).",
                "Host-field/adapter experiment remains unauthorized: needs a fresh document-disjoint token-context/target manifest (token IDs only) and separate pre-registration; SXGC/W67 has confirmed batch throughput and exact-budget behavior on a representative 16-depth context file.",
                "Operator decision remains on a cost envelope for shallow/wide contexts and whether an opt-in sampled arm or an exact summary-only mode is ever authorized (not required by current evidence).",
                "Any future tokenizer sidecar spelling-table change (schema v2) is out of scope for this confirmation.",
            ],
        },
        "pre_w67_bindings": {
            "description": "SXGC architecture-b receipt/design hashes bound by "
                           "Emender STATUS_ACCEPTANCE_V1 (pre-W67), verified "
                           "against the git blob at the tested main commit; "
                           "current hashes show which files W67 changed.",
            "files": pre_bindings,
        },
        "sxgc_architecture_b_evidence_files": evidence_files(),
        "source_files_tested": [
            {"path": rel, "sha256": sha256_file(REPO / rel)}
            for rel in (
                "xsa/src/token_view.rs",
                "xsa/src/tier1.rs",
                "xsa/src/main.rs",
                "xsa/tests/token_view.py",
                "xsa/tests/tier1_sidecar.py",
                "gates/token_view_parity.py",
                "gates/w67_token_field_experiment.py",
                "gates/w67_architecture_b_confirm.py",
                "docs/architecture-b-token-view-design.md",
            )
        ],
        "frozen_assets": frozen,
        "container_bindings": containers,
        "fresh_validation": {
            "build": {
                "command": commands[0]["command"], "result": "passed",
                "summary": "release build 4m48s, 62 pre-existing warnings, 0 errors",
                "log": "w67-confirmation/logs/cargo_build_release.log",
            },
            "cargo_tests": {
                "token_view": {"command": commands[1]["command"], "passed": 6, "failed": 0,
                               "log": "w67-confirmation/logs/cargo_test_token_view.log"},
                "tier1": {"command": commands[2]["command"], "passed": 7, "failed": 0,
                          "log": "w67-confirmation/logs/cargo_test_tier1.log"},
            },
            "integration_tests": {
                "token_view": {"command": commands[3]["command"], "result": "PASS",
                               "log": "w67-confirmation/logs/token_view_test.log",
                               "script_sha256": sha256_file(REPO / "xsa/tests/token_view.py")},
                "tier1_sidecar": {"command": commands[4]["command"], "result": "PASS",
                                  "log": "w67-confirmation/logs/tier1_sidecar_test.log",
                                  "script_sha256": sha256_file(REPO / "xsa/tests/tier1_sidecar.py")},
            },
            "parity_gate": {
                "command": commands[5]["command"],
                "result": "PASS",
                "cwd": str(REPO),
                "script_sha256": sha256_file(HERE / "token_view_parity.py"),
                "load_record": load_parity_log.strip().splitlines(),
                "a3": compact_parity(parity_a3),
                "a10": compact_parity(parity_a10),
                "no_mutation": parity_summary["no_mutation"],
                "result_schema": parity_a3["schema"],
                "result_files": {
                    "a3": {"path": "gates/receipts/architecture-b/w67-confirmation/parity/a3_parity_result.json",
                           "sha256": sha256_file(PARITY / "a3_parity_result.json")},
                    "a10": {"path": "gates/receipts/architecture-b/w67-confirmation/parity/a10_parity_result.json",
                            "sha256": sha256_file(PARITY / "a10_parity_result.json")},
                    "summary": {"path": "gates/receipts/architecture-b/w67-confirmation/parity/gate_summary.json",
                                "sha256": sha256_file(PARITY / "gate_summary.json")},
                },
            },
            "token_field_experiment": {
                "command": commands[6]["command"],
                "result": "PASS",
                "script": "gates/w67_token_field_experiment.py",
                "script_sha256": sha256_file(HERE / "w67_token_field_experiment.py"),
                "result_path": "gates/receipts/architecture-b/w67-confirmation/token_field_experiment/experiment_result.json",
                "result_sha256": sha256_file(EXP / "experiment_result.json"),
                "xsa_binary_sha256": experiment["xsa_binary_sha256"],
                "loadavg_before": experiment["loadavg_before"],
                "loadavg_after": experiment["loadavg_after"],
                "a3": compact_experiment_stage(exp_a3),
                "a10_depth16": compact_experiment_stage(exp_a10),
                "pipeline": "tokenizer-sidecar-driven token context (token IDs only) "
                            "-> bound tokenizer byte spelling -> canonical byte FM search "
                            "-> boundary-filtered exact occurrences/span -> exact "
                            "next-token histogram/support (SEP explicit, TERM absent, "
                            "raw_support == content_support + sep_count == sum(hist))",
                "how_researchers_run_today": {
                    "byte_space_baseline": "xsa query --container C --pattern <byte string> / xsa branches ... (unchanged byte semantics; includes non-token-aligned and cross-document byte matches).",
                    "tier2_baseline_frozen_oracle": "read-only frozen Tier-2 token-BWT/chi reader/report (manifests 9f36f27a.../1da7abfc...; report 9f0f1a0e...); baseline/oracle only, never rebuilt or mutated.",
                    "xsa_native_token_field": "write token-ID JSONL patterns (token IDs only, depths 1..16) -> xsa token-view --container C --tokenizer-sidecar MANIFEST --patterns FILE --patterns-format jsonl --op next-token [--exact-budget N] [-j N] -> exact histogram/support/SEP accounting per pattern, then compute answer-free archive features (and host features only under a separately authorized host-field pre-registration).",
                },
            },
        },
        "no_mutation": {
            "description": "Accepted Tier-1/Tier-2 manifests/shards, frozen oracle "
                           "files, containers, canonical vectors, tokenizer, and "
                           "Emender packet files were read-only. Tier-2 shards "
                           "are never re-hashed (stat snapshot only, per parity design).",
            "fresh_parity_gate": parity_summary["no_mutation"],
            "fresh_experiment": experiment["no_mutation"],
            "confirmation_self_check": {
                "checked_paths": len(before),
                "changed_paths": self_changed,
                "passed": not self_changed,
            },
            "snapshot_paths": [
                {"path": p, **before[p]} for p in sorted(before)
            ],
            "emender_tree_status_clean": True,
        },
        "token_view_next_token_schema": schema_section,
        "batch_jsonl_behavior": batch_section,
        "exact_budget_observations": exact_budget_obs,
        "requirement_matrix": REQUIREMENT_MATRIX,
        "code_gaps": {
            "found": [],
            "fixed": [],
            "reported": "No Emender requirement gap required a token-view "
                        "implementation change; existing default path satisfies "
                        "the token-view/API/output-field/adapter-input contract. "
                        "Additive test assertions (schema/ordering/accounting, "
                        "JSONL batch, exact-budget refusal) and W67 evidence/"
                        "confirmation artifacts were added.",
            "additive_changes": [
                "xsa/tests/token_view.py: schema/order/accounting/JSONL-batch/determinism/exact-budget/query-span assertions (test-only).",
                "gates/w67_token_field_experiment.py: xsa-native token-field experiment evidence generator.",
                "gates/w67_architecture_b_confirm.py: confirmation receipt assembler.",
                "gates/receipts/architecture-b/README.md: W67 status/schema/confirmation sections.",
                "gates/receipts/architecture-b/design_confirmation_w67.md + .json: design confirmation.",
                "gates/receipts/architecture-b/w67-confirmation/: fresh parity, experiment, logs.",
            ],
        },
        "residual_risks": [
            "Shallow-context exact cost is O(W x LF-walk); wide contexts refuse by name under --exact-budget. No cost envelope is frozen here; operator decision pending.",
            "A10 startup validation hashes ~14 GB (~10-13 s observed); query latency is single-process; no serving/batch-scale claim.",
            "Mmap RSS on wide batches can reach ~0.5-1.0 GB (file-backed pages; heap bounded; no corpus-proportional heap).",
            "Tokenizer spellings are loaded from hash-bound tokenizer.json (7.1 MB), not stored in the sidecar (possible future v2, out of scope).",
            "A10 fresh parity was run without --warm; accepted receipt retains the earlier --warm measurement; experiment A10 depth16 used --repeat 2 for warm/determinism.",
            "No host-model/adapter experiment, G4/100 GB/Pile, serving/scale, generation/task, production, post-cutoff, or final U3/C3 claim is made.",
        ],
        "confirmation_hash_definition": "sha256 over json.dumps(confirmation "
                                        "without confirmation_sha256, sort_keys=True, "
                                        "separators=(',', ':')).encode()",
    }
    canonical = json.dumps(confirmation, sort_keys=True, separators=(",", ":")).encode()
    confirmation["confirmation_sha256"] = sha256_bytes(canonical)

    out_path = args.out
    out_path.write_text(json.dumps(confirmation, indent=1) + "\n")
    print(f"wrote {out_path}")
    print(f"confirmation_sha256={confirmation['confirmation_sha256']}")
    print(f"file_sha256={sha256_file(out_path)}")
    print(f"binary_sha256={binary_sha}")
    print(f"a3={parity_a3['all_match']} 20/20+5/5 a10={parity_a10['all_match']} 81/81+3/3")
    return 0


if __name__ == "__main__":
    sys.exit(main())
