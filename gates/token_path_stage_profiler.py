#!/usr/bin/env python3
"""Bounded token-path stage profiler and benchmark harness (W131-P5; gate-only).

This module drives the ordinary product CLI (`xsa token-build` / `xsa token-view`)
on bounded corpora or pre-existing read-only containers and measures, per stage:
wall time, user/system CPU, average thread occupancy, tree RSS/PSS, corrected
scratch extents (the W125 union of directory-walk files, open fds and mapped
extents), page faults, rchar/wchar and read_bytes/write_bytes.

It makes no product-source changes, does not touch the live 100GB gate root or
its scratch, and only allows scratch/output under `/mnt/nvme2n1/erikg/w131-p5-*`
or `/mnt/nvme1n1/erikg/w131-p5-*` (never `/tmp`).  The current token format is
XSTK3 (virtual-END tape + DocumentTable, no stored SEP/TERM); the old XSTK2
pins/paths remain historical only.

Reuse: the process-tree accounting and `/usr/bin/time -v` parsing patterns come
from `gates/w119_build_run.py` (W119/W125 accepted build monitor).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gates"))
import w119_build_run as br  # noqa: E402

TOKENIZER_JSON = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")

A3_RAW = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin")
A3_MAP = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map")
M100_RAW = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw")
M100_MAP = Path("/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map")
A10_RAW = Path("/mnt/nvme2n1/erikg/pf-10gb.txt")
A10_MAP = Path("/mnt/nvme2n1/erikg/emend/real/qa/pilemap10")
# XSTK3 regenerated A3/100MB logical pins (old XSTK2 pins are retired as
# format pins; an A10/10GB XSTK3 pin requires a separately authorized build).
LOGICAL_PINS = {
    "a3": "48ae06cbe8a5886e28e50bc0876d741012e691c593c0ed499cfc977890e3399b",
    "100m": "06529f021f3ae45954a2172c463c51d1a8119a9b52fa0c66ae3d9170021c82e6",
}

GATE_ROOT_PREFIX = "/mnt/nvme2n1/erikg/xstk2-100gb-gate"
ALLOWED_WORK_ROOTS = ("/mnt/nvme2n1/erikg/w131-p5-", "/mnt/nvme1n1/erikg/w131-p5-")

PHASE_ORDER = [
    "S1_pre",
    "S1_tokenize",
    "S1_finish",
    "S2_pfp",
    "S3_prelude",
    "S3_expand_main",
    "S4_wavelet",
    "S4_inverse",
    "S5_pack",
    "S6_validate",
    "S7_publish_out_hash",
]

CUM_KEYS = (
    "utime", "stime", "minflt", "majflt",
    "rchar", "wchar", "syscr", "syscw", "read_bytes", "write_bytes",
)
CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def assert_safe_work_dir(path: Path) -> None:
    """Refuse /tmp, the live 100GB gate root, or any path outside the lane roots."""
    resolved = str(path.resolve()) if path.exists() else str(path.absolute())
    if resolved == "/tmp" or resolved.startswith("/tmp/"):
        raise SystemExit(f"refusing /tmp scratch: {resolved}")
    if resolved == GATE_ROOT_PREFIX or resolved.startswith(GATE_ROOT_PREFIX):
        raise SystemExit(f"refusing live 100GB gate root path: {resolved}")
    if not any(resolved.startswith(root) for root in ALLOWED_WORK_ROOTS):
        raise SystemExit(
            f"work path must be under one of {ALLOWED_WORK_ROOTS}: {resolved}"
        )


def _num(value: str):
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return float(value)
        except (TypeError, ValueError):
            return value


def _typed_kv(line: str, int_keys=(), float_keys=()) -> dict:
    raw = br.parse_kv(line)
    out = {"raw": raw}
    for k, v in raw.items():
        if k in int_keys:
            try:
                out[k] = int(v)
            except ValueError:
                out[k] = v
        elif k in float_keys:
            try:
                out[k] = float(v)
            except ValueError:
                out[k] = v
        else:
            out[k] = _num(v)
    return out


# --------------------------------------------------------------- stderr parsing

def parse_build_stderr(text: str) -> dict:
    """Parse the product build's stage telemetry and PFP helper lines."""
    out = {
        "open": {},
        "plan": {},
        "stats": {},
        "budget": [],
        "pfp_id_parse": [],
        "pfp_gather": [],
        "pfp_lift_time": [],
        "pfp_lift_lanes": [],
        "pfp_lift": [],
        "pfp_lift_buckets": [],
    }
    for line in text.splitlines():
        if line.startswith("TOKEN_BUILD_OPEN "):
            out["open"] = br.parse_kv(line)
        elif line.startswith("TOKEN_BUILD_PLAN "):
            out["plan"] = br.parse_kv(line)
        elif line.startswith("TOKEN_BUILD_STATS "):
            out["stats"] = br.parse_kv(line)
        elif line.startswith("TOKEN_BUILD_BUDGET "):
            out["budget"].append(_typed_kv(line))
        elif line.startswith("PFP_ID_PARSE "):
            rec = _typed_kv(
                line,
                int_keys=(
                    "symbols", "count_passes", "trigger_scans", "occurrences",
                    "words", "owned_offsets", "record_bytes", "target_records",
                    "max_residual", "external_merge_passes", "scratch_peak",
                    "scratch_final", "scratch_over", "workers", "root_workers",
                ),
                float_keys=("scan_s", "root_s", "radix_s", "gather_s", "name_s"),
            )
            rec["section_sum_s"] = sum(
                float(rec.get(k, 0.0))
                for k in ("scan_s", "root_s", "radix_s", "gather_s", "name_s")
            )
            out["pfp_id_parse"].append(rec)
        elif line.startswith("PFP_GATHER "):
            rec = _typed_kv(
                line,
                int_keys=(
                    "pages_touched", "page_faults_maj", "text_accesses",
                    "corpus_sweeps", "tied_keys", "tied_occurrences",
                    "tail_bytes", "tail_budget", "tail_spill_bytes",
                    "spill_operand_accesses", "spill_operand_bytes",
                    "occurrences_gathered", "gathered_bytes", "bytes_read_at_start",
                    "bytes_read_at_end", "bytes_written", "corpus_bytes",
                ),
                float_keys=("amplification",),
            )
            out["pfp_gather"].append(rec)
        elif line.startswith("PFP_LIFT_TIME "):
            out["pfp_lift_time"].append(
                _typed_kv(
                    line,
                    int_keys=("waves", "team_sum", "expand_team_sum",
                              "expand_lanes_max", "ranges", "slots", "extent",
                              "workers"),
                    float_keys=("view", "count", "plan", "route", "sort",
                                "expand", "finish", "total"),
                )
            )
        elif line.startswith("PFP_LIFT_LANES "):
            out["pfp_lift_lanes"].append(
                _typed_kv(
                    line,
                    int_keys=("wave", "requested", "lanes", "slots", "ranges",
                              "wave_units", "nonempty_lanes", "expand_lanes",
                              "expand_team"),
                    float_keys=("lane_wall_max", "lane_wall_mean", "sort_wall",
                                "expand_wall"),
                )
            )
        elif line.startswith("PFP_LIFT_BUCKETS "):
            out["pfp_lift_buckets"].append(
                _typed_kv(
                    line,
                    int_keys=("buckets", "block_slots", "batch_slots",
                              "placement_bytes", "buffer_bytes", "packed_bytes"),
                )
            )
        elif line.startswith("PFP_LIFT "):
            out["pfp_lift"].append(
                _typed_kv(
                    line,
                    int_keys=(
                        "lower", "upper", "words", "ranges", "slots", "counted",
                        "routed", "ordered", "shared_groups", "ranks",
                        "posting_bytes", "array_bound", "lower_resident_bytes",
                        "slab_pages", "slab_pages_needed", "slab_complete",
                        "slab_evictions", "slab_reloads",
                    ),
                )
            )
    return out


def derive_build_stage_attribution(parsed: dict) -> dict:
    """Exact product-counter attribution plus the S2/S4 split.

    Product counters give exact S1 tokenize (`tokenize_ms`), S3 (`expansion_ms`),
    S5 (`pack_ms`) and S6 (`index_validation_ms`).  `expansion_total_ms` is
    S2+S3+S4; the S2 tool-clock sum (PFP parse sections + lift totals) is a
    lower bound on S2, so `S4 = expansion_total - S3 - S2_tool` is an upper
    bound within the small process-spawn overhead.
    """
    stats = parsed["stats"]
    if not stats:
        return {}
    wall = float(stats.get("wall_s", 0.0))
    tokenize_s = float(stats.get("tokenize_ms", 0.0)) / 1000.0
    expansion_total_s = float(stats.get("expansion_total_ms", 0.0)) / 1000.0
    s3_expansion_s = float(stats.get("expansion_ms", 0.0)) / 1000.0
    pack_s = float(stats.get("pack_ms", 0.0)) / 1000.0
    validation_s = float(stats.get("index_validation_ms", 0.0)) / 1000.0
    parse_sections_s = sum(
        r["section_sum_s"] for r in parsed.get("pfp_id_parse", [])
    )
    lift_total_s = sum(
        float(r.get("total", 0.0)) for r in parsed.get("pfp_lift_time", [])
    )
    s2_tool_s = parse_sections_s + lift_total_s
    s4_derived_s = max(0.0, expansion_total_s - s3_expansion_s - s2_tool_s)
    other_residual_s = wall - (
        tokenize_s + expansion_total_s + pack_s + validation_s
    )
    lift_expand_s = sum(
        float(r.get("expand", 0.0)) for r in parsed.get("pfp_lift_time", [])
    )
    lifts = parsed.get("pfp_lift_time", [])
    largest_lift = max(lifts, key=lambda r: float(r.get("total", 0.0))) if lifts else {}
    p1_parse = parsed["pfp_id_parse"][0] if parsed.get("pfp_id_parse") else {}
    p1_gather = parsed["pfp_gather"][0] if parsed.get("pfp_gather") else {}
    share = (lambda v: (v / wall) if wall > 0 else 0.0)
    return {
        "wall_s": wall,
        "S1_tokenize_s": tokenize_s,
        "S1_tokenize_share": share(tokenize_s),
        "S1_other_residual_s": other_residual_s,
        "S1_other_residual_share": share(other_residual_s),
        "S2_pfp_tool_clock_s_lower_bound": s2_tool_s,
        "S2_parse_sections_s": parse_sections_s,
        "S2_lift_total_s": lift_total_s,
        "S2_lift_expand_s": lift_expand_s,
        "S2_largest_lift": {
            "total_s": float(largest_lift.get("total", 0.0)),
            "expand_s": float(largest_lift.get("expand", 0.0)),
            "sort_s": float(largest_lift.get("sort", 0.0)),
            "route_s": float(largest_lift.get("route", 0.0)),
            "waves": largest_lift.get("waves"),
            "expand_lanes_max": largest_lift.get("expand_lanes_max"),
            "slots": largest_lift.get("slots"),
            "extent": largest_lift.get("extent"),
            "ranges": largest_lift.get("ranges"),
        },
        "S2_p1_parse": {
            "symbols": p1_parse.get("symbols"),
            "gather_s": p1_parse.get("gather_s"),
            "scan_s": p1_parse.get("scan_s"),
            "root_s": p1_parse.get("root_s"),
            "radix_s": p1_parse.get("radix_s"),
            "name_s": p1_parse.get("name_s"),
            "section_sum_s": p1_parse.get("section_sum_s"),
            "workers": p1_parse.get("workers"),
            "root_workers": p1_parse.get("root_workers"),
        },
        "S2_p1_gather_tail_bytes": p1_gather.get("tail_bytes"),
        "S2_p1_gather_tied_occurrences": p1_gather.get("tied_occurrences"),
        "S2_p1_gather_page_faults_maj": p1_gather.get("page_faults_maj"),
        "S3_expand_s": s3_expansion_s,
        "S4_wavelet_lf_derived_s": s4_derived_s,
        "S4_wavelet_lf_derived_share": share(s4_derived_s),
        "S5_pack_s": pack_s,
        "S6_validate_s": validation_s,
        "S3_5_6_share": share(s3_expansion_s + pack_s + validation_s),
        "symbols": _num(stats.get("symbol_count", 0)),
        "tokens": _num(stats.get("tokens", 0)),
        "docs": _num(stats.get("docs", 0)),
        "ns_per_symbol": {
            "S1_tokenize": 1e9 * tokenize_s / max(1.0, float(stats.get("symbol_count", 0) or 1)),
            "S2_pfp_tool": 1e9 * s2_tool_s / max(1.0, float(stats.get("symbol_count", 0) or 1)),
            "S3_expand": 1e9 * s3_expansion_s / max(1.0, float(stats.get("symbol_count", 0) or 1)),
            "S4_wavelet_lf": 1e9 * s4_derived_s / max(1.0, float(stats.get("symbol_count", 0) or 1)),
            "S5_pack": 1e9 * pack_s / max(1.0, float(stats.get("symbol_count", 0) or 1)),
            "S6_validate": 1e9 * validation_s / max(1.0, float(stats.get("symbol_count", 0) or 1)),
        },
    }


def parse_query_stderr(text: str) -> dict:
    out = {"open": {}, "stats": {}, "per_pattern": []}
    for line in text.splitlines():
        if line.startswith("TOKEN_VIEW_OPEN "):
            out["open"] = br.parse_kv(line)
        elif line.startswith("TOKEN_VIEW_STATS "):
            out["stats"] = br.parse_kv(line)
        elif line.startswith("TOKEN_VIEW_INDEX_QUERY "):
            out["per_pattern"].append(_typed_kv(
                line,
                int_keys=(
                    "pattern_id", "global_index_queries", "global_interval_rows",
                    "distinct_symbols", "wavelet_rank_steps", "sa_samples_used",
                    "token_lf_steps", "max_token_lf_steps", "rows_located",
                    "document_table_touches", "support", "sidecar_rank_calls",
                    "sidecar_token_reads",
                    "query_us_cold", "query_us_warm",
                ),
                float_keys=(),
            ))
    return out


def derive_query_profile(parsed: dict, time_v: dict | None = None) -> dict:
    stats = parsed.get("stats", {})
    opn = parsed.get("open", {})
    query_s = float(stats.get("query_total_ms", 0.0)) / 1000.0
    startup_s = float(stats.get("startup_ms", opn.get("startup_ms", 0.0))) / 1000.0
    open_s = float(stats.get("index_open_validation_ms",
                             opn.get("index_open_validation_ms", 0.0))) / 1000.0
    docs_tokenized = int(stats.get("direct_docs_tokenized", 0) or 0)
    tokens_read = int(stats.get("direct_tokens_read", 0) or 0)
    out = {
        "query_total_s": query_s,
        "index_open_validation_s": open_s,
        "startup_s": startup_s,
        "span_source_open_s": max(0.0, startup_s - open_s),
        "direct_docs_tokenized": docs_tokenized,
        "direct_tokens_read": tokens_read,
        "tokens_per_s_retokenize": (
            tokens_read / query_s if query_s > 0 and tokens_read > 0 else 0.0
        ),
        "docs_per_s_retokenize": (
            docs_tokenized / query_s if query_s > 0 and docs_tokenized > 0 else 0.0
        ),
        "query_rss_kb": _num(stats.get("max_rss_kb", 0)),
    }
    if time_v:
        out["time_v"] = time_v
        wall = float(time_v.get("wall_s", 0.0) or 0.0)
        if wall > 0:
            out["retokenize_wall_share"] = query_s / wall
    return out


# --------------------------------------------------------------- sampler core

def _descendant_pids(root_pid: int) -> list[int]:
    """Targeted process-tree walk via /proc/<pid>/task/*/children."""
    pids: list[int] = []
    seen: set[int] = set()
    stack = [root_pid]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        pids.append(pid)
        taskdir = f"/proc/{pid}/task"
        try:
            tids = os.listdir(taskdir)
        except OSError:
            continue
        for tid in tids:
            try:
                with open(f"{taskdir}/{tid}/children", "r") as fh:
                    txt = fh.read()
            except OSError:
                continue
            for tok in txt.split():
                try:
                    child = int(tok)
                except ValueError:
                    continue
                if child not in seen:
                    stack.append(child)
    return pids


def _read_pid(pid: int, want_pss: bool = True) -> dict | None:
    try:
        with open(f"/proc/{pid}/stat", "r") as fh:
            data = fh.read()
    except OSError:
        return None
    lp = data.find("(")
    rp = data.rfind(")")
    if lp < 0 or rp < 0:
        return None
    comm = data[lp + 1:rp]
    rest = data[rp + 2:].split()
    if len(rest) < 18:
        return None
    try:
        rec = {
            "comm": comm,
            "state": rest[0],
            "pgrp": int(rest[2]),
            "minflt": int(rest[7]),
            "majflt": int(rest[9]),
            "utime": int(rest[11]),
            "stime": int(rest[12]),
            "threads": int(rest[17]),
        }
    except (ValueError, IndexError):
        return None
    try:
        with open(f"/proc/{pid}/statm", "r") as fh:
            parts = fh.read().split()
        rec["rss_kb"] = int(parts[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except (OSError, ValueError, IndexError):
        rec["rss_kb"] = 0
    rec["pss_kb"] = 0
    if want_pss:
        try:
            with open(f"/proc/{pid}/smaps_rollup", "r") as fh:
                for line in fh:
                    if line.startswith("Pss:"):
                        rec["pss_kb"] = int(line.split()[1])
                        break
        except (OSError, ValueError):
            pass
    io = {k: 0 for k in ("rchar", "wchar", "syscr", "syscw",
                         "read_bytes", "write_bytes")}
    try:
        with open(f"/proc/{pid}/io", "r") as fh:
            for line in fh:
                k, v = line.split(":", 1)
                if k in io:
                    io[k] = int(v.strip())
    except (OSError, ValueError):
        pass
    rec.update(io)
    return rec


def _scratch_extents_for_pids(pids: list[int], scratch_dir: Path) -> dict:
    """Corrected true-extent scratch union (mirrors w119_build_run semantics).

    Keyed by (st_dev, st_ino): union of live directory-walk files, open fds
    (including `(deleted)`) and file-backed mappings (including `(deleted)`).
    """
    if scratch_dir is None or not scratch_dir.exists():
        return {"total_bytes": 0, "dir_walk_bytes": 0,
                "unlinked_or_mapped_extra_bytes": 0, "extent_count": 0}
    root = str(scratch_dir.resolve()).rstrip("/")
    walk = br._scratch_files_index(scratch_dir)
    extents = dict(walk)
    mapped: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for pid in pids:
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            fds = []
        for fd in fds:
            link = f"/proc/{pid}/fd/{fd}"
            try:
                target = os.readlink(link)
            except OSError:
                continue
            if not target.startswith("/") or not br._scratch_under(target, root):
                continue
            try:
                st = os.stat(link)
            except OSError:
                continue
            if not (st.st_mode & 0o170000) == 0o100000:  # S_ISREG
                continue
            key = (st.st_dev, st.st_ino)
            extents[key] = max(extents.get(key, 0), st.st_size)
        try:
            with open(f"/proc/{pid}/maps", "r") as fh:
                maps_txt = fh.read()
        except OSError:
            maps_txt = ""
        for line in maps_txt.splitlines():
            parts = line.split(None, 5)
            if len(parts) < 6:
                continue
            rng, _perms, _off, dev_hex, ino_s, pathname = parts
            if not pathname.startswith("/") or not br._scratch_under(pathname, root):
                continue
            try:
                lo_s, hi_s = rng.split("-")
                lo, hi = int(lo_s, 16), int(hi_s, 16)
                ino = int(ino_s)
                maj_s, min_s = dev_hex.split(":")
                dev = os.makedev(int(maj_s, 16), int(min_s, 16))
            except (ValueError, OSError):
                continue
            mapped.setdefault((dev, ino), []).append((lo, hi))
    for key, spans in mapped.items():
        spans.sort()
        total = 0
        cur_lo, cur_hi = spans[0]
        for lo, hi in spans[1:]:
            if lo <= cur_hi:
                cur_hi = max(cur_hi, hi)
            else:
                total += cur_hi - cur_lo
                cur_lo, cur_hi = lo, hi
        total += cur_hi - cur_lo
        extents[key] = max(extents.get(key, 0), total)
    dir_walk = sum(walk.values())
    total = sum(extents.values())
    return {
        "total_bytes": total,
        "dir_walk_bytes": dir_walk,
        "unlinked_or_mapped_extra_bytes": max(0, total - dir_walk),
        "extent_count": len(extents),
    }


def _file_state(scratch: Path | None, out_path: Path | None, container: Path | None = None) -> dict:
    def size(p: Path) -> int | None:
        try:
            return p.stat().st_size
        except OSError:
            return None

    def mtime(p: Path) -> int | None:
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return None

    fs: dict = {}
    if scratch is not None:
        q = scratch / "Q.ids"
        s = scratch / "S.pak"
        s3 = scratch / "s3"
        s4 = scratch / "s4"
        fs.update({
            "S_pak_exists": s.exists(),
            "S_pak_size": size(s),
            "Q_ids_exists": q.exists(),
            "Q_ids_size": size(q),
            "s3_dir_exists": s3.is_dir(),
            "s3_wcap_exists": (s3 / "wcap.bin").exists(),
            "s3_bwt_exists": (s3 / "bwt0.pak").exists(),
            "wavelet_exists": (s4 / "wavelet.bin").exists(),
            "wavelet_size": size(s4 / "wavelet.bin"),
            "bwt_dec_a_exists": (s4 / "bwt_dec_a.pak").exists(),
            "bwt_dec_b_exists": (s4 / "bwt_dec_b.pak").exists(),
            "bwt_decoded_exists": (s4 / "bwt_decoded.pak").exists(),
            "bwt_decoded_size": size(s4 / "bwt_decoded.pak"),
            "bwt_decoded_mtime_ns": mtime(s4 / "bwt_decoded.pak"),
            "bwt_pp_a_exists": (s4 / "bwt_pp_a.pak").exists(),
            "bwt_pp_b_exists": (s4 / "bwt_pp_b.pak").exists(),
            "samples_exists": (s4 / "samples_s3.bin").exists(),
        })
    if out_path is not None:
        partial = Path(str(out_path) + ".partial")
        fs["partial_exists"] = partial.exists()
        fs["partial_size"] = size(partial)
        fs["out_exists"] = out_path.exists()
        fs["out_size"] = size(out_path)
    if container is not None:
        fs["container_exists"] = container.exists()
        fs["container_size"] = size(container)
        fs["container_mtime_ns"] = mtime(container)
    return fs


def classify_build_phase(marker: dict, fs: dict, state: dict) -> str:
    """Deterministic stage label from product markers, scratch files and I/O."""
    if fs.get("out_exists"):
        return "S7_publish_out_hash"
    if fs.get("partial_exists"):
        if state.get("partial_stable_count", 0) >= 1:
            return "S6_validate"
        return "S5_pack"
    if fs.get("bwt_decoded_exists"):
        # The decoded BWT is verified by one sequential digest pass; no LF
        # extent is built or walked, so this stays in S4_inverse.
        return "S4_inverse"
    if fs.get("bwt_dec_a_exists") or fs.get("bwt_dec_b_exists"):
        return "S4_inverse"
    if fs.get("wavelet_exists"):
        return "S4_wavelet"
    if fs.get("s3_dir_exists"):
        if fs.get("samples_exists"):
            return "S3_expand_main"
        return "S3_prelude"
    if marker.get("plan_seen"):
        return "S2_pfp"
    if fs.get("Q_ids_exists"):
        return "S1_finish"
    if fs.get("S_pak_exists"):
        return "S1_tokenize"
    return "S1_pre"


def classify_query_phase(marker: dict) -> str:
    return "query" if marker.get("open_seen") else "open_and_startup"


def _read_new_log_lines(path: Path, offset: int, carry: bytes):
    """Incrementally read complete lines from a growing text log."""
    if not path.exists():
        return offset, carry, []
    try:
        with open(path, "rb") as fh:
            fh.seek(offset)
            data = fh.read()
    except OSError:
        return offset, carry, []
    new_offset = offset + len(data)
    data = carry + data
    lines = data.split(b"\n")
    carry = lines.pop()
    return new_offset, carry, [ln.decode("utf-8", "replace") for ln in lines]


def _update_phase_bucket(bucket: dict, phase: str, wall_s: float, cpu_s: tuple,
                         counters: dict, threads: int, procs: int,
                         tree_rss_kb: int, tree_pss_kb: int,
                         scratch: dict | None, max_proc_rss_kb: int):
    b = bucket.setdefault(phase, {
        "wall_s": 0.0,
        "cpu_user_s": 0.0,
        "cpu_sys_s": 0.0,
        "cpu_total_s": 0.0,
        "minflt": 0,
        "majflt": 0,
        "rchar": 0,
        "wchar": 0,
        "syscr": 0,
        "syscw": 0,
        "read_bytes": 0,
        "write_bytes": 0,
        "samples": 0,
        "threads_avg_weighted": 0.0,
        "_threads_weight": 0.0,
        "threads_max": 0,
        "procs_max": 0,
        "peak_tree_rss_kb": 0,
        "peak_tree_pss_kb": 0,
        "peak_max_proc_rss_kb": 0,
        "peak_scratch_bytes": 0,
        "peak_scratch_dir_walk_bytes": 0,
        "peak_scratch_unlinked_or_mapped_bytes": 0,
    })
    b["wall_s"] += wall_s
    b["cpu_user_s"] += cpu_s[0]
    b["cpu_sys_s"] += cpu_s[1]
    b["cpu_total_s"] += cpu_s[0] + cpu_s[1]
    for k in ("minflt", "majflt", "rchar", "wchar", "syscr", "syscw",
              "read_bytes", "write_bytes"):
        b[k] += int(counters.get(k, 0))
    b["samples"] += 1
    b["threads_avg_weighted"] += threads * wall_s
    b["_threads_weight"] += wall_s
    b["threads_max"] = max(b["threads_max"], threads)
    b["procs_max"] = max(b["procs_max"], procs)
    b["peak_tree_rss_kb"] = max(b["peak_tree_rss_kb"], tree_rss_kb)
    b["peak_tree_pss_kb"] = max(b["peak_tree_pss_kb"], tree_pss_kb)
    b["peak_max_proc_rss_kb"] = max(b["peak_max_proc_rss_kb"], max_proc_rss_kb)
    if scratch is not None:
        b["peak_scratch_bytes"] = max(b["peak_scratch_bytes"], scratch["total_bytes"])
        b["peak_scratch_dir_walk_bytes"] = max(
            b["peak_scratch_dir_walk_bytes"], scratch["dir_walk_bytes"])
        b["peak_scratch_unlinked_or_mapped_bytes"] = max(
            b["peak_scratch_unlinked_or_mapped_bytes"],
            scratch["unlinked_or_mapped_extra_bytes"])


def _finalize_phases(bucket: dict) -> dict:
    out = {}
    for phase in PHASE_ORDER + ["query", "open_and_startup"]:
        if phase not in bucket:
            continue
        b = dict(bucket[phase])
        wt = b.pop("_threads_weight", 0.0)
        b["threads_avg"] = round(b.pop("threads_avg_weighted") / wt, 2) if wt > 0 else 0.0
        b["occupancy_cores"] = (
            round(b["cpu_total_s"] / b["wall_s"], 3) if b["wall_s"] > 0 else 0.0
        )
        for k in ("wall_s", "cpu_user_s", "cpu_sys_s", "cpu_total_s"):
            b[k] = round(b[k], 4)
        out[phase] = b
    return out


def _sample_process_tree(proc, scratch: Path | None, out_path: Path | None,
                         container: Path | None, stderr_log: Path, poll_s: float,
                         mode: str, marker: dict, state: dict) -> dict:
    """Run one monitored command until exit; return sampler summary."""
    t0 = time.time()
    load_start = br.loadavg()
    prev_stats: dict[int, dict] = {}
    phase_bucket: dict = {}
    peaks = {
        "tree_rss_kb": 0, "tree_pss_kb": 0, "max_proc_rss_kb": 0,
        "threads_max": 0, "procs_max": 0,
        "scratch_bytes": 0, "scratch_dir_walk_bytes": 0,
        "scratch_unlinked_or_mapped_bytes": 0,
        "partial_bytes": 0, "out_bytes": 0,
        "wavelet_size": 0, "bwt_decoded_size": 0, "Q_ids_size": 0,
    }
    marker_events: list[dict] = []
    phase_events: list[dict] = []
    timeline: list[dict] = []
    log_offset = 0
    log_carry = b""
    last_t = 0.0
    last_phase = None
    last_partial_size = None
    last_decoded_mtime = None
    last_timeline_bucket = -1.0
    state["partial_stable_count"] = 0
    state["wchar_delta_total"] = 0
    state["decoded_mtime_changed"] = False

    while True:
        now = time.time() - t0
        # 1. Grow the stderr log and update stage markers.
        log_offset, log_carry, lines = _read_new_log_lines(
            stderr_log, log_offset, log_carry)
        for line in lines:
            prefix = line.split(" ", 1)[0]
            if prefix.startswith("TOKEN_BUILD_") or prefix.startswith("PFP_") \
                    or prefix.startswith("TOKEN_VIEW_"):
                marker_events.append({"t_s": round(now, 3), "line": line[:240]})
            if line.startswith("TOKEN_BUILD_PLAN "):
                marker["plan_seen"] = True
            elif line.startswith("TOKEN_VIEW_OPEN "):
                marker["open_seen"] = True
            elif line.startswith("TOKEN_BUILD_STATS ") or line.startswith("TOKEN_VIEW_STATS "):
                marker["stats_seen"] = True

        # 2. Snapshot the process tree and per-pid deltas.
        pids = _descendant_pids(proc.pid)
        snap: dict[int, dict] = {}
        for pid in pids:
            rec = _read_pid(pid, want_pss=True)
            if rec is not None:
                snap[pid] = rec
        cpu_ticks = [0, 0]
        counters = {k: 0 for k in ("minflt", "majflt", "rchar", "wchar",
                                   "syscr", "syscw", "read_bytes", "write_bytes")}
        total_rss_kb = 0
        total_pss_kb = 0
        max_proc_rss_kb = 0
        total_threads = 0
        wchar_delta_total = 0
        comms: dict[str, int] = {}
        for pid, rec in snap.items():
            prev = prev_stats.get(pid)
            if prev is None:
                delta = {k: rec.get(k, 0) for k in CUM_KEYS}
            else:
                delta = {k: max(0, rec.get(k, 0) - prev.get(k, 0)) for k in CUM_KEYS}
            prev_stats[pid] = {k: rec.get(k, 0) for k in CUM_KEYS}
            cpu_ticks[0] += delta["utime"]
            cpu_ticks[1] += delta["stime"]
            for k in counters:
                counters[k] += delta[k]
            wchar_delta_total += delta["wchar"]
            total_rss_kb += rec["rss_kb"]
            total_pss_kb += rec["pss_kb"]
            max_proc_rss_kb = max(max_proc_rss_kb, rec["rss_kb"])
            total_threads += rec["threads"]
            comms[rec["comm"]] = comms.get(rec["comm"], 0) + 1
        # Drop exited pids from prev_stats to keep the map bounded.
        for pid in list(prev_stats):
            if pid not in snap and not os.path.exists(f"/proc/{pid}"):
                prev_stats.pop(pid, None)

        fs = _file_state(scratch, out_path, container)
        if fs.get("bwt_decoded_exists"):
            m = fs.get("bwt_decoded_mtime_ns")
            state["decoded_mtime_changed"] = (
                last_decoded_mtime is not None and m != last_decoded_mtime)
            last_decoded_mtime = m
        else:
            state["decoded_mtime_changed"] = False
        if fs.get("partial_exists"):
            ps = fs.get("partial_size")
            if last_partial_size is not None and ps == last_partial_size:
                state["partial_stable_count"] += 1
            else:
                state["partial_stable_count"] = 0
            last_partial_size = ps
        else:
            state["partial_stable_count"] = 0
            last_partial_size = None
        state["wchar_delta_total"] = wchar_delta_total

        phase = (classify_build_phase(marker, fs, state) if mode == "build"
                 else classify_query_phase(marker))
        if phase != last_phase:
            phase_events.append({"t_s": round(now, 3), "phase": phase})
            last_phase = phase

        scratch_ext = (_scratch_extents_for_pids(list(snap.keys()), scratch)
                       if scratch is not None else None)
        dt = max(0.0, now - last_t)
        if dt > 0:
            _update_phase_bucket(
                phase_bucket, phase, dt,
                (cpu_ticks[0] / CLK_TCK, cpu_ticks[1] / CLK_TCK),
                counters, total_threads, len(snap),
                total_rss_kb, total_pss_kb, scratch_ext, max_proc_rss_kb)
        last_t = now

        # Peaks and compact timeline.
        peaks["tree_rss_kb"] = max(peaks["tree_rss_kb"], total_rss_kb)
        peaks["tree_pss_kb"] = max(peaks["tree_pss_kb"], total_pss_kb)
        peaks["max_proc_rss_kb"] = max(peaks["max_proc_rss_kb"], max_proc_rss_kb)
        peaks["threads_max"] = max(peaks["threads_max"], total_threads)
        peaks["procs_max"] = max(peaks["procs_max"], len(snap))
        if scratch_ext is not None:
            peaks["scratch_bytes"] = max(peaks["scratch_bytes"], scratch_ext["total_bytes"])
            peaks["scratch_dir_walk_bytes"] = max(
                peaks["scratch_dir_walk_bytes"], scratch_ext["dir_walk_bytes"])
            peaks["scratch_unlinked_or_mapped_bytes"] = max(
                peaks["scratch_unlinked_or_mapped_bytes"],
                scratch_ext["unlinked_or_mapped_extra_bytes"])
        for key, fs_key in (("partial_bytes", "partial_size"),
                            ("out_bytes", "out_size"),
                            ("wavelet_size", "wavelet_size"),
                            ("bwt_decoded_size", "bwt_decoded_size"),
                            ("Q_ids_size", "Q_ids_size")):
            val = fs.get(fs_key)
            if isinstance(val, int):
                peaks[key] = max(peaks[key], val)
        # ~1 sample/sec timeline (plus first samples) keeps records small.
        bucket = int(now)
        if bucket != last_timeline_bucket:
            last_timeline_bucket = bucket
            timeline.append({
                "t_s": round(now, 3), "phase": phase,
                "tree_rss_mb": round(total_rss_kb / 1024.0, 1),
                "tree_pss_mb": round(total_pss_kb / 1024.0, 1),
                "threads": total_threads,
                "procs": len(snap),
                "scratch_mb": round((scratch_ext or {}).get("total_bytes", 0) / 1e6, 1),
            })
        if proc.poll() is not None:
            break
        time.sleep(poll_s)

    # Final stderr read after exit (for markers written just before exit).
    log_offset, log_carry, lines = _read_new_log_lines(
        stderr_log, log_offset, log_carry)
    for line in lines:
        prefix = line.split(" ", 1)[0]
        if prefix.startswith("TOKEN_BUILD_") or prefix.startswith("PFP_") \
                or prefix.startswith("TOKEN_VIEW_"):
            marker_events.append({"t_s": round(time.time() - t0, 3),
                                  "line": line[:240]})
        if line.startswith("TOKEN_BUILD_PLAN "):
            marker["plan_seen"] = True
        elif line.startswith("TOKEN_VIEW_OPEN "):
            marker["open_seen"] = True
        elif line.startswith("TOKEN_BUILD_STATS ") or line.startswith("TOKEN_VIEW_STATS "):
            marker["stats_seen"] = True

    return {
        "poll_s": poll_s,
        "samples_emitted_timeline": len(timeline),
        "phase_wall_sampled": _finalize_phases(phase_bucket),
        "peaks": peaks,
        "phase_events": phase_events,
        "marker_events": marker_events,
        "timeline": timeline,
        "loadavg_start": load_start,
        "loadavg_end": br.loadavg(),
    }


# --------------------------------------------------------------- build runner

def profile_build(
    xsa: Path,
    *,
    raw: Path,
    docs_map: Path,
    out_path: Path,
    scratch_dir: Path,
    logs_dir: Path,
    tag: str,
    threads: int = 16,
    tokenizer_json: Path = TOKENIZER_JSON,
    tokenizer_config: Path = TOKENIZER_CONFIG,
    poll_s: float = 0.05,
    keep_scratch: bool = False,
    expect_logical_sha: str | None = None,
) -> dict:
    assert_safe_work_dir(scratch_dir)
    assert_safe_work_dir(out_path.parent)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        raise SystemExit(f"output exists: {out_path}")
    stdout_log = logs_dir / f"{tag}.stdout.log"
    stderr_log = logs_dir / f"{tag}.stderr.log"
    cmd = [
        str(xsa), "token-build",
        "--input-mode", "builtin-tokenizer",
        "--tokenizer", str(tokenizer_json),
        "--tokenizer-config", str(tokenizer_config),
        "--corpus", str(raw),
        "--docs-map", str(docs_map),
        "-o", str(out_path),
        "-T", str(scratch_dir),
        "-j", str(threads),
        "--exec-range-ranks", "0",
    ]
    full = ["/usr/bin/time", "-v"] + cmd
    t0 = time.time()
    marker: dict = {}
    state: dict = {}
    with open(stdout_log, "w") as fo, open(stderr_log, "w") as fe:
        proc = subprocess.Popen(full, stdout=fo, stderr=fe, start_new_session=True)
        sampler = _sample_process_tree(
            proc, scratch_dir, out_path, None, stderr_log, poll_s,
            "build", marker, state)
        rc = proc.wait()
    wall_s = time.time() - t0
    stderr_text = stderr_log.read_text(errors="replace")
    stdout_text = stdout_log.read_text(errors="replace")
    time_v = br.parse_time_v(stderr_text)
    parsed = parse_build_stderr(stderr_text)
    attribution = derive_build_stage_attribution(parsed)
    out_bytes = out_path.stat().st_size if out_path.exists() else 0
    out_sha = br.sha256_file(out_path) if out_path.exists() else None
    stats = parsed["stats"]
    logical = stats.get("logical_index_sha256")
    scratch_final = br.tree_bytes(scratch_dir) if scratch_dir.exists() else 0
    ledger = br.reported_scratch_ledger_peaks(stderr_text)
    checks = {
        "rc_zero": rc == 0,
        "output_exists": out_path.exists(),
        "logical_sha_present": bool(logical),
        "logical_sha_matches_expected": (
            None if expect_logical_sha is None else logical == expect_logical_sha
        ),
    }
    record = {
        "tag": tag,
        "threads_requested": threads,
        "command": cmd,
        "rc": rc,
        "wall_s": round(wall_s, 4),
        "time_v": time_v,
        "product_stage_attribution": attribution,
        "product_stats": {k: _num(v) for k, v in stats.items()},
        "product_open": parsed["open"],
        "product_plan": parsed["plan"],
        "product_budgets": parsed["budget"],
        "pfp_id_parse": parsed["pfp_id_parse"],
        "pfp_gather": parsed["pfp_gather"],
        "pfp_lift_time": parsed["pfp_lift_time"],
        "pfp_lift_lanes": parsed["pfp_lift_lanes"],
        "pfp_lift": parsed["pfp_lift"],
        "pfp_lift_buckets": parsed["pfp_lift_buckets"],
        "out_path": str(out_path),
        "out_bytes": out_bytes,
        "out_sha256": out_sha,
        "logical_index_sha256": logical,
        "scratch_dir": str(scratch_dir),
        "scratch_final_bytes": scratch_final,
        "scratch_reported_ledger_peak_bytes": ledger["scratch_peak_bytes"],
        "sampler": sampler,
        "loadavg_start": sampler["loadavg_start"],
        "loadavg_end": sampler["loadavg_end"],
        "stdout_log": str(stdout_log),
        "stderr_log": str(stderr_log),
        "stdout_tail": stdout_text[-1000:],
        "nproc": os.cpu_count(),
        "checks": checks,
        "checks_ok": all(v is not False for v in checks.values()),
    }
    if not keep_scratch:
        shutil.rmtree(scratch_dir, ignore_errors=True)
        record["scratch_removed"] = True
    return record


# --------------------------------------------------------------- query runner

def profile_query(
    xsa: Path,
    *,
    container: Path,
    patterns: Path,
    op: str,
    logs_dir: Path,
    tag: str,
    work_dir: Path,
    threads: int = 1,
    limit: int | None = None,
    exact_budget: int = 20000,
    repeat: int = 1,
    poll_s: float = 0.1,
    expect_logical_sha: str | None = None,
) -> dict:
    assert_safe_work_dir(work_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdout_log = logs_dir / f"{tag}.stdout.log"
    stderr_log = logs_dir / f"{tag}.stderr.log"
    container_stat_before = _file_state(None, None, container)
    cmd = [
        str(xsa), "token-view",
        "--token-index", str(container),
        "--patterns", str(patterns),
        "--op", op,
        "--exact-budget", str(exact_budget),
        "-j", str(threads),
        "--repeat", str(repeat),
    ]
    if limit is not None:
        cmd += ["--limit", str(limit)]
    full = ["/usr/bin/time", "-v"] + cmd
    t0 = time.time()
    marker: dict = {}
    state: dict = {}
    with open(stdout_log, "w") as fo, open(stderr_log, "w") as fe:
        proc = subprocess.Popen(full, stdout=fo, stderr=fe, start_new_session=True)
        sampler = _sample_process_tree(
            proc, None, None, container, stderr_log, poll_s, "query", marker, state)
        rc = proc.wait()
    wall_s = time.time() - t0
    stderr_text = stderr_log.read_text(errors="replace")
    time_v = br.parse_time_v(stderr_text)
    parsed = parse_query_stderr(stderr_text)
    derived = derive_query_profile(parsed, time_v)
    stdout_bytes = stdout_log.stat().st_size if stdout_log.exists() else 0
    jsonl_summary = {"records": 0, "rows_located": 0, "occurrences_taken": 0,
                     "occurrence_entries": 0, "unique_docs": 0,
                     "byte_interval_width": 0, "statuses": {}}
    doc_ids: set[int] = set()
    try:
        with open(stdout_log, "r", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                jsonl_summary["records"] += 1
                jsonl_summary["rows_located"] += int(rec.get("rows_located", 0) or 0)
                jsonl_summary["occurrences_taken"] += int(rec.get("taken", 0) or 0)
                jsonl_summary["byte_interval_width"] += int(rec.get("byte_interval_width", 0) or 0)
                for occ in rec.get("occurrences", []) or []:
                    jsonl_summary["occurrence_entries"] += 1
                    if "doc_id" in occ:
                        doc_ids.add(int(occ["doc_id"]))
                st = str(rec.get("status", ""))
                jsonl_summary["statuses"][st] = jsonl_summary["statuses"].get(st, 0) + 1
    except OSError:
        pass
    jsonl_summary["unique_docs"] = len(doc_ids)
    jsonl_summary["rows_per_unique_doc"] = (
        round(jsonl_summary["rows_located"] / len(doc_ids), 3) if doc_ids else 0.0
    )
    container_stat_after = _file_state(None, None, container)
    logical = parsed["open"].get("logical_index_sha256")
    checks = {
        "rc_zero": rc == 0,
        "open_line_logical_sha_present": bool(logical),
        "logical_sha_matches_expected": (
            None if expect_logical_sha is None else logical == expect_logical_sha
        ),
        "container_unchanged": (
            container_stat_before.get("container_size") == container_stat_after.get("container_size")
            and container_stat_before.get("container_mtime_ns")
            == container_stat_after.get("container_mtime_ns")
        ),
        "no_scratch_used": True,
    }
    record = {
        "tag": tag,
        "op": op,
        "threads_requested": threads,
        "limit": limit,
        "exact_budget": exact_budget,
        "repeat": repeat,
        "command": cmd,
        "rc": rc,
        "wall_s": round(wall_s, 4),
        "time_v": time_v,
        "product_open": parsed["open"],
        "product_stats": {k: _num(v) for k, v in parsed["stats"].items()},
        "per_pattern": parsed["per_pattern"],
        "derived": derived,
        "stdout_log": str(stdout_log),
        "stdout_bytes": stdout_bytes,
        "jsonl_summary": jsonl_summary,
        "stderr_log": str(stderr_log),
        "container": str(container),
        "container_stat_before": container_stat_before,
        "container_stat_after": container_stat_after,
        "logical_index_sha256": logical,
        "sampler": sampler,
        "loadavg_start": sampler["loadavg_start"],
        "loadavg_end": sampler["loadavg_end"],
        "nproc": os.cpu_count(),
        "checks": checks,
        "checks_ok": all(v is not False for v in checks.values()),
    }
    return record


def analyze_query_jsonl(path: Path) -> dict:
    """Count rows, occurrence entries and unique doc_ids in token-view JSONL."""
    records = 0
    rows_located = 0
    occurrence_entries = 0
    doc_ids: set[int] = set()
    with open(path, "r", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("type") != "token_view":
                continue
            records += 1
            rows_located += int(rec.get("rows_located", 0) or 0)
            for occ in rec.get("occurrences", []) or []:
                occurrence_entries += 1
                if "doc_id" in occ:
                    doc_ids.add(int(occ["doc_id"]))
    return {
        "records": records,
        "rows_located": rows_located,
        "occurrence_entries": occurrence_entries,
        "unique_docs": len(doc_ids),
        "rows_per_unique_doc": (
            round(rows_located / len(doc_ids), 3) if doc_ids else 0.0
        ),
    }


def select_low_support_patterns(
    oracle_jsonl: Path, *, min_support: int = 10, max_support: int = 150,
    take: int = 2,
) -> list[list[int]]:
    """Pick bounded, deterministic query patterns from a frozen oracle jsonl."""
    rows: list[tuple[int, tuple[int, ...]]] = []
    with open(oracle_jsonl, "r") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            support = int(rec.get("support", 0) or 0)
            pattern = tuple(int(t) for t in rec.get("pattern", []))
            if pattern and min_support <= support <= max_support:
                rows.append((support, pattern))
    rows = sorted(set(rows))
    return [list(p) for _s, p in rows[:take]]


def write_patterns(path: Path, patterns: list[list[int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(" ".join(str(t) for t in p) + "\n" for p in patterns))


def write_manifest(out_dir: Path, manifest_name: str = "MANIFEST.sha256") -> dict:
    """Write sha256sum-compatible MANIFEST over receipt files (excluding itself)."""
    import hashlib
    files = sorted(
        p for p in out_dir.rglob("*") if p.is_file() and p.name != manifest_name
    )
    lines = []
    for p in files:
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        lines.append(f"{h.hexdigest()}  {p.relative_to(out_dir)}")
    (out_dir / manifest_name).write_text("\n".join(lines) + "\n")
    return {"manifest": str(out_dir / manifest_name), "files": len(files)}


# --------------------------------------------------------------- CLI

def _add_common_query_args(ap):
    ap.add_argument("--xsa", type=Path, required=True)
    ap.add_argument("--container", type=Path, required=True)
    ap.add_argument("--patterns", type=Path, required=True)
    ap.add_argument("--op", choices=["next-token", "count", "query", "branch"],
                    required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--logs-dir", type=Path, required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--exact-budget", type=int, default=20000)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--poll-s", type=float, default=0.1)
    ap.add_argument("--expect-logical-sha", default=None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="profile one bounded token-build run")
    b.add_argument("--xsa", type=Path, required=True)
    b.add_argument("--raw", type=Path, required=True)
    b.add_argument("--docs-map", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--scratch", type=Path, required=True)
    b.add_argument("--logs-dir", type=Path, required=True)
    b.add_argument("--tag", required=True)
    b.add_argument("--threads", type=int, default=16)
    b.add_argument("--tokenizer-json", type=Path, default=TOKENIZER_JSON)
    b.add_argument("--tokenizer-config", type=Path, default=TOKENIZER_CONFIG)
    b.add_argument("--poll-s", type=float, default=0.05)
    b.add_argument("--keep-scratch", action="store_true")
    b.add_argument("--expect-logical-sha", default=None)
    b.add_argument("--record-json", type=Path, default=None)

    q = sub.add_parser("query", help="profile one bounded token-view run")
    _add_common_query_args(q)
    q.add_argument("--record-json", type=Path, default=None)

    a = ap.parse_args()
    if a.cmd == "build":
        assert_safe_work_dir(a.scratch)
        rec = profile_build(
            a.xsa, raw=a.raw, docs_map=a.docs_map, out_path=a.out,
            scratch_dir=a.scratch, logs_dir=a.logs_dir, tag=a.tag,
            threads=a.threads, tokenizer_json=a.tokenizer_json,
            tokenizer_config=a.tokenizer_config, poll_s=a.poll_s,
            keep_scratch=a.keep_scratch,
            expect_logical_sha=a.expect_logical_sha)
    else:
        rec = profile_query(
            a.xsa, container=a.container, patterns=a.patterns, op=a.op,
            logs_dir=a.logs_dir, tag=a.tag, work_dir=a.work_dir,
            threads=a.threads, limit=a.limit, exact_budget=a.exact_budget,
            repeat=a.repeat, poll_s=a.poll_s,
            expect_logical_sha=a.expect_logical_sha)
    if a.record_json:
        a.record_json.parent.mkdir(parents=True, exist_ok=True)
        a.record_json.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    summary = {k: rec.get(k) for k in (
        "tag", "op", "rc", "wall_s", "out_bytes", "out_sha256",
        "logical_index_sha256", "threads_requested", "checks_ok")}
    summary["product_stage_attribution"] = rec.get("product_stage_attribution")
    summary["derived"] = rec.get("derived")
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if rec.get("rc") == 0 and rec.get("checks_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
