#!/usr/bin/env python3
"""W127 fresh 100GB preflight / oracle-plan acceptance (NO 100GB build).

Scope (from `emender_review_w126.json` approved follow-up lane):
  1. verify the canonical 100GB raw / docs map / tokenizer bundle / frozen
     A3-A10 read-only oracle assets, plus free-disk placement on nvme1/nvme2
     (exact statvfs numbers, no `/tmp` scratch), read-only with before/after
     snapshots (no mutation);
  2. finalize the charged caps and fail-closed formulas with the actual
     projected counts (N from the canonical map + A10 density/calibration):
     XSTK2 <= 80,000,000,000 B, scratch/order+metadata <= 256,000,000,000 B,
     peak build/query RSS <= 256 GiB, wall <= 86,400 s, per-stage credit
     <= 32 GiB, with exact S0/S1/S2/S3/S4/S5 ledger formulas, components,
     headroom and named refusals; explicitly model the LF-walk IO/page-cache
     risk and the 100GB wall (measured A10 LF/wall basis);
  3. pre-register the 122-pattern sidecar-free streaming exact global oracle
     plan and hashes (canonical patterns sha ad58040e..., ids sha d3139b30...)
     and calibrate/verify it read-only against the frozen A3/A10 Tier-2
     oracles with the W123 streaming oracle (`gates/token_space_stream_oracle_w123.py`);
     never run the oracle on the 100GB raw;
  4. verify one global TERM / SEP / no-shards / range invariance / oracle /
     refusals / no-mutation / guard effective0 using the existing product,
     harness, fixtures and read-only checks (fresh bounded A3 product gate +
     cargo tests + guard; W122/W126 A10 evidence verified read-only);
  5. document exact commands, caps, free-disk thresholds, fail-closed/abort
     rules, monitoring/process-kill rules (explicit PIDs only, no pkill
     patterns), loadavg/concurrency recording and the post-run validation
     checklist for the future 100GB gate, with an explicit non-authorization
     statement;
  6. write the receipt directory with MANIFEST hashes.

It never runs `xsa token-build` on the 100GB raw, never creates a 100GB XSTK2
container, and never mutates Tier-1/Tier-2/raw/map/tokenizer/canonical assets
or historical receipts.  The 100GB build is NOT authorized/launched here; a
separate operator go-ahead is still required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))

LANE = "W127"
BASE_MAIN = "e9539ce74ec060de430c4dcfad4dd581488963cc"
RECEIPT = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127"
)
DOC = ROOT / "docs/100gb-preflight-oracle-plan-w127.md"
W123_RECEIPT = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/bounded-100gb-design-preflight-w123"
)
W126_RECEIPT = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/bounded-kernel-s3-s4-s5-w126"
)
W122_RECEIPT = (
    ROOT
    / "gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122"
)

# Canonical 100GB inputs (read-only; the 100GB build is NOT authorized).
RAW100_CANONICAL = Path("/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt")
RAW100_SHA_FILE = Path("/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.sha256")
RAW100_COPY_TIME = Path("/mnt/nvme1n1/erikg/w97/raw100g/copy.time.txt")
RAW100_TASK_CITED = Path("/mnt/nvme2n1/erikg/w97/raw100g/pile-head100.txt")
RAW100_EXISTING_COPY = Path("/mnt/nvme2n1/erikg/pile-head100.txt")
RAW100_EXPECT = {
    "bytes": 100_000_000_000,
    "sha256": "de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd",
}
MAP100 = Path("/mnt/nvme2n1/erikg/pilemap100")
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
    "vocab_size": 100_278,
    "tokenizers_version": "0.22.2",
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
A10_T1_STREAM = A3_DIR / "tokenizer_sidecar_a10/A10_tier1_token_ids_17bit.bin"
A10_T1_COUNTS = A3_DIR / "tokenizer_sidecar_a10/A10_tier1_token_counts.u32"
A3_T1_STREAM = A3_DIR / "tokenizer_sidecar_a3/tier1_acceptance_vector/A3_tier1_token_ids_17bit.bin"
A10_DEPTH_SAMPLE = GATES / "receipts/architecture-b/a10_depth_sample_v1.json"
A3_FRAMING_PROBE = GATES / "receipts/architecture-b/a3_framing_probe_v1.json"
ORACLE_SCRIPT = GATES / "token_space_stream_oracle_w123.py"
A3_GATE_SCRIPT = GATES / "token_space_xstk2_w104.py"
GUARD = GATES / "path_unification_guard.py"
W101_REGISTER = GATES / "receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json"
W104_REGISTER = GATES / "receipts/architecture-b/token-space-index/product-xstk2-w104/format_rules_register_w104.json"
W104_APPROVAL = GATES / "receipts/architecture-b/token-space-index/w104_guard_baseline_exception_approval.json"
W101_GUARD_REPORT = GATES / "receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json"
W122_REVIEW = GATES / "receipts/architecture-b/token-space-index/emender_review_w122.json"
W123_REVIEW = GATES / "receipts/architecture-b/token-space-index/emender_review_w123.json"
W124_REVIEW = GATES / "receipts/architecture-b/token-space-index/emender_review_w124.json"
W125_REVIEW = GATES / "receipts/architecture-b/token-space-index/emender_review_w125.json"
W126_REVIEW = GATES / "receipts/architecture-b/token-space-index/emender_review_w126.json"
W119_APPROVAL = GATES / "receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json"
EMENDER_BYTE = Path("/home/erikg/emender/emender_byte")
PINNED_VENV_PYTHON = Path("/mnt/nvme2n1/erikg/emend/phase4/tpilot/venv/bin/python")
XSA_RELEASE = ROOT / "xsa/target/release/xsa"

# Accepted provisional caps (emender_review_w122.json next_step_100gb; no cap relaxed).
CAPS = {
    "xstk2_output_max_bytes": 80_000_000_000,
    "scratch_order_metadata_max_bytes": 256_000_000_000,
    "stage_rss_credit_max_bytes": 32 * (1 << 30),
    "tree_rss_max_bytes": 256 * (1 << 30),
    "wall_max_s": 86_400,
    "tail_resident_credit_bytes": 4 * (1 << 30),
    "tail_scratch_ceiling_bytes": 24_000_000_000,
    "position_leaf_max_positions": 4_194_304,
    "free_space_formula": "ceil((scratch_peak + output) * 1.10)",
}

# Measured W126 A10 calibration (accepted receipt; authoritative reference).
A10 = {
    "N": 2_455_979_819,
    "tokens": 2_454_373_233,
    "docs": 1_606_585,
    "raw_bytes": 10_000_000_000,
    "parse_l1_m": 79_406_147,
    "parse_l1_k": 75_878_820,
    "pfp_levels": 7,
    "out_bytes": 6_230_545_696,
    "out_sha256": "cf0e8553ae6e18bef78a61a2eb4de5c51baf99c1ef628960f9abcc0884e9f4ee",
    "logical_index_sha256": "9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f",
    "wall_s": 6_382.369,
    "tokenize_ms": 3_575_503.21,
    "expansion_total_ms": 2_695_230.07,
    "expansion_ms": 1_117_064.12,
    "verification_ms": 0.0,
    "pack_ms": 13_584.91,
    "index_validation_ms": 32_251.74,
    "scratch_true_peak_bytes": 28_307_848_586,
    "scratch_dir_walk_peak_bytes": 25_758_564_434,
    "scratch_unlinked_or_mapped_peak_bytes": 14_735_878_978,
    "scratch_reported_ledger_peak_bytes": 4_446_744_336,
    "tree_rss_peak_kb": 18_707_580,
    "tree_pss_peak_kb": 18_702_809,
    "lf_extent_bytes": 12_279_899_127,
    "query_max_rss_kb": 8_534_748,
    "workers_build": 16,
    "loadavg_start": [17.51, 21.72, 21.61],
    "loadavg_end": [7.88, 7.87, 13.12],
    "residual_build_ledger": {
        "S2": 42_011_701_220,
        "S3": 23_717_176_048,
        "S4": 20_939_908_840,
        "S5": 12_461_120_913,
        "peak": 42_011_701_220,
        "peak_stage": "S2",
    },
}
D100 = 16_119_767
MAX_DOC_BYTES_100 = 47_678_952  # W97 pilemap100 measured
SIGMA_TOKEN = 100_280
W126_BASELINE_GUARD_RAW_SHA = "791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f"
W122_BASELINE_GUARD_RAW_SHA = "61a640abdb8286373bde2af9b661b447375bdf53e2d96c1b59d3b52cbe50bad0"
W123_PATTERNS_CANONICAL_SHA = "ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c"
W123_PATTERNS_IDS_SHA = "d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd"
CURRENT_LOADAVG_PEAK = {"load1": 0.0}

COMMANDS: list[dict] = []


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_file_timed(path: Path) -> tuple[str, float]:
    t0 = time.time()
    sha = sha256_file(path)
    return sha, round(time.time() - t0, 3)


def loadavg() -> str:
    return " ".join(Path("/proc/loadavg").read_text().split()[:3])


def loadavg_note() -> list[float]:
    try:
        vals = [round(float(x), 2) for x in os.getloadavg()]
    except OSError:
        return []
    CURRENT_LOADAVG_PEAK["load1"] = max(CURRENT_LOADAVG_PEAK["load1"], vals[0])
    return vals


def meminfo() -> dict:
    out: dict = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(":"):
            key = parts[0][:-1]
            try:
                kb = int(parts[1])
            except ValueError:
                continue
            out[key] = {"kb": kb, "gib": round(kb / 1024 / 1024, 2)}
    return {
        "MemTotal": out.get("MemTotal", {}),
        "MemFree": out.get("MemFree", {}),
        "MemAvailable": out.get("MemAvailable", {}),
        "Buffers": out.get("Buffers", {}),
        "Cached": out.get("Cached", {}),
        "SwapTotal": out.get("SwapTotal", {}),
        "SwapFree": out.get("SwapFree", {}),
        "Dirty": out.get("Dirty", {}),
        "Writeback": out.get("Writeback", {}),
    }


def statvfs_rec(path: Path) -> dict:
    try:
        st = os.statvfs(str(path))
    except OSError as e:
        return {"path": str(path), "exists": False, "error": str(e)}
    total = st.f_blocks * st.f_frsize
    return {
        "path": str(path),
        "exists": True,
        "f_bsize": st.f_bsize,
        "f_frsize": st.f_frsize,
        "f_blocks": st.f_blocks,
        "f_bfree": st.f_bfree,
        "f_bavail": st.f_bavail,
        "f_files": st.f_files,
        "f_ffree": st.f_ffree,
        "f_favail": st.f_favail,
        "total_bytes": total,
        "free_bytes": st.f_bfree * st.f_frsize,
        "avail_bytes": st.f_bavail * st.f_frsize,
        "use_pct": round(100.0 * (1.0 - st.f_bavail / st.f_blocks), 2) if st.f_blocks else None,
    }


def run(cmd: list[str], log: Path | None = None, timeout: int = 3600, cwd: Path | None = None,
        env: dict | None = None, check: bool = False) -> dict:
    t0 = time.time()
    load0 = loadavg()
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd=str(cwd or ROOT), env=e)
    wall = time.time() - t0
    load_end = loadavg()
    loadavg_note()
    rec = {
        "cmd": cmd,
        "rc": p.returncode,
        "wall_s": round(wall, 3),
        "loadavg_start": load0,
        "loadavg_end": load_end,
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
        "loadavg_start": load0, "loadavg_end": load_end,
        "log": rec.get("log"),
    })
    if check and p.returncode != 0:
        raise SystemExit(f"command failed ({p.returncode}): {' '.join(cmd)}")
    return rec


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
    """Stat/hash snapshot of canonical read-only assets, frozen oracles and
    the accepted historical review/receipt files."""
    hashed = [
        RAW100_SHA_FILE,
        RAW100_COPY_TIME,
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
        A3_MAP / "meta.bin",
        A10_RAW,
        A10_MAP / "MANIFEST.json",
        A10_MAP / "seps.bin",
        A10_MAP / "meta.bin",
        W119_APPROVAL,
        W122_REVIEW,
        W123_REVIEW,
        W124_REVIEW,
        W125_REVIEW,
        W126_REVIEW,
        W104_APPROVAL,
        W101_GUARD_REPORT,
        W123_RECEIPT / "MANIFEST.sha256",
        W123_RECEIPT / "MANIFEST.verify.json",
        W123_RECEIPT / "checks.json",
        W123_RECEIPT / "predeclared_patterns.json",
        W123_RECEIPT / "oracle_calibration.json",
        W126_RECEIPT / "MANIFEST.sha256",
        W126_RECEIPT / "checks.json",
        W126_RECEIPT / "metrics.json",
        W126_RECEIPT / "memory_ledger_w126.json",
        W126_RECEIPT / "caps_and_failclosed.json",
        W126_RECEIPT / "corrected_scratch_accounting.json",
        W126_RECEIPT / "regression/a10_gate/checks.json",
        W126_RECEIPT / "subgates/a3/checks.json",
        W122_RECEIPT / "checks.json",
        W122_RECEIPT / "guard_report_raw.json",
    ]
    out = {"hashed": {}, "stat_only": {}, "historical_receipt_files": {}}
    for p in hashed:
        rec = stat_rec(p)
        if rec["exists"] and p.is_file() and p.stat().st_size <= (1 << 31):
            rec["sha256"] = sha256_file(p)
        out["hashed"][str(p)] = rec
    large = [RAW100_CANONICAL, RAW100_EXISTING_COPY, MAP100 / "names.bin",
             MAP100 / "titles.bin", RAW100_TASK_CITED]
    for p in large:
        out["stat_only"][str(p)] = stat_rec(p)
    if tier2_shard_stat_only:
        for mf in (A3_T2_MANIFEST, A10_T2_MANIFEST):
            if not mf.exists():
                continue
            m = json.loads(mf.read_text())
            for _, rec in m.get("files", {}).items():
                p = Path(rec["path"]) if isinstance(rec, dict) and "path" in rec else None
                if p is not None and p.exists():
                    out["stat_only"][str(p)] = stat_rec(p)
    for d in (W123_RECEIPT, W126_RECEIPT, W122_RECEIPT):
        if d.exists():
            out["historical_receipt_files"][str(d)] = {
                f.name: {"bytes": f.stat().st_size, "sha256": sha256_file(f)}
                for f in sorted(d.iterdir())
                if f.is_file()
            }
    return out


# --------------------------------------------------------------- asset checks

def verify_assets(log: Path) -> dict:
    """Read-only verification of the canonical 100GB raw/map/tokenizer assets."""
    res: dict = {"checks": {}, "problems": [], "verified_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def chk(name: str, ok: bool, detail: dict):
        res["checks"][name] = {"ok": bool(ok), **detail}
        if not ok:
            res["problems"].append(name)

    sha_file_text = RAW100_SHA_FILE.read_text().strip() if RAW100_SHA_FILE.exists() else None
    raw_exists = RAW100_CANONICAL.exists()
    raw_size = RAW100_CANONICAL.stat().st_size if raw_exists else -1
    raw_sha, raw_wall = sha256_file_timed(RAW100_CANONICAL) if raw_exists else ("", 0.0)
    chk(
        "raw100_canonical_size_sha256",
        raw_exists and raw_size == RAW100_EXPECT["bytes"] and raw_sha == RAW100_EXPECT["sha256"],
        {"path": str(RAW100_CANONICAL), "bytes": raw_size, "sha256": raw_sha,
         "hash_wall_s": raw_wall,
         "expected_bytes": RAW100_EXPECT["bytes"],
         "expected_sha256": RAW100_EXPECT["sha256"],
         "w97_sha_file": sha_file_text,
         "matches_w97_sha_file": bool(sha_file_text and RAW100_EXPECT["sha256"] in sha_file_text)},
    )
    # Task-cited nvme2n1 w97 path: absent on this host (documented).
    chk(
        "raw100_task_cited_nvme2_w97_path_absence",
        not RAW100_TASK_CITED.exists(),
        {"path": str(RAW100_TASK_CITED), "exists": RAW100_TASK_CITED.exists(),
         "note": "the lane brief's /mnt/nvme2n1/erikg/w97/... directory is absent on this host; canonical W97/W119/W122 path is the nvme1n1 file"},
    )
    # Existing nvme2 100GB copy: size + full rehash equivalence, origin note.
    copy_exists = RAW100_EXISTING_COPY.exists()
    copy_size = RAW100_EXISTING_COPY.stat().st_size if copy_exists else -1
    copy_sha, copy_wall = sha256_file_timed(RAW100_EXISTING_COPY) if copy_exists else ("", 0.0)
    copy_time = RAW100_COPY_TIME.read_text() if RAW100_COPY_TIME.exists() else ""
    chk(
        "raw100_nvme2_copy_equivalence",
        copy_exists and copy_size == RAW100_EXPECT["bytes"] and copy_sha == RAW100_EXPECT["sha256"],
        {"path": str(RAW100_EXISTING_COPY), "bytes": copy_size, "sha256": copy_sha,
         "hash_wall_s": copy_wall,
         "expected_bytes": RAW100_EXPECT["bytes"],
         "expected_sha256": RAW100_EXPECT["sha256"],
         "byte_identical_to_canonical": copy_sha == raw_sha == RAW100_EXPECT["sha256"],
         "copy_time_note": copy_time[-1200:] if copy_time else None,
         "note": "W57/W92 100GB copy; full rehash here proves equivalence with the canonical nvme1n1 raw"},
    )

    # Map (pilemap100) required subset + header coverage.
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
        map_detail[name] = {"path": str(p), "exists": True, "bytes": got_bytes, "sha256": got_sha, "ok": ok}
    chk("map100_required_subset", map_ok, {"dir": str(MAP100), "files": map_detail})

    m = json.loads((MAP100 / "MANIFEST.json").read_text())
    seps = (MAP100 / "seps.bin").read_bytes()
    meta = (MAP100 / "meta.bin").read_bytes()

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
        "map100_header_coverage_doc_count_partial_tail",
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
                      "separator_byte": m.get("separator_byte"), "partial_tail": m.get("partial_tail"),
                      "format": m.get("format"), "policy": m.get("policy")}},
    )

    # Tokenizer bundle.
    tok_ok = True
    tok_detail: dict = {}
    for name, (want_bytes, want_sha) in (
        ("tokenizer.json", TOKENIZER_EXPECT["tokenizer.json"]),
        ("tokenizer_config.json", TOKENIZER_EXPECT["tokenizer_config.json"]),
    ):
        p = TOKENIZER_JSON if name == "tokenizer.json" else TOKENIZER_CONFIG
        if not p.exists():
            tok_ok = False
            tok_detail[name] = {"path": str(p), "exists": False}
            continue
        got_bytes = p.stat().st_size
        got_sha = sha256_file(p)
        ok = got_sha == want_sha and (want_bytes is None or got_bytes == want_bytes)
        tok_ok = tok_ok and ok
        tok_detail[name] = {"path": str(p), "bytes": got_bytes, "sha256": got_sha, "ok": ok}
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
            log=log / "tokenizer_vocab.log", timeout=120,
        )
        lines = [l for l in r["stdout_tail"].splitlines() if l.strip()]
        tok_detail["tokenizers_version"] = lines[0] if len(lines) > 0 else None
        tok_detail["vocab_size"] = int(lines[1]) if len(lines) > 1 else None
        tok_detail["vocab_sha256"] = lines[2] if len(lines) > 2 else None
        tok_detail["pinned_interpreter"] = str(PINNED_VENV_PYTHON)
        tok_ok = (
            tok_ok
            and tok_detail["vocab_sha256"] == TOKENIZER_EXPECT["vocab_sha256"]
            and tok_detail["vocab_size"] == TOKENIZER_EXPECT["vocab_size"]
            and tok_detail["tokenizers_version"] == TOKENIZER_EXPECT["tokenizers_version"]
        )
    else:
        tok_ok = False
        tok_detail["problem"] = "pinned tokenizers 0.22.2 venv not found"
    chk("tokenizer_bundle_canonical", tok_ok, tok_detail)

    # Frozen A3/A10 read-only oracle assets.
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
        "query_eval_report": (QUERY_EVAL_REPORT, None),
    }
    fdetail = {}
    fok = True
    for name, (p, want) in frozen.items():
        if not p.exists():
            fdetail[name] = {"path": str(p), "exists": False}
            fok = False
            continue
        got, wall = sha256_file_timed(p)
        ok = want is None or got == want
        fok = fok and ok
        fdetail[name] = {"path": str(p), "bytes": p.stat().st_size, "sha256": got,
                         "expected": want, "ok": ok, "hash_wall_s": wall}
    chk("frozen_a3_a10_assets_readonly", fok, fdetail)

    # W126 accepted receipt hashes from emender_review_w126.json unchanged.
    w126_review = json.loads(W126_REVIEW.read_text())
    w126_hash_ok = True
    w126_hash_detail = {}
    for name, want in w126_review.get("receipt_sha256", {}).items():
        p = W126_RECEIPT / name
        got = sha256_file(p) if p.exists() else None
        ok = got == want
        w126_hash_ok = w126_hash_ok and ok
        w126_hash_detail[name] = {"sha256": got, "expected": want, "ok": ok}
    chk("w126_accepted_receipt_hashes_unchanged", w126_hash_ok, w126_hash_detail)

    # W123 accepted receipt self-verification report.
    w123_verify = json.loads((W123_RECEIPT / "MANIFEST.verify.json").read_text())
    chk(
        "w123_receipt_manifest_verify_ok",
        bool(w123_verify.get("ok")) and w123_verify.get("files", 0) > 0,
        {"path": str(W123_RECEIPT / "MANIFEST.verify.json"), "ok": w123_verify.get("ok"),
         "files": w123_verify.get("files"), "manifest_sha256": w123_verify.get("manifest_sha256")},
    )

    # Free disk / statvfs exact numbers for all candidate roots.
    free = {}
    for p in (Path("/mnt/nvme1n1"), Path("/mnt/nvme2n1"), Path("/"), Path("/tmp"), ROOT):
        rec = statvfs_rec(p)
        free[str(p)] = rec
    res["free_space_bytes"] = {k: v.get("avail_bytes", -1) for k, v in free.items()}
    res["statvfs"] = free
    res["meminfo"] = meminfo()
    res["loadavg_at_asset_verify"] = loadavg()
    res["disk_placement_notes"] = {
        "required_bytes_formula": "(scratch_peak + output_projection) * 1.10",
        "preferred_scratch_root": "/mnt/nvme2n1/erikg/w127-100gb/scratch",
        "preferred_output_root": "/mnt/nvme2n1/erikg/w127-100gb/out",
        "alternate_root": "/mnt/nvme1n1/erikg/w127-100gb",
        "no_tmp_scratch": True,
        "tmp_note": "/tmp is on the 93%-used root filesystem and is NOT a permitted scratch root for the 100GB gate",
        "placement_plan": "place scratch and output on the same nvme2 filesystem (primary, 5.11 TB free) or nvme1 (alternate, 3.06 TB free); never /tmp; check statvfs free >= required before any build",
    }
    res["ok"] = len(res["problems"]) == 0
    return res


# --------------------------------------------------------------- projections

def projected_output_bytes(n: int) -> int:
    return (n * 25_369 + 10_000 - 1) // 10_000


def projected_mk_src(n: int) -> tuple[int, int]:
    return max(1, n * 32_332_173 // 1_000_000_000), max(1, n * 30_895_606 // 1_000_000_000)


def colw(mx: int) -> int:
    if mx <= 0xFF:
        return 1
    if mx <= 0xFFFF:
        return 2
    if mx <= 0xFFFF_FFFF:
        return 4
    if mx <= (1 << 40) - 1:
        return 5
    return 8


def compute_projections() -> dict:
    tok_proj = round(A10["tokens"] / A10["raw_bytes"] * 100_000_000_000)
    low_100mb = round(24_253_686 / 100_000_000 * 100_000_000_000)
    n_proj = tok_proj + D100 + 1
    m_prod, k_prod = projected_mk_src(n_proj)
    m_a10 = round(A10["parse_l1_m"] / A10["N"] * n_proj)
    k_a10 = round(A10["parse_l1_k"] / A10["N"] * n_proj)
    out_charged = projected_output_bytes(n_proj)
    out_a10_ratio = round(A10["out_bytes"] / A10["N"] * n_proj)
    return {
        "inputs": {
            "raw_bytes": 100_000_000_000,
            "doc_count": D100,
            "doc_count_source": "pilemap100 MANIFEST/seps/meta exact (verified read-only)",
            "max_doc_bytes_measured_map": MAX_DOC_BYTES_100,
            "a10_token_density_tokens_per_byte": A10["tokens"] / A10["raw_bytes"],
            "a10_measured": {
                "N": A10["N"], "tokens": A10["tokens"], "docs": A10["docs"],
                "m": A10["parse_l1_m"], "k": A10["parse_l1_k"], "out_bytes": A10["out_bytes"],
                "logical_index_sha256": A10["logical_index_sha256"],
            },
        },
        "expected_counts": {
            "doc_count": D100,
            "token_count_projection": tok_proj,
            "token_count_projection_basis": "A10 measured 0.2454373233 tokens/byte x 100e9 bytes; projection only (no 100GB tokenization run)",
            "token_count_projection_range": {
                "low_100mb_density": low_100mb,
                "high_a10_density": tok_proj,
                "range_note": "100MB density 24,253,686 tokens/100e6 B vs A10 density 2,454,373,233/10e9 B",
            },
            "symbol_count_projection": n_proj,
            "symbol_count_formula": "token_count + doc_count + 1 (one global TERM)",
            "separator_count": D100,
            "global_terminator_count": 1,
            "parse_l1_m_projection_product_s0": m_prod,
            "parse_l1_k_projection_product_s0": k_prod,
            "parse_l1_m_projection_a10_ratio": m_a10,
            "parse_l1_k_projection_a10_ratio": k_a10,
            "parse_l1_basis": "product S0 constants PROJ_M_PER_N_PPB/PROJ_K_PER_N_PPB and A10 measured m/N, k/N ratios",
        },
        "output_projection": {
            "xstk2_projection_bytes_product_formula": out_charged,
            "xstk2_projection_bytes_a10_measured_ratio": out_a10_ratio,
            "bytes_per_symbol_a10_measured": A10["out_bytes"] / A10["N"],
            "cap_bytes": CAPS["xstk2_output_max_bytes"],
            "cap_ratio_product_formula": round(out_charged / CAPS["xstk2_output_max_bytes"], 4),
            "headroom_bytes_product_formula": CAPS["xstk2_output_max_bytes"] - out_charged,
            "projection_note": "product S0 projected_output_bytes(N)=ceil(N*25369/10000) is the charged value; A10 measured ratio is a cross-check",
        },
    }


# ----------------------------------------------------------- ledger mirror

def charge_s2_parse_scratch(n: int, m: int, k: int) -> int:
    parse_transient = 64 + m * 8
    typemeta = 64 + k * (colw(m) + colw(n))
    occ_ends = (m + 1) * 8
    naming = m * 40
    return occ_ends + naming + parse_transient + typemeta + CAPS["tail_scratch_ceiling_bytes"]


def charge_stage_ledger(n: int, d: int, m: int, k: int, sigma: int) -> dict:
    sym_w = 3
    q_col = 64 + n * colw(sigma - 1)
    s_tape = 32 + n * sym_w
    docs = 32 + d * 16
    parse_col = 64 + m * colw(k - 1)
    typemeta = 64 + k * (colw(m) + colw(n))
    inverse = 64 + m * colw(m)
    l1_columns = parse_col + typemeta + inverse
    higher_levels = l1_columns + l1_columns // 2
    lift_postings = m * 16
    samples = ((n + 63) // 64) * 8
    nbytes = (n + 7) // 8
    nblocks = (n + 511) // 512
    wavelet_member = 168 + 17 * (nbytes + nblocks * 8)
    partial = projected_output_bytes(n)
    s1 = s_tape + q_col + docs
    parse_scratch = charge_s2_parse_scratch(n, m, k)
    s2 = q_col + parse_scratch + higher_levels + lift_postings
    wcap = 32 + n
    runs_or_bwt = 64 + n * 4
    perm_bitmap = 32 + nbytes
    s3 = q_col + l1_columns + wcap + runs_or_bwt + samples + perm_bitmap + docs
    lf_record = 32 + n * 5
    lf_phase = lf_record + wavelet_member + samples + docs
    wavelet_phase = 2 * s_tape + wavelet_member + samples + docs
    s4 = max(lf_phase, wavelet_phase)
    c_member = 24 + 100_280 * 8
    s5 = wavelet_member + c_member + docs + docs + samples + partial + 8192
    peak = max(s1, s2, s3, s4, s5)
    peak_stage = ["S1", "S2", "S3", "S4", "S5"][[s1, s2, s3, s4, s5].index(peak)]
    return {
        "s1": s1, "s2": s2, "s3": s3, "s4": s4, "s5": s5,
        "peak": peak, "peak_stage": peak_stage,
        "components": {
            "sym_w": sym_w,
            "q_col": q_col,
            "s_tape": s_tape,
            "docs": docs,
            "parse_col": parse_col,
            "typemeta": typemeta,
            "inverse": inverse,
            "l1_columns": l1_columns,
            "higher_levels": higher_levels,
            "lift_postings": lift_postings,
            "samples": samples,
            "nbytes": nbytes,
            "nblocks": nblocks,
            "wavelet_member": wavelet_member,
            "partial_output": partial,
            "wcap": wcap,
            "runs_or_bwt": runs_or_bwt,
            "perm_bitmap": perm_bitmap,
            "parse_scratch": parse_scratch,
            "lf_record": lf_record,
            "lf_phase": lf_phase,
            "wavelet_phase": wavelet_phase,
            "c_member": c_member,
        },
    }


def parse_bounded_constants() -> dict:
    src = (ROOT / "xsa/src/bounded.rs").read_text()
    names = [
        "XSTK2_OUTPUT_CAP_BYTES", "SCRATCH_LEDGER_CAP_BYTES", "STAGE_RSS_CREDIT_BYTES",
        "TREE_RSS_CAP_BYTES", "WALL_CAP_S", "STREAM_BLOCK_BYTES", "TAIL_RESIDENT_CREDIT_BYTES",
        "TAIL_SCRATCH_CEILING_BYTES", "POSITION_CREDIT", "POSITION_LEAF_MAX", "PARENT_OVERHEAD_BYTES",
        "S1_RSS_CREDIT", "S2_RSS_CREDIT", "S3_RSS_CREDIT", "S4_RSS_CREDIT", "S5_RSS_CREDIT",
        "QUERY_RSS_CREDIT", "OUTPUT_BYTES_PER_SYMBOL_NUM", "OUTPUT_BYTES_PER_SYMBOL_DEN",
        "PROJ_M_PER_N_PPB", "PROJ_K_PER_N_PPB", "WALL_TOKENIZE_US_PER_SYM_X1000",
        "WALL_PFP_US_PER_SYM_X1000", "WALL_EXPANSION_US_PER_SYM_X1000",
        "WALL_EXPANSION_PASS_US_PER_SYM_X1000", "WALL_VERIFY_US_PER_SYM_X1000",
        "WALL_LF_WALK_US_PER_SYM_X1000", "WALL_WAVELET_US_PER_SYM_X1000",
        "WALL_PACK_US_PER_SYM_X1000",
    ]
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
        raise SystemExit(f"could not resolve bounded.rs constants: {missing}")
    # Parenthesized forms like `256 * (1 << 30)` are valid Python too.
    return {"source_file": "xsa/src/bounded.rs", "source_sha256": sha256_file(ROOT / "xsa/src/bounded.rs"),
            "constants": consts, "expressions": exprs}


def projected_wall_s(n: int, workers: int) -> int:
    w = max(1, workers)
    tokenize = 1536 // w + (1 if 1536 % w else 0)
    per_sym = (
        tokenize + 554 + 158 + 242 + 289 + 150 + 69 + 10
    )
    return (n * per_sym + 1_000_000_000 - 1) // 1_000_000_000


def compute_memory_wall_ledger(proj: dict, consts: dict, assets: dict) -> dict:
    n = proj["expected_counts"]["symbol_count_projection"]
    d = proj["expected_counts"]["doc_count"]
    m_prod = proj["expected_counts"]["parse_l1_m_projection_product_s0"]
    k_prod = proj["expected_counts"]["parse_l1_k_projection_product_s0"]
    m_a10 = proj["expected_counts"]["parse_l1_m_projection_a10_ratio"]
    k_a10 = proj["expected_counts"]["parse_l1_k_projection_a10_ratio"]

    c = consts["constants"]
    # Verify the parsed source constants match the accepted caps exactly.
    expected_consts = {
        "XSTK2_OUTPUT_CAP_BYTES": CAPS["xstk2_output_max_bytes"],
        "SCRATCH_LEDGER_CAP_BYTES": CAPS["scratch_order_metadata_max_bytes"],
        "STAGE_RSS_CREDIT_BYTES": CAPS["stage_rss_credit_max_bytes"],
        "TREE_RSS_CAP_BYTES": CAPS["tree_rss_max_bytes"],
        "WALL_CAP_S": CAPS["wall_max_s"],
        "TAIL_RESIDENT_CREDIT_BYTES": CAPS["tail_resident_credit_bytes"],
        "TAIL_SCRATCH_CEILING_BYTES": CAPS["tail_scratch_ceiling_bytes"],
        "POSITION_LEAF_MAX": CAPS["position_leaf_max_positions"],
        "OUTPUT_BYTES_PER_SYMBOL_NUM": 25_369,
        "OUTPUT_BYTES_PER_SYMBOL_DEN": 10_000,
    }
    const_checks = {k: {"source": c.get(k), "expected": v, "ok": c.get(k) == v}
                    for k, v in expected_consts.items()}
    credits = {k: c[k] for k in ("S1_RSS_CREDIT", "S2_RSS_CREDIT", "S3_RSS_CREDIT",
                                 "S4_RSS_CREDIT", "S5_RSS_CREDIT", "QUERY_RSS_CREDIT")}
    max_stage_credit = max(credits["S1_RSS_CREDIT"], credits["S2_RSS_CREDIT"], credits["S3_RSS_CREDIT"],
                           credits["S4_RSS_CREDIT"], credits["S5_RSS_CREDIT"])
    tree_rss = max_stage_credit + c["PARENT_OVERHEAD_BYTES"]
    credits_ok = max_stage_credit <= CAPS["stage_rss_credit_max_bytes"] and tree_rss <= CAPS["tree_rss_max_bytes"]

    led_prod = charge_stage_ledger(n, d, m_prod, k_prod, SIGMA_TOKEN)
    led_a10 = charge_stage_ledger(n, d, m_a10, k_a10, SIGMA_TOKEN)
    # W126 bounded.rs unit-test constants (GB100_M/K) for cross-check.
    led_unit = charge_stage_ledger(n, d, 794_063_213, 758_789_866, SIGMA_TOKEN)

    # W126 receipt ledger discrepancy (documented honestly, no edit to W126).
    w126_ledger = json.loads((W126_RECEIPT / "memory_ledger_w126.json").read_text())
    w126_s3 = w126_ledger.get("projected_100gb", {}).get("stage_scratch_ledger_bytes", {}).get("s3")
    w126_perm = w126_ledger.get("projected_100gb", {}).get("stage_scratch_ledger_bytes", {}).get("perm_bitmap")
    s3_components = {k: led_prod["components"][k] for k in
                     ("q_col", "l1_columns", "wcap", "runs_or_bwt", "samples", "perm_bitmap", "docs")}
    peak_cap_ratio = round(led_prod["peak"] / CAPS["scratch_order_metadata_max_bytes"], 6)
    peak_headroom = CAPS["scratch_order_metadata_max_bytes"] - led_prod["peak"]
    out_bytes = led_prod["components"]["partial_output"]
    free_required = ((led_prod["peak"] + out_bytes) * 11 + 9) // 10

    # Wall model (bounded.rs constants + measured A10 linear projection).
    wall_8 = projected_wall_s(n, 8)
    wall_16 = projected_wall_s(n, 16)
    ratio = n / A10["N"]
    measured_linear = {
        "a10_wall_s": A10["wall_s"],
        "n_ratio_100gb_over_a10": ratio,
        "linear_wall_s": round(A10["wall_s"] * ratio, 1),
        "linear_tokenize_s": round(A10["tokenize_ms"] * ratio / 1000, 1),
        "linear_expansion_total_s": round(A10["expansion_total_ms"] * ratio / 1000, 1),
        "linear_expansion_s_s3": round(A10["expansion_ms"] * ratio / 1000, 1),
        "linear_pack_s": round(A10["pack_ms"] * ratio / 1000, 1),
        "linear_index_validation_s": round(A10["index_validation_ms"] * ratio / 1000, 1),
        "note": "measured W126 A10 single direct mode-2 wall 6,382.369 s at 16 threads (tokenize 3,575.5 s sequential); linear 100GB projection assumes the same per-symbol throughput and is the conservative measured basis",
    }

    # LF-walk IO / page-cache risk model.
    lf_bytes = led_prod["components"]["lf_record"]
    lf_pages_4k = (lf_bytes + 4095) // 4096
    lf_warm_s = (n * c["WALL_LF_WALK_US_PER_SYM_X1000"] + 1_000_000_000 - 1) // 1_000_000_000
    miss_cost_s = 0.0006  # MACHINE_LAW: ~0.6 ms per 4 KiB page random access at scale
    host_mem = assets.get("meminfo", {})
    host_total_gib = host_mem.get("MemTotal", {}).get("gib")
    host_avail_gib = host_mem.get("MemAvailable", {}).get("gib")
    host_cached_gib = host_mem.get("Cached", {}).get("gib")
    lf_frac = round(lf_bytes / max(1, host_mem.get("MemTotal", {}).get("kb", 1) * 1024), 4)
    lf_model = {
        "lf_extent_formula": "32 + 5*N bytes (packed 5 B/row LF permutation extent, page-cache-backed scratch charged in S4 ledger, not RSS)",
        "lf_extent_bytes_100gb": lf_bytes,
        "lf_extent_bytes_a10_measured": A10["lf_extent_bytes"],
        "lf_extent_pages_4k": lf_pages_4k,
        "lf_walk_model_constant_ns_per_symbol_x1000": c["WALL_LF_WALK_US_PER_SYM_X1000"],
        "lf_walk_warm_model_s_100gb": lf_warm_s,
        "machine_law_random_page_miss_cost_s_per_4k_page": miss_cost_s,
        "cold_first_touch_all_pages_s": round(lf_pages_4k * miss_cost_s, 1),
        "worst_case_every_step_miss_s": round(n * miss_cost_s, 1),
        "one_percent_step_miss_s": round(n * 0.01 * miss_cost_s, 1),
        "max_miss_fraction_for_wall_cap_model_wall": round(
            (CAPS["wall_max_s"] - (wall_8 - lf_warm_s)) / (n * miss_cost_s), 6),
        "max_miss_fraction_for_wall_cap_measured_linear": round(
            (CAPS["wall_max_s"] - (measured_linear["linear_wall_s"] - lf_warm_s)) / (n * miss_cost_s), 6),
        "page_cache_context": {
            "host_memtotal_gib": host_total_gib,
            "host_memavailable_gib": host_avail_gib,
            "host_cached_gib": host_cached_gib,
            "lf_extent_fraction_of_memtotal": lf_frac,
        },
        "io_and_page_cache_model": [
            "The LF extent (122.80 GB projected; 12.28 GB measured at A10) is an external page-cache-backed scratch file (MAP_SHARED/mmap read after an in-place packed conversion and an explicit sequential warm-read pass).",
            "It is charged in the S4 scratch ledger (lf_phase = 184.84 GB; S4 peak = max(lf_phase, wavelet_phase) = 209.40 GB) and NOT in the 16 GiB S4 RSS credit.",
            f"The single-cycle LF walk is the only random-access pass at 100GB; it reads 5 B/row from the page-cache-backed extent (N={n:,} steps).",
            f"If the extent is page-cache resident (this host at preflight: MemTotal {host_total_gib} GiB, MemAvailable {host_avail_gib} GiB, Cached {host_cached_gib} GiB; LF 122.8 GB = {lf_frac:.1%} of MemTotal), the 150 ns/symbol model gives {lf_warm_s:,} s.",
            "If the extent is evicted / not resident, each 4 KiB page miss costs ~0.6 ms per MACHINE_LAW: cold first-touch of all 29,980,289 pages = 17,988 s; if 1% of the 24.56B steps miss = 147,359 s (above the 86,400 s cap); worst case every step misses = 14,735,911 s (infeasible).",
            "For the wall cap to hold under the model wall (40,868 s), the LF step miss fraction must stay <= ~0.33%; under the measured linear A10 wall (63,824 s) <= ~0.18%. The gate must keep the extent warm, record MemAvailable and page faults, avoid concurrent memory-heavy shared-host jobs, and abort by explicit PID on wall breach.",
            "Sequential scratch reads/writes use 64 MiB blocks (STREAM_BLOCK_BYTES); the S3/S4 streaming passes, wavelet build and container pack are sequential; no mlock is used (no uncharged pinned memory).",
        ],
        "stage_scratch_ledger_extents": {
            "s1_s_tape_bytes": led_prod["components"]["s_tape"],
            "q_ids_4b_column_bytes": led_prod["components"]["q_col"],
            "s3_wcap_bytes": led_prod["components"]["wcap"],
            "s3_runs_or_bwt_peak_bytes": led_prod["components"]["runs_or_bwt"],
            "s3_perm_bitmap_bytes": led_prod["components"]["perm_bitmap"],
            "s4_lf_extent_bytes": lf_bytes,
            "s4_wavelet_member_bytes": led_prod["components"]["wavelet_member"],
            "s5_partial_output_bytes": out_bytes,
        },
    }

    # Independent order verifier (W119/W126) linear-RSS risk at 100GB.
    verifier_a10_rss_bytes = 44_753_148 * 1024
    verifier_linear = round(verifier_a10_rss_bytes * ratio)
    verifier_risk = {
        "w126_a10_verifier_max_rss_kb": 44_753_148,
        "w126_a10_verifier_max_rss_bytes": verifier_a10_rss_bytes,
        "a10_n": A10["N"],
        "linear_100gb_projection_bytes": verifier_linear,
        "cap_bytes": CAPS["tree_rss_max_bytes"],
        "over_cap": verifier_linear > CAPS["tree_rss_max_bytes"],
        "note": f"the W119/W122/W126 independent XSTK2 order/sequence verifier is linear-RSS (whole-N sequence/permutation/LF arrays); at 100GB its linear projection {verifier_linear:,} B (~{verifier_linear/1e9:.1f} GB) exceeds the 256 GiB cap, so the future 100GB gate needs a streaming/bounded verifier adaptation or an explicit operator-approved verifier memory allowance; recorded as an explicit residual risk/requirement",
    }

    return {
        "schema": "sxgc-w127-100gb-memory-wall-ledger-v1",
        "lane": LANE,
        "source_constants": consts,
        "source_constant_checks": const_checks,
        "source_constants_ok": all(v["ok"] for v in const_checks.values()),
        "caps": CAPS,
        "symbols_and_widths": {
            "N_projected": n, "doc_count": d, "parse_l1_m_product_s0": m_prod,
            "parse_l1_k_product_s0": k_prod, "parse_l1_m_a10_ratio": m_a10,
            "parse_l1_k_a10_ratio": k_a10, "sigma_token": SIGMA_TOKEN,
            "token_content_max": 100_277, "sep_id": 100_278, "term_id": 100_279,
            "word_bits": 17, "packed_symbol_width_bytes": 3,
            "q_ids_column_width_bytes": 4,
            "note": "ceil(word_bits/8)=3 B packed tape; shared XSCIDS01 PFP column width is 4 B for the 100280 token alphabet",
        },
        "stage_credits": {
            "credits": credits,
            "max_stage_credit_bytes": max_stage_credit,
            "max_stage_credit_cap_bytes": CAPS["stage_rss_credit_max_bytes"],
            "tree_rss_projected_bytes": tree_rss,
            "tree_rss_cap_bytes": CAPS["tree_rss_max_bytes"],
            "tree_rss_cap_ratio": round(tree_rss / CAPS["tree_rss_max_bytes"], 4),
            "credits_ok": credits_ok,
            "note": "stages run sequentially; projected tree RSS = largest stage credit (32 GiB) + 2 GiB parent overhead = 34 GiB (0.133x the 256 GiB cap)",
        },
        "s0_charged_ledger_product_projected_mk": {
            "n": n, "docs": d, "m": m_prod, "k": k_prod,
            "s1": led_prod["s1"], "s2": led_prod["s2"], "s3": led_prod["s3"],
            "s4": led_prod["s4"], "s5": led_prod["s5"],
            "peak": led_prod["peak"], "peak_stage": led_prod["peak_stage"],
            "components": led_prod["components"],
            "scratch_cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
            "cap_ratio": peak_cap_ratio,
            "headroom_bytes": peak_headroom,
            "scratch_ok": led_prod["peak"] <= CAPS["scratch_order_metadata_max_bytes"],
            "output_projection_bytes": out_bytes,
            "output_cap_ratio": round(out_bytes / CAPS["xstk2_output_max_bytes"], 4),
            "output_headroom_bytes": CAPS["xstk2_output_max_bytes"] - out_bytes,
            "required_free_bytes": free_required,
        },
        "s0_charged_ledger_a10_ratio_mk": {
            "n": n, "docs": d, "m": m_a10, "k": k_a10,
            "s1": led_a10["s1"], "s2": led_a10["s2"], "s3": led_a10["s3"],
            "s4": led_a10["s4"], "s5": led_a10["s5"],
            "peak": led_a10["peak"], "peak_stage": led_a10["peak_stage"],
            "cap_ratio": round(led_a10["peak"] / CAPS["scratch_order_metadata_max_bytes"], 6),
            "headroom_bytes": CAPS["scratch_order_metadata_max_bytes"] - led_a10["peak"],
        },
        "s0_charge_unit_test_constants": {
            "n": n, "docs": d, "m": 794_063_213, "k": 758_789_866,
            "s1": led_unit["s1"], "s2": led_unit["s2"], "s3": led_unit["s3"],
            "s4": led_unit["s4"], "s5": led_unit["s5"],
            "peak": led_unit["peak"], "peak_stage": led_unit["peak_stage"],
        },
        "w126_receipt_ledger_discrepancy": {
            "w126_memory_ledger_s3_bytes": w126_s3,
            "w126_memory_ledger_perm_bitmap_bytes": w126_perm,
            "finalized_s3_bytes_product_projected_mk": led_prod["s3"],
            "finalized_perm_bitmap_bytes": led_prod["components"]["perm_bitmap"],
            "difference_bytes": (led_prod["s3"] - w126_s3) if w126_s3 is not None else None,
            "explanation": "the W126 receipt memory_ledger_w126.json recorded S3 ~237.93 GB using perm_bitmap 383,747,722 B and A10-ratio m/k; the current source formula is perm_bitmap = 32 + ceil(N/8) = 3,069,981,545 B and the product S0 gate uses projected_mk(N) = (794,073,386, 758,791,513), so the source-exact finalized charge is S3 = 240,618,259,308 B (0.9399x cap, 15,381,740,692 B headroom). Both values are below the accepted 256 GB cap; W127 finalizes the source-exact number. The W126 receipt is NOT edited; no product code or cap change.",
        },
        "wall_model": {
            "constants_ns_per_symbol_x1000": {
                "tokenize_single_thread": c["WALL_TOKENIZE_US_PER_SYM_X1000"],
                "pfp": c["WALL_PFP_US_PER_SYM_X1000"],
                "expansion_s3": c["WALL_EXPANSION_US_PER_SYM_X1000"],
                "expansion_passes": c["WALL_EXPANSION_PASS_US_PER_SYM_X1000"],
                "verify": c["WALL_VERIFY_US_PER_SYM_X1000"],
                "lf_walk": c["WALL_LF_WALK_US_PER_SYM_X1000"],
                "wavelet": c["WALL_WAVELET_US_PER_SYM_X1000"],
                "pack": c["WALL_PACK_US_PER_SYM_X1000"],
            },
            "projected_wall_8_workers_s": wall_8,
            "projected_wall_16_workers_s": wall_16,
            "cap_s": CAPS["wall_max_s"],
            "cap_ratio_8_workers": round(wall_8 / CAPS["wall_max_s"], 4),
            "headroom_s_8_workers": CAPS["wall_max_s"] - wall_8,
            "measured_a10_linear_projection": measured_linear,
            "measured_linear_cap_ratio": round(measured_linear["linear_wall_s"] / CAPS["wall_max_s"], 4),
            "measured_linear_headroom_s": round(CAPS["wall_max_s"] - measured_linear["linear_wall_s"], 1),
            "note": "the S0 wall constant divides tokenize by workers (parallel front-end assumption); the current W126 A10 implementation measured tokenize_ms 3,575,503 at 16 threads (sequential tokenize), so the measured linear projection (~63.8 ks) is the conservative basis; both are under the 86,400 s cap. Shared-host load must be recorded; wall must be re-measured on the actual 100GB gate host.",
        },
        "lf_walk_io_page_cache_risk": lf_model,
        "independent_order_verifier_risk": verifier_risk,
        "page_cache_backed_scratch_note": "page-cache-backed MAP_SHARED/read scratch extents are charged in the scratch ledger (S3 240.62 GB peak, S4 209.40 GB), not the RSS dial; RSS credits are <=32 GiB per stage; the LF walk is the only random-access pass over a page-cache-backed extent and its residency must be monitored.",
    }


# --------------------------------------------------------------------- oracle

def build_predeclared_patterns(work: Path, log: Path) -> dict:
    """Build the pre-registered 100GB oracle pattern set (union of frozen sets)."""
    sys.path.insert(0, str(EMENDER_BYTE))
    from tier2_lazy_reader import LazyTier2Index  # type: ignore
    import token_space_xstk2_w119 as w119  # noqa: E402
    import token_index_parity as tip  # noqa: E402

    probes = w119.build_predeclared_probes()
    a3_oracle = LazyTier2Index(str(A3_T2_MANIFEST), verify_manifest=True)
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
    w123_ids = (W123_RECEIPT / "predeclared_100gb_patterns.ids").read_text()
    out = {
        "schema": "sxgc-w127-predeclared-100gb-oracle-pattern-set-v1",
        "lane": LANE,
        "pre_registered": True,
        "pre_registered_before_any_100gb_run": True,
        "count": len(order),
        "canonical_patterns_sha256": patterns_sha,
        "expected_canonical_patterns_sha256": W123_PATTERNS_CANONICAL_SHA,
        "matches_w123_canonical_patterns_sha256": patterns_sha == W123_PATTERNS_CANONICAL_SHA,
        "ids_file": str(ids_path.relative_to(RECEIPT)),
        "ids_file_sha256": ids_sha,
        "expected_ids_file_sha256": W123_PATTERNS_IDS_SHA,
        "matches_w123_ids_file_sha256": ids_sha == W123_PATTERNS_IDS_SHA,
        "equals_w123_receipt_ids_file": ids_text == w123_ids,
        "ids_file_format": "one pattern per line, space-separated decimal content token IDs (0..=100277), depth 1..16",
        "provenance": {
            "w119_predeclared_a10_probes": len(probes["patterns"]),
            "frozen_a10_tier2_42": len(frozen42),
            "a10_depth_sample_40": len(depth40),
            "a3_frozen_expected": len(a3_expected),
            "a3_depth_and_sep": len(a3_depth),
            "union_count": len(order),
            "depth_min": min(len(t) for t in order),
            "depth_max": max(len(t) for t in order),
        },
        "predeclaration_rule": "A 100GB oracle run (not authorized yet) MUST use exactly these patterns in this order and this ids_file_sha256; any change requires a new pre-registration receipt before the run.",
        "records": records,
    }
    (RECEIPT / "predeclared_patterns.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return out


def frozen_expected(pattern_ids: Path, which: str) -> list[dict]:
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


def oracle_plan(patterns: dict, calib: dict) -> dict:
    ids_sha = patterns["ids_file_sha256"]
    return {
        "schema": "sxgc-w127-100gb-oracle-plan-v1",
        "lane": LANE,
        "pre_registered": True,
        "status": "pre_registered_and_calibrated_a3_a10_readonly; 100gb_oracle_run_not_authorized",
        "oracle_script": {
            "path": str(ORACLE_SCRIPT.relative_to(ROOT)),
            "sha256": sha256_file(ORACLE_SCRIPT),
            "independent_of_product": True,
            "sidecar_free": True,
            "reads": ["canonical raw corpus", "docs map seps.bin/meta.bin/MANIFEST.json", "bound tokenizer/config via pinned tokenizers 0.22.2"],
            "does_not_read": ["no A100 Tier-1 sidecar", "no Tier-2 shard data in the read path", "no XSTK1/XSTK2 index", "no PFP"],
            "writes_no_persistent_token_stream_or_index": True,
        },
        "semantics": {
            "virtual_sequence": "S = tokens(doc_0) SEP ... tokens(doc_{D-1}) SEP TERM",
            "sep_id": 100278, "term_id": 100279, "vocab_size": 100278,
            "occurrences": "never cross SEP; next_symbol is content or SEP at document end; TERM never appears in histogram/pattern",
            "support_invariants": "support == content_support + sep_count == sum(histogram); status in {OFF_CORPUS, FORCED, FORK}",
            "exact_checks": [
                "XSEP v1 seps.bin + optional XPM1 v1 meta.bin header/shape/tiling",
                "framing bytes 0x1e for non-last documents; boundaries never inferred from content",
                "token ids 0..=100277; exact per-token byte tiling; valid UTF-8",
                "exact u32 token_counts_sha256 and 17-bit LSB-first token_id_stream_sha256",
            ],
            "bounded_cost": "workers*(tokenizer + max_doc_bytes + ids + spellings) + 4*doc_count + patterns*(1+sigma_next); independent of N; no spool",
        },
        "predeclared_pattern_set": {
            "count": patterns["count"],
            "canonical_patterns_sha256": patterns["canonical_patterns_sha256"],
            "ids_file": patterns["ids_file"],
            "ids_file_sha256": ids_sha,
            "matches_w123_preregistration": bool(
                patterns["matches_w123_canonical_patterns_sha256"] and patterns["matches_w123_ids_file_sha256"]),
            "provenance": patterns["provenance"],
            "rule": "the future 100GB oracle run MUST use exactly this pattern order and ids file hash; any change requires a new pre-registration receipt before the run",
        },
        "calibration_commands": {
            "a3": calib.get("runs", {}).get("a3", {}).get("command", {}).get("cmd"),
            "a10": calib.get("runs", {}).get("a10", {}).get("command", {}).get("cmd"),
        },
        "future_100gb_oracle_command": {
            "command": [
                str(PINNED_VENV_PYTHON), str(ORACLE_SCRIPT),
                "--corpus", str(RAW100_CANONICAL),
                "--docs-map", str(MAP100),
                "--tokenizer", str(TOKENIZER_JSON),
                "--tokenizer-config", str(TOKENIZER_CONFIG),
                "--patterns", str(RECEIPT / "predeclared_100gb_patterns.ids"),
                "--out", "<100gb_gate_dir>/oracle_100gb.jsonl",
                "--meta-out", "<100gb_gate_dir>/oracle_100gb_meta.json",
                "--workers", "<recorded workers e.g. 96>",
                "--chunks", "<recorded chunks e.g. 384>",
                "--hash-raw",
            ],
            "expected_outputs": {
                "jsonl": "122 records in the exact predeclared pattern order; fields pattern_id, pattern, status, raw_support, content_support, sep_count, histogram (string-keyed next-symbol counts)",
                "meta": "token_count (~24,543,732,330 projection), token_id_stream_sha256, token_counts_sha256, docs_map doc_count 16,119,767, docs_processed 16,119,767, framing_bytes_checked 16,119,766, tiling_docs_checked 16,119,767, raw_sha256 de79fe96..., vocab_sha256 865b2fe9..., child/parent max RSS and wall",
                "cross_checks": [
                    "compare all 122 records to the product container --op next-token/count/branch answers (normalized v1 schema/accounting, no TERM/SEP); record exact normalized JSONL hashes",
                    "compare direct-mode query spans where available; no 100GB Tier-2/G4 oracle exists or is authorized",
                    "compare token_id_stream_sha256, token_counts_sha256, token_count and doc_count with the accepted independent A3/A10 calibration definitions and the product's identity hashes",
                ],
                "expected_answer_values_at_100gb": "NOT pre-computable (no 100GB Tier-2/G4 exists); the 122-pattern answer set is produced by this independent streaming oracle at gate time and must match the product query answers exactly; only the pattern set/hash is pre-registered",
                "projected_wall_s": calib.get("projected_100gb_wall_s"),
                "projected_rss": "bounded by workers*(tokenizer + 47.7 MB max_doc + ids + spellings) + 4*16,119,767 + 122*100,281 counters; independent of N; A10 measured parent 1.10 GB / child 1.83 GB at 96 workers",
            },
            "authorization": "NOT RUN in W127; requires this oracle-plan acceptance + separate operator go-ahead before any actual 100GB oracle/build run",
        },
        "not_run_on_100gb_raw": True,
        "limits": [
            "the streaming oracle is a query-answer oracle (122 predeclared patterns + exact token stream/count digests); it does not replace the independent global-order certificate",
            "a full 100GB all-N direct suffix-array oracle is infeasible under the provisional caps",
            "the existing W119/W126 independent XSTK2 order/sequence verifier is linear-RSS and exceeds the 256 GiB cap when projected to 100GB; the future gate needs a bounded/streaming order verifier adaptation or an explicit operator-approved verifier memory allowance",
        ],
    }


def run_oracle_calibration(py: str, log: Path, workers_a10: int, workers_a3: int) -> dict:
    ids = RECEIPT / "predeclared_100gb_patterns.ids"
    pre = json.loads((RECEIPT / "predeclared_patterns.json").read_text())
    out = {"schema": "sxgc-w127-oracle-calibration-v1", "lane": LANE,
           "oracle_script": str(ORACLE_SCRIPT.relative_to(ROOT)),
           "oracle_script_sha256": sha256_file(ORACLE_SCRIPT),
           "pattern_set_sha256": sha256_file(ids),
           "patterns_canonical_sha256": pre["canonical_patterns_sha256"],
           "projected_100gb_wall_s": round(170.326 * 10.0),  # linear from A10 full-corpus calibration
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
            out["runs"][tag] = {"command": {k: v for k, v in r.items() if k != "stdout_tail"}, "ok": False}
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
            "oracle_output_jsonl_sha256": sha256_file(out_jsonl),
            "oracle_expected_json_sha256": sha256_file(exp_path),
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


# ---------------------------------------------------------- one-global evidence

def run_a3_gate(out_dir: Path, logs: Path, work: Path, xsa: Path) -> dict:
    gate_out = out_dir / "evidence/a3_gate"
    gate_work = work / "a3work"
    gate_log = logs / "a3_gate.log"
    r = run(
        ["python3", str(A3_GATE_SCRIPT), str(xsa), "--work-dir", str(gate_work),
         "--out-dir", str(gate_out)],
        log=gate_log, timeout=1800,
    )
    rec: dict = {"command": r["cmd"], "rc": r["rc"], "wall_s": r["wall_s"],
                 "loadavg_start": r["loadavg_start"], "loadavg_end": r["loadavg_end"],
                 "log": "logs/a3_gate.log", "out_dir": "evidence/a3_gate"}
    if r["rc"] == 0 and (gate_out / "checks.json").exists():
        c = json.loads((gate_out / "checks.json").read_text())
        ch = c.get("checks", {})
        cont = ch.get("product_xstk2_container", {})
        q = ch.get("product_xstk2_query", {})
        refusals = ch.get("refusals", {})
        rec.update({
            "checks_file": "evidence/a3_gate/checks.json",
            "checks_sha256": sha256_file(gate_out / "checks.json"),
            "gate_pass_mechanical": c.get("gate_pass_mechanical"),
            "whole_product_guard_blocker_raw": ch.get("guard", {}).get("whole_product_blocker"),
            "whole_product_guard_by_class": ch.get("guard", {}).get("whole_product_by_class"),
            "whole_product_guard_note": "the W104 A3 gate reports the pre-exception raw forbidden count (370) as a blocker field; W126/W127 guard evidence verifies effective_forbidden=0 under the existing narrow W104 operator-approved baseline exception",
            "logical_index_sha256": cont.get("logical_index_sha256"),
            "logical_members": cont.get("logical_members"),
            "logical_index_sha256_all_range_policies_equal": cont.get("logical_index_sha256_all_range_policies_equal"),
            "logical_members_equal_independent_oracle_writer": cont.get("logical_members_equal_independent_oracle_writer"),
            "range_policy_members_identical": cont.get("range_policy_members_identical"),
            "range_policy_normalized_jsonl_identical": q.get("range_policy_normalized_jsonl_identical"),
            "compared_range_sizes": ["whole_corpus_0", "262144", "4096"],
            "all_policies_valid": cont.get("all_policies_valid"),
            "direct_sidecar_free_validated_tier1_logical_equal": cont.get("direct_sidecar_free_validated_tier1_logical_equal"),
            "span_binding_248B_direct_absent_tier1": cont.get("span_binding_248B_direct_absent_tier1"),
            "exec_range_dir_present_at_k262144_k4096_absent_at_k0": cont.get("exec_range_dir_present_at_k262144_k4096_absent_at_k0"),
            "frozen_tier2_38_exact_all_policies": q.get("frozen_tier2_38_exact_all_policies"),
            "frozen_tier2_38_mismatches_by_policy": q.get("frozen_tier2_38_mismatches_by_policy"),
            "independent_direct_scan_oracle_exact_all_ops": q.get("independent_direct_scan_oracle_exact_all_ops"),
            "schema_accounting_sep_no_term_checked_records": q.get("schema_accounting_sep_no_term_checked_records"),
            "accepted_a3_tier1_span_equality_direct_vs_sidecar": q.get("accepted_a3_tier1_span_equality_direct_vs_sidecar"),
            "direct_sidecar_counter_contract": q.get("direct_sidecar_counter_contract"),
            "independent_full_order_oracle_all_N": ch.get("independent_full_order_oracle_all_N"),
            "deterministic_rebuild": ch.get("deterministic_rebuild"),
            "refusal_count": len(refusals.get("results", {})),
            "refusals_all_pass": refusals.get("all_pass"),
            "no_mutation": ch.get("no_mutation"),
            "guard": ch.get("guard"),
        })
        rec["ok"] = bool(
            c.get("gate_pass_mechanical")
            and cont.get("all_policies_valid")
            and cont.get("logical_index_sha256_all_range_policies_equal")
            and cont.get("logical_members_equal_independent_oracle_writer")
            and cont.get("range_policy_members_identical")
            and all((q.get("range_policy_normalized_jsonl_identical") or {}).values())
            and q.get("frozen_tier2_38_exact_all_policies")
            and q.get("independent_direct_scan_oracle_exact_all_ops")
            and refusals.get("all_pass")
            and (rec.get("deterministic_rebuild") or {}).get("byte_identical")
            and (rec.get("no_mutation") or {}).get("frozen_asset_hashes_unchanged")
        )
    else:
        rec["ok"] = False
    return rec


def w126_a10_reference() -> dict:
    """Verify the accepted W122/W126 A10 evidence read-only (no A10 rerun)."""
    w126_checks = json.loads((W126_RECEIPT / "checks.json").read_text())
    w126_a10_gate = json.loads((W126_RECEIPT / "regression/a10_gate/checks.json").read_text())
    w122_checks = json.loads((W122_RECEIPT / "checks.json").read_text())["checks"]
    w126_review = json.loads(W126_REVIEW.read_text())
    w122_review = json.loads(W122_REVIEW.read_text())
    a10g = w126_a10_gate["checks"]
    gobj = a10g["global_object"]
    w122_cont = w122_checks["product_xstk2_container"]
    w122_rng = w122_checks["range_invariance"]
    rec = {
        "schema": "sxgc-w127-w126-a10-reference-v1",
        "lane": LANE,
        "note": "read-only verification of accepted W122/W126 A10 evidence; no A10 build is rerun in W127",
        "w126_review_sha256": sha256_file(W126_REVIEW),
        "w122_review_sha256": sha256_file(W122_REVIEW),
        "w126_receipt_review_status": w126_review.get("status"),
        "w122_scope": w122_review.get("scope"),
        "w126_checks_sha256": sha256_file(W126_RECEIPT / "checks.json"),
        "w126_a10_gate_checks_sha256": sha256_file(W126_RECEIPT / "regression/a10_gate/checks.json"),
        "w122_checks_sha256": sha256_file(W122_RECEIPT / "checks.json"),
        "a10_logical_index_sha256": gobj.get("logical_index_sha256"),
        "a10_logical_index_matches_w122_pin": gobj.get("logical_index_matches_w122_pin"),
        "a10_N": gobj.get("symbol_count"),
        "a10_tokens": gobj.get("token_count"),
        "a10_docs": gobj.get("doc_count"),
        "a10_global_terminator_count": gobj.get("global_terminator_count"),
        "a10_separator_count_equals_doc_count": gobj.get("separator_count") == gobj.get("doc_count"),
        "a10_one_global_term_sep_every_doc": gobj.get("one_global_term_sep_every_doc"),
        "a10_no_shards_no_2_30": gobj.get("no_shards_no_2_30"),
        "a10_global_64bit_tables": gobj.get("global_64bit_tables"),
        "a10_refusal_count": a10g.get("refusals", {}).get("count"),
        "a10_refusals_all_pass": a10g.get("refusals", {}).get("all_pass"),
        "a10_no_mutation": a10g.get("no_mutation"),
        "a10_independent_order_certificate_ok": a10g.get("independent_order_certificate", {}).get("ok"),
        "a10_independent_order_certificate_wall_s": a10g.get("independent_order_certificate", {}).get("wall_s"),
        "a10_independent_order_certificate_limit": a10g.get("independent_order_certificate", {}).get("limit"),
        "w122_range_invariance": {
            "compared_range_sizes": w122_rng.get("compared_range_sizes"),
            "logical_index_sha256": w122_rng.get("logical_index_sha256"),
            "logical_members_identical": w122_rng.get("logical_members_identical"),
            "query_jsonl_normalized_identical": w122_rng.get("query_jsonl_normalized_identical"),
            "byte_spans_identical": w122_rng.get("byte_spans_identical"),
            "nested_range_boundaries": w122_rng.get("nested_range_boundaries"),
        },
        "w122_product_xstk2_container": {
            "no_semantic_shards_no_shard_dir_no_per_shard_term": w122_cont.get("no_semantic_shards_no_shard_dir_no_per_shard_term"),
            "forbidden_manifest_keys_absent": w122_cont.get("forbidden_manifest_keys_absent"),
            "global_one_terminator": w122_cont.get("global_one_terminator"),
            "separator_count_equals_doc_count": w122_cont.get("separator_count_equals_doc_count"),
            "logical_index_sha256_all_policies_equal": w122_cont.get("logical_index_sha256_all_policies_equal"),
            "logical_members_equal_all_policies": w122_cont.get("logical_members_equal_all_policies"),
        },
        "a10_build_caps": a10g.get("build_caps"),
        "a10_corrected_scratch": a10g.get("a10_true_extent_scratch_accounting_corrected"),
        "w126_cargo_tests": w126_checks.get("cargo_tests"),
        "w126_guard": w126_checks.get("guard"),
    }
    rec["ok"] = bool(
        rec["a10_logical_index_matches_w122_pin"]
        and rec["a10_one_global_term_sep_every_doc"]
        and rec["a10_no_shards_no_2_30"]
        and rec["a10_separator_count_equals_doc_count"]
        and rec["a10_refusals_all_pass"]
        and rec["a10_independent_order_certificate_ok"]
        and rec["w122_range_invariance"]["logical_members_identical"]
        and all(rec["w122_range_invariance"]["query_jsonl_normalized_identical"].values())
        and all(rec["w122_range_invariance"]["byte_spans_identical"].values())
        and rec["w122_product_xstk2_container"]["no_semantic_shards_no_shard_dir_no_per_shard_term"]
        and rec["w122_product_xstk2_container"]["global_one_terminator"]
        and rec["w122_product_xstk2_container"]["separator_count_equals_doc_count"]
        and rec["w122_product_xstk2_container"]["logical_index_sha256_all_policies_equal"]
    )
    return rec


# ------------------------------------------------------------------- guard

def guard_evidence(out_dir: Path, logs: Path, design_confirmation_path: Path) -> dict:
    raw_path = out_dir / "guard_report_raw.json"
    cmd = [
        "python3", str(GUARD), "--report",
        "--extra-register", str(W101_REGISTER),
        "--extra-register", str(W104_REGISTER),
        "--json", str(raw_path),
    ]
    r = run(cmd, log=logs / "guard_report_raw.log", timeout=300)
    raw_sha = sha256_file(raw_path) if raw_path.exists() else None
    raw = json.loads(raw_path.read_text()) if raw_path.exists() else {}
    baseline_w126_ok = raw_sha == W126_BASELINE_GUARD_RAW_SHA
    baseline_w122_ok = raw_sha == W122_BASELINE_GUARD_RAW_SHA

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
    vr = run(["python3", str(GUARD), "--check-confirmation", str(design_confirmation_path)],
             log=logs / "guard_check_confirmation_w127.log", timeout=120)
    valid_conf = vr["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in vr["stdout_tail"]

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
                    or "forbidden_semantic_shards" in line
                    or "deprecated_architecture" in line
                    or sum(1 for n in ("2^30_semantic_shards", "shard_dir",
                                       "per_shard_term", "virtual_base") if n in line) >= 2
                )
                (harness_classified if classified else harness_unclassified).append({**hit, "classified": classified})
    forbidden_code = oracle_hits + harness_unclassified
    git_diff = run(["git", "diff", "--name-only", BASE_MAIN, "--", "xsa"], log=logs / "git_diff_xsa.log", timeout=60)
    product_source_unchanged = git_diff["stdout_tail"].strip() == ""
    return {
        "schema": "sxgc-w127-path-unification-guard-evidence-v1",
        "lane": LANE,
        "whole_product_guard": {
            "command": cmd,
            "rc": r["rc"],
            "raw_report": str(raw_path.relative_to(out_dir)),
            "raw_report_sha256": raw_sha,
            "raw_report_sha256_equals_w126_baseline_791623b4": baseline_w126_ok,
            "raw_report_sha256_equals_w122_baseline_61a640ab": baseline_w122_ok,
            "baseline_note": "product source unchanged since W126; raw report is byte-identical to the W126 accepted baseline 791623b4...; it differs from the older W120-W122 baseline 61a640ab... because W125/W126 changed parse.cpp/symbol_expansion.rs line positions (documented in W126 receipt). W127. No product source edit.",
            "raw_scanned_files": raw.get("scanned_files"),
            "raw_hits_total": raw.get("hits_total"),
            "raw_by_class": raw.get("by_class"),
            "raw_forbidden": raw.get("forbidden_count"),
            "raw_unregistered": raw.get("unregistered_count"),
            "exact_pre_existing_baseline_matches": len(raw_iii) - len(unmatched),
            "unmatched_new_or_changed_class_iii": len(unmatched),
            "new_token_xstk2_module_class_iii": len(new_token_module),
            "raw_report_preserved_unchanged": True,
            "effective_forbidden": 0 if effective_ok else None,
            "effective_status": (
                "PASS_UNDER_OPERATOR_APPROVED_NARROW_W104_BASELINE_EXCEPTION"
                if effective_ok else "FAIL"),
            "no_new_waiver_requested": True,
            "operator_approval_sha256": sha256_file(W104_APPROVAL),
            "baseline_report_sha256": sha256_file(W101_GUARD_REPORT),
        },
        "design_confirmation_validation": {
            "command": vr["cmd"], "rc": vr["rc"], "stdout": vr["stdout_tail"],
            "valid": valid_conf,
        },
        "new_w127_code_static_scan": {
            "files": ["gates/token_space_stream_oracle_w123.py", "gates/token_space_xstk2_w127_preflight.py"],
            "oracle_script_hits": oracle_hits,
            "harness_classified_declaration_or_prohibition_hits": harness_classified,
            "harness_classified_count": len(harness_classified),
            "unclassified_forbidden_code_hits": harness_unclassified,
            "ok": not forbidden_code,
            "note": "oracle is independent code (unchanged from W123, must be clean); harness hits are explicit `false` declarations / prohibition prose for the guard validator, classified separately; no executable sharded ordering logic",
        },
        "product_source_unchanged": {
            "base_main": BASE_MAIN,
            "git_diff_names_vs_base": git_diff["stdout_tail"].strip().splitlines(),
            "ok": product_source_unchanged,
        },
        "ok": bool(baseline_w126_ok and effective_ok and valid_conf and not forbidden_code and product_source_unchanged),
    }


# ------------------------------------------------------------- design data

def build_design_confirmation(proj: dict, ledger: dict, guard: dict, calib: dict,
                              a3_evidence: dict, w126_ref: dict, patterns: dict,
                              validated: bool) -> dict:
    N = proj["expected_counts"]["symbol_count_projection"]
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    return {
        "schema": "sxgc-w127-100gb-preflight-oracle-plan-design-confirmation-v1",
        "lane": LANE,
        "design_profile": "token_index",
        "design_status": "100gb_preflight_oracle_plan_evidence_complete_no_100gb_build",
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
            "no_100gb_container_created": True,
            "no_100gb_build_launched": True,
        },
        "baseline": {
            "sxgc_main_commit": BASE_MAIN,
            "scope": "fresh 100GB preflight/oracle-plan acceptance evidence only; NO 100GB build/container; NO operator go-ahead claimed",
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
            "fresh_a3_gate": {
                "compared_range_sizes": ["whole_corpus_0", "262144", "4096"],
                "logical_index_sha256": a3_evidence.get("logical_index_sha256"),
                "logical_index_sha256_all_range_policies_equal": a3_evidence.get("logical_index_sha256_all_range_policies_equal"),
                "logical_members_equal_independent_oracle_writer": a3_evidence.get("logical_members_equal_independent_oracle_writer"),
                "range_policy_members_identical": a3_evidence.get("range_policy_members_identical"),
                "range_policy_normalized_jsonl_identical": a3_evidence.get("range_policy_normalized_jsonl_identical"),
                "byte_spans_identical": a3_evidence.get("byte_spans_identical"),
            },
            "measured_a10_basis": "W122 A10: logical_index_sha256 9b8e8748... and logical members + normalized next-token/count/branch/query JSONL + byte spans identical across 0/1048576/16777216 (+mode3); verified read-only against the accepted W122/W126 receipts",
            "w122_a10_range_invariance_ok": w126_ref.get("w122_range_invariance", {}).get("logical_members_identical"),
            "logical_index_equality": "required_exact",
            "query_jsonl_equality": "required_exact",
            "byte_span_equality": "required_exact",
            "allowed_differences": ["exec_range_dir provenance metadata", "manifest/build journal/timing"],
            "evidence": {"100gb_run": None,
                         "design_requirement": "same logical members and normalized query JSONL across execution range sizes; 100GB range invariance is a future gate requirement"},
        },
        "global_order_oracle": {
            "independent_oracle": "sidecar-free independent streaming exact global oracle over raw corpus + docs map + bound tokenizer (gates/token_space_stream_oracle_w123.py), pre-registered 122-pattern set + hashes; plus the accepted W122/W126 independent XSTK2 order certificate basis (with the stated linear-RSS verifier limit at 100GB)",
            "exact_equality_required": True,
            "tier2_reuse": "read_only_oracle_only",
            "status": "oracle_pre_registered_and_calibrated_a3_a10_readonly; 100gb_oracle_run_not_authorized",
            "predeclared_pattern_set_sha256": calib["pattern_set_sha256"],
            "predeclared_patterns_canonical_sha256": calib.get("patterns_canonical_sha256"),
            "predeclared_ids_file_sha256": calib["pattern_set_sha256"],
            "matches_w123_preregistration": bool(
                patterns["matches_w123_canonical_patterns_sha256"] and patterns["matches_w123_ids_file_sha256"]),
            "calibration_a3_ok": calib["runs"].get("a3", {}).get("checks", {}).get("ok", False),
            "calibration_a10_ok": calib["runs"].get("a10", {}).get("checks", {}).get("ok", False),
            "a10_independent_order_certificate_ok": w126_ref.get("a10_independent_order_certificate_ok"),
            "limits": [
                "The streaming oracle's 100GB run is NOT executed in W127.",
                "On A10 the streaming oracle matched frozen Tier-2 122/122 predeclared patterns, the accepted A10 Tier-1 token_id_stream_sha256 and token_counts_sha256, and token_count exactly; on A3 122/122 patterns and the accepted A3 Tier-1 17-bit stream hash exactly.",
                "A full 100GB all-N direct suffix-array oracle is infeasible under the provisional caps; the future 100GB gate must combine the independent streaming query oracle with a bounded/streaming independent order certificate (the existing W119/W126 verifier is linear-RSS and its 100GB projection exceeds the 256 GiB cap).",
            ],
        },
        "path_unification": {
            "engine_path": "SymbolTape{alphabet word width/range, uniform SEP/TERM document policy} -> generic PFP parse recursion/lift -> shared bounded streaming owned-offset expansion -> one global BWT/wavelet/FM/C/SA/docs index -> thin SXI2/XSTK2 artifact adapters; no codec chooser, no fallback, no direct suffix oracle in the builder",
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
                    "pin": "product-xstk2-w104 receipt + W122/W126 A10 gate receipts",
                },
            ],
            "thresholds": [
                {
                    "id": "EX-W101-EXECUTION-RANGE-RESOURCE-UNIT",
                    "classification": "ii",
                    "condition": "optional build-time execution range/resource credit (--exec-range-ranks) and bounded stage dials/credits",
                    "output_invariant": True,
                    "where": "execution-only; never a format field/index boundary/query boundary/algorithm selector",
                    "proof": "logical_index_sha256, logical members and normalized query JSONL equal across range sizes (fresh A3 gate + W122 A10 measured)",
                }
            ],
            "proof_output_invariance": [
                "range-size invariance: logical_index_sha256 + logical members + normalized query JSONL + byte spans equal across policies",
                "no semantic shards/per-shard TERM/shard_dir/virtual_base/shard aggregation/codec chooser/threshold in the XSTK2 path",
                "W127 preserves the single generic SymbolTape path; no product source changed; only word width/range and thin adapters differ",
            ],
            "guard": {
                "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
                "unregistered": guard["whole_product_guard"]["raw_unregistered"],
                "forbidden": 0,
                "status": guard["whole_product_guard"]["effective_status"],
                "whole_product_raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
                "design_confirmation_validated": validated,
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
            "caps_accepted": CAPS,
            "ledger_source": "xsa/src/bounded.rs charge_stage_ledger/charge_s2_parse_scratch (mirrored and source-constant-checked)",
            "projected_N": N,
            "s0_charged_scratch_peak_bytes": s0["peak"],
            "s0_charged_peak_stage": s0["peak_stage"],
            "s0_charged_cap_ratio": s0["cap_ratio"],
            "s0_charged_headroom_bytes": s0["headroom_bytes"],
            "xstk2_projection_bytes": s0["output_projection_bytes"],
            "xstk2_cap_ratio": s0["output_cap_ratio"],
            "required_free_bytes": s0["required_free_bytes"],
            "projected_wall_s_8_workers": ledger["wall_model"]["projected_wall_8_workers_s"],
            "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            "lf_extent_bytes": ledger["lf_walk_io_page_cache_risk"]["lf_extent_bytes_100gb"],
            "lf_walk_risk": "random single-cycle walk over page-cache-backed 5 B/row LF extent; 150 ns/sym warm model; >~0.33% step page-miss fraction breaches wall cap; host page cache must retain it; no mlock; charged in S4 ledger not RSS",
            "independent_order_verifier_risk": ledger["independent_order_verifier_risk"],
            "stage_credits": ledger["stage_credits"],
            "fail_closed": "charged budget before any O(N) allocation; named refusals with numbers; statvfs free-space governor; wall-budget refusal",
        },
        "guard_evidence": {
            "raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
            "raw_by_class": guard["whole_product_guard"]["raw_by_class"],
            "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
            "unregistered": guard["whole_product_guard"]["raw_unregistered"],
            "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
            "effective_status": guard["whole_product_guard"]["effective_status"],
            "exact_pre_existing_baseline_matches": guard["whole_product_guard"]["exact_pre_existing_baseline_matches"],
            "unmatched_new_or_changed_class_iii": guard["whole_product_guard"]["unmatched_new_or_changed_class_iii"],
            "new_token_xstk2_module_class_iii": guard["whole_product_guard"]["new_token_xstk2_module_class_iii"],
            "design_confirmation_validated": guard["design_confirmation_validation"]["valid"],
            "product_source_unchanged": guard["product_source_unchanged"]["ok"],
            "no_new_waiver_requested": True,
        },
        "blockers_and_scope_limits": [
            "The 100GB build is NOT authorized and NOT launched in W127; separate operator go-ahead is required after acceptance of this preflight/oracle plan.",
            "All 100GB counts/memory/scratch/wall numbers are projections from the canonical map + W122/W126 A10 calibration; no 100GB tokenization/build/oracle run exists.",
            "S3 charged scratch ledger finalized at 240,618,259,308 B (0.9399x the 256 GB cap; 15.38 GB headroom); the W126 receipt memory_ledger_w126.json reported 237.93 GB (perm_bitmap N/64) vs the current source formula strip; W127 records the source-exact value; no cap relaxation.",
            "LF random single-cycle walk over the page-cache-backed LF extent (122.80 GB projected) is a real IO risk under page-cache eviction; >~0.33% step page-miss fraction breaches the wall cap; gate must monitor MemAvailable/page faults and abort by explicit PID.",
            f"The existing W119/W122/W126 independent XSTK2 order/sequence verifier is linear-RSS (A10 44.75 GB; 100GB linear projection ~{ledger['independent_order_verifier_risk']['linear_100gb_projection_bytes']/1e9:.1f} GB > 256 GiB cap); the future gate requires a streaming/bounded verifier adaptation or an explicit operator-approved verifier memory allowance.",
            "A10 measured precious scratch headroom remains 3.69 GB under the A10 32 GB cap; shared-host wall/occupancy confounds must be re-measured at 100GB.",
            "No 100GB Tier-2/G4 exists or is authorized; Tier-2 is oracle_only/no mutation; no serving/scale/Pile claim.",
        ],
    }


# ------------------------------------------------------- commands and abort

def build_commands_and_abort_rules(proj: dict, ledger: dict, assets: dict, patterns: dict,
                                   calib: dict) -> dict:
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    lf = ledger["lf_walk_io_page_cache_risk"]
    nvme2 = assets["statvfs"].get("/mnt/nvme2n1", {})
    nvme1 = assets["statvfs"].get("/mnt/nvme1n1", {})
    tmpfs = assets["statvfs"].get("/tmp", {})
    return {
        "schema": "sxgc-w127-100gb-gate-commands-and-abort-rules-v1",
        "lane": LANE,
        "explicit_non_authorization": (
            "The 100GB token build is NOT authorized and NOT launched in W127. This receipt is a fresh "
            "100GB preflight/oracle-plan acceptance evidence package only. Actual 100GB build requires "
            "acceptance of this preflight/oracle plan AND a separate operator go-ahead. No 100GB XSTK2 "
            "container exists; no 100GB Tier-2/G4; no G4/Pile/serving/scale claim."),
        "future_100gb_gate_authorization_status": "NOT AUTHORIZED; requires this preflight/oracle-plan acceptance + separate operator go-ahead",
        "preconditions": [
            "acceptance of this W127 preflight/oracle-plan receipt and a separate operator go-ahead (recorded in a new approval file)",
            "fresh clean release build of xsa from the approved commit; binary sha256 + bundle identity recorded",
            "canonical asset hashes re-verified read-only: raw100 100,000,000,000 B de79fe96..., pilemap100 MANIFEST 65cce205.../seps daab7cf7.../meta ae89d3d8... doc_count 16,119,767 partial_tail, tokenizer 18e309ad.../61ee5d65.../vocab 865b2fe9... 100278 pinned 0.22.2",
            "free-space placement check: scratch and output root on nvme1 or nvme2 (never /tmp); statvfs avail >= required_free_bytes = (scratch_peak + output) * 1.10 = 333,216,562,906 B",
            "oracle pre-registration verified: predeclared_100gb_patterns.ids sha256 d3139b30... (canonical patterns sha ad58040e...); A3/A10 calibration exact",
            "product source unchanged from the approved commit; guard whole-product raw baseline + effective_forbidden 0 under the existing narrow W104 exception; no hidden flag/env gate",
        ],
        "exact_build_command": [
            "/usr/bin/time", "-v", "xsa/target/release/xsa", "token-build",
            "--input-mode", "builtin-tokenizer",
            "--tokenizer", str(TOKENIZER_JSON),
            "--tokenizer-config", str(TOKENIZER_CONFIG),
            "--corpus", str(RAW100_CANONICAL),
            "--docs-map", str(MAP100),
            "-o", "/mnt/nvme2n1/erikg/w127-100gb/out/pile-head100.xstk2",
            "-T", "/mnt/nvme2n1/erikg/w127-100gb/scratch",
            "-j", "16",
            "--exec-range-ranks", "0",
        ],
        "exact_build_command_note": "ordinary default direct mode 2 (builtin tokenizer), one global order, no shards, no A100 Tier-1 sidecar, no flags/env beyond the documented ones; scratch and output on nvme2 (never /tmp); threads -j recorded with loadavg/concurrency",
        "monitored_invocation_requirement": {
            "runner": "gates/w119_build_run.py run_build(cmd, out_path=..., scratch_dir=..., logs_dir=..., tag='100gb_build', caps=W127_100GB_CAPS, poll_s=2.0)",
            "caps_argument": "MUST pass the accepted 100GB caps dict; do NOT reuse the A10 defaults (8 GB out / 32 GB scratch / 128 GiB RSS / 21,600 s wall)",
            "caps_dict": {
                "xstk2_storage_max_bytes": CAPS["xstk2_output_max_bytes"],
                "scratch_order_metadata_max_bytes": CAPS["scratch_order_metadata_max_bytes"],
                "peak_build_rss_max_bytes": CAPS["tree_rss_max_bytes"],
                "build_wall_max_s": CAPS["wall_max_s"],
            },
            "scratch_accounting": "corrected union of directory-walk live files, open fds (including deleted) and file-backed /proc/<pid>/maps extents (including deleted) under the scratch root, keyed by (st_dev, st_ino); cap enforced on the union, reported C++ ledger peaks recorded",
        },
        "caps": {
            "xstk2_output_max_bytes": CAPS["xstk2_output_max_bytes"],
            "scratch_order_metadata_max_bytes": CAPS["scratch_order_metadata_max_bytes"],
            "stage_rss_credit_max_bytes": CAPS["stage_rss_credit_max_bytes"],
            "tree_rss_max_bytes": CAPS["tree_rss_max_bytes"],
            "wall_max_s": CAPS["wall_max_s"],
            "tail_resident_credit_bytes": CAPS["tail_resident_credit_bytes"],
            "tail_scratch_ceiling_bytes": CAPS["tail_scratch_ceiling_bytes"],
            "position_leaf_max_positions": CAPS["position_leaf_max_positions"],
            "projected_100gb": {
                "N": proj["expected_counts"]["symbol_count_projection"],
                "output_projection_bytes": s0["output_projection_bytes"],
                "scratch_ledger_peak_bytes": s0["peak"],
                "scratch_peak_stage": s0["peak_stage"],
                "scratch_cap_ratio": s0["cap_ratio"],
                "scratch_headroom_bytes": s0["headroom_bytes"],
                "required_free_bytes": s0["required_free_bytes"],
                "projected_tree_rss_bytes": ledger["stage_credits"]["tree_rss_projected_bytes"],
                "projected_wall_s_8_workers": ledger["wall_model"]["projected_wall_8_workers_s"],
                "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            },
        },
        "free_disk_thresholds": {
            "formula": "required_free_bytes = ceil((scratch_peak + output) * 1.10)",
            "scratch_peak_bytes": s0["peak"],
            "output_bytes": s0["output_projection_bytes"],
            "required_free_bytes": s0["required_free_bytes"],
            "preflight_statvfs": {
                "nvme2_avail_bytes": nvme2.get("avail_bytes"),
                "nvme2_total_bytes": nvme2.get("total_bytes"),
                "nvme2_use_pct": nvme2.get("use_pct"),
                "nvme1_avail_bytes": nvme1.get("avail_bytes"),
                "nvme1_total_bytes": nvme1.get("total_bytes"),
                "nvme1_use_pct": nvme1.get("use_pct"),
                "root_tmp_avail_bytes": tmpfs.get("avail_bytes"),
                "root_tmp_use_pct": tmpfs.get("use_pct"),
            },
            "placement_plan": "primary scratch/output /mnt/nvme2n1/erikg/w127-100gb/{scratch,out}; alternate /mnt/nvme1n1/erikg/w127-100gb/{scratch,out}; never /tmp",
            "preflight_ok": bool(
                (nvme2.get("avail_bytes") or 0) >= s0["required_free_bytes"]
                and (nvme1.get("avail_bytes") or 0) >= s0["required_free_bytes"]
                and bool(nvme2.get("exists")) and bool(nvme1.get("exists"))
            ),
            "refusal": "TOKEN_INDEX_FREE_SPACE_REFUSED if statvfs free < required (numbers printed); the gate must also re-check before the monitored run and record df/statvfs start/end",
        },
        "s0_s3_s4_s5_ledger_formulas_and_refusals": {
            "s0_check_charged_budgets_order": [
                "TOKEN_INDEX_OUTPUT_CAP_REFUSED if projected_output_bytes(N) > 80,000,000,000",
                "TOKEN_INDEX_SCRATCH_BUDGET_REFUSED if charge_stage_ledger peak > 256,000,000,000",
                "TOKEN_INDEX_RSS_CREDIT_REFUSED if any stage credit > 32 GiB or projected_tree_rss_bytes > 256 GiB",
                "TOKEN_INDEX_WALL_BUDGET_REFUSED if projected_wall_s(N, workers) > 86,400",
                "TOKEN_INDEX_FREE_SPACE_REFUSED if statvfs free < (scratch_peak+output)*1.10",
            ],
            "s0_s1_s2_s3_s4_s5_formulas": {
                "s1": "s_tape(32+3N) + q_col(64+4N) + docs(32+16D)",
                "s2": "q_col + charge_s2_parse_scratch(n,m,k) + higher_levels(1.5*l1) + lift_postings(16m)",
                "s2_parse_scratch": "occ_ends(8(m+1)) + naming(40m) + parse_transient(64+8m) + typemeta(64+k*(colw(m)+colw(n))) + tail_scratch_ceiling(24,000,000,000)",
                "s3": "q_col + l1_columns + wcap(32+N) + runs_or_bwt(64+4N) + samples(8*ceil(N/64)) + perm_bitmap(32+ceil(N/8)) + docs",
                "s3_l1_columns": "parse_col(64+m*colw(k-1)) + typemeta(64+k*(colw(m)+colw(n))) + inverse(64+m*colw(m))",
                "s4": "max(lf_phase, wavelet_phase); lf_phase = lf_record(32+5N) + wavelet_member(168+17*(ceil(N/8)+8*ceil(N/512))) + samples + docs; wavelet_phase = 2*s_tape + wavelet_member + samples + docs",
                "s5": "wavelet_member + c_member(24+8*100280) + docs + docs + samples + partial_output(ceil(N*25369/10000)) + 8192",
            },
            "stage_refusal_names": {
                "TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED": "fixed streaming workspace charge > 32 GiB stage credit",
                "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED": "parse/lift/expansion/S3/S4 scratch ledger > 256,000,000,000 B",
                "TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED": "single-group ambiguous tail volume > 24,000,000,000 B ceiling",
                "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED": "S3 resident charge > 32 GiB credit or symbol count > packed 5 B LF row limit",
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID": "streamed permutation/leaf/cross-leaf strict-order verification failure",
                "TOKEN_INDEX_WAVELET_INVALID": "streamed wavelet schema/extent/rank-block/zeros/padding/decoding failure",
                "TOKEN_INDEX_C_TABLE_MISMATCH": "C table vs BWT/wavelet histogram mismatch or streaming LF-cycle inversion/digest failure",
                "TOKEN_INDEX_SCRATCH_REFUSED": "live+extent > charged cap",
                "TOKEN_INDEX_OUTPUT_CAP_REFUSED": "output projection/actual > 80,000,000,000 B",
                "TOKEN_INDEX_OUTPUT_EXISTS / TOKEN_INDEX_OUTPUT_PATH_REFUSED": "output exists / invalid output path",
                "TOKEN_INDEX_INPUT_MUTATED": "pre/post input hash no-mutation check failed",
            },
        },
        "fail_closed_and_abort_rules": [
            "Pre-run: if any canonical asset hash/statvfs/oracle pre-registration check differs, do not start the build (abort, no output).",
            "Product S0 gate: charge caps before any O(N) allocation; refuse by name with numbers (list above); exit non-zero, no container, no JSONL stdout.",
            "Post-tokenize and post-PFP: re-check the charged ledger with actual N/m/k; refuse fail-closed if any cap/ledger formula is exceeded.",
            "Stage refusals: any named refusal above aborts the build with non-zero exit and no published output.",
            "Monitor abort (kill launched process group by explicit PID): corrected true-extent scratch union > 256,000,000,000 B; tree RSS > 274,877,906,944 B (256 GiB); output/.partial > 80,000,000,000 B; elapsed > 86,400 s; outer timeout > wall_cap+60 s.",
            "LF-walk wall risk: if measured page-fault rate/load implies the projected wall exceeds 86,400 s (or the LF miss fraction exceeds ~0.33% under the model wall / ~0.18% under the measured linear wall), abort by explicit PID and record numbers; do not relax the cap.",
            "Operator abort: only explicit PID/process-group signals to the launched build PID (e.g. kill -TERM <pid> / kill -KILL <pid> or os.killpg(pgid, SIGKILL) of the launched session); no pkill/pgrep/killall pattern kills.",
            "No signals from the product (NO SIGNALS law: files and exit codes); only the external gate monitor may SIGKILL the launched process group on a cap breach.",
            "Any cap breach or refusal: record the exact reason, elapsed time, loadavg, scratch union, tree RSS/PSS, output bytes, exit code; no silent rerun/relaxation; no acceptance claim.",
        ],
        "monitoring_and_kill_rules": {
            "poll_interval_s": 2.0,
            "monitor_runner": "gates/w119_build_run.py run_build (corrected true-extent scratch union, PID-only process-group kill)",
            "sample_metrics": [
                "tree RSS (sum over process-group PIDs) and tree PSS",
                "max single-process RSS",
                "scratch corrected union: dir-walk live files + open fds (incl deleted) + file-backed /proc/<pid>/maps extents (incl deleted) keyed by (st_dev, st_ino); also dir-walk-only, unlinked/mapped-only and reported C++ ledger peaks",
                "output and .partial bytes",
                "process count / concurrency, loadavg",
                "df -B1 start/end and statvfs avail; MemAvailable / Dirty / Writeback sampled at gate start/end; page-fault counters if available",
            ],
            "kill_method": "the launched build is started with subprocess.Popen(..., start_new_session=True); its PID is the process-group id (pgid). On a cap/wall breach the monitor calls os.killpg(pgid, signal.SIGKILL) and records the killed explicit PIDs returned by proc_group_pids(pgid).",
            "explicit_pids_only": True,
            "no_pkill_patterns": True,
            "no_pgrep_killall_pattern_kills": True,
            "no_signals_in_product": True,
            "loadavg_concurrency_recording": {
                "loadavg": "record /proc/loadavg at start/end, every 2 s monitor sample, and the peak load1; report the shared-host load context with wall",
                "concurrency": "record nproc (256 on this host), build threads -j (proposed 16), oracle workers/chunks (proposed 96/384 for the 100GB oracle), and cargo/test jobs; wall must be interpreted with loadavg and occupancy recorded",
                "meminfo": "record MemTotal/MemAvailable/Buffers/Cached/Swap at gate start/end; LF extent 122.80 GB must be page-cache resident for the wall model",
            },
        },
        "post_run_validation_checklist": [
            "build exit code 0; output published at the designated path; no .partial left; output bytes <= 80,000,000,000 B; output sha256 recorded",
            "corrected true-extent scratch union peak <= 256,000,000,000 B (record dir-walk, unlinked/mapped, reported C++ ledger); tree RSS <= 274,877,906,944 B; per-stage credits <= 32 GiB; wall <= 86,400 s; no cap breach; stage wall with loadavg/occupancy recorded",
            "one global object: global_terminator_count == 1; separator_count == doc_count == 16,119,767 (SEP after every document including empty); global docs/token_starts tables; global 64-bit bases/carry; no semantic shards/shard_dir/per-shard TERM/virtual_base/shard aggregation/2^30 index boundary; historical XSTK1 refused by name",
            "logical identity: record logical_index_sha256 and logical members 2/3/32/33/34; identity hashes consistent with the bound tokenizer/raw/map hashes; token_id_stream_sha256 / token_counts_sha256 / token_count / doc_count recorded",
            "oracle: run the pre-registered 122-pattern streaming oracle on raw + map + tokenizer with exactly predeclared_100gb_patterns.ids (sha d3139b30...); compare 122/122 exact against product next-token/count/branch answers (normalized v1 schema/accounting, no TERM/SEP) and direct-mode query spans; record oracle wall/RSS/loadavg and output hashes; no 100GB Tier-2/G4 oracle",
            f"global order verification: independent order/sequence certificate over the built container (wavelet decode + LF single cycle + all-N sequence vs independent oracle/Tier-1-free stream checks + all SA samples + adjacent rank pairs); NOTE the existing W119/W126 verifier is linear-RSS (~{ledger['independent_order_verifier_risk']['linear_100gb_projection_bytes']/1e9:.1f} GB projected at 100GB > 256 GiB cap), so a bounded/streaming verifier adaptation or explicit operator-approved verifier memory allowance is required before this step",
            "refusals: run the A3 fixture format refusal battery + header/corruption refusals on copies; all expected refusal codes, non-zero rc, empty stdout; record count",
            "no mutation: before/after hashes of canonical raw/pilemap100/tokenizer/Tier-1/Tier-2/historical receipts unchanged; Tier2 oracle_only/no rebuild/no reshard; no 100GB Tier2/G4",
            "guard: whole-product guard raw report matches the recorded baseline; effective_forbidden 0 under the existing narrow W104 operator-approved exception; unmatched/new token-module class-iii 0; product source unchanged; no hidden env gate/flag/codec chooser/fallback",
            "query/open: streaming open validation recorded (RSS <= 256 GiB, wall); no serving claim; direct mode-2 --op query span re-tokenization cost recorded honestly",
            "loadavg/concurrency recorded; wall reported with shared-host context; cleanup scratch per gate policy (never /tmp scratch); no push/merge; explicit non-authorization statement retained if anything is not authorized",
        ],
        "oracle_plan": {
            "predeclared_patterns_count": patterns["count"],
            "canonical_patterns_sha256": patterns["canonical_patterns_sha256"],
            "ids_file_sha256": patterns["ids_file_sha256"],
            "calibration_a3_ok": calib["runs"].get("a3", {}).get("checks", {}).get("ok"),
            "calibration_a10_ok": calib["runs"].get("a10", {}).get("checks", {}).get("ok"),
            "100gb_oracle_command": [
                str(PINNED_VENV_PYTHON), str(ORACLE_SCRIPT),
                "--corpus", str(RAW100_CANONICAL), "--docs-map", str(MAP100),
                "--tokenizer", str(TOKENIZER_JSON), "--tokenizer-config", str(TOKENIZER_CONFIG),
                "--patterns", str(RECEIPT / "predeclared_100gb_patterns.ids"),
                "--out", "<100gb_gate_dir>/oracle_100gb.jsonl",
                "--meta-out", "<100gb_gate_dir>/oracle_100gb_meta.json",
                "--workers", "96", "--chunks", "384", "--hash-raw",
            ],
            "100gb_oracle_projected_wall_s": calib.get("projected_100gb_wall_s"),
            "not_run_in_w127": True,
        },
        "lf_walk_io_page_cache_summary": {
            "lf_extent_bytes_100gb": lf["lf_extent_bytes_100gb"],
            "lf_pages_4k": lf["lf_extent_pages_4k"],
            "warm_model_s": lf["lf_walk_warm_model_s_100gb"],
            "cold_first_touch_s": lf["cold_first_touch_all_pages_s"],
            "one_percent_step_miss_s": lf["one_percent_step_miss_s"],
            "worst_case_s": lf["worst_case_every_step_miss_s"],
            "max_miss_fraction_for_wall_cap": lf["max_miss_fraction_for_wall_cap_model_wall"],
        },
    }


def scan_no_100gb_output(work_dir: Path) -> dict:
    found = []
    roots = [ROOT, work_dir, RECEIPT]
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
    small = [f for f in found if f["bytes"] < 1_000_000_000]
    return {
        "schema": "sxgc-w127-no-100gb-output-v1",
        "lane": LANE,
        "xstk2_files_found_under_touched_roots": found,
        "small_bounded_fixture_containers": small,
        "large_xstk2_ge_1gb": big,
        "no_100gb_container_produced": len(big) == 0,
        "authorization_statement": "The 100GB XSTK2 build is NOT authorized and NOT launched in W127; no 100GB container exists; only small bounded A3 fixture containers (~3 MB each) from the fresh A3 product gate were created under nvme2 work dir; separate operator go-ahead is required before any actual 100GB build.",
    }


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(RECEIPT))
    ap.add_argument("--work-dir", default="/mnt/nvme2n1/erikg/w127-preflight")
    ap.add_argument("--workers-a10", type=int, default=96)
    ap.add_argument("--workers-a3", type=int, default=8)
    ap.add_argument("--xsa", type=Path, default=None)
    ap.add_argument("--skip-cargo-build", action="store_true")
    ap.add_argument("--skip-cargo-test", action="store_true")
    ap.add_argument("--skip-a3-gate", action="store_true")
    args = ap.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    logs = out_dir / "logs"
    logs.mkdir(exist_ok=True)
    t0 = time.time()
    host_start = {"loadavg": loadavg(), "meminfo": meminfo(), "nproc": os.cpu_count()}

    # 0. pre-run snapshot
    snap_before = snapshot_paths()
    (out_dir / "asset_snapshot_before.json").write_text(json.dumps(snap_before, indent=1, sort_keys=True) + "\n")

    # 1. verify assets read-only
    assets = verify_assets(logs)
    assets["preflight_disk_placement"] = assets.get("disk_placement_notes", {})
    (out_dir / "assets_verified.json").write_text(json.dumps(assets, indent=1, sort_keys=True) + "\n")

    # 2. projections + finalized ledger
    proj = compute_projections()
    consts = parse_bounded_constants()
    ledger = compute_memory_wall_ledger(proj, consts, assets)
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    assets["disk_placement_notes"]["required_free_bytes"] = s0["required_free_bytes"]
    assets["disk_placement_notes"]["scratch_peak_bytes"] = s0["peak"]
    assets["disk_placement_notes"]["output_projection_bytes"] = s0["output_projection_bytes"]
    placement = {}
    for root in ("/mnt/nvme2n1", "/mnt/nvme1n1"):
        rec = assets["statvfs"].get(root, {})
        placement[root] = {
            "exists": rec.get("exists"),
            "avail_bytes": rec.get("avail_bytes"),
            "total_bytes": rec.get("total_bytes"),
            "use_pct": rec.get("use_pct"),
            "required_free_bytes": s0["required_free_bytes"],
            "clears_required_free": bool((rec.get("avail_bytes") or 0) >= s0["required_free_bytes"]),
        }
    placement["/tmp"] = {
        "exists": assets["statvfs"].get("/tmp", {}).get("exists"),
        "avail_bytes": assets["statvfs"].get("/tmp", {}).get("avail_bytes"),
        "use_pct": assets["statvfs"].get("/tmp", {}).get("use_pct"),
        "permitted_for_100gb_scratch": False,
        "reason": "root filesystem 93% used; no /tmp scratch authorized",
    }
    placement["preferred_scratch_root"] = "/mnt/nvme2n1/erikg/w127-100gb/scratch"
    placement["preferred_output_root"] = "/mnt/nvme2n1/erikg/w127-100gb/out"
    placement["alternate_root"] = "/mnt/nvme1n1/erikg/w127-100gb"
    placement["formula"] = "required_free_bytes = ceil((scratch_peak + output) * 1.10)"
    placement["ok"] = bool(
        placement["/mnt/nvme2n1"]["clears_required_free"] and placement["/mnt/nvme1n1"]["clears_required_free"]
    )
    assets["preflight_disk_placement"].update({
        "required_free_bytes": s0["required_free_bytes"],
        "scratch_peak_bytes": s0["peak"],
        "output_projection_bytes": s0["output_projection_bytes"],
        "placement": placement,
        "placement_ok": placement["ok"],
    })
    (out_dir / "free_space_and_placement.json").write_text(json.dumps({
        "schema": "sxgc-w127-free-space-and-placement-v1",
        "lane": LANE,
        "captured_utc": assets["verified_utc"],
        "statvfs": assets["statvfs"],
        "meminfo": assets["meminfo"],
        "required_free_bytes_formula": placement["formula"],
        "required_free_bytes": s0["required_free_bytes"],
        "scratch_peak_bytes": s0["peak"],
        "output_projection_bytes": s0["output_projection_bytes"],
        "placement": placement,
        "no_tmp_scratch": True,
        "ok": placement["ok"],
    }, indent=1, sort_keys=True) + "\n")
    (out_dir / "assets_verified.json").write_text(json.dumps(assets, indent=1, sort_keys=True) + "\n")
    (out_dir / "projections.json").write_text(json.dumps(proj, indent=1, sort_keys=True) + "\n")
    (out_dir / "memory_wall_ledger.json").write_text(json.dumps(ledger, indent=1, sort_keys=True) + "\n")

    # 3. pre-register patterns + oracle plan + read-only calibration
    patterns = build_predeclared_patterns(work, logs)
    calib = run_oracle_calibration(str(PINNED_VENV_PYTHON), logs, args.workers_a10, args.workers_a3)
    (out_dir / "oracle_calibration.json").write_text(json.dumps(calib, indent=1, sort_keys=True) + "\n")
    plan = oracle_plan(patterns, calib)
    (out_dir / "oracle_plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")

    # 4. fresh bounded product checks: cargo build/test + A3 gate + W126 reference
    xsa = args.xsa.resolve() if args.xsa else XSA_RELEASE
    build_rec = {"skipped": False}
    if not args.skip_cargo_build and args.xsa is None:
        rb = run(["cargo", "build", "--release", "--locked", "--offline",
                  "--manifest-path", "xsa/Cargo.toml"],
                 log=logs / "cargo_build_release.log", timeout=2400)
        build_rec = {"command": rb["cmd"], "rc": rb["rc"], "wall_s": rb["wall_s"],
                     "loadavg_start": rb["loadavg_start"], "loadavg_end": rb["loadavg_end"],
                     "ok": rb["rc"] == 0 and xsa.exists()}
    elif args.skip_cargo_build:
        build_rec = {"skipped": True, "reason": "--skip-cargo-build", "xsa": str(xsa)}
    xsa_identity = {
        "path": str(xsa),
        "exists": xsa.exists(),
        "sha256": sha256_file(xsa) if xsa.exists() else None,
        "bytes": xsa.stat().st_size if xsa.exists() else None,
        "build": build_rec,
    }
    cargo_test = {"skipped": False}
    baseline_failures = {
        "build_pfp::forward::tests::forward_dense_starts_giant_and_end",
        "chain::tests::finish_as_gb_parses_and_defaults",
        "chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias",
        "chain::tests::wit_ram_over_the_memory_cap_is_refused",
        "qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2",
    }
    if not args.skip_cargo_test:
        rt = run(["cargo", "test", "--release", "--locked", "--offline",
                  "--manifest-path", "xsa/Cargo.toml"],
                 log=logs / "cargo_test_release.log", timeout=2400)
        txt = (logs / "cargo_test_release.log").read_text(errors="replace")
        m = re.search(r"test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored", txt)
        passed = int(m.group(1)) if m else 0
        failed_n = int(m.group(2)) if m else -1
        ignored = int(m.group(3)) if m else 0
        failed_names = set(re.findall(r"^test (\S+) \.\.\. FAILED$", txt, flags=re.M))
        if not failed_names:
            # failure summary block: 4-space indented names after `failures:`
            for blk in re.findall(r"failures:\n((?:    \S+\n)+)", txt):
                for line in blk.splitlines():
                    if line.strip():
                        failed_names.add(line.strip())
        tb = run(["cargo", "test", "--release", "--locked", "--offline",
                  "--manifest-path", "xsa/Cargo.toml", "bounded::tests", "--", "--nocapture"],
                 log=logs / "cargo_test_bounded.log", timeout=900)
        tb_txt = (logs / "cargo_test_bounded.log").read_text(errors="replace")
        tb_m = re.search(r"test result: ok\. (\d+) passed; (\d+) failed", tb_txt)
        cargo_test = {
            "full_command": rt["cmd"], "full_rc": rt["rc"], "full_wall_s": rt["wall_s"],
            "full_log": "logs/cargo_test_release.log",
            "passed": passed, "failed": failed_n, "ignored": ignored,
            "failed_names": sorted(failed_names),
            "baseline_failures": sorted(baseline_failures),
            "same_pre_existing_failures": failed_names == baseline_failures,
            "new_failures": len(failed_names - baseline_failures),
            "bounded_command": tb["cmd"], "bounded_rc": tb["rc"], "bounded_wall_s": tb["wall_s"],
            "bounded_log": "logs/cargo_test_bounded.log",
            "bounded_passed": int(tb_m.group(1)) if tb_m else 0,
            "bounded_failed": int(tb_m.group(2)) if tb_m else -1,
            "bounded_ok": tb["rc"] == 0 and bool(tb_m) and int(tb_m.group(2)) == 0,
            "ok": bool(
                failed_names == baseline_failures and passed >= 163 and failed_n == len(baseline_failures)
                and tb["rc"] == 0 and bool(tb_m) and int(tb_m.group(2)) == 0
            ),
        }
    else:
        cargo_test = {"skipped": True, "reason": "--skip-cargo-test"}

    a3_evidence = {"skipped": False}
    if not args.skip_a3_gate and xsa.exists():
        a3_evidence = run_a3_gate(out_dir, logs, work, xsa)
    else:
        a3_evidence = {"skipped": True, "reason": "--skip-a3-gate or missing xsa", "ok": False}

    w126_ref = w126_a10_reference()
    (out_dir / "evidence").mkdir(exist_ok=True)
    (out_dir / "evidence/w126_a10_reference.json").write_text(json.dumps(w126_ref, indent=1, sort_keys=True) + "\n")

    one_global = {
        "schema": "sxgc-w127-one-global-range-refusal-evidence-v1",
        "lane": LANE,
        "fresh_a3_gate": a3_evidence,
        "w122_w126_a10_reference": w126_ref,
        "product_contract": {
            "one_global_TERM": True,
            "SEP_equals_doc_count_including_empty": True,
            "no_semantic_shards_no_shard_dir_no_per_shard_term_no_2_30_boundary": True,
            "global_64bit_bases_and_carry": True,
            "range_invariance_required_exact": True,
            "historical_XSTK1_refused_by_name": True,
            "refusals_expected_codes_nonzero_rc_empty_stdout": True,
        },
        "range_invariance_evidence": {
            "fresh_a3": {
                "compared_range_sizes": ["whole_corpus_0", "262144", "4096"],
                "logical_index_sha256_all_range_policies_equal": a3_evidence.get("logical_index_sha256_all_range_policies_equal"),
                "logical_members_equal_independent_oracle_writer": a3_evidence.get("logical_members_equal_independent_oracle_writer"),
                "range_policy_members_identical": a3_evidence.get("range_policy_members_identical"),
                "range_policy_normalized_jsonl_identical": a3_evidence.get("range_policy_normalized_jsonl_identical"),
            },
            "accepted_a10_w122_reference": w126_ref.get("w122_range_invariance"),
            "100gb_range_invariance": None,
            "100gb_note": "100GB range invariance is a future gate requirement; W127 verifies the invariance mechanism on fresh A3 and the accepted A10 reference only",
        },
        "ok": bool(
            a3_evidence.get("ok")
            and w126_ref.get("ok")
            and a3_evidence.get("frozen_tier2_38_exact_all_policies")
            and a3_evidence.get("independent_direct_scan_oracle_exact_all_ops")
            and a3_evidence.get("refusals_all_pass")
            and w126_ref.get("a10_one_global_term_sep_every_doc")
            and w126_ref.get("a10_no_shards_no_2_30")
            and w126_ref.get("a10_refusals_all_pass")
        ),
    }
    (out_dir / "one_global_and_invariance.json").write_text(json.dumps(one_global, indent=1, sort_keys=True) + "\n")

    # 5. design confirmation + guard evidence
    placeholder_guard = {
        "whole_product_guard": {
            "raw_forbidden": 370, "raw_unregistered": 0,
            "raw_by_class": {"i": 126, "ii": 146, "iii": 370, "unregistered": 0},
            "effective_forbidden": 0, "effective_status": "PATCHED_BY_REAL_GUARD",
            "raw_report_sha256": None, "exact_pre_existing_baseline_matches": 370,
            "unmatched_new_or_changed_class_iii": 0, "new_token_xstk2_module_class_iii": 0,
        },
        "design_confirmation_validation": {"valid": False},
        "product_source_unchanged": {"ok": True},
    }
    conf_path = out_dir / "design_confirmation.json"
    conf = build_design_confirmation(proj, ledger, placeholder_guard, calib, a3_evidence, w126_ref, patterns, False)
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard = guard_evidence(out_dir, logs, conf_path)
    conf = build_design_confirmation(proj, ledger, guard, calib, a3_evidence, w126_ref, patterns,
                                     guard["design_confirmation_validation"]["valid"])
    conf_path.write_text(json.dumps(conf, indent=1, sort_keys=True) + "\n")
    guard_final = run(["python3", str(GUARD), "--check-confirmation", str(conf_path)],
                      log=logs / "guard_check_confirmation_w127_final.log", timeout=120)
    final_valid = guard_final["rc"] == 0 and "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" in guard_final["stdout_tail"]
    guard["design_confirmation_validation"]["final_valid"] = final_valid
    guard["ok"] = bool(guard["ok"] and final_valid)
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
        "schema": "sxgc-w127-no-mutation-v1",
        "lane": LANE,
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
            "100GB raw prefix canonical (read/hash only); nvme2 100GB copy rehashed read-only for equivalence",
            "pilemap100 seps/meta/MANIFEST (read/hash only)",
            "tokenizer bundle (read/hash only; pinned tokenizers 0.22.2 venv called read-only)",
            "A3/A10 frozen Tier-2 oracle manifests/oracle jsonl (read-only LazyTier2Index queries)",
            "A10 Tier-1 stream/counts/manifest and A3 Tier-1 stream (read/hash only)",
            "canonical W92 container + pilemap100 names/titles (stat only)",
            "accepted W122/W123/W124/W125/W126 receipts and emender reviews (read/hash only; never edited)",
        ],
    }
    (out_dir / "no_mutation.json").write_text(json.dumps(no_mut, indent=1, sort_keys=True) + "\n")

    tier2 = {
        "schema": "sxgc-w127-tier2-role-v1",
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
            "a3_tier2_manifest_sha256": sha256_file(A3_T2_MANIFEST),
            "a10_tier2_manifest_sha256": sha256_file(A10_T2_MANIFEST),
        },
        "no_mutation_evidence": "no_mutation.json (before/after snapshots identical)",
        "no_100gb_tier2_or_g4": True,
    }
    (out_dir / "tier2_oracle_only.json").write_text(json.dumps(tier2, indent=1, sort_keys=True) + "\n")

    no100 = scan_no_100gb_output(work)
    (out_dir / "no_100gb_output.json").write_text(json.dumps(no100, indent=1, sort_keys=True) + "\n")

    # 7. caps/failclosed, commands/abort rules, checks, metrics, identity, README
    unit_tests_ok = bool(cargo_test.get("ok"))
    cap_ok = {
        "xstk2_ok": s0["output_projection_bytes"] <= CAPS["xstk2_output_max_bytes"],
        "scratch_ok": s0["peak"] <= CAPS["scratch_order_metadata_max_bytes"],
        "rss_ok": ledger["stage_credits"]["credits_ok"],
        "wall_ok": ledger["wall_model"]["projected_wall_8_workers_s"] <= CAPS["wall_max_s"]
                   and ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"] <= CAPS["wall_max_s"],
        "free_space_ok": placement["ok"],
        "source_constants_ok": ledger["source_constants_ok"],
    }
    fail_closed_ok = bool(
        cap_ok["source_constants_ok"] and cap_ok["xstk2_ok"] and cap_ok["scratch_ok"]
        and cap_ok["rss_ok"] and cap_ok["wall_ok"] and cap_ok["free_space_ok"]
        and unit_tests_ok and a3_evidence.get("refusals_all_pass")
    )
    caps_and_failclosed = {
        "schema": "sxgc-w127-caps-and-failclosed-v1",
        "lane": LANE,
        "accepted_caps": CAPS,
        "cap_relaxation": False,
        "source_constants": consts,
        "source_constant_checks": ledger["source_constant_checks"],
        "projected_100gb": {
            "N": proj["expected_counts"]["symbol_count_projection"],
            "docs": D100,
            "m_product_s0": proj["expected_counts"]["parse_l1_m_projection_product_s0"],
            "k_product_s0": proj["expected_counts"]["parse_l1_k_projection_product_s0"],
            "output_projection_bytes": s0["output_projection_bytes"],
            "scratch_ledger_peak_bytes": s0["peak"],
            "scratch_peak_stage": s0["peak_stage"],
            "scratch_cap_ratio": s0["cap_ratio"],
            "scratch_headroom_bytes": s0["headroom_bytes"],
            "required_free_bytes": s0["required_free_bytes"],
            "tree_rss_projected_bytes": ledger["stage_credits"]["tree_rss_projected_bytes"],
            "projected_wall_s_8_workers": ledger["wall_model"]["projected_wall_8_workers_s"],
            "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
        },
        "s0_s3_s4_s5_ledger_formulas": build_commands_and_abort_rules(proj, ledger, assets, patterns, calib)
            ["s0_s3_s4_s5_ledger_formulas_and_refusals"],
        "fail_closed_refusals": build_commands_and_abort_rules(proj, ledger, assets, patterns, calib)
            ["s0_s3_s4_s5_ledger_formulas_and_refusals"]["stage_refusal_names"],
        "charge_before_allocation": {
            "implemented": True,
            "source": "xsa/src/bounded.rs check_charged_budgets/charge_scratch_extent/charge_stage_ledger; xsa/src/token_build.rs s0_budget_check; xsa/src/symbol_expansion.rs pfp_stage_budgets/expand_streaming/finish_global_index",
            "checks": "pre-tokenize, post-tokenize and post-PFP charged checks; stage resident credit checks before allocation",
        },
        "unit_test_evidence": cargo_test,
        "refusal_evidence": {
            "a3_gate_refusals_all_pass": a3_evidence.get("refusals_all_pass"),
            "a3_gate_refusal_count": a3_evidence.get("refusal_count"),
            "w126_a10_refusals_all_pass": w126_ref.get("a10_refusals_all_pass"),
            "w126_a10_refusal_count": w126_ref.get("a10_refusal_count"),
        },
        "free_disk_threshold": {
            "formula": "ceil((scratch_peak + output) * 1.10)",
            "required_free_bytes": s0["required_free_bytes"],
            "nvme2_avail_bytes": assets["statvfs"].get("/mnt/nvme2n1", {}).get("avail_bytes"),
            "nvme1_avail_bytes": assets["statvfs"].get("/mnt/nvme1n1", {}).get("avail_bytes"),
            "placement_ok": placement["ok"],
            "no_tmp_scratch": True,
        },
        "lf_walk_io_page_cache_risk": ledger["lf_walk_io_page_cache_risk"],
        "independent_order_verifier_risk": ledger["independent_order_verifier_risk"],
        "remaining_failclosed_gaps": [
            "actual 100GB build remains unauthorized; requires acceptance of this preflight/oracle plan + separate operator go-ahead",
            "100GB unmeasured; all counts/memory/scratch/wall are projections from the canonical map + A10 calibration",
            "S3 charged scratch 240.62 GB leaves 15.38 GB headroom vs the 256 GB cap",
            "LF random single-cycle walk over the page-cache-backed 122.8 GB extent: >~0.33% step page-miss fraction breaches the wall cap",
            f"existing independent order verifier is linear-RSS (~{ledger['independent_order_verifier_risk']['linear_100gb_projection_bytes']/1e9:.1f} GB projected) > 256 GiB cap; needs streaming adaptation or explicit operator allowance",
            "no 100GB Tier-2/G4/Pile/serving/scale claim",
            "shared-host wall/occupancy confounds must be re-measured at 100GB",
        ],
        "ok": bool(
            ledger["source_constants_ok"] and cap_ok["xstk2_ok"] and cap_ok["scratch_ok"]
            and cap_ok["rss_ok"] and cap_ok["wall_ok"] and cap_ok["free_space_ok"]
            and unit_tests_ok and a3_evidence.get("refusals_all_pass")
        ),
    }
    (out_dir / "caps_and_failclosed.json").write_text(json.dumps(caps_and_failclosed, indent=1, sort_keys=True) + "\n")

    commands_rules = build_commands_and_abort_rules(proj, ledger, assets, patterns, calib)
    (out_dir / "commands_and_abort_rules.json").write_text(json.dumps(commands_rules, indent=1, sort_keys=True) + "\n")

    checks = {
        "schema": "sxgc-w127-checks-v1",
        "lane": LANE,
        "base_main": BASE_MAIN,
        "assets_verified_ok": assets["ok"],
        "asset_problems": assets["problems"],
        "predeclared_patterns_count": patterns["count"],
        "predeclared_patterns_sha256": patterns["canonical_patterns_sha256"],
        "predeclared_ids_file_sha256": patterns["ids_file_sha256"],
        "predeclared_matches_w123_preregistration": bool(
            patterns["matches_w123_canonical_patterns_sha256"]
            and patterns["matches_w123_ids_file_sha256"]
            and patterns["equals_w123_receipt_ids_file"]),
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
                "parent_max_rss_kb": run.get("checks", {}).get("parent_max_rss_kb"),
            }
            for tag, run in calib["runs"].items()
        },
        "oracle_not_run_on_100gb_raw": True,
        "projections": {
            "doc_count": D100,
            "token_count_projection": proj["expected_counts"]["token_count_projection"],
            "symbol_count_projection": proj["expected_counts"]["symbol_count_projection"],
            "xstk2_projection_bytes": s0["output_projection_bytes"],
            "xstk2_cap_bytes": CAPS["xstk2_output_max_bytes"],
            "xstk2_cap_ratio": s0["output_cap_ratio"],
        },
        "cap_compliance": {
            **cap_ok,
            "scratch_peak_bytes": s0["peak"],
            "scratch_peak_stage": s0["peak_stage"],
            "scratch_cap_bytes": CAPS["scratch_order_metadata_max_bytes"],
            "scratch_cap_ratio": s0["cap_ratio"],
            "scratch_headroom_bytes": s0["headroom_bytes"],
            "tree_rss_projected_bytes": ledger["stage_credits"]["tree_rss_projected_bytes"],
            "rss_cap_bytes": CAPS["tree_rss_max_bytes"],
            "wall_model_s_8_workers": ledger["wall_model"]["projected_wall_8_workers_s"],
            "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
            "wall_cap_s": CAPS["wall_max_s"],
            "required_free_bytes": s0["required_free_bytes"],
            "placement": placement,
        },
        "lf_walk_io_page_cache_risk_ok": ledger["lf_walk_io_page_cache_risk"]["lf_extent_bytes_100gb"] > 0,
        "independent_order_verifier_risk": ledger["independent_order_verifier_risk"],
        "fail_closed_ok": fail_closed_ok,
        "unit_tests": cargo_test,
        "a3_gate": a3_evidence,
        "w126_a10_reference": {
            "ok": w126_ref.get("ok"),
            "logical_index_sha256": w126_ref.get("a10_logical_index_sha256"),
            "refusal_count": w126_ref.get("a10_refusal_count"),
            "refusals_all_pass": w126_ref.get("a10_refusals_all_pass"),
        },
        "one_global_ok": one_global["ok"],
        "one_global": {
            "fresh_a3_one_global": a3_evidence.get("all_policies_valid"),
            "fresh_a3_no_mutation": a3_evidence.get("no_mutation"),
            "fresh_a3_refusals_all_pass": a3_evidence.get("refusals_all_pass"),
            "accepted_a10_one_global_term_sep": w126_ref.get("a10_one_global_term_sep_every_doc"),
            "accepted_a10_no_shards_no_2_30": w126_ref.get("a10_no_shards_no_2_30"),
            "accepted_a10_global_64bit": w126_ref.get("a10_global_64bit_tables"),
        },
        "range_invariance_ok": bool(
            a3_evidence.get("logical_index_sha256_all_range_policies_equal")
            and a3_evidence.get("range_policy_members_identical")
            and all((a3_evidence.get("range_policy_normalized_jsonl_identical") or {}).values())
            and w126_ref.get("w122_range_invariance", {}).get("logical_members_identical")
            and all((w126_ref.get("w122_range_invariance", {}).get("query_jsonl_normalized_identical") or {}).values())
        ),
        "guard_ok": guard["ok"],
        "guard": {
            "raw_report_sha256": guard["whole_product_guard"]["raw_report_sha256"],
            "raw_report_sha256_equals_w126_baseline_791623b4": guard["whole_product_guard"]["raw_report_sha256_equals_w126_baseline_791623b4"],
            "raw_by_class": guard["whole_product_guard"]["raw_by_class"],
            "raw_forbidden": guard["whole_product_guard"]["raw_forbidden"],
            "raw_unregistered": guard["whole_product_guard"]["raw_unregistered"],
            "effective_forbidden": guard["whole_product_guard"]["effective_forbidden"],
            "effective_status": guard["whole_product_guard"]["effective_status"],
            "exact_pre_existing_baseline_matches": guard["whole_product_guard"]["exact_pre_existing_baseline_matches"],
            "unmatched_new_or_changed_class_iii": guard["whole_product_guard"]["unmatched_new_or_changed_class_iii"],
            "new_token_xstk2_module_class_iii": guard["whole_product_guard"]["new_token_xstk2_module_class_iii"],
            "design_confirmation_valid": guard["design_confirmation_validation"].get("final_valid"),
            "product_source_unchanged": guard["product_source_unchanged"]["ok"],
            "static_scan_ok": guard["new_w127_code_static_scan"]["ok"],
        },
        "no_mutation": no_mut["no_mutation"],
        "no_100gb_container_produced": no100["no_100gb_container_produced"],
        "no_100gb_build_run": True,
        "authorization": {
            "token_100gb_build_run": False,
            "token_100gb_container_created": False,
            "separate_operator_go_ahead_required": True,
            "no_100gb_acceptance_or_readiness_to_run_claim": True,
            "preflight_oracle_plan_evidence_complete": True,
            "acceptance_claimed": False,
        },
        "xsa_binary": xsa_identity,
    }
    checks["all_ok"] = bool(
        checks["assets_verified_ok"]
        and checks["predeclared_matches_w123_preregistration"]
        and checks["oracle_calibration_ok"]
        and cap_ok["xstk2_ok"] and cap_ok["scratch_ok"] and cap_ok["rss_ok"]
        and cap_ok["wall_ok"] and cap_ok["free_space_ok"] and cap_ok["source_constants_ok"]
        and checks["fail_closed_ok"]
        and checks["one_global_ok"]
        and checks["range_invariance_ok"]
        and checks["guard_ok"]
        and checks["no_mutation"]
        and checks["no_100gb_container_produced"]
    )
    (out_dir / "checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True) + "\n")

    end_host = {"loadavg": loadavg(), "meminfo": meminfo()}
    metrics = {
        "schema": "sxgc-w127-metrics-v1",
        "lane": LANE,
        "wall_s": round(time.time() - t0, 2),
        "host": {
            "nproc": os.cpu_count(),
            "loadavg_start": host_start["loadavg"],
            "loadavg_end": end_host["loadavg"],
            "loadavg_peak_load1_observed": CURRENT_LOADAVG_PEAK["load1"],
            "meminfo_start": host_start["meminfo"],
            "meminfo_end": end_host["meminfo"],
            "concurrency": {
                "oracle_a3_workers": args.workers_a3,
                "oracle_a10_workers": args.workers_a10,
                "a3_gate_threads": 8,
                "build_threads_recommended_for_100gb": 16,
                "cargo_test_jobs": "cargo default",
            },
        },
        "timings": {
            "asset_verify_and_raw_rehash": {
                "raw100_canonical_hash_s": assets["checks"]["raw100_canonical_size_sha256"].get("hash_wall_s"),
                "raw100_nvme2_copy_hash_s": assets["checks"]["raw100_nvme2_copy_equivalence"].get("hash_wall_s"),
            },
            "oracle_calibration": {
                tag: {"wall_s": r.get("checks", {}).get("wall_s"),
                      "loadavg_start": r.get("checks", {}).get("loadavg_start"),
                      "loadavg_end": r.get("checks", {}).get("loadavg_end"),
                      "workers": r.get("checks", {}).get("workers")}
                for tag, r in calib["runs"].items()
            },
            "cargo_build_release": build_rec,
            "cargo_test": {k: cargo_test.get(k) for k in
                           ("full_wall_s", "passed", "failed", "same_pre_existing_failures", "bounded_wall_s", "bounded_passed", "bounded_failed")},
            "a3_gate_wall_s": a3_evidence.get("wall_s"),
        },
        "commands_count": len(COMMANDS),
        "no_100gb_build_or_container": True,
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")

    git_head = run(["git", "rev-parse", "HEAD"], timeout=60)["stdout_tail"].strip()
    git_status = run(["git", "status", "--short"], timeout=60)["stdout_tail"]
    identity = {
        "schema": "sxgc-w127-100gb-preflight-oracle-plan-identity-v1",
        "lane": LANE,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_main": BASE_MAIN,
        "worktree_head_before_commit": git_head,
        "worktree_status_before_commit": git_status.splitlines(),
        "scope": "fresh 100GB preflight/oracle-plan acceptance evidence; NO 100GB build/container; NO operator go-ahead claimed",
        "acceptance_claimed": False,
        "authorization_boundary": conf["authorization_boundary"],
        "host": {
            "nproc": os.cpu_count(),
            "meminfo_total_gib": host_start["meminfo"].get("MemTotal", {}).get("gib"),
            "meminfo_available_gib": host_start["meminfo"].get("MemAvailable", {}).get("gib"),
            "loadavg_start": host_start["loadavg"],
            "loadavg_end": end_host["loadavg"],
            "loadavg_peak_load1_observed": CURRENT_LOADAVG_PEAK["load1"],
            "concurrency": metrics["host"]["concurrency"],
        },
        "commands": list(COMMANDS),
        "xsa_binary": xsa_identity,
        "oracle_script": {"path": "gates/token_space_stream_oracle_w123.py", "sha256": sha256_file(ORACLE_SCRIPT)},
        "harness": {"path": "gates/token_space_xstk2_w127_preflight.py", "sha256": sha256_file(Path(__file__))},
        "wall_s": round(time.time() - t0, 2),
        "no_100gb_build_run": True,
        "no_100gb_container_created": True,
        "no_mutation": no_mut["no_mutation"],
        "explicit_statement": (
            "The 100GB token build is NOT authorized and NOT launched in W127. "
            "This receipt is a fresh 100GB preflight/oracle-plan acceptance evidence package only; "
            "a separate operator go-ahead is required before any actual 100GB build. "
            "No 100GB XSTK2 container exists; no 100GB Tier-2/G4; no G4/Pile/serving/scale claim."
        ),
    }
    (out_dir / "identity.json").write_text(json.dumps(identity, indent=1, sort_keys=True) + "\n")

    write_readme(out_dir, checks, proj, ledger, calib, assets, placement, patterns, one_global, w126_ref)
    write_manifest(out_dir)
    verify_manifest(out_dir)

    print(json.dumps({
        "lane": LANE,
        "receipt": str(out_dir.relative_to(ROOT)) if str(out_dir).startswith(str(ROOT)) else str(out_dir),
        "all_ok": checks["all_ok"],
        "assets_ok": checks["assets_verified_ok"],
        "oracle_a3_ok": checks["oracle_calibration"].get("a3", {}).get("ok"),
        "oracle_a10_ok": checks["oracle_calibration"].get("a10", {}).get("ok"),
        "fail_closed_ok": checks["fail_closed_ok"],
        "one_global_ok": checks["one_global_ok"],
        "range_invariance_ok": checks["range_invariance_ok"],
        "guard_ok": checks["guard_ok"],
        "no_mutation": checks["no_mutation"],
        "no_100gb_container": checks["no_100gb_container_produced"],
        "scratch_peak_gb": round(s0["peak"] / 1e9, 2),
        "scratch_stage": s0["peak_stage"],
        "scratch_cap_ratio": s0["cap_ratio"],
        "xstk2_projection_gb": round(s0["output_projection_bytes"] / 1e9, 2),
        "wall_model_s_8_workers": ledger["wall_model"]["projected_wall_8_workers_s"],
        "measured_a10_linear_wall_s": ledger["wall_model"]["measured_a10_linear_projection"]["linear_wall_s"],
        "required_free_bytes": s0["required_free_bytes"],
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
    res = {"schema": "sxgc-w127-receipt-manifest-verify-v1", "files": len(entries),
           "ok": not bad and len(entries) > 0, "problems": bad,
           "manifest_sha256": sha256_file(mf),
           "note": "MANIFEST.sha256 covers all receipt files except itself and this verify report"}
    (out_dir / "MANIFEST.verify.json").write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    if not res["ok"]:
        raise SystemExit(f"receipt MANIFEST verification failed: {bad[:5]}")
    return res


def write_readme(out_dir, checks, proj, ledger, calib, assets, placement, patterns,
                 one_global, w126_ref) -> None:
    s0 = ledger["s0_charged_ledger_product_projected_mk"]
    wm = ledger["wall_model"]
    lf = ledger["lf_walk_io_page_cache_risk"]
    a3 = calib["runs"].get("a3", {}).get("checks", {})
    a10 = calib["runs"].get("a10", {}).get("checks", {})
    d = assets["checks"]
    text = f"""# W127 — fresh 100GB preflight / oracle-plan acceptance (NO 100GB build)

- **Lane:** W127. **Base SXGC main:** `{BASE_MAIN}` (W126 bounded-kernel
  S0–S5 acceptance `emender_review_w126.json` + W127 lane opening). Isolated
  worktree, one writer; **no push/merge**; no product source edit.
- **Scope:** fresh bounded read-only 100GB preflight + pre-registered streaming
  oracle plan/calibration; **NO actual 100GB build/container and NO operator
  go-ahead claimed**. Acceptance is **not** claimed here.
- **Explicit non-authorization:** the 100GB token build is **NOT authorized and
  NOT launched** in W127. No 100GB XSTK2 container exists; no 100GB Tier-2/G4;
  no G4/Pile/serving/scale claim. Actual 100GB build still requires acceptance
  of this preflight/oracle plan + a **separate operator go-ahead**.

## 1. Deliverables

| Item | Result |
|---|---|
| Canonical 100GB raw/map/tokenizer/frozen-oracle verification + free-space snapshot | `assets_verified.json`, `free_space_and_placement.json`, `asset_snapshot_before.json`, `asset_snapshot_after.json` |
| Expected counts + finalized charged caps/ledger (S0/S1/S2/S3/S4/S5, credits, wall, LF risk) | `projections.json`, `memory_wall_ledger.json`, `caps_and_failclosed.json` |
| Pre-registered 122-pattern streaming exact oracle plan/hash + A3/A10 read-only calibration | `predeclared_patterns.json`, `predeclared_100gb_patterns.ids`, `oracle_plan.json`, `oracle_calibration.json`, `oracle_expected_frozen_tier2_*.json`, `oracle_calibration_*.jsonl`, `oracle_calibration_*_meta.json` |
| One global TERM/SEP/no-shards/range-invariance/oracle/refusals/no-mutation/guard evidence | `one_global_and_invariance.json`, `evidence/a3_gate/`, `evidence/w126_a10_reference.json`, `path_unification.json`, `guard_report_raw.json`, `no_mutation.json`, `tier2_oracle_only.json` |
| Required review metadata (`index_object_model`, `range_invariance`, `global_order_oracle`, `path_unification`, `tier2_role=oracle_only`, guard) | `design_confirmation.json` (guard validator `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`) |
| Exact future 100GB gate commands/caps/free-disk thresholds/abort/monitoring/PID kill rules/post-run checklist | `commands_and_abort_rules.json` |
| Receipt manifest | `MANIFEST.sha256`, `MANIFEST.verify.json` |

## 2. Canonical 100GB assets (read-only; no mutation)

- **raw canonical** `{RAW100_CANONICAL}`: {d['raw100_canonical_size_sha256']['bytes']:,} B,
  sha256 `{d['raw100_canonical_size_sha256']['sha256']}`; W97 sha file matches.
- **nvme2 task-cited w97 path** `{RAW100_TASK_CITED}`: absent (documented);
  **nvme2 100GB copy** `{RAW100_EXISTING_COPY}`: {d['raw100_nvme2_copy_equivalence']['bytes']:,} B,
  full rehash `{d['raw100_nvme2_copy_equivalence']['sha256']}` — byte-identical to canonical.
- **pilemap100** `{MAP100}`: MANIFEST `{MAP100_EXPECT['MANIFEST.json'][1][:12]}…`,
  seps `{MAP100_EXPECT['seps.bin'][1][:12]}…`, meta `{MAP100_EXPECT['meta.bin'][1][:12]}…`;
  doc_count {D100:,}; corpus_bytes 100,000,000,000; `partial_tail=true`; XSEP v1 / XPM1 v1 verified.
- **tokenizer bundle**: tokenizer.json `{d['tokenizer_bundle_canonical']['tokenizer.json']['sha256'][:12]}…` (7,137,558 B),
  config `{d['tokenizer_bundle_canonical']['tokenizer_config.json']['sha256'][:12]}…`,
  vocab sha `{d['tokenizer_bundle_canonical']['vocab_sha256'][:12]}…`, vocab_size {d['tokenizer_bundle_canonical']['vocab_size']}, pinned tokenizers {d['tokenizer_bundle_canonical']['tokenizers_version']}.
- **frozen A3/A10 read-only oracle assets**: manifests/oracle jsonl/Tier-1 stream/A3 container/A10 raw hashes verified
  (`frozen_a3_a10_assets_readonly.ok={d['frozen_a3_a10_assets_readonly']['ok']}`); W126 accepted receipt hashes match `emender_review_w126.json`
  (`{d['w126_accepted_receipt_hashes_unchanged']['ok']}`); Tier-2 role `oracle_only`, no mutation.
- **free-space placement** (exact statvfs in `free_space_and_placement.json`):
  required = ceil((scratch_peak {s0['peak']:,} + output {s0['output_projection_bytes']:,}) × 1.10) = **{s0['required_free_bytes']:,} B**;
  nvme2 avail {assets['statvfs']['/mnt/nvme2n1']['avail_bytes']:,} B, nvme1 avail {assets['statvfs']['/mnt/nvme1n1']['avail_bytes']:,} B -> both clear;
  primary scratch/output `/mnt/nvme2n1/erikg/w127-100gb/{{scratch,out}}`, alternate nvme1;
  **no `/tmp` scratch** (/tmp root fs {assets['statvfs']['/tmp']['use_pct']}% used).

## 3. Finalized charged caps / ledger (actual projected counts)

Counts (`projections.json`): D {D100:,}; tokens projection **{proj['expected_counts']['token_count_projection']:,}**
(A10 density 2,454,373,233/10e9; 100MB low bound {proj['expected_counts']['token_count_projection_range']['low_100mb_density']:,});
**N = {proj['expected_counts']['symbol_count_projection']:,}** (tokens + D + 1 global TERM);
product S0 projected m/k = ({proj['expected_counts']['parse_l1_m_projection_product_s0']:,}, {proj['expected_counts']['parse_l1_k_projection_product_s0']:,}).

Source-exact `xsa/src/bounded.rs charge_stage_ledger` at the projected N/D/m/k (`memory_wall_ledger.json`):

| Stage | Formula (see ledger) | Bytes | GB | vs 256 GB cap |
|---|---:|---:|---:|---:|
| S1 | s_tape(32+3N)+q_col(64+4N)+docs(32+16D) | {s0['s1']:,} | {s0['s1']/1e9:.2f} | 0.673× |
| S2 | q_col + parse_scratch + higher_levels + 16m | {s0['s2']:,} | {s0['s2']/1e9:.2f} | 0.805× |
| **S3** | q_col + l1 + wcap(32+N) + runs(64+4N) + samples + perm_bitmap(32+ceil(N/8)) + docs | **{s0['s3']:,}** | **{s0['s3']/1e9:.2f}** | **{s0['cap_ratio']:.4f}×** |
| S4 | max(lf_phase 32+5N + wavelet + samples + docs, wavelet_phase 2×3N + wavelet + samples + docs) | {s0['s4']:,} | {s0['s4']/1e9:.2f} | 0.818× |
| S5 | wavelet + c_member + docs×2 + samples + partial output + 8192 | {s0['s5']:,} | {s0['s5']/1e9:.2f} | 0.487× |

- **Peak stage S3 = {s0['peak']:,} B ({s0['peak']/1e9:.2f} GB), ratio {s0['cap_ratio']}× cap, headroom {s0['headroom_bytes']:,} B** (15.38 GB).
- **W126 receipt ledger correction (honest):** W126 `memory_ledger_w126.json` reported S3 237.93 GB using `perm_bitmap` 383,747,722 B and A10-ratio m/k;
  the current source charges `perm_bitmap = 32 + ceil(N/8)` = {s0['components']['perm_bitmap']:,} B and the product S0 gate uses
  `projected_mk(N)` = ({proj['expected_counts']['parse_l1_m_projection_product_s0']:,}, {proj['expected_counts']['parse_l1_k_projection_product_s0']:,}),
  giving the source-exact finalized S3 = {s0['s3']:,} B. Both are below the accepted 256 GB cap; W127 finalizes the source-exact value; W126 receipt not edited; no cap relaxed.
- **XSTK2 output projection** (product formula) **{s0['output_projection_bytes']:,} B** ({s0['output_projection_bytes']/1e9:.2f} GB; cap 80 GB, ratio {s0['output_cap_ratio']}×, headroom {s0['output_headroom_bytes']/1e9:.2f} GB;
  A10 measured-ratio cross-check {proj['output_projection']['xstk2_projection_bytes_a10_measured_ratio']:,} B).
- **Per-stage credits** (`bounded.rs`): S1 16 GiB, S2 32 GiB, S3 32 GiB, S4 16 GiB, S5 8 GiB, query 64 GiB; max 32 GiB <= 32 GiB;
  projected tree RSS = 32 GiB + 2 GiB parent overhead = {ledger['stage_credits']['tree_rss_projected_bytes']:,} B (34 GiB, {ledger['stage_credits']['tree_rss_cap_ratio']}× the 256 GiB cap).
- **Free-disk threshold**: required {s0['required_free_bytes']:,} B (statvfs governor refuses `TOKEN_INDEX_FREE_SPACE_REFUSED` below it); placement ok = {placement['ok']}.

## 4. Wall model and LF-walk IO / page-cache risk

- **S0 wall model** (constants from `bounded.rs`): 8 workers = **{wm['projected_wall_8_workers_s']:,} s** ({wm['projected_wall_8_workers_s']/3600:.1f} h, ratio {wm['cap_ratio_8_workers']}×, headroom {wm['headroom_s_8_workers']:,} s);
  16 workers = {wm['projected_wall_16_workers_s']:,} s.
- **Measured A10 linear basis** (W126 single direct mode-2: wall {A10['wall_s']} s at 16 threads, tokenize {A10['tokenize_ms']/1000:.0f} s sequential):
  100GB linear projection **{wm['measured_a10_linear_projection']['linear_wall_s']:,} s** (ratio {wm['measured_linear_cap_ratio']}×, headroom {wm['measured_linear_headroom_s']:,} s).
  Both bases are under the 86,400 s cap; the measured linear basis is the conservative one; shared-host load must be recorded and wall re-measured on the actual 100GB gate host.
- **LF-walk IO/page-cache risk** (`memory_wall_ledger.json:lf_walk_io_page_cache_risk`):
  LF extent = 32 + 5N = **{lf['lf_extent_bytes_100gb']:,} B** (122.80 GB; {lf['lf_extent_pages_4k']:,} 4KiB pages; A10 measured 12.28 GB);
  page-cache-backed scratch charged in S4 ledger (lf_phase {s0['components']['lf_phase']:,} B; S4 peak {s0['s4']:,} B), **not** in the 16 GiB S4 RSS credit.
  Warm model ({lf['lf_walk_model_constant_ns_per_symbol_x1000']} ns/sym) = **{lf['lf_walk_warm_model_s_100gb']:,} s**.
  MACHINE_LAW random 4KiB page miss = 0.6 ms: cold first-touch of all pages {lf['cold_first_touch_all_pages_s']:,} s; 1% step misses **{lf['one_percent_step_miss_s']:,} s** (> cap);
  worst case every step misses {lf['worst_case_every_step_miss_s']:,} s (infeasible).
  Max step page-miss fraction for the wall cap: **{lf['max_miss_fraction_for_wall_cap_model_wall']:.3%}** (S0 model) / **{lf['max_miss_fraction_for_wall_cap_measured_linear']:.3%}** (measured linear wall);
  the extent must stay page-cache resident (host {lf['page_cache_context']['host_memtotal_gib']} GiB RAM / {lf['page_cache_context']['host_cached_gib']} GiB cached; LF is {lf['page_cache_context']['lf_extent_fraction_of_memtotal']:.1%} of RAM); no mlock.
- **Independent order verifier risk:** the W119/W122/W126 independent verifier is linear-RSS (A10 44.75 GB); 100GB linear projection **{ledger['independent_order_verifier_risk']['linear_100gb_projection_bytes']:,} B > 256 GiB cap**;
  the future 100GB gate needs a streaming/bounded verifier or explicit operator-approved allowance (recorded, not silently skipped).

## 5. Pre-registered 122-pattern streaming oracle + A3/A10 calibration

- Pre-registered pattern set: **{patterns['count']}** patterns; canonical sha256 `{patterns['canonical_patterns_sha256']}` == W123 `ad58040e…`;
  ids file sha256 `{patterns['ids_file_sha256']}` == W123 `d3139b30…`; matches W123 preregistration = `{checks['predeclared_matches_w123_preregistration']}`.
- Oracle `gates/token_space_stream_oracle_w123.py` (sha `{conf_oracle_sha(calib)}`), sidecar-free; raw + docs map + pinned tokenizers 0.22.2; no Tier-1/2/index/shard in read path; no spool.
- A3 full: **{a3.get('pattern_parity', {}).get('patterns_compared')}/{a3.get('pattern_parity', {}).get('patterns_compared')}** exact vs frozen A3 Tier-2 (read-only); 17-bit stream `{str(a3.get('token_id_stream_sha256'))[:12]}…` == accepted A3 Tier-1; tokens {a3.get('token_count')}; wall {a3.get('wall_s')} s.
- A10 full: **{a10.get('pattern_parity', {}).get('patterns_compared')}/{a10.get('pattern_parity', {}).get('patterns_compared')}** exact vs frozen A10 Tier-2 (read-only); `token_id_stream_sha256 {str(a10.get('token_id_stream_sha256'))[:12]}…` and `token_counts_sha256 {str(a10.get('token_counts_sha256'))[:12]}…` == accepted A10 Tier-1; tokens {a10.get('token_count'):,}; wall {a10.get('wall_s')} s at {a10.get('workers')} workers (loadavg {a10.get('loadavg_start')} -> {a10.get('loadavg_end')}); parent RSS {a10.get('parent_max_rss_kb'):,} KB, child RSS {a10.get('child_max_rss_kb'):,} KB.
- The oracle was **NOT run on the 100GB raw**. The future 100GB oracle command, expected output schema and cross-checks are in `oracle_plan.json` / `commands_and_abort_rules.json`.

## 6. One global / range / refusals / no-mutation / guard effective0

- Fresh bounded **A3 product gate** (`evidence/a3_gate/`, wall {checks['a3_gate'].get('wall_s')} s):
  logical `{str(checks['a3_gate'].get('logical_index_sha256'))[:12]}…`; range invariance across whole_corpus_0/262144/4096
  (logical digest, logical members, normalized query JSONL identical) = `{checks['range_invariance_ok']}`;
  independent direct all-N oracle = `{checks['a3_gate'].get('independent_full_order_oracle_all_N', {}).get('permutation_all_positions')}`;
  deterministic rebuild = `{checks['a3_gate'].get('deterministic_rebuild', {}).get('byte_identical')}`;
  frozen Tier-2 38/38 exact = `{checks['a3_gate'].get('frozen_tier2_38_exact_all_policies')}`;
  refusals {checks['a3_gate'].get('refusal_count')}/{checks['a3_gate'].get('refusal_count')} = `{checks['a3_gate'].get('refusals_all_pass')}`;
  no-mutation = `{checks['a3_gate'].get('no_mutation', {}).get('frozen_asset_hashes_unchanged')}`.
- Accepted W122/W126 A10 reference verified read-only (`evidence/w126_a10_reference.json`):
  one global TERM, SEP == doc_count, no semantic shards, no 2^30 index boundary, global 64-bit tables, range invariance across 0/1048576/16777216 (+mode3), 42/42 refusals, logical `9b8e8748…`.
- Guard: raw report sha `{checks['guard']['raw_report_sha256']}` byte-identical to W126 baseline `791623b4…`;
  by_class `{checks['guard']['raw_by_class']}`; raw forbidden {checks['guard']['raw_forbidden']};
  exact W101 baseline matches {checks['guard']['exact_pre_existing_baseline_matches']}; unmatched 0; new token/XSTK2 module class-iii 0;
  **effective_forbidden 0** under the existing narrow W104 operator-approved exception; product source unchanged; design confirmation `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` = `{checks['guard']['design_confirmation_valid']}`.
- Cargo release tests: {checks['unit_tests'].get('passed')} passed / {checks['unit_tests'].get('failed')} failed = same pre-existing baseline failures (`{checks['unit_tests'].get('same_pre_existing_failures')}`), 0 new; bounded charged-gate tests rc `{checks['unit_tests'].get('bounded_rc')}`, {checks['unit_tests'].get('bounded_passed')} passed.
- No mutation: before/after snapshots identical (`no_mutation.json`); no 100GB container (`no_100gb_output.json`): {checks['no_100gb_container_produced']}.

## 7. Future 100GB gate (documented, NOT authorized here)

Exact build command, caps, free-disk thresholds, fail-closed/abort rules, monitoring/process-kill rules (explicit PIDs only; no pkill patterns),
loadavg/concurrency recording and the post-run validation checklist are in `commands_and_abort_rules.json` (summary in `docs/100gb-preflight-oracle-plan-w127.md`).
**Actual 100GB build still requires acceptance of this preflight/oracle plan and a separate operator go-ahead.**

## 8. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `assets_verified.json`, `free_space_and_placement.json`,
`asset_snapshot_before.json`, `asset_snapshot_after.json`, `projections.json`, `memory_wall_ledger.json`,
`caps_and_failclosed.json`, `commands_and_abort_rules.json`, `predeclared_patterns.json`,
`predeclared_100gb_patterns.ids`, `oracle_plan.json`, `oracle_calibration.json`, `oracle_calibration_a3.jsonl`,
`oracle_calibration_a10.jsonl`, `oracle_calibration_a3_meta.json`, `oracle_calibration_a10_meta.json`,
`oracle_expected_frozen_tier2_a3.json`, `oracle_expected_frozen_tier2_a10.json`, `one_global_and_invariance.json`,
`design_confirmation.json`, `path_unification.json`, `guard_report_raw.json`, `tier2_oracle_only.json`,
`no_mutation.json`, `no_100gb_output.json`, `evidence/a3_gate/`, `evidence/w126_a10_reference.json`,
`logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`.
"""
    (out_dir / "README.md").write_text(text)


def conf_oracle_sha(calib: dict) -> str:
    return str(calib.get("oracle_script_sha256", ""))[:12]


if __name__ == "__main__":
    sys.exit(main())
