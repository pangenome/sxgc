#!/usr/bin/env python3
"""Generate the frozen W78B mode (a) built-in tokenizer edge-case/refusal
fixture suite from the accepted reference tokenizer implementation.

The fixture is generated with the pinned official Python `tokenizers` 0.22.2
binding and the accepted OLMo 275M `tokenizer.json`/`tokenizer_config.json`
(hash-verified). It freezes exact token IDs, exact byte spans derived from the
ByteLevel vocabulary, document token boundaries, and the SEP/TERM virtual
sequence digest for each content case, plus invalid UTF-8 and tokenizer/config
binding refusal cases.  Note: the SEP/TERM sequence digest is the historical
Tier-1 boundary bookkeeping digest, not the XSTK3 stored tape (XSTK3 stores no
SEP/TERM symbols; see `docs/xstk3-token-virtual-end-format.md`).

Usage:
  /home/erikg/emender/.venv/bin/python xsa/tests/w78b_tokenizer_fixtures.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

TOKENIZER_JSON = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path(
    "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
EXPECTED_TOKENIZER_SHA = (
    "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300")
EXPECTED_CONFIG_SHA = (
    "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a")
EXPECTED_VOCAB_SHA = (
    "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85")
EXPECTED_TOKENIZERS_VERSION = "0.22.2"
VOCAB_SIZE = 100278
SEP_ID = 100278
TERM_ID = 100279
EOS_ID = 100257
PAD_ID = 100277
BOUNDARY_ID = 100278
GUARD_ID = 100279


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bytes_to_unicode() -> dict[int, str]:
    bs = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, (chr(c) for c in cs)))


def byte_decoder() -> dict[str, int]:
    table = bytes_to_unicode()
    assert len(table) == 256
    return {v: k for k, v in table.items()}


def tokenize_doc(tok, dec: dict[str, int], raw: bytes) -> dict:
    """Reference tokenization: IDs + exact byte spans via ByteLevel decoder."""
    text = raw.decode("utf-8")
    enc = tok.encode(text, add_special_tokens=False)
    ids = [int(i) for i in enc.ids]
    spellings = [tok.id_to_token(i) for i in ids]
    spans = []
    pieces = []
    pos = 0
    for i, (token_id, spelling) in enumerate(zip(ids, spellings)):
        if not isinstance(spelling, str) or not spelling:
            raise RuntimeError(f"token {i} id {token_id} has bad spelling {spelling!r}")
        try:
            piece = bytes(bytearray(dec[c] for c in spelling))
        except KeyError as exc:
            raise RuntimeError(
                f"token {i} id {token_id} spelling {spelling!r} not byte-level: {exc}")
        if not piece:
            raise RuntimeError(f"token {i} id {token_id} has zero byte length")
        spans.append([pos, pos + len(piece)])
        pos += len(piece)
        pieces.append(piece)
    if b"".join(pieces) != raw:
        raise RuntimeError(
            f"token bytes do not tile raw document ({pos} vs {len(raw)})")
    return {"ids": ids, "byte_spans": spans}


def sequence_digest(doc_ids: list[list[int]]) -> dict:
    symbols: list[int] = []
    for ids in doc_ids:
        symbols.extend(ids)
        symbols.append(SEP_ID)
    symbols.append(TERM_ID)
    blob = b"".join(struct.pack("<I", s) for s in symbols)
    return {
        "separator_count": len(doc_ids),
        "terminator_count": 1,
        "n_symbols": len(symbols),
        "sequence_sha256": sha256_bytes(blob),
    }


def make_case(tok, dec, name: str, docs: list[bytes]) -> dict:
    expected_docs = []
    doc_ids = []
    first = 0
    for raw in docs:
        res = tokenize_doc(tok, dec, raw)
        expected_docs.append({
            "ids": res["ids"],
            "byte_spans": [x for span in res["byte_spans"] for x in span],
            "token_count": len(res["ids"]),
            "token_index_first": first,
        })
        first += len(res["ids"])
        doc_ids.append(res["ids"])
    seq = sequence_digest(doc_ids)
    return {
        "name": name,
        "docs": [{"hex": raw.hex()} for raw in docs],
        "expected_docs": expected_docs,
        "separator_count": seq["separator_count"],
        "terminator_count": seq["terminator_count"],
        "n_symbols": seq["n_symbols"],
        "sequence_sha256": seq["sequence_sha256"],
    }


def long_doc_bytes(target: int = 32768) -> bytes:
    chunks = [
        b"the quick brown fox jumps over the lazy dog. ",
        "unicode: h\u00e9llo w\u00f6rld \u6f22\u5b57 \U0001f600\n".encode("utf-8"),
        b"punctuation!!!???...<|endoftext|> ",
        b"numbers 1234567890 42 3.14159\t",
        b"line one\r\nline two\n\nline three ",
    ]
    out = bytearray()
    i = 0
    while len(out) < target:
        out.extend(chunks[i % len(chunks)])
        i += 1
    return bytes(out)


def build_fixture(tok) -> dict:
    dec = byte_decoder()
    content_cases = [
        make_case(tok, dec, "empty_docs", [b"", b"", b"a", b"", b"bc", b""]),
        make_case(tok, dec, "whitespace_punctuation", [
            b" ", b"  \t\t", b"\r\n\r\n", b"!!!???...,,,;;;",
            b"hello, world! (test) [x] {y} <z>", b"    leading and trailing    ",
        ]),
        make_case(tok, dec, "unicode_utf8_edges", [
            "h\u00e9llo w\u00f6rld".encode("utf-8"),
            "\u65e5\u672c\u8a9e\u30c6\u30ad\u30b9\u30c8".encode("utf-8"),
            "\U0001f600\U0001f680\U0001f9ea\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466".encode("utf-8"),
            "e\u0301 combining".encode("utf-8"),
            "\ufeffBOM start".encode("utf-8"),
            "zero\u200dwidth".encode("utf-8"),
            b"nul\x00byte",
            b"\x01\x02\x7f",
            "\U0001d573\U0001d58a\U0001d591\U0001d591\U0001d594 astral".encode("utf-8"),
            "\ufffd replacement".encode("utf-8"),
        ]),
        make_case(tok, dec, "special_token_looking_text", [
            b"<|endoftext|>",
            b"<|fim_prefix|>abc<|fim_suffix|>",
            b"<|pad|>",
            b"<|extra_id_0|>",
            b"|||PHONE_NUMBER|||",
            b"a<|endoftext|>b",
            b"<|endoftext",
            b"<|endoftext|",
            b"not <|special|> token",
            b"<|im_start|>hi<|im_end|>",
        ]),
        make_case(tok, dec, "long_doc_boundary", [
            b"short prefix",
            long_doc_bytes(32768),
            b"z",
        ]),
        make_case(tok, dec, "prefix_tail", [
            b"", b"a", b" leading", b"trailing ", b"\n", b" ", b"\t", b"A",
            b"wordprefixtail",
        ]),
    ]

    tokenize_refusal_cases = [
        {"name": "invalid_utf8_ff", "hex": "ff", "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "invalid_utf8_a_truncated", "hex": "61c3", "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "invalid_utf8_surrogate", "hex": "eda080", "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "invalid_utf8_overlong", "hex": "c0af", "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "invalid_utf8_lone_continuation", "hex": "80", "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
    ]

    binding_expectation = {
        "vocab_size": VOCAB_SIZE,
        "tokenizer": {
            "sha256": EXPECTED_TOKENIZER_SHA,
            "vocab_size": VOCAB_SIZE,
            "vocab_sha256": EXPECTED_VOCAB_SHA,
            "config_sha256": EXPECTED_CONFIG_SHA,
            "implementation": "tokenizers",
            "implementation_version": EXPECTED_TOKENIZERS_VERSION,
        },
        "special_token_policy": {
            "add_special_tokens": False,
            "boundary_id": BOUNDARY_ID,
            "byte_fallback": "exact byte-level decoder; token byte strings tile each document content interval",
            "eos_id": EOS_ID,
            "guard_id": GUARD_ID,
            "normalization": "none",
            "pad_id": PAD_ID,
            "stored_in_stream": False,
        },
        "framing_policy": {
            "name": "xsep_v1_flags1_last_partial_tail",
            "last_partial_tail": True,
            "separator_byte": 30,
            "m15_is_authority": True,
        },
    }

    zero_sha = "0" * 64
    binding_refusal_cases = [
        {"name": "config_add_prefix_space_true", "kind": "mutate_config_pointer",
         "pointer": "/add_prefix_space", "value": True,
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "config_bos_nonnull", "kind": "mutate_config_pointer",
         "pointer": "/bos_token", "value": "<|endoftext|>",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "config_eos_wrong", "kind": "mutate_config_pointer",
         "pointer": "/eos_token", "value": "<|pad|>",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "config_pad_wrong", "kind": "mutate_config_pointer",
         "pointer": "/pad_token", "value": "<|endoftext|>",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "config_cleanup_true", "kind": "mutate_config_pointer",
         "pointer": "/clean_up_tokenization_spaces", "value": True,
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "tokenizer_normalizer_nonnull", "kind": "mutate_tokenizer_pointer",
         "pointer": "/normalizer", "value": {"type": "NFC"},
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "tokenizer_post_processor_adds_special", "kind": "mutate_tokenizer_pointer",
         "pointer": "/post_processor/special_tokens",
         "value": {"<|bos|>": {"id": "<|bos|>", "ids": [EOS_ID], "tokens": ["<|endoftext|>"]}},
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "tokenizer_model_type_wrong", "kind": "mutate_tokenizer_pointer",
         "pointer": "/model/type", "value": "WordPiece",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "tokenizer_merges_empty", "kind": "mutate_tokenizer_pointer",
         "pointer": "/model/merges", "value": [],
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "tokenizer_decoder_wrong", "kind": "mutate_tokenizer_pointer",
         "pointer": "/decoder", "value": {"type": "WordPiece"},
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "corrupt_tokenizer_json", "kind": "corrupt_tokenizer_json",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "corrupt_config_json", "kind": "corrupt_config_json",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "tokenizer_file_hash_mismatch", "kind": "tokenizer_hash_mismatch",
         "pointer": "/tokenizer/sha256", "value": EXPECTED_TOKENIZER_SHA,
         "expected_code": "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH"},
        {"name": "config_file_hash_mismatch", "kind": "config_hash_mismatch",
         "expected_code": "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH"},
        {"name": "manifest_tokenizer_sha_mismatch", "kind": "manifest_pointer",
         "pointer": "/tokenizer/sha256", "value": zero_sha,
         "expected_code": "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH"},
        {"name": "manifest_vocab_sha_mismatch", "kind": "manifest_pointer",
         "pointer": "/tokenizer/vocab_sha256", "value": zero_sha,
         "expected_code": "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH"},
        {"name": "manifest_config_sha_mismatch", "kind": "manifest_pointer",
         "pointer": "/tokenizer/config_sha256", "value": zero_sha,
         "expected_code": "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH"},
        {"name": "manifest_impl_name_mismatch", "kind": "manifest_pointer",
         "pointer": "/tokenizer/implementation", "value": "custom-native",
         "expected_code": "TOKEN_INDEX_TOKENIZER_IMPL_MISMATCH"},
        {"name": "manifest_impl_version_mismatch", "kind": "manifest_pointer",
         "pointer": "/tokenizer/implementation_version", "value": "0.22.1",
         "expected_code": "TOKEN_INDEX_TOKENIZER_IMPL_MISMATCH"},
        {"name": "manifest_add_special_tokens_true", "kind": "manifest_pointer",
         "pointer": "/special_token_policy/add_special_tokens", "value": True,
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "manifest_stored_in_stream_true", "kind": "manifest_pointer",
         "pointer": "/special_token_policy/stored_in_stream", "value": True,
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "manifest_normalization_non_none", "kind": "manifest_pointer",
         "pointer": "/special_token_policy/normalization", "value": "NFC",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "manifest_eos_id_wrong", "kind": "manifest_pointer",
         "pointer": "/special_token_policy/eos_id", "value": 100256,
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "manifest_framing_policy_unknown", "kind": "manifest_pointer",
         "pointer": "/framing_policy/name", "value": "unknown_policy",
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "manifest_last_partial_tail_false", "kind": "manifest_pointer",
         "pointer": "/framing_policy/last_partial_tail", "value": False,
         "expected_code": "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED"},
        {"name": "nonlocal_tokenizer_path", "kind": "nonlocal_path",
         "path": "http://example.invalid/tokenizer.json",
         "expected_code": "TOKEN_INDEX_NONLOCAL_INPUT_REFUSED"},
        {"name": "missing_tokenizer_file", "kind": "missing_tokenizer",
         "expected_code": "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH"},
    ]

    return {
        "schema": "w78b-builtin-tokenizer-edge-fixtures-v1",
        "reference_implementation": {
            "name": "tokenizers",
            "version": EXPECTED_TOKENIZERS_VERSION,
            "language": "python",
            "tokenizer_sha256": EXPECTED_TOKENIZER_SHA,
            "tokenizer_config_sha256": EXPECTED_CONFIG_SHA,
            "vocab_sha256": EXPECTED_VOCAB_SHA,
            "vocab_size": VOCAB_SIZE,
        },
        "content_cases": content_cases,
        "tokenize_refusal_cases": tokenize_refusal_cases,
        "binding_expectation": binding_expectation,
        "binding_refusal_cases": binding_refusal_cases,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokenizer", default=str(TOKENIZER_JSON))
    ap.add_argument("--tokenizer-config", default=str(TOKENIZER_CONFIG))
    ap.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent / "fixtures"
                    / "w78b_tokenizer_edge_fixtures_v1.json"),
    )
    args = ap.parse_args()

    import tokenizers
    from tokenizers import Tokenizer

    if tokenizers.__version__ != EXPECTED_TOKENIZERS_VERSION:
        raise SystemExit(
            f"reference tokenizers version {tokenizers.__version__} != pinned {EXPECTED_TOKENIZERS_VERSION}"
        )
    tok_path = Path(args.tokenizer)
    cfg_path = Path(args.tokenizer_config)
    if sha256_file(tok_path) != EXPECTED_TOKENIZER_SHA:
        raise SystemExit("tokenizer.json sha256 mismatch")
    if sha256_file(cfg_path) != EXPECTED_CONFIG_SHA:
        raise SystemExit("tokenizer_config.json sha256 mismatch")
    tok = Tokenizer.from_file(str(tok_path))
    vocab = tok.get_vocab()
    vocab_canon = json.dumps(vocab, sort_keys=True, separators=(",", ":")).encode()
    if sha256_bytes(vocab_canon) != EXPECTED_VOCAB_SHA:
        raise SystemExit("vocab_sha256 mismatch")

    fixture = build_fixture(tok)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(fixture, indent=1, sort_keys=True) + "\n")
    print(json.dumps({
        "out": str(out_path),
        "sha256": sha256_file(out_path),
        "bytes": out_path.stat().st_size,
        "content_cases": len(fixture["content_cases"]),
        "tokenize_refusal_cases": len(fixture["tokenize_refusal_cases"]),
        "binding_refusal_cases": len(fixture["binding_refusal_cases"]),
    }, indent=2))


if __name__ == "__main__":
    main()
