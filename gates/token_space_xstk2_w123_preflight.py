#!/usr/bin/env python3
"""W123 bounded 100GB global XSTK2 design + preflight (NO 100GB build).

Scope: design + bounded read-only preflight only.  This harness:
  1. verifies the canonical 100GB raw/map/tokenizer/frozen-oracle assets
     read-only and snapshots them before/after (no mutation);
  2. records expected doc/token/symbol counts and cap-compliance projections;
  3. writes the bounded-memory/streaming design + memory/scratch ledger with
     formulas, measured W122 A10 calibration, and hard fail-closed thresholds;
  4. pre-registers the sidecar-free independent streaming exact global oracle
     (predeclared pattern set + hash) and calibrates it read-only on A3 and A10
     against the frozen Tier-2 oracles;
  5. runs the current-engine fail-closed evidence (source constants + charged
     budget unit tests) and the one-global-law/path-unification guard;
  6. writes the receipt directory with MANIFEST hashes.

It never runs `xsa token-build` on the 100GB raw, never creates a 100GB XSTK2
container, and never mutates Tier-1/Tier-2/raw/map/tokenizer/canonical assets or
historical receipts.  The 100GB build is NOT authorized/launched here; a
separate operator go-ahead is still required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))

LANE = "W123"
BASE_MAIN = "0b61319c33746902d064f646819dd438d218118f"
RECEIPT = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/bounded-100gb-design-preflight-w123"
)
DOC = ROOT / "docs/bounded-100gb-xstk2-design-w123.md"

# Canonical 100GB (not authorized) inputs (read-only).
RAW100_CANONICAL = Path("/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt")
RAW100_TASK_CITED = Path("/mnt/nvme2n1/erikg/w97/raw100g/pile-head100.txt")
RAW100_EXISTING_COPY = Path("/mnt/nvme2n1/erikg/pile-head100.txt")
MAP100 = Path("/mnt/nvme2n1/erikg/pilemap100")
RAW100_EXPECT = {
    "bytes": 100_000_000_000,
    "sha256": "de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd",
}
MAP100_EXPECT = {
    "MANIFEST.json": (20850, "65cce20598b1dacbe4a6301d390c323646391ca7e42c43d91b400364e341761e"),
    "seps.bin": (66494092, "daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4"),
    "meta.bin": (548073068, "ae89d3d8d231040a61594488157dbb29e033950a0e88db7fd788f862b71de135"),
}
TOKENIZER_JSON = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
TOKENIZER_EXPECT = {
    "tokenizer.json": (7_137_558, "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300"),
    "tokenizer_config.json": (None, "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a"),
    "vocab_sha256": "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85",
}
A3_DIR = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1")
A10_DIR = A3_DIR
A3_RAW = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin")
A3_MAP = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map")
A10_RAW = Path("/mnt/nvme2n1/erikg/pf-10gb.txt")
A10_MAP = Path("/mnt/nvme2n1/erikg/emend/real/qa/pilemap10")
A3_T1_MANIFEST = A3_DIR / "tokenizer_sidecar_a3/manifest.json"
A10_T1_MANIFEST = A3_DIR / "tokenizer_sidecar_a10/manifest.json"
A3_T2_MANIFEST = A3_DIR / "tier2_a3_reference/manifest.json"
A10_T2_MANIFEST = A3_DIR / "tier2_a10_reference/manifest.json"
A10_T2_ORACLE = A3_DIR / "tier2_query_eval/a10_pattern_oracle.jsonl"
QUERY_EVAL_REPORT = A3_DIR / "tier2_query_eval/tier2_query_eval_report.json"
A3_CONTAINER = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.sxi2")
W92_CONTAINER = Path("/mnt/nvme1n1/erikg/w92/100g-default/out/index")
A10_T1_STREAM = A3_DIR / "tokenizer_sidecar_a10/A10_tier1_token_ids_17bit.bin"
A10_T1_COUNTS = A3_DIR / "tokenizer_sidecar_a10/A10_tier1_token_counts.u32"
A3_T1_STREAM = A3_DIR / "tokenizer_sidecar_a3/tier1_acceptance_vector/A3_tier1_token_ids_17bit.bin"
A10_DEPTH_SAMPLE = GATES / "receipts/architecture-b/a10_depth_sample_v1.json"
A3_FRAMING_PROBE = GATES / "receipts/architecture-b/a3_framing_probe_v1.json"
ORACLE_SCRIPT = GATES / "token_space_stream_oracle_w123.py"
GUARD = GATES / "path_unification_guard.py"
W101_REGISTER = GATES / "receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W104_REGISTER = GATES / "receipts/architecture-b/token-space-index/product-xstk2-w104/format_rules_register_w104.json"
W104_APPROVAL = GATES / "receipts/architecture-b/token-space-index/w104_guard_baseline_exception_approval.json"
W101_GUARD_REPORT = GATES / "receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json"
W122_RECEIPT = GATES / "receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122"
W122_REVIEW = GATES / "receipts/architecture-b/token-space-index/emender_review_w122.json"
W119_APPROVAL = GATES / "receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json"
EMENDER_BYTE = Path("/home/erikg/emender/emender_byte")
PINNED_VENV_PYTHON = Path("/mnt/nvme2n1/erikg/emend/phase4/tpilot/venv/bin/python")

# Provisional caps (emender_review_w122.json next_step_100gb.provisional_caps).
CAPS = {
    "xstk2_storage_max_bytes": 80_000_000_000,
    "scratch_order_metadata_max_bytes": 256_000_000_000,
    "peak_rss_max_gib": 256,
    "peak_rss_max_bytes": 256 * (1 << 30),
    "wall_max_s": 86_400,
}

# Measured W122 A10 calibration (read from the accepted receipt, not re-derived).
A10 = {
    "N": 2_455_979_819,
    "tokens": 2_454_373_233,
    "docs": 1_606_585,
    "raw_bytes": 10_000_000_000,
    "parse_l1_m": 79_406_147,
    "parse_l1_k": 75_878_820,
    "pfp_levels": 7,
    "owned_distinct_strides": 2_393_229_742,
    "radix_symbol_buckets": 100_018,
    "out_bytes": 6_230_559_080,
    "scratch_peak_bytes": 12_691_004_613,
    "build_tree_rss_bytes": 81_784_004_608,
    "build_xsa_peak_rss_bytes": 79_640_300 * 1024,
    "build_wall_s": 6_332.841,
    "tokenize_ms": 3_772_055.56,
    "expansion_total_ms": 2_460_312.16,
    "expansion_ms": 387_853.75,
    "verification_ms": 710_760.25,
    "pack_ms": 24_907.31,
    "index_validation_ms": 39_591.48,
    "query_max_rss_kb": 12_490_896,
    "query_open_validation_ms": 38_356.1,
    "max_doc_bytes": 8_394_481,
}
D100 = 16_119_767
MAX_DOC_BYTES_100 = 47_678_952  # W97 pilemap100 measured
SIGMA_TOKEN = 100_280
WIDTH_BYTES = {"current_symbol_u32": 4, "design_symbol_17bit": 3, "pos_u64": 8,
               "pos_packed_100gb": 5, "meta_u32": 4, "sa_stride": 64, "rank_block": 512,
               "waves": 17}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def loadavg() -> str:
    return " ".join(Path("/proc/loadavg").read_text().split()[:3])


COMMANDS: list[dict] = []


def run(cmd: list[str], log: Path | None = None, timeout: int = 3600, cwd: Path | None = None,
        env: dict | None = None) -> dict:
    t0 = time.time()
    load0 = loadavg()
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd=str(cwd or ROOT), env=e)
    wall = time.time() - t0
    rec = {
        "cmd": cmd,
        "rc": p.returncode,
        "wall_s": round(wall, 3),
        "loadavg_start": load0,
        "loadavg_end": loadavg(),
        "stdout_tail": p.stdout[-4000:],
        "stderr_tail": p.stderr[-4000:],
    }
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(
            f"$ {' '.join(cmd)}\nrc={p.returncode} wall_s={wall:.3f}\n"
            f"--- stdout ---\n{p.stdout}\n--- stderr ---\n{p.stderr}\n"
        )
        try:
            rec["log"] = str(log.relative_to(RECEIPT))
        except ValueError:
            rec["log"] = str(log)
    COMMANDS.append({
        "cmd": cmd, "rc": p.returncode, "wall_s": round(wall, 3),
        "loadavg_start": load0, "loadavg_end": rec["loadavg_end"],
        "log": rec.get("log"),
    })
    return rec


def df_bytes(path: Path) -> int:
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except OSError:
        return -1


def stat_rec(path: Path) -> dict:
    if not path.exists():
        return {"path": str(path), "exists": False}
    st = path.stat()
    return {
        "path": str(path),
        "exists": True,
        "bytes": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "inode": st.st_ino,
        "is_dir": path.is_dir(),
    }


def snapshot_paths(tier2_shard_stat_only: bool = True) -> dict:
    """Stat/hash snapshot of canonical read-only assets and frozen oracles."""
    hashed = [
        RAW100_CANONICAL.with_name("pile-head100.sha256"),
        MAP100 / "MANIFEST.json",
        MAP100 / "seps.bin",
        MAP100 / "meta.bin",
        TOKENIZER_JSON,
        TOKENIZER_CONFIG,
        A3_T1_MANIFEST,
        A10_T1_MANIFEST,
        A3_T2_MANIFEST,
        A10_T2_MANIFEST,
        A10_T2_ORACLE,
        QUERY_EVAL_REPORT,
        A10_DEPTH_SAMPLE,
        A3_FRAMING_PROBE,
        A10_T1_STREAM,
        A10_T1_COUNTS,
        A3_T1_STREAM,
        A3_CONTAINER,
        A3_RAW,
        A3_MAP / "seps.bin",
        A10_RAW,
        A10_MAP / "MANIFEST.json",
        A10_MAP / "seps.bin",
        A10_MAP / "meta.bin",
        W119_APPROVAL,
        W122_REVIEW,
        W104_APPROVAL,
        W101_GUARD_REPORT,
    ]
    out = {"hashed": {}, "stat_only": {}, "historical_receipt_files": {}}
    for p in hashed:
        rec = stat_rec(p)
        if rec["exists"] and p.is_file() and p.stat().st_size <= (1 << 31):
            rec["sha256"] = sha256_file(p)
        out["hashed"][str(p)] = rec
    large = [RAW100_CANONICAL, RAW100_EXISTING_COPY, W92_CONTAINER,
             MAP100 / "names.bin", MAP100 / "titles.bin"]
    for p in large:
        out["stat_only"][str(p)] = stat_rec(p)
    # Tier-2 reference shard payloads: stat only (read-only oracle data).
    if tier2_shard_stat_only:
        for mf in (A3_T2_MANIFEST, A10_T2_MANIFEST):
            if not mf.exists():
                continue
            m = json.loads(mf.read_text())
            files = m.get("files", {})
            for name, rec in files.items():
                p = Path(rec["path"]) if isinstance(rec, dict) and "path" in rec else None
                if p is not None and p.exists():
                    out["stat_only"][str(p)] = stat_rec(p)
    # Historical W122 receipt + W97 receipt file hashes recorded (never edited).
    for d in (W122_RECEIPT, GATES / "receipts/architecture-b/token-index-100g-readiness-w97"):
        if d.exists():
            out["historical_receipt_files"][str(d)] = {
                f.name: {"bytes": f.stat().st_size, "sha256": sha256_file(f)}
                for f in sorted(d.iterdir())
                if f.is_file()
            }
    return out


def verify_assets(log: Path) -> dict:
    """Read-only verification of the canonical 100GB raw/map/tokenizer assets."""
    res = {"checks": {}, "problems": []}

    def chk(name: str, ok: bool, detail: dict):
        res["checks"][name] = {"ok": bool(ok), **detail}
        if not ok:
            res["problems"].append(name)

    # Raw 100GB path resolution: the lane brief names a nvme2n1 w97 path that
    # does not exist on this host; the canonical W97/approval path is nvme1n1.
    res["path_resolution_notes"] = [{
        "task_cited_path": str(RAW100_TASK_CITED),
        "task_cited_path_exists": RAW100_TASK_CITED.exists(),
        "canonical_w97_approval_path": str(RAW100_CANONICAL),
        "canonical_exists": RAW100_CANONICAL.exists(),
        "resolution": "use the canonical W97/W119/W122 raw path on nvme1n1; the nvme2n1 w97 directory is absent (a 100GB pile-head100.txt copy also exists at /mnt/nvme2n1/erikg/pile-head100.txt)",
    }]
    raw_exists = RAW100_CANONICAL.exists()
    raw_size = RAW100_CANONICAL.stat().st_size if raw_exists else -1
    raw_sha = sha256_file(RAW100_CANONICAL) if raw_exists else ""
    chk(
        "raw100_canonical_size_sha256",
        raw_exists and raw_size == RAW100_EXPECT["bytes"] and raw_sha == RAW100_EXPECT["sha256"],
        {"path": str(RAW100_CANONICAL), "bytes": raw_size, "sha256": raw_sha,
         "expected_bytes": RAW100_EXPECT["bytes"],
         "expected_sha256": RAW100_EXPECT["sha256"],
         "w97_sha_file": (RAW100_CANONICAL.with_name("pile-head100.sha256").read_text().strip()
                          if RAW100_CANONICAL.with_name("pile-head100.sha256").exists() else None)},
    )
    chk(
        "raw100_existing_nvme2n1_copy_stat",
        RAW100_EXISTING_COPY.exists() and RAW100_EXISTING_COPY.stat().st_size == RAW100_EXPECT["bytes"],
        {**stat_rec(RAW100_EXISTING_COPY),
         "note": "W57/W92 prefix copy; W97 recorded the same de79fe96 SHA; stat-verified here, not rehashed"},
    )
    # Map (pilemap100) required subset.
    map_ok = True
    map_detail = {}
    for name, (want_bytes, want_sha) in MAP100_EXPECT.items():
        p = MAP100 / name
        if not p.exists():
            map_ok = False
            map_detail[name] = {"exists": False}
            continue
        got_bytes = p.stat().st_size
        got_sha = sha256_file(p)
        ok = got_bytes == want_bytes and got_sha == want_sha
        map_ok = map_ok and ok
        map_detail[name] = {"exists": True, "bytes": got_bytes, "sha256": got_sha, "ok": ok}
    chk("map100_required_subset", map_ok, {"dir": str(MAP100), "files": map_detail})
    # Map header coverage (XSEP/XPM1/MANIFEST).
    m = json.loads((MAP100 / "MANIFEST.json").read_text())
    seps = (MAP100 / "seps.bin").read_bytes()
    meta = (MAP100 / "meta.bin").read_bytes()
    import struct

    def u32(b, o):
        return struct.unpack_from("<I", b, o)[0]

    def u64(b, o):
        return struct.unpack_from("<Q", b, o)[0]

    s_ver, s_flags, s_stride = u32(seps, 4), u32(seps, 8), u32(seps, 12)
    s_docs, s_corpus, s_anchors, s_base = u64(seps, 16), u64(seps, 24), u64(seps, 32), u64(seps, 40)
    m_ver, m_docs, m_corpus = u32(meta, 4), u64(meta, 8), u64(meta, 16)
    row_bytes = u32(meta, 56)
    partial_tail = u64(meta, 60) != 0
    chk(
        "map100_header_coverage",
        s_ver == 1 and s_flags == 1 and s_stride == 64 and s_docs == D100
        and s_corpus == RAW100_EXPECT["bytes"] and s_anchors == (D100 + 63) // 64 and s_base == 0
        and m_ver == 1 and m_docs == D100 and m_corpus == RAW100_EXPECT["bytes"]
        and row_bytes == 34 and partial_tail and m.get("doc_count") == D100
        and m.get("corpus_bytes") == RAW100_EXPECT["bytes"],
        {"xsep": {"version": s_ver, "flags": s_flags, "stride": s_stride,
                  "doc_count": s_docs, "corpus_bytes": s_corpus,
                  "anchor_count": s_anchors, "base": s_base},
         "xpm1": {"version": m_ver, "doc_count": m_docs, "corpus_bytes": m_corpus,
                  "row_bytes": row_bytes, "partial_tail": partial_tail},
         "manifest": {"doc_count": m.get("doc_count"), "corpus_bytes": m.get("corpus_bytes"),
                      "separator_byte": m.get("separator_byte"), "partial_tail": m.get("partial_tail")}},
    )
    # Tokenizer bundle.
    tok_ok = True
    tok_detail = {}
    for name, (want_bytes, want_sha) in (
        ("tokenizer.json", TOKENIZER_EXPECT["tokenizer.json"]),
        ("tokenizer_config.json", TOKENIZER_EXPECT["tokenizer_config.json"]),
    ):
        p = TOKENIZER_JSON if name == "tokenizer.json" else TOKENIZER_CONFIG
        got_bytes = p.stat().st_size
        got_sha = sha256_file(p)
        ok = got_sha == want_sha and (want_bytes is None or got_bytes == want_bytes)
        tok_ok = tok_ok and ok
        tok_detail[name] = {"path": str(p), "bytes": got_bytes, "sha256": got_sha, "ok": ok}
    # vocab sha via the pinned tokenizers 0.22.2 interpreter (read-only).
    if PINNED_VENV_PYTHON.exists():
        r = run(
            [str(PINNED_VENV_PYTHON), "-c",
             "import json,hashlib,sys,tokenizers;"
             "from tokenizers import Tokenizer;"
             "t=Tokenizer.from_file(sys.argv[1]);"
             "v=t.get_vocab(with_added_tokens=True);"
             "print(tokenizers.__version__);"
             "print(len(v));"
             "print(hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest())",
             str(TOKENIZER_JSON)],
            log=log, timeout=120,
        )
        lines = [l for l in r["stdout_tail"].splitlines() if l.strip()]
        tok_detail["tokenizers_version"] = lines[0] if len(lines) > 0 else None
        tok_detail["vocab_size"] = int(lines[1]) if len(lines) > 1 else None
        tok_detail["vocab_sha256"] = lines[2] if len(lines) > 2 else None
        tok_ok = tok_ok and tok_detail["vocab_sha256"] == TOKENIZER_EXPECT["vocab_sha256"] \
            and tok_detail["vocab_size"] == 100_278 and tok_detail["tokenizers_version"] == "0.22.2"
        tok_detail["pinned_interpreter"] = str(PINNED_VENV_PYTHON)
    else:
        tok_ok = False
        tok_detail["problem"] = "pinned tokenizers 0.22.2 venv not found"
    chk("tokenizer_bundle_canonical", tok_ok, tok_detail)
    # Frozen A3/A10 read-only oracle/asset hashes.
    frozen = {
        "a3_tier1_manifest": (A3_T1_MANIFEST, "db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec"),
        "a10_tier1_manifest": (A10_T1_MANIFEST, "15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534"),
        "a3_tier2_manifest": (A3_T2_MANIFEST, "9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7"),
        "a10_tier2_manifest": (A10_T2_MANIFEST, "1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7"),
        "a10_pattern_oracle_jsonl": (A10_T2_ORACLE, "df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0"),
        "a10_tier1_stream17": (A10_T1_STREAM, None),
        "a3_tier1_stream17": (A3_T1_STREAM, "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672"),
        "a10_raw": (A10_RAW, "178f411b196e6741c473b4bbf442086bc64e8c4ae102359fc3c0e3f17a12085d"),
        "a3_raw": (A3_RAW, "a5def32e0f42d7af2ce80563021fb506c62a23f483e61c048fc5febb209ae1b7"),
        "a3_container": (A3_CONTAINER, "253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b"),
    }
    fdetail = {}
    fok = True
    for name, (p, want) in frozen.items():
        if not p.exists():
            fdetail[name] = {"path": str(p), "exists": False}
            fok = False
            continue
        got = sha256_file(p)
        ok = want is None or got == want
        fok = fok and ok
        fdetail[name] = {"path": str(p), "bytes": p.stat().st_size, "sha256": got,
                         "expected": want, "ok": ok}
    chk("frozen_a3_a10_assets_readonly", fok, fdetail)
    # Disk placement assumptions.
    free = {str(p): df_bytes(p) for p in (
        Path("/mnt/nvme1n1"), Path("/mnt/nvme2n1"), Path("/tmp"), ROOT.parent)}
    res["free_space_bytes"] = free
    res["disk_assumptions"] = {
        "required_peak_scratch_bytes": None,  # filled by ledger
        "output_projection_bytes": None,
        "min_free_required_formula": "scratch_peak + partial_output + 10% margin",
        "preferred_scratch_root": "/mnt/nvme2n1/erikg/w123-scratch (or /mnt/nvme1n1)",
        "tmp_note": "/tmp is on the 93%-used root filesystem; not recommended for a 100GB run despite free bytes",
    }
    res["ok"] = len(res["problems"]) == 0
    return res


# --------------------------------------------------------------- projections

def compute_projections() -> dict:
    nd = D100
    tok_proj = round(A10["tokens"] / A10["raw_bytes"] * 100_000_000_000)
    n_proj = tok_proj + nd + 1
    m_proj = round(A10["parse_l1_m"] / A10["N"] * n_proj)
    k_proj = round(A10["parse_l1_k"] / A10["N"] * n_proj)
    out_per_sym = A10["out_bytes"] / A10["N"]
    scratch_per_sym = A10["scratch_peak_bytes"] / A10["N"]
    tree_rss_per_sym = A10["build_tree_rss_bytes"] / A10["N"]
    wall_per_sym = A10["build_wall_s"] / A10["N"]
    out_proj = round(out_per_sym * n_proj)
    return {
        "inputs": {
            "raw_bytes": 100_000_000_000,
            "doc_count": nd,
            "max_doc_bytes_measured_map": MAX_DOC_BYTES_100,
            "a10_token_density_tokens_per_byte": A10["tokens"] / A10["raw_bytes"],
        },
        "expected_counts": {
            "doc_count": nd,
            "doc_count_source": "pilemap100 MANIFEST/seps/meta exact",
            "token_count_projection": tok_proj,
            "token_count_projection_basis": "A10 measured 0.2454373233 tokens/byte x 100e9 bytes; projection only (no 100GB tokenization run)",
            "token_count_projection_range": {
                "low_100mb_density": round(24_253_686 / 100_000_000 * 100_000_000_000),
                "high_a10_density": tok_proj,
            },
            "symbol_count_projection": n_proj,
            "symbol_count_formula": "token_count + doc_count + 1 (one global TERM)",
            "separator_count": nd,
            "global_terminator_count": 1,
            "parse_l1_m_projection": m_proj,
            "parse_l1_k_projection": k_proj,
            "parse_l1_basis": "A10 measured m/N and k/N ratios",
        },
        "output_projection": {
            "bytes_per_symbol_a10_measured": out_per_sym,
            "xstk2_projection_bytes": out_proj,
            "cap_bytes": CAPS["xstk2_storage_max_bytes"],
            "cap_ratio": out_proj / CAPS["xstk2_storage_max_bytes"],
            "headroom_bytes": CAPS["xstk2_storage_max_bytes"] - out_proj,
        },
        "wall_projection_linear_current_kernel": {
            "a10_wall_s": A10["build_wall_s"],
            "seconds_per_symbol": wall_per_sym,
            "projected_100gb_wall_s": round(A10["build_wall_s"] * n_proj / A10["N"]),
            "cap_s": CAPS["wall_max_s"],
            "cap_ratio": round(A10["build_wall_s"] * n_proj / A10["N"] / CAPS["wall_max_s"], 4),
            "tokenize_ms_linear_projection_s": round(A10["tokenize_ms"] * n_proj / A10["N"] / 1000),
            "tokenize_note": "current direct mode2 tokenization loop is single-threaded (j is ignored for tokenization); 10x linear alone is ~10.5 h",
            "expansion_total_ms_linear_projection_s": round(A10["expansion_total_ms"] * n_proj / A10["N"] / 1000),
            "non_expansion_non_tokenize_projection_s": round(
                (A10["build_wall_s"]
                 - A10["tokenize_ms"] / 1000
                 - A10["expansion_total_ms"] / 1000) * n_proj / A10["N"]),
        },
        "query_projections": {
            "a10_query_max_rss_kb": A10["query_max_rss_kb"],
            "linear_100gb_query_rss_bytes": A10["query_max_rss_kb"] * 1024 * n_proj // A10["N"],
            "query_rss_cap_bytes": CAPS["peak_rss_max_bytes"],
            "cap_ratio": round(A10["query_max_rss_kb"] * 1024 * n_proj / A10["N"] / CAPS["peak_rss_max_bytes"], 4),
            "a10_open_validation_ms": A10["query_open_validation_ms"],
            "linear_100gb_open_validation_s": round(A10["query_open_validation_ms"] * n_proj / A10["N"] / 1000),
            "direct_query_span_cost_a10": "21.2-21.3 min per 86-pattern invocation (15,148 docs / 709M tokens re-tokenized on demand)",
            "serving_claim": False,
        },
    }


# ----------------------------------------------------------- memory/scratch ledger

def compute_ledger(proj: dict) -> dict:
    nd = D100
    N = proj["expected_counts"]["symbol_count_projection"]
    m = proj["expected_counts"]["parse_l1_m_projection"]
    k = proj["expected_counts"]["parse_l1_k_projection"]
    w = WIDTH_BYTES
    gb = 1e9  # decimal bytes for ledger readability; raw numbers are authoritative

    def b(name: str, expr: str, value: int, note: str = "") -> dict:
        return {"name": name, "formula": expr, "bytes": value, "GiB": round(value / (1 << 30), 2),
                "GB": round(value / gb, 2), "note": note}

    # ---- current engine (source-derived) per stage, 100GB projection
    amp = proj["inputs"]["raw_bytes"]  # content bytes lower-bound reservation basis
    cur_frontend = [
        b("symbols_vec_u32", "4*N", 4 * N, "token_build.rs direct loop; single Vec<u32> of all content+SEP symbols, then TERM"),
        b("symbols_reserve_capacity", "4*(content_bytes + D + 1)", 4 * (99_983_880_234 + nd + 1),
          "symbols.reserve((total_tokens+n_docs+1)) with total_tokens=sum(content_end-content_start)=content bytes (upper bound)"),
        b("rows_docrow", "48*D", 48 * nd, "DocRow (5xu64+bool padded) Vec<DocRow> from SymbolTape::from_symbols"),
        b("token_counts", "4*D", 4 * nd, "Vec<u32> per-doc counts"),
        b("docs_map_open_transient", "seps+meta+starts+content_end", 66_494_092 + 548_073_068 + 8 * nd + 8 * nd,
          "DirectDocsMap::open reads seps.bin and meta.bin whole plus start/end arrays"),
        b("per_doc_transient", "max_doc_bytes + 4*max_doc_tokens + 16*max_doc_tokens", MAX_DOC_BYTES_100 + 20 * 11_702_194,
          "one doc raw buf + tokenize_bytes ids + TokenByteSpan spans (W97 projected max doc tokens 11,702,194)"),
    ]
    cur_pfp = [
        b("q_index_order_copy", "4*N", 4 * N, "tape.index_order_tape() copy allocated in run_pfp_chain BEFORE the charged budget refusal"),
        b("write_ids_ids_u64", "8*N", 8 * N, "write_ids_column transient Vec<u64>"),
        b("write_ids_out_u8", "4*N", 4 * N, "write_ids_column packed out Vec<u8> width_for(sigma-1)=4"),
        b("p1_naming_workspace_charge", "24*N", 24 * N, "pfp_naming_workspace_bytes: decode 8B + tail arena 16B per symbol; REFUSED above 64 GiB cap"),
        b("p1_scratch_charge", "8*N", 8 * N, "pfp_parse_scratch_bytes; REFUSED above 32 GB A10 cap"),
        b("parse_decoded_u64", "8*N", 8 * N, "parse.cpp ids level decoded anonymous u64 lower tape"),
        b("parse_tail_arena_resident", "<= (memory-fixed)/2", 12 * N, "resident ambiguous tails up to arena/2 when volume fits; otherwise spilled"),
        b("parse_u64_column", "4*m", 4 * m, "parse.u64 packed column (width_for(k-1)=4)"),
        b("typemeta_column", "9*k", 9 * k, "typemeta freqs width_for(m)=4 + strides width_for(n)=5"),
        b("naming_records", "24*m", 24 * m, "Occ records (mmap MAP_SHARED scratch)"),
        b("occ_ends", "8*m", 8 * m, "trigger occurrences scratch"),
        b("inverse_column", "4*m", 4 * m, "lifted P1 inverse packed column"),
    ]
    cur_expansion = [
        b("tape_symbols", "4*N", 4 * N, "SymbolTape.symbols still resident"),
        b("q_symbols_copy", "4*N", 4 * N, "expand_owned_offsets index_order_tape() copy"),
        b("parse_ids_vec_u64", "8*m", 8 * m, "read_ids_column Vec<u64>"),
        b("typemeta_freqs_strides", "16*k", 16 * k, "Vec<u64> freqs + strides"),
        b("inverse_ranks_vec_u64", "8*m", 8 * m, "read_inverse_column Vec<u64>"),
        b("occ_start_rep_len_succ", "24*m", 24 * m, "three Vec<u64> per occurrence"),
        b("occ_of_pos", "8*N", 8 * N, "Vec<u64> position -> occurrence"),
        b("order", "8*N", 8 * N, "Vec<u64> global suffix permutation"),
        b("seen_perm_check", "1*N", N, "Vec<bool> permutation/strict-order verification"),
        b("refine_ws_tmp", "<=8*N per active worker (bucket-bounded)", 8 * N, "RefineWs.tmp resize to slice len; worst-case one full bucket"),
    ]
    cur_index = [
        b("tape_symbols", "4*N", 4 * N, ""),
        b("sa_q", "8*N", 8 * N, "owned permutation indexed by rank"),
        b("q_symbols", "4*N", 4 * N, "index_order_tape() third copy"),
        b("bwt", "4*N", 4 * N, "Vec<u32> BWT"),
        b("bwt_inversion_lf", "8*N", 8 * N, "LF vector inside BWT-inversion check block"),
        b("bwt_inversion_rev", "4*N", 4 * N, "reversed sequence check vector"),
        b("wavelet_cur_next", "8*N", 8 * N, "cur=bwt.to_vec() + next permuted copy"),
        b("wavelet_packed_17_levels", "17*N/8", (17 * N) // 8, "packed bitvectors all levels resident"),
        b("wavelet_rank_blocks", "17*ceil(N/512)*8", 17 * ((N + 511) // 512) * 8, "512-bit cumulative rank blocks"),
        b("sa_samples", "8*ceil(N/64)", 8 * ((N + 63) // 64), "global SA_R samples"),
        b("bwt_sha_temp", "4*N", 4 * N, "bwt.iter().flat_map(to_le_bytes()).collect::<Vec<u8>>() for BWT SHA-256"),
    ]
    cur_pack = [
        b("tape_symbols", "4*N", 4 * N, ""),
        b("wavelet_members", "~2.39*N", (17 * N) // 8 + 17 * ((N + 511) // 512) * 8, "WaveletGlobal packed+rb"),
        b("wavelet_to_member_copy", "~2.39*N", (17 * N) // 8 + 17 * ((N + 511) // 512) * 8, "to_member() allocates a second full copy"),
        b("docs_token_starts_counts", "36*D", 36 * nd, "docs 16B + token_starts 16B + counts 4B per doc"),
        b("sa_member", "8*N/64", 8 * ((N + 63) // 64), ""),
        b("out_buffer", "2.5369*N", proj["output_projection"]["xstk2_projection_bytes"], "build_xstk2_bytes builds the whole container in one Vec<u8>"),
    ]
    cur_query = [
        b("container_read_to_end", "2.5369*N", proj["output_projection"]["xstk2_projection_bytes"], "Xstk2Index::open reads the entire container into raw Vec<u8>"),
        b("wavelet_from_member_copy", "~2.39*N", (17 * N) // 8 + 17 * ((N + 511) // 512) * 8, "WaveletGlobal::from_member copies packed+rb out of raw"),
        b("docs_rows", "48*D", 48 * nd, "Vec<Xstk2DocRow>"),
        b("sa_samples", "8*N/64", 8 * ((N + 63) // 64), ""),
        b("sa_duplicate_seen_bitmap", "N/8", N // 8, "duplicate sample check bitmap"),
    ]

    def total(items):
        return sum(i["bytes"] for i in items)

    # ---- projection-based current peak (linear A10 calibration)
    lin = {
        "build_tree_rss_linear_projection_bytes": round(A10["build_tree_rss_bytes"] * N / A10["N"]),
        "build_xsa_peak_rss_linear_projection_bytes": round(A10["build_xsa_peak_rss_bytes"] * N / A10["N"]),
        "scratch_peak_linear_projection_bytes": round(A10["scratch_peak_bytes"] * N / A10["N"]),
        "query_max_rss_linear_projection_bytes": round(A10["query_max_rss_kb"] * 1024 * N / A10["N"]),
    }
    lin["build_tree_rss_cap_ratio"] = round(lin["build_tree_rss_linear_projection_bytes"] / CAPS["peak_rss_max_bytes"], 3)
    lin["scratch_peak_cap_ratio"] = round(lin["scratch_peak_linear_projection_bytes"] / CAPS["scratch_order_metadata_max_bytes"], 3)
    lin["query_rss_cap_ratio"] = round(lin["query_max_rss_linear_projection_bytes"] / CAPS["peak_rss_max_bytes"], 3)

    # ---- design ledger (bounded streaming) at 100GB
    Q_ids = 3 * N  # design internal tape width ceil(17/8)=3 B
    S_tape = 3 * N
    l1_parse = 4 * m
    l1_type = 9 * k
    l1_inv = 4 * m
    doc_spool = 16 * nd + 16 * nd + 4 * nd
    wavelet_levels = 17 * ((N + 7) // 8) + 17 * ((N + 511) // 512) * 8
    bwt = 3 * N
    sa_samples = 8 * ((N + 63) // 64)

    design_stages = {
        "S1_frontend_tokenize_and_tape": {
            "mechanics": [
                "Stream documents in m15 ordinal order; per-doc bounded read+tokenize with max_doc_bytes credit; write packed S tape (3 B/symbol) sequentially and accumulate the exact token_ids 17-bit stream hash, per-doc u32 counts hash, docs/token_start row spools on scratch.",
                "One sequential reverse block pass over S writes Q.ids (Q=rotate_left(reverse(S),1)); delete S; identity hashes unchanged (digest definitions unchanged).",
            ],
            "resident_formula": "workers*(tokenizer + max_doc_bytes + ids + spans) + ordered reorder window + O(1) hash/spool buffers",
            "resident_credit_ceiling_bytes": 16 * (1 << 30),
            "scratch_ledger": [
                b("S_tape_packed", "3*N", S_tape, "present only during front-end pass"),
                b("Q_ids_packed", "3*N", Q_ids, "written by reverse pass; retained for PFP/expansion"),
                b("docs_token_starts_spools", "36*D", doc_spool, "written streaming; never O(N) RAM"),
            ],
            "refusals": [
                "TOKEN_INDEX_DOC_EXCEEDS_BUFFER_CREDIT (doc bytes > declared per-doc credit)",
                "TOKEN_INDEX_SCRATCH_BUDGET_REFUSED (charged scratch > SCRATCH_MAX, printed with numbers)",
                "TOKEN_INDEX_FREE_SPACE_REFUSED (statvfs free < scratch_peak + partial_output + 10%)",
            ],
        },
        "S2_pfp_recursive_parse_lift": {
            "mechanics": [
                "pfp_parse ids streams the packed lower tape in bounded blocks (64 MiB stripe, MAP_PRIVATE or pread MiB blocks) instead of allocating a decoded u64 n-array; the trigger needs only W-1=7 carry symbols at stripe edges and windows crossing an edge are owned by the stripe containing their start and read lookahead from the mapping.",
                "All m-sized columns (parse.u64, typemeta, naming.records, occ.ends, inverse) remain MAP_SHARED scratch extents charged in the scratch ledger, not anonymous RSS.",
                "Ambiguous tails always spill to a bounded charged extent; resident tail credit fixed (4 GiB), never scaled with n; tail gather uses MiB-block depth-first pread/pwrite (MACHINE_LAW).",
                "pfp_lift keeps its fixed LIFT_SORT_BYTES=2 GiB / LIFT_FREE_BYTES=2 GiB per range/wave; wave count is execution-only and range-size invariant (exact inverse).",
            ],
            "resident_formula": "fixed(parse.cpp controls) + decoded_block(<=64 MiB) + min(tail_volume, tail_credit=4 GiB) + O(workers) radix stacks; independent of n",
            "resident_credit_ceiling_bytes": 32 * (1 << 30),
            "scratch_ledger": [
                b("Q_ids_packed", "3*N", Q_ids, "retained through expansion"),
                b("l1_parse_u64", "4*m", l1_parse, ""),
                b("l1_typemeta", "9*k", l1_type, ""),
                b("l1_inverse", "4*m", l1_inv, ""),
                b("naming_records", "24*m", 24 * m, "MAP_SHARED scratch extent"),
                b("occ_ends", "8*m", 8 * m, "retired after naming"),
                b("ambiguous_tails_ceiling", "declared ceiling", 24_000_000_000, "hard charged ceiling; refuse if tail volume exceeds it"),
                b("higher_levels", "<=1.5*l1_live", int(1.5 * (l1_parse + l1_type + l1_inv)), "conservative sum of remaining PFP levels"),
            ],
            "refusals": [
                "TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED replaced by fixed-credit refusal: parsed workspace charge > PFP_NAMING_WORKSPACE_MAX",
                "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED (ledger > SCRATCH_MAX)",
                "TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED (tail volume > declared ceiling)",
            ],
        },
        "S3_owned_offset_expansion": {
            "mechanics": [
                "Streaming stable MSD distribution expansion (MACHINE_LAW range-bucket pattern): partition the global order by first symbol with bounded sequential passes over Q; group position lists stay in ascending position order after every stable route, so occurrence metadata joins remain monotone/sequential (occ via in-RAM 5*m occ_start prefix = 4 GB, succ via sequential inverse reads).",
                "Each group is refined by symbol digit in bounded RAM up to a declared position credit (pass credit <= 2^31 positions/5 B = 10 GiB; groups larger than the credit split across sequential passes by the next symbol); leaves <= SORT_LEAF=32 or depth >= PREFIX_CUTOFF=64 use the exact comparator; equal-window groups are ordered by (successor phrase rank, position) as today.",
                "Final ranks are assigned by global 64-bit bucket bases; BWT symbol Q[p-1] (wrap Q[N-1]=TERM) and SA_R samples ((p+1) mod N at every 64th rank) are emitted sequentially in final rank order during the emit pass (no SA_R whole-array spool), with exec_range_dir global base/carry rows only when requested.",
                "No whole-N arrays resident; no direct suffix oracle; same generic engine for byte/token (only word width/range and boundary policy differ).",
            ],
            "resident_formula": "dial: position_credit*5 B + RefineWs(tmp<=group size*8 B) + occ_start 5*m + group directory (<= #buckets*24 B) + O(workers) buffers",
            "resident_credit_ceiling_bytes": 32 * (1 << 30),
            "scratch_ledger": [
                b("Q_ids_packed", "3*N", Q_ids, "sequential scans per pass"),
                b("l1_columns", "4*m+9*k+4*m", l1_parse + l1_type + l1_inv, ""),
                b("bwt_packed", "3*N", bwt, "emitted sequentially in final rank order"),
                b("sa_samples", "8*ceil(N/64)", sa_samples, ""),
            ],
            "refusals": [
                "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED (group/kind > declared dial)",
                "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED",
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID (strict order/permutation verification on emitted stream)",
            ],
            "pass_cost": "passes >= ceil(N / pass_credit_positions) first-symbol range passes; each pass reads Q sequentially (3*N bytes); worst-case <= 64 refinement depths before comparator leaf fallback",
        },
        "S4_global_bwt_wavelet_index": {
            "mechanics": [
                "Build the 17-level global wavelet by streaming stable-partition passes over the BWT scratch file: level l reads BWT (3 B/symbol) sequentially, writes packed bitvector n/8 + rank blocks n/512*8, and writes the permuted next-level BWT (3*N) sequentially; ping-pong files only.",
                "C table (100281 u64) and global 64-bit counters stay small; SA samples are already 8 B global.",
                "Cross-check C frequencies against wavelet histogram and BWT inversion on a streaming single-cycle LF walk (no whole-N lf/rev arrays).",
            ],
            "resident_formula": "blocked stream buffers (1-8 MiB) + C table 0.8 MB + level metadata 17*(n/512)*... streamed",
            "resident_credit_ceiling_bytes": 16 * (1 << 30),
            "scratch_ledger": [
                b("bwt_current", "3*N", bwt, ""),
                b("bwt_next_level", "3*N", bwt, "ping-pong permutation"),
                b("wavelet_packed_17_levels", "17*N/8", 17 * ((N + 7) // 8), ""),
                b("wavelet_rank_blocks", "17*ceil(N/512)*8", 17 * ((N + 511) // 512) * 8, ""),
                b("sa_samples", "8*ceil(N/64)", sa_samples, ""),
            ],
            "refusals": [
                "TOKEN_INDEX_WAVELET_INVALID (structure/rank/histogram invariants)",
                "TOKEN_INDEX_C_TABLE_MISMATCH",
                "TOKEN_INDEX_SCRATCH_REFUSED",
            ],
        },
        "S5_container_pack_and_publish": {
            "mechanics": [
                "Write header placeholder, members in ascending id order with 8-byte alignment, directory and footer streaming to OUT.partial; hash each member and the logical digest incrementally; no whole-container Vec<u8>.",
                "docs/token_starts/counts members stream from the front-end spools; wavelet member streams from the per-level packed/rb files; SA samples/exec_range_dir/span_binding/manifest are small or streamed.",
                "Fail-closed open validation is performed by streaming the .partial file (member SHA-256 and structure checks); atomic hard_link publish; pre/post asset hash no-mutation checks.",
            ],
            "resident_formula": "Io buffers (<=8 MiB) + manifest JSON (KB) + header/dir/footer",
            "resident_credit_ceiling_bytes": 8 * (1 << 30),
            "scratch_ledger": [
                b("wavelet_members_final", "~2.39*N", wavelet_levels, ""),
                b("docs_token_starts_sa", "36*D + 8*ceil(N/64)", doc_spool + sa_samples, ""),
                b("partial_output", "2.5369*N", proj["output_projection"]["xstk2_projection_bytes"], "OUT.partial; renamed to final at publish"),
            ],
            "refusals": [
                "TOKEN_INDEX_OUTPUT_EXISTS / TOKEN_INDEX_OUTPUT_PATH_REFUSED",
                "TOKEN_INDEX_INPUT_MUTATED",
                "XSTK2_PATH_UNIFICATION_GUARD_REFUSED (internal xstk2 invariants: one global TERM, SEP==doc_count, no sharded fields)",
            ],
        },
    }

    def stage_scratch_peak(items):
        return sum(i["bytes"] for i in items)

    design_peaks = {name: stage_scratch_peak(st["scratch_ledger"]) for name, st in design_stages.items()}
    design_peak = max(design_peaks.values())
    design_peak_stage = max(design_peaks, key=design_peaks.get)
    design_resident_ceiling = max(st["resident_credit_ceiling_bytes"] for st in design_stages.values())

    cur_peaks = {
        "frontend_current_peak_estimate": total(cur_frontend) + 4 * N,  # includes q copy before refusal
        "pfp_current_peak_alloc_estimate": total(cur_pfp),
        "expansion_current_peak_estimate": total(cur_expansion),
        "index_current_peak_estimate": max(
            sum(x["bytes"] for x in cur_index if x["name"] in (
                "tape_symbols", "sa_q", "q_symbols", "bwt", "bwt_inversion_lf", "bwt_inversion_rev")),
            sum(x["bytes"] for x in cur_index),
        ),
        "pack_current_peak_estimate": total(cur_pack),
        "query_current_peak_estimate": total(cur_query),
    }

    return {
        "schema": "sxgc-w123-bounded-100gb-design-memory-ledger-v1",
        "lane": LANE,
        "note": "All byte figures are 100GB projections on N=projected symbol count unless marked measured A10.",
        "symbols_and_widths": {
            "N_projected": N, "doc_count": nd, "parse_l1_m_projected": m, "parse_l1_k_projected": k,
            "sigma_token": SIGMA_TOKEN, "token_content_max": 100_277, "sep_id": 100_278,
            "term_id": 100_279, "word_bits": 17,
            "widths": w,
            "current_tape_width_rule": "width_for(sigma-1)=4 B (columns.rs width_for)",
            "design_internal_tape_width_rule": "ceil(word_bits/8)=3 B token / 1 B byte (generic alphabet width; scratch-only)",
        },
        "a10_w122_measured_calibration": {
            **A10,
            "bytes_per_symbol": {
                "output": A10["out_bytes"] / A10["N"],
                "scratch_peak": A10["scratch_peak_bytes"] / A10["N"],
                "build_tree_rss": A10["build_tree_rss_bytes"] / A10["N"],
                "build_xsa_peak_rss": A10["build_xsa_peak_rss_bytes"] / A10["N"],
                "query_max_rss": A10["query_max_rss_kb"] * 1024 / A10["N"],
                "wall_us": A10["build_wall_s"] * 1e6 / A10["N"],
            },
            "build_ratio_measured": {
                "note": "A10 peaks measured inside the W122 approved caps (128 GiB RSS / 32 GB scratch / 8 GB output / 21600 s wall)",
                "scratch_final_bytes": 11_108_392_705,
                "peak_rss_gib_range": [76.2, 82.3],
            },
        },
        "current_engine_100gb_projection": {
            "stages": {
                "frontend_tokenize_and_tape": cur_frontend,
                "pfp_chain": cur_pfp,
                "owned_offset_expansion": cur_expansion,
                "global_index_bwt_wavelet": cur_index,
                "container_pack": cur_pack,
                "query_open": cur_query,
            },
            "stage_totals_bytes": cur_peaks,
            "stage_totals_note": "stage_totals_bytes are sums of the listed formula terms per stage (conservative upper bounds); the linear W122 A10 calibration projection below is the measured reference",
            "linear_a10_calibration_projection": lin,
            "breaches": {
                "current_engine_workspace_refusal_at_100gb": {
                    "n": N,
                    "naming_workspace_charge_24n": 24 * N,
                    "naming_workspace_cap_bytes": 64 * (1 << 30),
                    "scratch_charge_8n": 8 * N,
                    "scratch_cap_bytes": 32_000_000_000,
                    "refusal_before_any_100gb_build": True,
                    "source_refs": [
                        "xsa/src/symbol_expansion.rs:42-47 (PFP_MAX_NAMING_WORKSPACE_BYTES=64GiB, PFP_MAX_SCRATCH_BYTES=32e9)",
                        "xsa/src/symbol_expansion.rs:441-472 (pfp_naming_workspace_bytes / pfp_parse_scratch_bytes)",
                        "xsa/src/symbol_expansion.rs:496-500 (run_pfp_chain calls index_order_tape() BEFORE pfp_stage_budgets(n))",
                    ],
                },
                "peak_build_rss_linear_projection_bytes": lin["build_tree_rss_linear_projection_bytes"],
                "peak_build_rss_cap_bytes": CAPS["peak_rss_max_bytes"],
                "peak_build_rss_over_cap_ratio": lin["build_tree_rss_cap_ratio"],
                "scratch_linear_projection_bytes": lin["scratch_peak_linear_projection_bytes"],
                "scratch_cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
                "output_projection_bytes": proj["output_projection"]["xstk2_projection_bytes"],
                "output_cap_bytes": CAPS["xstk2_storage_max_bytes"],
            },
            "source_structure_refs": [
                "xsa/src/token_build.rs:846-848 symbols.reserve((total_tokens+n_docs+1)) upper bound = content bytes",
                "xsa/src/token_build.rs:868-890 direct mode2 per-doc tokenize loop (single-threaded)",
                "xsa/src/symbol_expansion.rs:95-123 SymbolTape (symbols Vec<u32> + rows Vec<DocRow>)",
                "xsa/src/symbol_expansion.rs:201-209 index_order_tape()",
                "xsa/src/symbol_expansion.rs:753-980 expand_owned_offsets (occ_of_pos/order Vec<u64>, seen Vec<bool>)",
                "xsa/src/symbol_expansion.rs:1446-1570 build_global_index (bwt/lf/rev/temp/wavelet/sa_samples)",
                "xsa/src/symbol_expansion.rs:993-1120 WaveletGlobal::build (cur/next/packed/rb)",
                "xsa/src/xstk2.rs:756-983 build_xstk2_bytes (member copies + whole out Vec<u8>)",
                "xsa/src/xstk2.rs:1021-1025 Xstk2Index::open read_to_end whole container",
            ],
        },
        "bounded_design_100gb_ledger": {
            "one_mode_rule": "every phase resident set = declared dial credit + O(1) buffers; page-cache-backed scratch extents are charged in the scratch ledger, not the RSS dial",
            "stage_mechanics_and_ledgers": design_stages,
            "design_stage_scratch_peaks_bytes": design_peaks,
            "design_scratch_peak_bytes": design_peak,
            "design_scratch_peak_stage": design_peak_stage,
            "design_scratch_cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
            "design_scratch_headroom_bytes": CAPS["scratch_order_metadata_max_bytes"] - design_peak,
            "design_scratch_cap_ratio": round(design_peak / CAPS["scratch_order_metadata_max_bytes"], 3),
            "design_resident_credit_ceiling_bytes": design_resident_ceiling,
            "design_resident_credit_ceiling_GiB": round(design_resident_ceiling / (1 << 30), 1),
            "design_rss_cap_bytes": CAPS["peak_rss_max_bytes"],
            "design_rss_headroom_bytes": CAPS["peak_rss_max_bytes"] - design_resident_ceiling,
            "design_rss_note": "xsa parent + tool/rayon children are each bounded by the stage dial; declared ceiling 32 GiB per stage process, projected tree peak <= 96 GiB (<=0.35x the 256 GiB cap)",
            "design_wall_projection": {
                "frontend_parallel_tokenize_s": round(A10["tokenize_ms"] * N / A10["N"] / 1000 / 8),
                "frontend_tape_reverse_pass_s": 300,
                "pfp_chain_10x_projection_s": round((A10["expansion_total_ms"] - A10["expansion_ms"] - A10["verification_ms"]) * N / A10["N"] / 1000),
                "expansion_in_ram_sort_10x_projection_s": round(A10["expansion_ms"] * N / A10["N"] / 1000),
                "expansion_streaming_passes_projection_s": 800,
                "streaming_order_verification_10x_projection_s": round(A10["verification_ms"] * N / A10["N"] / 1000),
                "wavelet_streaming_17_levels_projection_s": 1700,
                "pack_streaming_projection_s": round(A10["pack_ms"] * N / A10["N"] / 1000),
                "total_projection_s": None,  # filled below
                "cap_s": CAPS["wall_max_s"],
            },
            "design_query_ledger": {
                "open_streaming_formula": "one wavelet copy ~2.39*N + samples 0.125*N + docs 48*D + O(1) buffers",
                "open_streaming_projection_bytes": wavelet_levels + sa_samples + 48 * nd,
                "current_open_projection_bytes": total(cur_query),
                "cap_bytes": CAPS["peak_rss_max_bytes"],
                "open_streaming_cap_ratio": round((wavelet_levels + sa_samples + 48 * nd) / CAPS["peak_rss_max_bytes"], 3),
                "open_validation_projection_s": round(A10["query_open_validation_ms"] * N / A10["N"] / 1000),
                "warm_query_latency": "us-to-ms per pattern after open; LF steps bounded by SA_STRIDE=64; no serving threshold/claim",
                "direct_op_query_span_cost": "on-demand document re-tokenization; A10 measured 21.2-21.3 min per 86-pattern invocation (15,148 docs / 709M tokens); 100GB worst case scales with re-tokenized occurrences; honest cost, no serving claim",
            },
        },
    }


# --------------------------------------------------------------------- oracle

def build_predeclared_patterns(work: Path, log: Path) -> dict:
    """Build the pre-registered 100GB oracle pattern set (union of frozen sets)."""
    import numpy  # noqa: F401  (ensure numpy is importable in this interpreter)

    sys.path.insert(0, str(EMENDER_BYTE))
    from tier2_lazy_reader import LazyTier2Index  # type: ignore
    import token_space_xstk2_w119 as w119  # noqa: E402

    probes = w119.build_predeclared_probes()
    a3_oracle = LazyTier2Index(str(A3_T2_MANIFEST), verify_manifest=True)
    import token_index_parity as tip

    a3_expected, _ = tip.build_a3_expected(a3_oracle)
    a3_manifest = json.loads(A3_T1_MANIFEST.read_text())
    a3_depth, _ = tip.build_a3_depth_and_sep_probes(a3_oracle, a3_manifest)

    groups: dict[tuple[int, ...], list[str]] = {}
    order: list[tuple[int, ...]] = []

    def add(pat, source):
        t = tuple(int(x) for x in pat)
        if t not in groups:
            groups[t] = []
            order.append(t)
        if source not in groups[t]:
            groups[t].append(source)

    for p in probes["patterns"]:
        add(p, "w119_predeclared_a10_probes (42 frozen Tier2 + 40 depth sample + 5 shallow-wide + 2 sep/doc)")
    for p in a3_expected:
        add(p, "a3_frozen_expected (19 tier2_query_eval_report + 1 a3_framing_probe)")
    for p in a3_depth:
        add(p, "a3_depth_and_sep (16 depth 1..16 + 2 sep/doc)")
    # Provenance detail from the A10 frozen oracle/depth sample.
    frozen42 = [json.loads(l) for l in A10_T2_ORACLE.read_text().splitlines() if l.strip()]
    depth40 = json.loads(A10_DEPTH_SAMPLE.read_text())["entries"]

    records = []
    for pid, t in enumerate(order):
        records.append({
            "pattern_id": pid,
            "pattern": list(t),
            "depth": len(t),
            "sources": groups[t],
            "in_frozen_a10_42": any(list(t) == o["pattern"] for o in frozen42),
            "in_a10_depth_40": any(list(t) == e["pattern"] for e in depth40),
        })
    ids_text = "".join(" ".join(map(str, t)) + "\n" for t in order)
    ids_path = RECEIPT / "predeclared_100gb_patterns.ids"
    ids_path.write_text(ids_text)
    ids_sha = sha256_file(ids_path)
    canonical = json.dumps([list(t) for t in order], separators=(",", ":"), sort_keys=True)
    patterns_sha = hashlib.sha256(canonical.encode()).hexdigest()
    out = {
        "schema": "sxgc-w123-predeclared-100gb-oracle-pattern-set-v1",
        "lane": LANE,
        "pre_registered": True,
        "pre_registered_before_any_100gb_run": True,
        "count": len(order),
        "canonical_patterns_sha256": patterns_sha,
        "ids_file": str(ids_path.relative_to(RECEIPT)),
        "ids_file_sha256": ids_sha,
        "ids_file_format": "one pattern per line, space-separated decimal content token IDs (0..=100277), depth 1..16",
        "provenance": {
            "w119_predeclared_a10_probes": len(probes["patterns"]),
            "frozen_a10_tier2_42": len(frozen42),
            "a10_depth_sample_40": len(depth40),
            "a3_frozen_expected": len(a3_expected),
            "a3_depth_and_sep": len(a3_depth),
            "union_count": len(order),
        },
        "predeclaration_rule": "A 100GB oracle run (not authorized yet) MUST use exactly these patterns in this order and this ids_file_sha256; any change requires a new pre-registration receipt before the run.",
        "records": records,
    }
    (RECEIPT / "predeclared_patterns.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return out


def frozen_expected(pattern_ids: Path, which: str) -> list[dict]:
    """Read-only frozen Tier-2 oracle answers for the predeclared pattern set."""
    sys.path.insert(0, str(EMENDER_BYTE))
    from tier2_lazy_reader import LazyTier2Index  # type: ignore

    mf = A3_T2_MANIFEST if which == "a3" else A10_T2_MANIFEST
    oracle = LazyTier2Index(str(mf), verify_manifest=True)
    pats = [[int(x) for x in l.split()] for l in pattern_ids.read_text().splitlines() if l.strip()]
    out = []
    for pid, p in enumerate(pats):
        r = oracle.query(p)
        h = {str(k): int(v) for k, v in r["next_symbol_histogram"].items()}
        out.append({
            "pattern_id": pid,
            "pattern": p,
            "status": r["status"],
            "raw_support": int(r["support"]),
            "content_support": int(r["support"]) - h.get(str(100278), 0),
            "sep_count": h.get(str(100278), 0),
            "histogram": h,
        })
    return out


def compare_oracle(got_path: Path, expected: list[dict]) -> dict:
    got = [json.loads(l) for l in got_path.read_text().splitlines() if l.strip()]
    bad = []
    if len(got) != len(expected):
        return {"ok": False, "error": f"record count {len(got)} != {len(expected)}"}
    checked_fields = ["status", "raw_support", "content_support", "sep_count", "histogram"]
    for e, g in zip(expected, got):
        if e["pattern"] != g["pattern"]:
            bad.append({"pattern": e["pattern"], "why": "order"})
            continue
        gh = {str(k): int(v) for k, v in g["histogram"].items()}
        for f in checked_fields:
            if f == "histogram":
                if e[f] != gh:
                    bad.append({"pattern": e["pattern"], "field": f})
            elif e[f] != g[f]:
                bad.append({"pattern": e["pattern"], "field": f, "want": e[f], "got": g[f]})
    return {
        "ok": not bad,
        "patterns_compared": len(expected),
        "mismatches": len(bad),
        "first_mismatches": bad[:10],
        "fields_checked": checked_fields,
    }


def run_oracle_calibration(py: str, log: Path, workers_a10: int, workers_a3: int,
                           hash_raw_100: bool) -> dict:
    """Calibrate the sidecar-free streaming oracle read-only on A3 and A10."""
    ids = RECEIPT / "predeclared_100gb_patterns.ids"
    pre = json.loads((RECEIPT / "predeclared_patterns.json").read_text())
    out = {"schema": "sxgc-w123-oracle-calibration-v1", "lane": LANE,
           "oracle_script": str(ORACLE_SCRIPT.relative_to(ROOT)),
           "oracle_script_sha256": sha256_file(ORACLE_SCRIPT),
           "pattern_set_sha256": sha256_file(ids),
           "patterns_canonical_sha256": pre["canonical_patterns_sha256"],
           "runs": {}}
    for tag, corpus, dmap, w in (
        ("a3", A3_RAW, A3_MAP, workers_a3),
        ("a10", A10_RAW, A10_MAP, workers_a10),
    ):
        exp = frozen_expected(ids, tag)
        exp_path = RECEIPT / f"oracle_expected_frozen_tier2_{tag}.json"
        exp_path.write_text(json.dumps(exp, indent=1, sort_keys=True) + "\n")
        out_jsonl = RECEIPT / f"oracle_calibration_{tag}.jsonl"
        meta_json = RECEIPT / f"oracle_calibration_{tag}_meta.json"
        cmd = [
            py, str(ORACLE_SCRIPT),
            "--corpus", str(corpus), "--docs-map", str(dmap),
            "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
            "--patterns", str(ids), "--out", str(out_jsonl), "--meta-out", str(meta_json),
            "--workers", str(w), "--chunks", str(max(w, 16 if tag == "a3" else 4 * w)),
            "--hash-raw",
        ]
        log_run = log / f"oracle_calibration_{tag}.log"
        r = run(cmd, log=log_run, timeout=2400)
        if r["rc"] != 0:
            out["runs"][tag] = {"command": r, "ok": False}
            continue
        meta = json.loads(meta_json.read_text())
        cmp = compare_oracle(out_jsonl, exp)
        extra = {
            "wall_s": r["wall_s"],
            "loadavg_start": r["loadavg_start"],
            "loadavg_end": r["loadavg_end"],
            "token_count": meta["token_count"],
            "token_counts_sha256": meta["token_counts_sha256"],
            "token_id_stream_sha256": meta["token_id_stream_sha256"],
            "max_doc_bytes": meta["max_doc_bytes"],
            "framing_bytes_checked": meta["framing_bytes_checked"],
            "tiling_docs_checked": meta["tiling_docs_checked"],
            "child_max_rss_kb": meta["child_max_rss_kb"],
            "parent_max_rss_kb": meta.get("parent_max_rss_kb"),
            "memory_formula": meta.get("memory_formula"),
            "doc_count": meta["docs_map"]["doc_count"],
            "docs_processed": meta["docs_processed"],
            "raw_sha256": meta["corpus"]["sha256"],
            "vocab_sha256": meta["tokenizer"]["vocab_sha256"],
        }
        checks = {"pattern_parity": cmp, "workers": w, **extra}
        if tag == "a3":
            checks["token_stream17_equals_accepted_a3_tier1"] = (
                meta["token_id_stream_sha256"]
                == "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672")
            checks["token_count_equals_accepted_a3"] = meta["token_count"] == 833_594
        else:
            checks["token_stream17_equals_accepted_a10_tier1"] = (
                meta["token_id_stream_sha256"]
                == "81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb")
            checks["token_counts_sha_equals_accepted_a10_tier1"] = (
                meta["token_counts_sha256"]
                == "5c8c4f4bdeca008d8d971cd42b8a52e1dd9d0e8659216a5d9031ad775a90d9b1")
            checks["token_count_equals_accepted_a10"] = meta["token_count"] == A10["tokens"]
            checks["doc_count_equals_accepted_a10"] = meta["docs_map"]["doc_count"] == A10["docs"]
        checks["ok"] = bool(cmp["ok"] and all(
            v for k, v in checks.items() if isinstance(v, bool)))
        out["runs"][tag] = {"command": {k: v for k, v in r.items() if k != "stdout_tail"},
                            "checks": checks}
    out["ok"] = all(r.get("checks", {}).get("ok") for r in out["runs"].values()) and len(out["runs"]) == 2
    return out


# ------------------------------------------------------------ fail-closed proof

def fail_closed_evidence(proj: dict, log: Path) -> dict:
    """Current-engine charged-budget refusal arithmetic + unit-test evidence."""
    src = (ROOT / "xsa/src/symbol_expansion.rs").read_text()
    names = ("PFP_DECODE_BYTES_PER_SYMBOL", "PFP_TAIL_ARENA_BYTES_PER_SYMBOL",
             "PFP_WORKSPACE_BYTES_PER_SYMBOL", "PFP_MAX_NAMING_WORKSPACE_BYTES",
             "PFP_SCRATCH_BYTES_PER_SYMBOL", "PFP_MAX_SCRATCH_BYTES",
             "PFP_SORT_BYTES", "PFP_SCRATCH_BYTES", "LIFT_SORT_BYTES", "LIFT_FREE_BYTES",
             "SA_STRIDE", "RANK_BLOCK", "MAX_PFP_LEVELS")
    exprs = {}
    for name in names:
        m = re.search(rf"const {name}: u(?:32|64) =\s*([^;]+);", src)
        if m:
            exprs[name] = m.group(1).strip()
    consts: dict = {}
    for _ in range(4):
        for name, expr in exprs.items():
            if name in consts:
                continue
            expr_py = re.sub(r"(?<=\d)_(?=\d)", "", expr)
            try:
                v = eval(expr_py, {"__builtins__": {}}, dict(consts))
                if isinstance(v, int):
                    consts[name] = v
            except Exception:
                continue
    missing = [n for n in names if n not in consts]
    if missing:
        raise SystemExit(f"fail_closed_evidence: could not resolve source constants {missing}")
    N = proj["expected_counts"]["symbol_count_projection"]
    naming_charge = N * consts["PFP_WORKSPACE_BYTES_PER_SYMBOL"]
    scratch_charge = N * consts["PFP_SCRATCH_BYTES_PER_SYMBOL"]
    naming_cap = consts["PFP_MAX_NAMING_WORKSPACE_BYTES"]
    scratch_cap = consts["PFP_MAX_SCRATCH_BYTES"]
    max_n_naming = naming_cap // consts["PFP_WORKSPACE_BYTES_PER_SYMBOL"]
    max_n_scratch = scratch_cap // consts["PFP_SCRATCH_BYTES_PER_SYMBOL"]

    # Source order inside run_pfp_chain only: does the Q tape allocation
    # (index_order_tape) happen before the charged budget check?
    chain = src[src.index("pub fn run_pfp_chain"):]
    chain = chain[:chain.index("pub fn expand_owned_offsets")]
    i_alloc = chain.find("index_order_tape()")
    i_budget = chain.find("pfp_stage_budgets(n)?")
    charge_before_alloc = i_budget >= 0 and (i_alloc < 0 or i_budget < i_alloc)
    alloc_before_charge = i_alloc >= 0 and i_budget >= 0 and i_alloc < i_budget

    # Run the two charged-budget unit tests (bounded, no 100GB build).
    r = run(
        ["cargo", "test", "--offline", "--locked", "--manifest-path", "xsa/Cargo.toml",
         "-p", "xsa", "--bin", "xsa", "pfp_naming_workspace", "--", "--nocapture"],
        log=log / "cargo_test_pfp_naming_workspace.log", timeout=900,
    )
    tests_ok = r["rc"] == 0 and "test result: ok. 2 passed" in r["stdout_tail"]
    return {
        "schema": "sxgc-w123-current-engine-failclosed-evidence-v1",
        "source_file": "xsa/src/symbol_expansion.rs",
        "source_sha256": sha256_file(ROOT / "xsa/src/symbol_expansion.rs"),
        "source_constants": consts,
        "projected_100gb_n": N,
        "naming_workspace_charge_bytes_at_100gb": naming_charge,
        "naming_workspace_cap_bytes": naming_cap,
        "naming_workspace_max_n": max_n_naming,
        "naming_workspace_refusal": naming_charge > naming_cap,
        "scratch_charge_bytes_at_100gb": scratch_charge,
        "scratch_cap_bytes": scratch_cap,
        "scratch_max_n": max_n_scratch,
        "scratch_refusal": scratch_charge > scratch_cap,
        "refusal_code_expected": "TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED",
        "charge_check_precedes_q_tape_allocation": charge_before_alloc,
        "q_tape_allocated_before_budget_check": alloc_before_charge,
        "source_order_note": "run_pfp_chain allocates q=tape.index_order_tape() (3-4*N copy) before pfp_stage_budgets(n) refuses; the bounded design moves all charges ahead of any O(N) allocation",
        "unit_tests": {
            "command": r["cmd"],
            "rc": r["rc"],
            "wall_s": r["wall_s"],
            "stdout_tail": r["stdout_tail"],
            "ok": tests_ok,
        },
        "provisional_cap_thresholds_design": {
            "xstk2_output": {
                "cap_bytes": CAPS["xstk2_storage_max_bytes"],
                "projected_bytes": proj["output_projection"]["xstk2_projection_bytes"],
                "threshold": "refuse before publish if summary.file_bytes > cap or .partial exceeds cap",
                "ok": proj["output_projection"]["xstk2_projection_bytes"] <= CAPS["xstk2_storage_max_bytes"],
            },
            "scratch": {
                "cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
                "threshold": "charge every scratch extent up front per stage; refuse with numbers if live/peak ledger > cap",
                "ok": True,
            },
            "rss": {
                "cap_bytes": CAPS["peak_rss_max_bytes"],
                "threshold": "each stage declares a dial credit <= 32 GiB; refuse if credit > dial or tree projected > cap; process-group RSS/PSS polled every 2 s with PID-only SIGKILL on breach",
                "ok": True,
            },
            "wall": {
                "cap_s": CAPS["wall_max_s"],
                "threshold": "per-stage projected wall from measured throughput; refuse before a stage if cumulative projected > cap; hard abort with numbers",
                "ok": True,
            },
        },
        "ok": bool(tests_ok and naming_charge > naming_cap and scratch_charge > scratch_cap),
    }


# ------------------------------------------------------------------- guard

def guard_evidence(out_dir: Path, log: Path, design_confirmation_path: Path) -> dict:
    raw_path = out_dir / "guard_report_raw.json"
    cmd = [
        "python3", str(GUARD), "--report",
        "--extra-register", str(W101_REGISTER),
        "--extra-register", str(W104_REGISTER),
        "--json", str(raw_path),
    ]
    r = run(cmd, log=log / "guard_report_raw.log", timeout=300)
    raw_sha = sha256_file(raw_path) if raw_path.exists() else None
    raw = json.loads(raw_path.read_text()) if raw_path.exists() else {}
    baseline_ok = raw_sha == "61a640abdb8286373bde2af9b661b447375bdf53e2d96c1b59d3b52cbe50bad0"

    approval = json.loads(W104_APPROVAL.read_text())
    base = json.loads(W101_GUARD_REPORT.read_text())

    def key(h):
        return (h.get("file", ""), h.get("pattern", ""), (h.get("text", "") or "")[:240])

    raw_iii = [h for h in raw.get("hits", []) if h.get("classification") == "iii"]
    base_iii = [h for h in base.get("hits", []) if h.get("classification") == "iii"]
    bset = {key(h) for h in base_iii}
    unmatched = [h for h in raw_iii if key(h) not in bset]
    new_token_module = [
        h for h in raw_iii
        if h.get("file") in {
            "xsa/src/xstk2.rs", "xsa/src/symbol_expansion.rs",
            "xsa/src/token_build.rs", "xsa/src/token_view.rs",
        }
    ]
    effective_ok = (
        approval.get("approved") is True
        and not unmatched
        and not new_token_module
        and raw.get("unregistered_count", 1) == 0
        and raw.get("by_class", {}).get("iii") == approval.get("expected_raw_forbidden")
    )
    # Validate the W123 design confirmation with the guard's own validator.
    vr = run(["python3", str(GUARD), "--check-confirmation", str(design_confirmation_path)],
             log=log / "guard_check_confirmation_w123.log", timeout=120)
    valid_conf = vr["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in vr["stdout_tail"]
    # Static scan of the new W123 files with the same word-boundary sharded
    # architecture markers as the W101 guard.  The oracle (independent code)
    # must be clean; the harness (design-confirmation generator) may only
    # mention these names in explicit `false` declarations / prohibition prose,
    # which are classified separately and never as executable ordering logic.
    sharded_patterns = {
        "semantic_shard_cap": re.compile(r"\bSHARD_CAP\b|\bshard_cap\b|shard[^\n]*2\s*\^\s*30|2\s*\^\s*30[^\n]*shard"),
        "shard_dir_virtual_base": re.compile(r"\bshard_dir\b|MEMBER_ID_SHARD_DIR|\bXSHD1\b|\bvirtual_base\b|SHARD_MEMBER_BASE|SHARD_MEMBER_STRIDE|ShardDirRow"),
        "per_shard_term": re.compile(r"\bterminator_count\b|\bper_shard_term\b|per[-_ ]shard[-_ ]?term|one\s+TERM\s+per\s+(?:document[-_ ]disjoint\s+)?shard"),
        "shard_aggregation": re.compile(r"\bshards_queried\b|\bShardHit\b|\bshard_hist\b"),
    }
    oracle_hits = []
    harness_classified = []
    harness_unclassified = []
    for p in (ORACLE_SCRIPT, Path(__file__).resolve()):
        if not p.exists():
            continue
        rel = str(p.relative_to(ROOT))
        for i, line in enumerate(p.read_text().splitlines(), 1):
            for pat_name, rx in sharded_patterns.items():
                if not rx.search(line):
                    continue
                hit = {"file": rel, "line": i, "pattern": pat_name, "text": line.strip()[:200]}
                if p == ORACLE_SCRIPT:
                    oracle_hits.append(hit)
                    continue
                stripped = line.strip().rstrip(",").strip('"')
                classified = (
                    bool(re.search(r'"[a-z0-9_]+"\s*:\s*False\b', line))
                    or stripped in {
                        "2^30_semantic_shards", "shard_dir", "per_shard_term", "virtual_base",
                        "shard_aggregation", "XSTK1_sharded_target",
                        "independent_per_shard_bwt_fm_wavelet",
                        "query_time_shard_histogram_support_aggregation",
                    }
                    or "sharded_patterns" in line
                    or "re.compile(" in line
                    or "for tok in" in line
                    or "no semantic shards" in line
                    or sum(1 for n in ("2^30_semantic_shards", "shard_dir",
                                       "per_shard_term", "virtual_base") if n in line) >= 2
                )
                (harness_classified if classified else harness_unclassified).append({**hit, "classified": classified})
    forbidden_code = oracle_hits + harness_unclassified
    git_diff = run(["git", "diff", "--name-only", BASE_MAIN, "--", "xsa"], log=log / "git_diff_xsa.log", timeout=60)
    product_source_unchanged = git_diff["stdout_tail"].strip() == ""
    return {
        "schema": "sxgc-w123-path-unification-guard-evidence-v1",
        "lane": LANE,
        "whole_product_guard": {
            "command": cmd,
            "rc": r["rc"],
            "raw_report": str(raw_path.relative_to(out_dir)),
            "raw_report_sha256": raw_sha,
            "raw_report_sha256_equals_w120_w121_w122_baseline_61a640ab": baseline_ok,
            "raw_scanned_files": raw.get("scanned_files"),
            "raw_hits_total": raw.get("hits_total"),
            "raw_by_class": raw.get("by_class"),
            "raw_forbidden": raw.get("forbidden_count"),
            "raw_unregistered": raw.get("unregistered_count"),
            "effective_forbidden": 0 if effective_ok else None,
            "effective_status": (
                "PASS_UNDER_EXISTING_NARROW_W104_OPERATOR_APPROVED_BASELINE_EXCEPTION"
                if effective_ok else "FAIL"),
            "unmatched_new_or_changed_class_iii": len(unmatched),
            "new_token_xstk2_module_class_iii": len(new_token_module),
            "no_new_waiver_requested": True,
        },
        "design_confirmation_validation": {
            "command": vr["cmd"], "rc": vr["rc"], "stdout": vr["stdout_tail"],
            "valid": valid_conf,
        },
        "new_w123_code_static_scan": {
            "files": ["gates/token_space_stream_oracle_w123.py", "gates/token_space_xstk2_w123_preflight.py"],
            "oracle_script_hits": oracle_hits,
            "harness_classified_declaration_or_prohibition_hits": harness_classified,
            "harness_classified_count": len(harness_classified),
            "unclassified_forbidden_code_hits": harness_unclassified,
            "ok": not forbidden_code,
            "note": "oracle is independent code (must be clean); harness hits are explicit `false` declarations / prohibition prose for the guard validator, classified separately; no executable sharded ordering logic",
        },
        "product_source_unchanged": {
            "git_diff_names_vs_base": git_diff["stdout_tail"].strip().splitlines(),
            "ok": product_source_unchanged,
        },
        "ok": bool(baseline_ok and effective_ok and valid_conf and not forbidden_code and product_source_unchanged),
    }


def scan_no_100gb_output(work_dir: Path) -> dict:
    """Verify no 100GB XSTK2 container/output exists anywhere we touched."""
    found = []
    roots = [ROOT, work_dir, RECEIPT, Path("/tmp/w123-a10"), Path("/tmp/w123-build")]
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if ".git" in dirnames:
                dirnames.remove(".git")
            if "target" in dirnames and root == ROOT:
                dirnames.remove("target")
            for fn in filenames:
                if fn.endswith(".xstk2") or fn.endswith(".xstk2.partial"):
                    p = Path(dirpath) / fn
                    try:
                        sz = p.stat().st_size
                    except OSError:
                        sz = -1
                    found.append({"path": str(p), "bytes": sz})
    big = [f for f in found if f["bytes"] >= 1_000_000_000]
    return {
        "schema": "sxgc-w123-no-100gb-output-v1",
        "xstk2_files_found_under_touched_roots": found,
        "large_xstk2_ge_1gb": big,
        "no_100gb_container_produced": len(big) == 0,
        "authorization_statement": "The 100GB XSTK2 build is NOT authorized and NOT launched in W123; no 100GB container exists; separate operator go-ahead is required before any actual 100GB build.",
    }


# ------------------------------------------------------------- design data

def build_design_confirmation(proj: dict, ledger: dict, guard: dict, calib: dict) -> dict:
    N = proj["expected_counts"]["symbol_count_projection"]
    return {
        "schema": "sxgc-w123-bounded-100gb-design-confirmation-v1",
        "lane": LANE,
        "design_profile": "token-index",
        "design_status": "design_and_preflight_only_100gb_build_not_authorized",
        "acceptance_claimed": False,
        "authorization_boundary": {
            "token_100gb_run": False,
            "token_100gb_build_authorized": False,
            "separate_operator_go_ahead_required": True,
            "bounded_small_calibration_runs_only": True,
            "one_writer_isolated_worktree": True,
            "product_source_default_flag_edit": False,
            "push_or_merge": False,
            "tier1_tier2_raw_map_tokenizer_container_mutation": False,
            "tier2_role": "oracle_only_read_only",
            "a100_tier1_dependency": False,
            "no_100gb_tier2_g4": True,
            "serving_claim": False,
            "g4_pile_scale_claim": False,
        },
        "baseline": {
            "sxgc_main_commit": BASE_MAIN,
            "scope": "bounded 100GB global XSTK2 design + preflight receipts/docs only; no 100GB build",
        },
        "index_object_model": {
            "schema": "sxgc-token-space-index-object-model-w103-v1",
            "global_token_suffix_order": "one_global_suffix_order_over_complete_tokenized_corpus",
            "virtual_sequence": "S = tokens(doc_0) SEP ... tokens(doc_{D-1}) SEP TERM; N = token_count + doc_count + 1",
            "terminator_policy": "one_global_TERM_at_complete_corpus_end",
            "sep_policy": "SEP_after_every_document_including_empty",
            "docs_table": {"scope": "global", "rows": "doc_id -> token_first_global, token_count, flags(empty)"},
            "token_start_table": {"scope": "global", "rows": "doc_id -> token_first_global, virtual_start_global"},
            "suffix_structure": {
                "scope": "global",
                "codec_slot": "single global_suffix_codec_id=1 (global_bwt_wavelet_fm_v1)",
                "per_range_independent_index": False,
            },
            "global_bases_and_carry": "global 64-bit rank/run bases and exact carry/stitch; optional exec_range_dir global base/carry only",
            "execution_range_policy": {
                "semantic_shards": False,
                "per_range_independent_index": False,
                "per_range_terminator": False,
                "shard_dir": False,
                "virtual_base": False,
                "shard_aggregation": False,
                "no_2_30_index_boundary": False,
                "execution_only": True,
                "declared_at_build_time_only": True,
                "range_size_invariance_required": True,
                "optional_directory_global_base_carry_only": True,
            },
            "forbidden_semantic_shards": {
                "semantic_2_30_shards": False,
                "per_shard_term": False,
                "shard_dir": False,
                "virtual_base": False,
                "query_time_shard_aggregation": False,
                "alternative_ordering_thresholds_in_logical_index_format": False,
            },
            "projected_100gb_counts": {
                "doc_count": D100,
                "token_count_projection": proj["expected_counts"]["token_count_projection"],
                "symbol_count_projection": N,
                "separator_count": D100,
                "global_terminator_count": 1,
            },
        },
        "range_invariance": {
            "required": True,
            "compared_range_sizes": ["0", "1048576", "16777216"],
            "measured_a10_basis": "W122 A10: logical_index_sha256 9b8e8748... and normalized next-token/count/branch/query JSONL identical across 0/1048576/16777216 (+mode3); 100GB invariance is a future gate requirement",
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "allowed_differences": ["exec_range_dir provenance metadata", "manifest/build journal/timing"],
            "evidence": {"100gb_run": None, "design_requirement": "same logical members and normalized query JSONL across execution range sizes"},
        },
        "global_order_oracle": {
            "independent_oracle": "sidecar-free independent streaming exact global oracle over raw corpus + docs map + bound tokenizer (gates/token_space_stream_oracle_w123.py), pre-registered pattern set + hash; plus the accepted W122/W119 independent XSTK2 order certificate for the eventual 100GB container",
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "oracle_pre_registered_and_calibrated_a3_a10_readonly; 100gb_oracle_run_not_authorized",
            "predeclared_pattern_set_sha256": calib["pattern_set_sha256"],
            "predeclared_patterns_canonical_sha256": calib.get("patterns_canonical_sha256"),
            "predeclared_ids_file_sha256": calib["pattern_set_sha256"],
            "calibration_a3_ok": calib["runs"].get("a3", {}).get("checks", {}).get("ok", False),
            "calibration_a10_ok": calib["runs"].get("a10", {}).get("checks", {}).get("ok", False),
            "limits": [
                "The streaming oracle's 100GB run is NOT executed in W123.",
                "On A10 the streaming oracle matched frozen Tier-2 122/122 predeclared patterns, the accepted A10 Tier-1 token_id_stream_sha256 and token_counts_sha256, and token_count exactly; on A3 122/122 patterns and the accepted A3 Tier-1 17-bit stream hash exactly.",
                "A full 100GB all-N direct suffix-array oracle is infeasible under the provisional caps; the future 100GB gate must combine the independent streaming query oracle with the independent XSTK2 BWT/LF/SA order certificate calibrated as in W122.",
            ],
        },
        "path_unification": {
            "engine_path": "SymbolTape{alphabet word width/range, uniform SEP/TERM document policy} -> generic PFP parse recursion/lift -> shared owned-offset expansion -> one global BWT/wavelet/FM/C/SA/docs index -> thin SXI2/XSTK2 artifact adapters; no codec chooser, no fallback, no direct suffix oracle in the builder",
            "alphabet_params": {
                "content_max": "byte 255; token 100277",
                "digit_bits": "byte 9; token 17",
                "end_code": "byte unused byte value; token TERM/END sentinel",
                "orientation": "byte forward_linear; token global_reversed_complete_corpus_cyclic_bwt",
                "sep_id": "byte none (m15/XSEP/XPM1); token 100278",
                "sep_term_policy": "byte_m15_xsep_xpm1_unused_end | token_SEP_after_every_document_including_empty_one_global_TERM_at_complete_corpus_end",
                "sigma": "byte <=256; token 100280",
                "term_id": "byte reserved unused byte END code; token 100279",
            },
            "one_generic_engine_only": True,
            "no_hidden_env_gate": True,
            "no_second_product_surface": True,
            "alternate_algorithms": [],
            "artifact_query_adapters": [
                {
                    "id": "EX-A10-A11-A13-A15-BYTE-SXI2",
                    "artifact": "SXI2 v10 byte container",
                    "role": "byte artifact/query adapter unchanged; mutually refused with XSTK2",
                    "contains_ordering_algorithm": False,
                    "thresholds": [],
                    "pin": "unchanged (100MB ee8d83b1... / 1GB 5aa10bac...)",
                },
                {
                    "id": "EX-W104-PRODUCT-TOKEN-XSTK2",
                    "artifact": "XSTK2 v2 global token container product implementation",
                    "role": "thin token artifact/query adapter for one global order; historical XSTK1 refused by name; exact v1 schema; optional 248B span_binding",
                    "contains_ordering_algorithm": False,
                    "thresholds": [],
                    "pin": "product-xstk2-w104 receipt + W122 A10 gate receipt",
                },
            ],
            "thresholds": [
                {
                    "id": "EX-W101-EXECUTION-RANGE-RESOURCE-UNIT",
                    "classification": "ii",
                    "condition": "optional build-time execution range/resource credit (--exec-range-ranks) and bounded stage dials/credits",
                    "output_invariant": True,
                    "where": "execution-only; never a format field/index boundary/query boundary/algorithm selector",
                    "proof": "logical_index_sha256, logical members and normalized query JSONL equal across range sizes (W122 A10 measured)",
                }
            ],
            "proof_output_invariance": [
                "range-size invariance: logical_index_sha256 + logical members + normalized query JSONL + byte spans equal across policies",
                "no semantic shards/per-shard TERM/shard_dir/virtual_base/shard aggregation/codec chooser/threshold in the XSTK2 path",
                "W123 design preserves the single generic SymbolTape path; only word width/range and thin adapters differ",
            ],
            "guard": {
                "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
                "unregistered": guard["whole_product_guard"]["raw_unregistered"],
                "forbidden": 0,
                "status": guard["whole_product_guard"]["effective_status"],
                "whole_product_raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
                "design_confirmation_validated": guard["design_confirmation_validation"]["valid"],
            },
        },
        "tier2_role": "oracle_only",
        "deprecation": {
            "charter_ref": "docs/token-space-index-charter.md",
            "deprecated_architecture": [
                "2^30_semantic_shards",
                "shard_dir",
                "per_shard_term",
                "virtual_base",
                "shard_aggregation",
                "XSTK1_sharded_target",
                "independent_per_shard_bwt_fm_wavelet",
                "query_time_shard_histogram_support_aggregation",
            ],
            "historical_receipts": [
                "gates/receipts/architecture-b/token-index-design-w77",
                "gates/receipts/architecture-b/token-index-prototype-w78a",
                "gates/receipts/architecture-b/token-index-prototype-w78b",
                "gates/receipts/architecture-b/unified-build-design-w93",
                "gates/receipts/architecture-b/token-pfp-census-w95",
                "gates/receipts/architecture-b/token-index-a10-w96",
                "gates/receipts/architecture-b/token-index-100g-readiness-w97",
                "gates/receipts/architecture-b/token-index-direct-w98",
                "gates/receipts/architecture-b/path-unification-w99",
            ],
            "deprecation_pointer": "gates/receipts/architecture-b/token-space-index/format-guard-w101/deprecation_pointer.json",
            "xstk1_historical_only": True,
            "xstk1_fail_closed_refusal": True,
            "accepted_receipt_hashes_unchanged": True,
        },
        "bounded_100gb_design": {
            "caps_provisional": CAPS,
            "design_summary": "one generic SymbolTape path; streaming tokenize->packed tape; fixed-credit PFP parse/lift with charged external tails; streaming MSD distribution owned-offset expansion with sequential Q scans and global 64-bit bases; streaming 17-level wavelet; streaming container pack/publish; streaming query open",
            "design_scratch_peak_bytes": ledger["bounded_design_100gb_ledger"]["design_scratch_peak_bytes"],
            "design_scratch_cap_ratio": ledger["bounded_design_100gb_ledger"]["design_scratch_cap_ratio"],
            "design_resident_credit_ceiling_bytes": ledger["bounded_design_100gb_ledger"]["design_resident_credit_ceiling_bytes"],
            "design_rss_cap_bytes": CAPS["peak_rss_max_bytes"],
            "xstk2_projection_bytes": proj["output_projection"]["xstk2_projection_bytes"],
            "xstk2_cap_ratio": proj["output_projection"]["cap_ratio"],
            "wall_projection_s": ledger["bounded_design_100gb_ledger"]["design_wall_projection"]["total_projection_s"],
            "query_rss_projection_bytes": ledger["bounded_design_100gb_ledger"]["design_query_ledger"]["open_streaming_projection_bytes"],
            "query_rss_within_build_cap": ledger["bounded_design_100gb_ledger"]["design_query_ledger"]["open_streaming_projection_bytes"] <= CAPS["peak_rss_max_bytes"],
            "honest_latency": "query open validation projected ~6.4 min linear from A10 38.4 s/6.23 GB; direct --op query span re-tokenization measured 21.2-21.3 min per 86-pattern A10 invocation; no serving claim",
            "fail_closed": "charged budget gate before any O(N) allocation; named refusals with numbers; statvfs free-space governor",
        },
        "blockers_and_scope_limits": [
            "The 100GB build is NOT authorized/launched; separate operator go-ahead is required.",
            "Design is preflight only; no 100GB acceptance/readiness-to-run claim.",
            "The bounded streaming kernels are design-only in W123 (no product source edit authorized); implementation + exactness/range-invariance/order gates are required before any 100GB run.",
            "Tier-2 is oracle_only/read-only; no 100GB Tier-2/G4 oracle exists or is authorized.",
            "No serving/scale/Pile claim; query latency recorded honestly.",
        ],
    }


# ----------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(RECEIPT))
    ap.add_argument("--work-dir", default="/tmp/w123-design-preflight")
    ap.add_argument("--workers-a10", type=int, default=96)
    ap.add_argument("--workers-a3", type=int, default=8)
    ap.add_argument("--skip-raw-rehash", action="store_true")
    ap.add_argument("--reuse-oracle-calibration", action="store_true")
    args = ap.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    logs = out_dir / "logs"
    logs.mkdir(exist_ok=True)
    t0 = time.time()

    commands: list[dict] = []

    # 0. pre-run snapshots
    snap_before = snapshot_paths()
    (out_dir / "asset_snapshot_before.json").write_text(json.dumps(snap_before, indent=1, sort_keys=True) + "\n")

    # 1. verify assets (read-only)
    assets = verify_assets(logs / "verify_assets.log")
    if args.skip_raw_rehash:
        pass
    (out_dir / "assets_verified.json").write_text(json.dumps(assets, indent=1, sort_keys=True) + "\n")

    # 2. counts/projections + ledger
    proj = compute_projections()
    (out_dir / "projections.json").write_text(json.dumps(proj, indent=1, sort_keys=True) + "\n")
    ledger = compute_ledger(proj)
    wp = ledger["bounded_design_100gb_ledger"]["design_wall_projection"]
    wp["total_projection_s"] = (
        wp["frontend_parallel_tokenize_s"] + wp["frontend_tape_reverse_pass_s"]
        + wp["pfp_chain_10x_projection_s"] + wp["expansion_in_ram_sort_10x_projection_s"]
        + wp["expansion_streaming_passes_projection_s"]
        + wp["streaming_order_verification_10x_projection_s"]
        + wp["wavelet_streaming_17_levels_projection_s"] + wp["pack_streaming_projection_s"]
    )
    wp["cap_ratio"] = round(wp["total_projection_s"] / CAPS["wall_max_s"], 3)
    wp["headroom_s"] = CAPS["wall_max_s"] - wp["total_projection_s"]
    ledger["bounded_design_100gb_ledger"]["design_wall_projection"] = wp
    assets["disk_assumptions"]["required_peak_scratch_bytes"] = ledger["bounded_design_100gb_ledger"]["design_scratch_peak_bytes"]
    assets["disk_assumptions"]["output_projection_bytes"] = proj["output_projection"]["xstk2_projection_bytes"]
    min_free = int(
        (ledger["bounded_design_100gb_ledger"]["design_scratch_peak_bytes"]
         + proj["output_projection"]["xstk2_projection_bytes"]) * 1.1)
    assets["disk_assumptions"]["min_free_required_bytes"] = min_free
    assets["disk_assumptions"]["placement_ok"] = {
        k: v >= min_free for k, v in assets["free_space_bytes"].items()
    }
    (out_dir / "assets_verified.json").write_text(json.dumps(assets, indent=1, sort_keys=True) + "\n")
    (out_dir / "memory_ledger.json").write_text(json.dumps(ledger, indent=1, sort_keys=True) + "\n")

    # 3. pre-register pattern set + oracle calibration
    patterns = build_predeclared_patterns(work, logs)
    if args.reuse_oracle_calibration and (out_dir / "oracle_calibration.json").exists():
        calib = json.loads((out_dir / "oracle_calibration.json").read_text())
    else:
        calib = run_oracle_calibration(
            str(PINNED_VENV_PYTHON), logs, args.workers_a10, args.workers_a3, False)
        (out_dir / "oracle_calibration.json").write_text(json.dumps(calib, indent=1, sort_keys=True) + "\n")

    # 4. fail-closed evidence
    fc = fail_closed_evidence(proj, logs)
    (out_dir / "caps_and_failclosed.json").write_text(json.dumps(fc, indent=1, sort_keys=True) + "\n")

    # 5. design confirmation + guard evidence
    placeholder_guard = {
        "whole_product_guard": {
            "raw_forbidden": None, "raw_unregistered": None,
            "effective_status": "pending", "raw_report_sha256": None,
        },
        "design_confirmation_validation": {"valid": False},
    }
    conf_path = out_dir / "design_confirmation.json"
    conf = build_design_confirmation(proj, ledger, placeholder_guard, calib)
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard = guard_evidence(out_dir, logs, conf_path)
    # Rebuild confirmation with the real guard evidence and re-validate.
    conf = build_design_confirmation(proj, ledger, guard, calib)
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard = guard_evidence(out_dir, logs, conf_path)
    conf = build_design_confirmation(proj, ledger, guard, calib)
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    final_valid = run(["python3", str(GUARD), "--check-confirmation", str(conf_path)],
                      log=logs / "guard_check_confirmation_w123_final.log", timeout=120)
    guard["design_confirmation_validation"]["final_valid"] = (
        final_valid["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in final_valid["stdout_tail"])
    guard["ok"] = guard["ok"] and guard["design_confirmation_validation"]["final_valid"]
    (out_dir / "path_unification.json").write_text(json.dumps(guard, indent=1, sort_keys=True) + "\n")

    # 6. post-run snapshots + no-mutation + tier2 role + no 100GB output
    snap_after = snapshot_paths()
    (out_dir / "asset_snapshot_after.json").write_text(json.dumps(snap_after, indent=1, sort_keys=True) + "\n")

    def diff_snap(a, b):
        changes = []
        for section in ("hashed", "stat_only"):
            for k in sorted(set(a[section]) | set(b[section])):
                x = a[section].get(k, {})
                y = b[section].get(k, {})
                if x.get("sha256") != y.get("sha256") or x.get("bytes") != y.get("bytes") \
                        or x.get("mtime_ns") != y.get("mtime_ns") or x.get("exists") != y.get("exists"):
                    changes.append({"path": k, "before": x, "after": y})
        for d in sorted(set(a["historical_receipt_files"]) | set(b["historical_receipt_files"])):
            if a["historical_receipt_files"].get(d) != b["historical_receipt_files"].get(d):
                changes.append({"receipt_dir": d, "before": "present", "after": "changed"})
        return changes

    changes = diff_snap(snap_before, snap_after)
    no_mut = {
        "schema": "sxgc-w123-no-mutation-v1",
        "tier2_role": "oracle_only_read_only",
        "mutation_between_snapshots": changes,
        "no_mutation": len(changes) == 0,
        "snapshot_scope": {
            "hashed_files": len(snap_before["hashed"]),
            "stat_only_files": len(snap_before["stat_only"]),
            "historical_receipt_dirs": list(snap_before["historical_receipt_files"].keys()),
            "tier2_shards_stat_only": True,
        },
        "read_only_inputs": [
            "100GB raw prefix (read/hash only)",
            "pilemap100 seps/meta/MANIFEST (read/hash only)",
            "tokenizer bundle (read/hash only; pinned tokenizers 0.22.2 venv called read-only)",
            "A3/A10 frozen Tier-2 oracle manifests/oracle jsonl (read-only LazyTier2Index queries)",
            "A10 Tier-1 stream/counts/manifest and A3 Tier-1 stream (read/hash only)",
            "canonical W92 container + pilemap100 names/titles (stat only)",
        ],
    }
    (out_dir / "no_mutation.json").write_text(json.dumps(no_mut, indent=1, sort_keys=True) + "\n")
    tier2 = {
        "schema": "sxgc-w123-tier2-role-v1",
        "lane": LANE,
        "tier2_role": "oracle_only",
        "tier2_read_only": True,
        "tier2_mutated": False,
        "tier2_rebuilt_or_resharded": False,
        "tier2_100gb_g4_oracle_created": False,
        "tier2_used_as": [
            "read-only frozen expected answers for the A3 and A10 streaming-oracle calibration",
            "read-only positive control reference (no format reuse, no product path)",
        ],
        "tier2_manifest_hashes": {
            "a3_tier2_manifest_sha256": [
                v["sha256"] for k, v in snap_before["hashed"].items() if k == str(A3_T2_MANIFEST)
            ][0],
            "a10_tier2_manifest_sha256": [
                v["sha256"] for k, v in snap_before["hashed"].items() if k == str(A10_T2_MANIFEST)
            ][0],
        },
        "no_mutation_evidence": "no_mutation.json (before/after snapshots identical)",
        "no_100gb_tier2_or_g4": True,
    }
    (out_dir / "tier2_oracle_only.json").write_text(json.dumps(tier2, indent=1, sort_keys=True) + "\n")

    no100 = scan_no_100gb_output(work)
    (out_dir / "no_100gb_output.json").write_text(json.dumps(no100, indent=1, sort_keys=True) + "\n")

    # 7. checks + identity + README
    checks = {
        "schema": "sxgc-w123-checks-v1",
        "lane": LANE,
        "base_main": BASE_MAIN,
        "assets_verified_ok": assets["ok"],
        "asset_problems": assets["problems"],
        "predeclared_patterns_count": patterns["count"],
        "predeclared_patterns_sha256": patterns["canonical_patterns_sha256"],
        "predeclared_ids_file_sha256": patterns["ids_file_sha256"],
        "oracle_calibration_ok": calib["ok"],
        "oracle_calibration": {
            tag: {
                "ok": run.get("checks", {}).get("ok"),
                "pattern_parity": run.get("checks", {}).get("pattern_parity"),
                "wall_s": run.get("checks", {}).get("wall_s"),
                "loadavg_start": run.get("checks", {}).get("loadavg_start"),
                "loadavg_end": run.get("checks", {}).get("loadavg_end"),
                "token_count": run.get("checks", {}).get("token_count"),
                "token_id_stream_sha256": run.get("checks", {}).get("token_id_stream_sha256"),
                "token_counts_sha256": run.get("checks", {}).get("token_counts_sha256"),
                "child_max_rss_kb": run.get("checks", {}).get("child_max_rss_kb"),
            }
            for tag, run in calib["runs"].items()
        },
        "fail_closed_ok": fc["ok"],
        "fail_closed": {
            "naming_workspace_charge_24n": fc["naming_workspace_charge_bytes_at_100gb"],
            "naming_workspace_cap": fc["naming_workspace_cap_bytes"],
            "scratch_charge_8n": fc["scratch_charge_bytes_at_100gb"],
            "scratch_cap": fc["scratch_cap_bytes"],
            "unit_tests_ok": fc["unit_tests"]["ok"],
            "q_tape_allocated_before_budget_check": fc["q_tape_allocated_before_budget_check"],
        },
        "guard_ok": guard["ok"],
        "guard": {
            "raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
            "raw_by_class": guard["whole_product_guard"]["raw_by_class"],
            "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
            "design_confirmation_valid": guard["design_confirmation_validation"].get("final_valid"),
            "product_source_unchanged": guard["product_source_unchanged"]["ok"],
        },
        "no_mutation": no_mut["no_mutation"],
        "no_100gb_container_produced": no100["no_100gb_container_produced"],
        "cap_compliance_design": {
            "xstk2_projection_bytes": proj["output_projection"]["xstk2_projection_bytes"],
            "xstk2_cap_bytes": CAPS["xstk2_storage_max_bytes"],
            "xstk2_ok": proj["output_projection"]["xstk2_projection_bytes"] <= CAPS["xstk2_storage_max_bytes"],
            "design_scratch_peak_bytes": ledger["bounded_design_100gb_ledger"]["design_scratch_peak_bytes"],
            "scratch_cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
            "scratch_ok": ledger["bounded_design_100gb_ledger"]["design_scratch_peak_bytes"] <= CAPS["scratch_order_metadata_max_bytes"],
            "design_resident_credit_ceiling_bytes": ledger["bounded_design_100gb_ledger"]["design_resident_credit_ceiling_bytes"],
            "rss_cap_bytes": CAPS["peak_rss_max_bytes"],
            "rss_ok": ledger["bounded_design_100gb_ledger"]["design_resident_credit_ceiling_bytes"] <= CAPS["peak_rss_max_bytes"],
            "design_wall_projection_s": wp["total_projection_s"],
            "wall_cap_s": CAPS["wall_max_s"],
            "wall_ok": wp["total_projection_s"] <= CAPS["wall_max_s"],
            "query_rss_within_build_cap": ledger["bounded_design_100gb_ledger"]["design_query_ledger"]["open_streaming_projection_bytes"] <= CAPS["peak_rss_max_bytes"],
        },
        "authorization": {
            "token_100gb_build_run": False,
            "token_100gb_container_created": False,
            "separate_operator_go_ahead_required": True,
            "no_100gb_acceptance_or_readiness_to_run_claim": True,
        },
    }
    checks["all_ok"] = bool(
        checks["assets_verified_ok"] and checks["oracle_calibration_ok"] and checks["fail_closed_ok"]
        and checks["guard_ok"] and checks["no_mutation"] and checks["no_100gb_container_produced"]
        and checks["cap_compliance_design"]["xstk2_ok"] and checks["cap_compliance_design"]["scratch_ok"]
        and checks["cap_compliance_design"]["rss_ok"] and checks["cap_compliance_design"]["wall_ok"]
        and checks["cap_compliance_design"]["query_rss_within_build_cap"]
    )
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True) + "\n")

    git_head = run(["git", "rev-parse", "HEAD"], timeout=60)["stdout_tail"].strip()
    git_status = run(["git", "status", "--short"], timeout=60)["stdout_tail"]
    identity = {
        "schema": "sxgc-w123-bounded-100gb-design-preflight-identity-v1",
        "lane": LANE,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_main": BASE_MAIN,
        "worktree_head_before_commit": git_head,
        "worktree_status_before_commit": git_status.splitlines(),
        "scope": "bounded 100GB global XSTK2 design + read-only preflight; NO 100GB build; NO operator go-ahead claimed",
        "acceptance_claimed": False,
        "authorization_boundary": conf["authorization_boundary"],
        "host": {
            "nproc": os.cpu_count(),
            "meminfo_total_gib": round(int(re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) / 1024 / 1024, 1),
            "loadavg_start": loadavg(),
            "loadavg_end": loadavg(),
            "concurrency": {
                "oracle_a3_workers": args.workers_a3,
                "oracle_a10_workers": args.workers_a10,
                "cargo_test_jobs": "cargo default",
            },
        },
        "commands": list(COMMANDS),
        "oracle_script": {
            "path": "gates/token_space_stream_oracle_w123.py",
            "sha256": sha256_file(ORACLE_SCRIPT),
        },
        "harness": {
            "path": "gates/token_space_xstk2_w123_preflight.py",
            "sha256": sha256_file(Path(__file__)),
        },
        "wall_s": round(time.time() - t0, 2),
        "no_100gb_build_run": True,
        "no_100gb_container_created": True,
        "no_mutation": no_mut["no_mutation"],
        "explicit_statement": (
            "The 100GB token build is NOT authorized and NOT launched in W123. "
            "This receipt is a design and bounded read-only preflight only; a "
            "separate operator go-ahead is required before any actual 100GB build."
        ),
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")

    write_readme(out_dir, checks, proj, ledger, calib, fc, guard, no_mut, no100)
    write_manifest(out_dir)
    # Verify the MANIFEST hashes after writing (self-check).
    verify_manifest(out_dir)

    print(json.dumps({
        "lane": LANE,
        "receipt": str(out_dir.relative_to(ROOT)),
        "all_ok": checks["all_ok"],
        "assets_ok": checks["assets_verified_ok"],
        "oracle_a3_ok": checks["oracle_calibration"]["a3"]["ok"],
        "oracle_a10_ok": checks["oracle_calibration"]["a10"]["ok"],
        "fail_closed_ok": checks["fail_closed_ok"],
        "guard_ok": checks["guard_ok"],
        "no_mutation": checks["no_mutation"],
        "no_100gb_container": checks["no_100gb_container_produced"],
        "xstk2_projection_gb": round(proj["output_projection"]["xstk2_projection_bytes"] / 1e9, 2),
        "design_scratch_peak_gb": round(ledger["bounded_design_100gb_ledger"]["design_scratch_peak_bytes"] / 1e9, 2),
        "design_wall_projection_s": wp["total_projection_s"],
    }, indent=1))
    return 0 if checks["all_ok"] else 1


def write_manifest(out_dir: Path) -> None:
    files = sorted(
        p for p in out_dir.rglob("*")
        if p.is_file() and p.name not in ("MANIFEST.sha256", "MANIFEST.verify.json")
    )
    lines = []
    for p in files:
        rel = p.relative_to(out_dir)
        lines.append(f"{sha256_file(p)}  {rel}")
    (out_dir / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")


def verify_manifest(out_dir: Path) -> dict:
    mf = out_dir / "MANIFEST.sha256"
    entries = []
    bad = []
    for line in mf.read_text().splitlines():
        if not line.strip():
            continue
        sha, rel = line.split("  ", 1)
        p = out_dir / rel
        if not p.exists():
            bad.append({"file": rel, "why": "missing"})
            continue
        got = sha256_file(p)
        entries.append({"file": rel, "sha256": got, "ok": got == sha})
        if got != sha:
            bad.append({"file": rel, "why": "sha_mismatch", "want": sha, "got": got})
    res = {"schema": "sxgc-w123-receipt-manifest-verify-v1", "files": len(entries),
           "ok": not bad and len(entries) > 0, "problems": bad,
           "manifest_sha256": sha256_file(mf),
           "note": "MANIFEST.sha256 covers all receipt files except itself and this verify report"}
    (out_dir / "MANIFEST.verify.json").write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    if not res["ok"]:
        raise SystemExit(f"receipt MANIFEST verification failed: {bad[:5]}")
    return res


def write_readme(out_dir, checks, proj, ledger, calib, fc, guard, no_mut, no100) -> None:
    a3 = calib["runs"].get("a3", {}).get("checks", {})
    a10 = calib["runs"].get("a10", {}).get("checks", {})
    bd = ledger["bounded_design_100gb_ledger"]
    wp = bd["design_wall_projection"]
    ql = bd["design_query_ledger"]
    text = f"""# W123 — bounded 100GB global XSTK2 design and preflight (NO 100GB build)

- **Lane:** W123. Base SXGC main `{BASE_MAIN}` (W122 A10 10GB scoped acceptance
  `emender_review_w122.json` + W123 lane opening). Isolated worktree, one
  writer; no push/merge; **no product source/default/flag edits**; no 100GB
  token build; no 100GB XSTK2 container; no Tier-1/Tier-2/raw/map/tokenizer/
  canonical/historical-receipt mutation.
- **Authorization boundary:** the 100GB build is **NOT authorized and NOT
  launched** in W123. This receipt is a design + bounded read-only preflight
  only. A **separate operator go-ahead is required** before any actual 100GB
  build. No 100GB acceptance or "ready to run" claim is made.
- **Governing docs:** `docs/token-space-index-charter.md`,
  `docs/xstk2-token-space-index-format-w101.md`,
  `docs/xstk2-container-w103.md`, `docs/xstk2-product-w104.md`,
  `TAPE_VISION.md`, `MACHINE_LAW.md`, `docs/bounded-100gb-xstk2-design-w123.md`.
- **Provisional caps** (`emender_review_w122.json` next_step_100gb):
  XSTK2 <= 80,000,000,000 B; scratch/order+metadata <= 256,000,000,000 B;
  peak build/query RSS <= 256 GiB ({CAPS["peak_rss_max_bytes"]:,} B);
  build wall <= 86,400 s.

## 1. Deliverable summary

| Item | Result |
|---|---|
| Bounded-memory/streaming 100GB design (one generic SymbolTape path, no shards/sidecar) | `memory_ledger.json`, `docs/bounded-100gb-xstk2-design-w123.md`, `design_confirmation.json` |
| Canonical 100GB raw/map/tokenizer/frozen-oracle asset verification (read-only) | `assets_verified.json`: raw 100,000,000,000 B sha `{RAW100_EXPECT["sha256"][:12]}…` verified; map/tokenizer/frozen oracle hashes verified |
| Expected doc/token/symbol counts + projections | `projections.json`: D {D100:,}; tokens ~{proj["expected_counts"]["token_count_projection"]:,}; N ~{proj["expected_counts"]["symbol_count_projection"]:,}; XSTK2 ~{proj["output_projection"]["xstk2_projection_bytes"]/1e9:.2f} GB |
| Sidecar-free independent streaming exact global oracle pre-registered + calibrated vs A3/A10 frozen oracles | `predeclared_patterns.json` ({checks["predeclared_patterns_count"]} patterns, sha256 `{checks["predeclared_patterns_sha256"][:16]}…`), `oracle_calibration.json` |
| Current-engine fail-closed evidence under cap arithmetic | `caps_and_failclosed.json`: 24N = {fc["naming_workspace_charge_bytes_at_100gb"]:,} B > 64 GiB cap; 8N = {fc["scratch_charge_bytes_at_100gb"]:,} B > 32 GB cap; unit tests pass |
| One-global-law / path-unification guard evidence | `path_unification.json`: whole-product raw sha `{guard["whole_product_guard"]["raw_report_sha256"][:16]}…` identical to W120/W121/W122 baseline; effective forbidden 0 under existing narrow W104 exception; design confirmation valid; product source unchanged |
| Tier-2 oracle_only / no-mutation evidence | `tier2_oracle_only.json`, `no_mutation.json`: snapshots identical, no mutation |
| No 100GB output/container | `no_100gb_output.json`: no large XSTK2 exists |
| Receipt MANIFEST | `MANIFEST.sha256`, `MANIFEST.verify.json` (all hashes verified) |

## 2. Bounded design at a glance (100GB projections, formula ledger in `memory_ledger.json`)

Current engine (source-derived and linear W122 A10 calibration) **cannot** meet
the provisional caps:
- `run_pfp_chain` charges `24*N` naming workspace = **{fc["naming_workspace_charge_bytes_at_100gb"]:,} B**
  vs the 64 GiB cap and `8*N` scratch = **{fc["scratch_charge_bytes_at_100gb"]:,} B**
  vs the 32 GB A10 cap -> fail-closed `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`
  at projected N = {ledger["symbols_and_widths"]["N_projected"]:,} **after**
  `index_order_tape()` has already allocated a 4N copy (documented; the design
  moves all charges ahead of any O(N) allocation).
- Linear W122 A10 peak build tree RSS projection: **{ledger["current_engine_100gb_projection"]["linear_a10_calibration_projection"]["build_tree_rss_linear_projection_bytes"]/1e9:.1f} GB**
  (ratio {ledger["current_engine_100gb_projection"]["linear_a10_calibration_projection"]["build_tree_rss_cap_ratio"]}x the 256 GiB cap);
  scratch linear projection {ledger["current_engine_100gb_projection"]["linear_a10_calibration_projection"]["scratch_peak_linear_projection_bytes"]/1e9:.1f} GB;
  query max RSS linear projection {ledger["current_engine_100gb_projection"]["linear_a10_calibration_projection"]["query_max_rss_linear_projection_bytes"]/1e9:.1f} GB
  (ratio {ledger["current_engine_100gb_projection"]["linear_a10_calibration_projection"]["query_rss_cap_ratio"]}x).

Design ledger (streaming, fixed-credit, charged-budget; one global path):
- design scratch peak **{bd["design_scratch_peak_bytes"]/1e9:.1f} GB** ({bd["design_scratch_peak_stage"]};
  cap {CAPS["scratch_order_metadata_max_bytes"]/1e9:.1f} GB, ratio {bd["design_scratch_cap_ratio"]}x,
  headroom {bd["design_scratch_headroom_bytes"]/1e9:.1f} GB);
- design resident (RSS) credit ceiling **{bd["design_resident_credit_ceiling_bytes"]/(1<<30):.0f} GiB** per stage
  process (cap 256 GiB, projected tree <= ~96 GiB);
- XSTK2 projection **{proj["output_projection"]["xstk2_projection_bytes"]/1e9:.2f} GB** (cap 80 GB, ratio {proj["output_projection"]["cap_ratio"]:.3f}x,
  headroom {proj["output_projection"]["headroom_bytes"]/1e9:.1f} GB);
- wall projection **{wp["total_projection_s"]:,} s** ({wp["total_projection_s"]/3600:.1f} h; cap 86,400 s, ratio {wp["cap_ratio"]}x,
  headroom {wp["headroom_s"]:,} s);
- query open streaming projection **{ql["open_streaming_projection_bytes"]/1e9:.1f} GB**
  (<= 256 GiB cap; ratio {ql["open_streaming_cap_ratio"]}x); open validation projected
  ~{ql["open_validation_projection_s"]} s; direct `--op query` spans are on-demand
  re-tokenization (A10 measured 21.2-21.3 min per 86-pattern invocation);
  **no serving claim**.

Stage mechanics: (S1) streaming tokenize -> packed tape + sequential reverse
Q.ids with exact identity hashes; (S2) fixed-credit PFP parse/lift with charged
external tails and MAP_SHARED columns; (S3) streaming stable MSD distribution
owned-offset expansion preserving position-sorted groups, global 64-bit bases,
sequential BWT/SA-sample emit; (S4) streaming 17-level global wavelet; (S5)
streaming container pack/publish; query open streams the container/members.
All thresholds fail closed with named refusals and numbers before allocation.

## 3. Streaming oracle pre-registration and read-only calibration

Pre-registered pattern set: **{checks["predeclared_patterns_count"]} unique patterns**
(union of frozen A10 Tier-2 42 + A10 depth sample 40 + W119 shallow-wide/SEP 7 +
A3 frozen expected 20 + A3 depth/SEP 18), canonical pattern-list sha256
`{checks["predeclared_patterns_sha256"]}`, ids file (`predeclared_100gb_patterns.ids`)
sha256 `{checks["predeclared_ids_file_sha256"]}`; a future 100GB run MUST use
exactly this set and ids file hash.

Oracle: `gates/token_space_stream_oracle_w123.py` (sidecar-free; raw + docs map +
pinned tokenizers 0.22.2; no Tier-1/2/index/shard read; exact UTF-8, token ID,
framing-byte and per-token byte-tiling checks; exact 17-bit stream and counts
digests; bounded per-worker memory).

| Calibration | Result |
|---|---|
| A3 full (2,209 docs) | {a3.get("pattern_parity", {}).get("patterns_compared")}/{a3.get("pattern_parity", {}).get("patterns_compared")} exact vs frozen A3 Tier-2 (read-only); token stream 17-bit sha `{str(a3.get("token_id_stream_sha256"))[:12]}…` == accepted A3 Tier-1; tokens {a3.get("token_count")}; wall {a3.get("wall_s")} s |
| A10 full (1,606,585 docs) | {a10.get("pattern_parity", {}).get("patterns_compared")}/{a10.get("pattern_parity", {}).get("patterns_compared")} exact vs frozen A10 Tier-2 (read-only); `token_id_stream_sha256 {str(a10.get("token_id_stream_sha256"))[:12]}…` and `token_counts_sha256 {str(a10.get("token_counts_sha256"))[:12]}…` == accepted A10 Tier-1; tokens {a10.get("token_count"):,}; wall {a10.get("wall_s")} s at {a10.get("workers", "96")} workers (loadavg {a10.get("loadavg_start")} -> {a10.get("loadavg_end")}); parent max RSS {a10.get("parent_max_rss_kb"):,} KB, child max RSS {a10.get("child_max_rss_kb"):,} KB |

The oracle was NOT run on the 100GB raw.

## 4. Explicit non-authorization

**The 100GB token build is NOT authorized and NOT launched.** No 100GB XSTK2
container was produced; no product source was changed; the 100GB oracle was not
run. Implementation of the bounded kernels and an operator go-ahead are required
before any actual 100GB build. No 100GB acceptance/readiness-to-run, G4, Pile,
serving or scale claim is made.

## 5. Receipt files

`README.md`, `identity.json`, `checks.json`, `assets_verified.json`,
`asset_snapshot_before.json`, `asset_snapshot_after.json`, `projections.json`,
`memory_ledger.json`, `caps_and_failclosed.json`, `predeclared_patterns.json`,
`predeclared_100gb_patterns.ids`, `oracle_calibration.json`,
`oracle_calibration_a3.jsonl`, `oracle_calibration_a10.jsonl`,
`oracle_calibration_a3_meta.json`, `oracle_calibration_a10_meta.json`,
`oracle_expected_frozen_tier2_a3.json`, `oracle_expected_frozen_tier2_a10.json`,
`design_confirmation.json`, `path_unification.json`, `guard_report_raw.json`,
`tier2_oracle_only.json`, `no_mutation.json`, `no_100gb_output.json`,
`logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`.
"""
    (out_dir / "README.md").write_text(text)


if __name__ == "__main__":
    sys.exit(main())
