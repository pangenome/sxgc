#!/usr/bin/env python3
"""XSTK2 1 TB resource-policy preflight and cgroup-v2 attempt runner (gate helper).

Operator-approved resource policy (`docs/resource-policy.md`): no fixed
output, scratch, stage/tree RSS or wall caps in the product.  The product
projects scratch/output/workspace bytes and checks actual disk free space with
a documented 10% safety margin; physical memory is enforced here with a
dedicated cgroup v2 scope and RLIMIT backstops.  This helper does not modify
product source or read any environment-variable gate.

Modes:
  plan / dry-run : compute the exact 1 TB projections, real statvfs free-space
                   fit, path checks and cgroup-v2 capability; never launch a
                   build.
  self-test      : run plan checks, explicit refusal-name checks and a tiny
                   dedicated-scope cgroup probe with RLIMIT_AS/DATA backstop;
                   never launches a 1 TB build.
  cgroup-probe   : internal mode run inside the transient systemd scope.
  run            : explicit operator run mode; re-execs itself inside a
                   dedicated systemd user scope and launches `xsa token-build`
                   under the cgroup/RLIMIT controls.
                   No 1 TB build is authorized or launched by this lane.

The 512 GiB cgroup-v2 `memory.max` (and 480 GiB `memory.high` throttle, zero
swap, `memory.oom.group=1`) is the operator-approved attempt control, not a
product refusal cap.  cgroup v2 `memory.max` counts file-backed page cache,
so 512 GiB is not an anonymous-only RSS cap; `memory.peak`, `memory.events`,
`memory.stat` refaults/major faults and `memory.pressure` are recorded for
review.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import w119_build_run as wbr  # noqa: E402

PREFLIGHT_SCHEMA = "sxgc-xstk2-1tb-resource-preflight-v1"
SELFTEST_SCHEMA = "sxgc-xstk2-1tb-resource-selftest-v1"
RUN_SCHEMA = "sxgc-xstk2-1tb-resource-run-v1"
PROBE_SCHEMA = "sxgc-xstk2-1tb-cgroup-probe-v1"

POLICY_NAME = "operator-resource-policy-v1"
# Operator-approved placement roots (docs/resource-policy.md): 1 TB build
# output/scratch/logs/results and verifier scratch may live under the erikg
# subtree of either NVMe device (nvme1n1 added by operator decision
# 2027-01-02); /tmp and every other root stay refused.
ALLOWED_ROOTS = (
    Path("/mnt/nvme2n1/erikg"),
    Path("/mnt/nvme1n1/erikg"),
)
ALLOWED_ROOT = ALLOWED_ROOTS[0]  # default root for --output/--scratch and self-test
ALLOWED_ROOTS_TEXT = " or ".join(str(r) for r in ALLOWED_ROOTS)

# Declared stage workspace projections mirrored from `xsa/src/bounded.rs`
# (telemetry/physical-fit input only; no fixed refusal caps).
DECLARED_STAGE_CREDITS = {
    "S1": 17_179_869_184,   # 16 GiB
    "S2": 34_359_738_368,   # 32 GiB
    "S3": 34_359_738_368,   # 32 GiB
    "S4": 17_179_869_184,   # 16 GiB
    "S5": 8_589_934_592,    # 8 GiB
}
FREE_SPACE_SAFETY_MARGIN_PCT = 10

# Attempt enforcement: operator-approved explicit cgroup v2 + RLIMIT controls.
CGROUP_MEMORY_MAX_BYTES = 549_755_813_888       # 512 GiB
CGROUP_MEMORY_HIGH_BYTES = 515_396_075_520      # 480 GiB throttle
CGROUP_MEMORY_SWAP_MAX = 0
CGROUP_MEMORY_OOM_GROUP = 1
RLIMIT_AS_BYTES = 4_398_046_511_104             # 4 TiB address-space backstop
RLIMIT_DATA_BYTES = 549_755_813_888             # 512 GiB anonymous-data backstop
PRLIMIT = Path("/usr/bin/prlimit")

REFERENCE_N = 245_114_326_870
REFERENCE_D = 161_197_670
REFERENCE_M = 7_925_043_000
REFERENCE_K = 7_205_311_300
SIGMA = 100_280
DEFAULT_WORKERS = 16

OUTPUT_PER_SYMBOL_NUM = 25_369
OUTPUT_PER_SYMBOL_DEN = 10_000
PROJ_M_PER_N_PPB = 32_332_173
PROJ_K_PER_N_PPB = 30_895_606
WALL_TOKENIZE_US_PER_SYM_X1000 = 1_536
WALL_PFP_US_PER_SYM_X1000 = 554
WALL_EXPANSION_US_PER_SYM_X1000 = 158
WALL_EXPANSION_PASS_US_PER_SYM_X1000 = 242
WALL_VERIFY_US_PER_SYM_X1000 = 289
WALL_WAVELET_US_PER_SYM_X1000 = 69
WALL_PACK_US_PER_SYM_X1000 = 10
TAIL_SCRATCH_CEILING_BYTES = 24_000_000_000
PARENT_OVERHEAD_BYTES = 2_147_483_648

REFUSAL_NAMES = {
    "path": "XSTK2_1TB_PATH_REFUSED",
    "output_exists": "XSTK2_1TB_OUTPUT_EXISTS_REFUSED",
    "scratch_nonempty": "XSTK2_1TB_SCRATCH_NONEMPTY_REFUSED",
    "input": "XSTK2_1TB_INPUT_REFUSED",
    "free_space": "XSTK2_1TB_FREE_SPACE_REFUSED",
    "cgroup_unavailable": "XSTK2_1TB_CGROUP_UNAVAILABLE",
    "cgroup_config": "XSTK2_1TB_CGROUP_CONFIG_REFUSED",
    "cgroup_membership": "XSTK2_1TB_CGROUP_MEMBERSHIP_REFUSED",
    "cgroup_oom": "XSTK2_1TB_CGROUP_OOM_REFUSED",
    "rlimit": "XSTK2_1TB_RLIMIT_REFUSED",
}
PRODUCT_REFUSAL_NAMES = [
    "TOKEN_INDEX_FREE_SPACE_REFUSED",
    "TOKEN_INDEX_GLOBAL_TABLE_INVALID",
    "TOKEN_INDEX_CAP_PROFILE_RETIRED",
]
RETIRED_PRODUCT_REFUSAL_NAMES = [
    "TOKEN_INDEX_CAP_PROFILE_REFUSED",
    "TOKEN_INDEX_OUTPUT_CAP_REFUSED",
    "TOKEN_INDEX_SCRATCH_BUDGET_REFUSED",
    "TOKEN_INDEX_RSS_CREDIT_REFUSED",
    "TOKEN_INDEX_WALL_BUDGET_REFUSED",
]
OPERATOR_DECISION_POINTS = [
    "Operator direction: up to 512 GiB RAM with explicit cgroup control; no fixed output/scratch/stage/tree/wall product caps.",
    "Confirm the attempt cgroup memory.max/memory.high throttle and RLIMIT backstops before launch.",
    "Confirm the target scratch/output filesystems clear the computed scratch+output*1.10 free-space margin.",
    "Review cgroup page-cache/refault telemetry (memory.peak, memory.stat, memory.pressure) after any attempt.",
    "Separate operator go-ahead required before any 1 TB build/verify/query; historical receipts stay unchanged.",
]


class Refusal(RuntimeError):
    def __init__(self, code: str, message: str, detail: dict | None = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.detail = detail or {}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def ceil_div(a: int, b: int) -> int:
    return (a + b - 1) // b


def column_width(v: int) -> int:
    if v <= 0xFF:
        return 1
    if v <= 0xFFFF:
        return 2
    if v <= 0xFFFF_FFFF:
        return 4
    if v <= (1 << 40) - 1:
        return 5
    return 8


def projected_output_bytes(n: int) -> int:
    return ceil_div(n * OUTPUT_PER_SYMBOL_NUM, OUTPUT_PER_SYMBOL_DEN)


def projected_mk(n: int) -> tuple[int, int]:
    m = max(1, (n * PROJ_M_PER_N_PPB) // 1_000_000_000)
    k = max(1, (n * PROJ_K_PER_N_PPB) // 1_000_000_000)
    return m, k


def charge_stage_ledger(n: int, d: int, m: int, k: int, sigma: int) -> dict:
    """Exact mirror of `xsa::bounded::charge_stage_ledger`."""
    q_col = 64 + n * column_width(sigma - 1)
    s_tape = 32 + 3 * n
    docs = 32 + 16 * d
    parse_col = 64 + m * column_width(k - 1)
    typemeta = 64 + k * (column_width(m) + column_width(n))
    inverse = 64 + m * column_width(m)
    l1_columns = parse_col + typemeta + inverse
    higher_levels = l1_columns + l1_columns // 2
    lift_postings = 16 * m
    samples = ceil_div(n, 64) * 8
    nbytes = ceil_div(n, 8)
    nblocks = ceil_div(n, 512)
    wavelet_member = 168 + 17 * (nbytes + 8 * nblocks)
    partial = projected_output_bytes(n)
    parse_scratch = (
        (m + 1) * 8
        + 40 * m
        + (64 + 8 * m)
        + (64 + k * (column_width(m) + column_width(n)))
        + TAIL_SCRATCH_CEILING_BYTES
    )
    s1 = s_tape + q_col + docs
    s2 = q_col + parse_scratch + higher_levels + lift_postings
    # W5/W13-D S3-LAYERFLAT: prelude (Q+L1) vs flat phase (Q + 8N compact
    # route with bit-packed 17-bit prev_sym + 3.25N leaf spool + samples +
    # bitmap + docs); L1 retired before flat.
    perm_bitmap = 32 + ceil_div(n, 8)
    prelude = q_col + l1_columns + samples + perm_bitmap + docs
    flat_phase = (
        q_col
        + (64 + 8 * n)
        + (64 + (13 * n) // 4)
        + samples
        + perm_bitmap
        + docs
    )
    s3 = max(prelude, flat_phase)
    s4 = 2 * s_tape + wavelet_member + samples + docs
    c_member = 24 + ALPHABET_COUNT * 8
    s5 = wavelet_member + c_member + docs + docs + samples + partial + 8192
    stages = {"S1": s1, "S2": s2, "S3": s3, "S4": s4, "S5": s5}
    peak_stage, peak = max(stages.items(), key=lambda kv: kv[1])
    return {
        "s1": s1, "s2": s2, "s3": s3, "s4": s4, "s5": s5,
        "peak": peak, "peak_stage": peak_stage,
    }


ALPHABET_COUNT = 100_280


def required_free_bytes(scratch_peak: int, output: int) -> int:
    base = scratch_peak + output
    return base + base // 10 + (1 if base % 10 else 0)


def projected_wall_s(n: int, workers: int) -> int:
    w = max(1, workers)
    tokenize = WALL_TOKENIZE_US_PER_SYM_X1000 // w + (
        1 if WALL_TOKENIZE_US_PER_SYM_X1000 % w else 0
    )
    per_sym_x1000 = (
        tokenize
        + WALL_PFP_US_PER_SYM_X1000
        + WALL_EXPANSION_US_PER_SYM_X1000
        + WALL_EXPANSION_PASS_US_PER_SYM_X1000
        + WALL_VERIFY_US_PER_SYM_X1000
        + WALL_WAVELET_US_PER_SYM_X1000
        + WALL_PACK_US_PER_SYM_X1000
    )
    return ceil_div(n * per_sym_x1000, 1_000_000_000)


def policy_record() -> dict:
    return {
        "name": POLICY_NAME,
        "fixed_output_cap_bytes": None,
        "fixed_scratch_cap_bytes": None,
        "fixed_stage_rss_cap_bytes": None,
        "fixed_tree_rss_cap_bytes": None,
        "fixed_wall_cap_s": None,
        "free_space_safety_margin_pct": FREE_SPACE_SAFETY_MARGIN_PCT,
        "declared_stage_credits": dict(DECLARED_STAGE_CREDITS),
        "declared_max_stage_credit_bytes": max(DECLARED_STAGE_CREDITS.values()),
        "projected_tree_rss_bytes": max(DECLARED_STAGE_CREDITS.values()) + PARENT_OVERHEAD_BYTES,
        "attempt_cgroup_memory_max_bytes": CGROUP_MEMORY_MAX_BYTES,
        "attempt_cgroup_memory_high_bytes": CGROUP_MEMORY_HIGH_BYTES,
        "attempt_cgroup_memory_swap_max": CGROUP_MEMORY_SWAP_MAX,
        "attempt_cgroup_memory_oom_group": CGROUP_MEMORY_OOM_GROUP,
        "attempt_rlimit_as_bytes": RLIMIT_AS_BYTES,
        "attempt_rlimit_data_bytes": RLIMIT_DATA_BYTES,
        "retired_product_refusal_names": RETIRED_PRODUCT_REFUSAL_NAMES,
    }


def free_space_requirements(scratch_peak: int, output: int,
                            same_filesystem: bool) -> tuple[int, int, int]:
    if same_filesystem:
        required = required_free_bytes(scratch_peak, output)
        return required, required, required
    scratch_required = required_free_bytes(scratch_peak, 0)
    output_required = required_free_bytes(0, output)
    return scratch_required, output_required, scratch_required + output_required


def fit_record(n: int, d: int, m: int, k: int, sigma: int, workers: int,
               scratch_free: int, output_free: int, same_filesystem: bool) -> dict:
    out_bytes = projected_output_bytes(n)
    ledger = charge_stage_ledger(n, d, m, k, sigma)
    max_stage_credit = max(DECLARED_STAGE_CREDITS.values())
    tree_bytes = max_stage_credit + PARENT_OVERHEAD_BYTES
    wall_s = projected_wall_s(n, workers)
    scratch_req, output_req, required = free_space_requirements(
        ledger["peak"], out_bytes, same_filesystem
    )
    geometry_ok = n > 1 and d > 0
    if same_filesystem:
        free_ok = scratch_free >= required
        free_detail = (
            f"free {scratch_free} B on shared scratch/output filesystem < required {required} B "
            f"= ceil((scratch_peak {ledger['peak']} + output {out_bytes}) * 1.10)"
        )
    else:
        free_ok = scratch_free >= scratch_req and output_free >= output_req
        free_detail = (
            f"scratch free {scratch_free} B < required {scratch_req} B "
            f"= ceil(scratch_peak {ledger['peak']} * 1.10) or output free {output_free} B "
            f"< required {output_req} B = ceil(output {out_bytes} * 1.10)"
        )
    failures = []
    if not geometry_ok:
        failures.append({
            "code": REFUSAL_NAMES["input"],
            "product_code": "TOKEN_INDEX_GLOBAL_TABLE_INVALID",
            "detail": f"invalid tape geometry n={n} docs={d}",
        })
    elif not free_ok:
        failures.append({
            "code": REFUSAL_NAMES["free_space"],
            "product_code": "TOKEN_INDEX_FREE_SPACE_REFUSED",
            "detail": free_detail,
        })
    checks = {
        "geometry_valid": geometry_ok,
        "free_space_available": free_ok,
        "no_fixed_output_cap": True,
        "no_fixed_scratch_cap": True,
        "no_fixed_stage_or_tree_rss_cap": True,
        "no_fixed_wall_cap": True,
    }
    return {
        "resource_policy": POLICY_NAME,
        "geometry": {
            "n": n, "docs": d, "m": m, "k": k, "sigma": sigma, "workers": workers,
        },
        "projections": {
            "output_bytes": out_bytes,
            "ledger": ledger,
            "peak_stage": ledger["peak_stage"],
            "scratch_peak_bytes": ledger["peak"],
            "declared_stage_credits": dict(DECLARED_STAGE_CREDITS),
            "declared_max_stage_credit_bytes": max_stage_credit,
            "projected_tree_rss_bytes": tree_bytes,
            "wall_s": wall_s,
            "free_space_safety_margin_pct": FREE_SPACE_SAFETY_MARGIN_PCT,
            "formula_required_free_bytes": required,
            "required_free_bytes": required,
            "scratch_required_free_bytes": scratch_req,
            "output_required_free_bytes": output_req,
        },
        "free_space": {
            "same_filesystem": same_filesystem,
            "scratch_free_bytes": scratch_free,
            "output_free_bytes": output_free,
            "ok": free_ok,
        },
        "checks": checks,
        "failures": failures,
        "ok": not failures,
    }


def require_fit(record: dict) -> dict:
    if not record["ok"]:
        f = record["failures"][0]
        raise Refusal(
            f["code"],
            f"{f['product_code']}: {f['detail']}",
            {"product_code": f["product_code"], "fit": record},
        )
    return record


def resolve_path(p: Path) -> Path:
    return p.expanduser().resolve(strict=False)


def is_under_allowed_root(p: Path) -> bool:
    p = resolve_path(p)
    return any(p != root and root in p.parents for root in ALLOWED_ROOTS)


def validate_paths(out_path: Path, scratch_path: Path) -> dict:
    out_raw = out_path
    scratch_raw = scratch_path
    if not out_path.is_absolute() or not scratch_path.is_absolute():
        raise Refusal(REFUSAL_NAMES["path"], f"scratch and output must be absolute paths (output={out_raw}, scratch={scratch_raw})")
    out = resolve_path(out_path)
    scratch = resolve_path(scratch_path)
    for label, p, raw in (("output", out, out_raw), ("scratch", scratch, scratch_raw)):
        if str(raw).startswith("/tmp") or str(p) == "/tmp" or str(p).startswith("/tmp/"):
            raise Refusal(REFUSAL_NAMES["path"], f"{label} path {p} is under /tmp; /tmp scratch/output is forbidden")
        if not is_under_allowed_root(p):
            raise Refusal(
                REFUSAL_NAMES["path"],
                f"{label} path {p} is outside the allowed roots {ALLOWED_ROOTS_TEXT}",
            )
    if scratch == out or scratch in out.parents or out in scratch.parents:
        raise Refusal(REFUSAL_NAMES["path"], f"scratch {scratch} and output {out} must be disjoint")
    partial = Path(str(out) + ".partial")
    if out.exists() or partial.exists():
        raise Refusal(
            REFUSAL_NAMES["output_exists"],
            f"refusing existing output {out} (partial exists={partial.exists()})",
        )
    if out.parent.exists() and not out.parent.is_dir():
        raise Refusal(REFUSAL_NAMES["path"], f"output parent {out.parent} is not a directory")
    scratch_exists = scratch.exists()
    scratch_empty = True
    if scratch_exists:
        if not scratch.is_dir():
            raise Refusal(REFUSAL_NAMES["scratch_nonempty"], f"scratch {scratch} exists and is not a directory")
        scratch_empty = not any(scratch.iterdir())
        if not scratch_empty:
            raise Refusal(REFUSAL_NAMES["scratch_nonempty"], f"refusing non-empty scratch {scratch}")
    return {
        "output": str(out),
        "output_partial": str(partial),
        "output_parent": str(out.parent),
        "output_parent_exists": out.parent.is_dir(),
        "output_exists": False,
        "partial_exists": False,
        "scratch": str(scratch),
        "scratch_exists": scratch_exists,
        "scratch_empty": scratch_empty,
        "allowed_roots": [str(r) for r in ALLOWED_ROOTS],
        "under_allowed_root": True,
        "tmp_forbidden": True,
    }


def statvfs_record(p: Path) -> dict:
    q = resolve_path(p)
    while not q.exists() and q != q.parent:
        q = q.parent
    st = os.statvfs(q)
    fr = st.f_frsize or st.f_bsize
    st_q = os.stat(q)
    return {
        "path": str(p),
        "existing_ancestor": str(q),
        "device": st_q.st_dev,
        "f_bavail": st.f_bavail,
        "f_bsize": st.f_bsize,
        "f_frsize": st.f_frsize,
        "avail_bytes": st.f_bavail * fr,
        "total_bytes": st.f_blocks * fr,
    }


# --------------------------------------------------------------- cgroup v2

def cgroup_v2_path() -> Path:
    try:
        text = Path("/proc/self/cgroup").read_text()
    except OSError as e:
        raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], f"cannot read /proc/self/cgroup: {e}")
    for line in text.splitlines():
        if line.startswith("0::"):
            rel = line[3:].strip()
            cg = Path("/sys/fs/cgroup") / rel.lstrip("/")
            if not (Path("/sys/fs/cgroup/cgroup.controllers")).exists():
                raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], "cgroup v2 memory controller files are absent")
            return cg
    raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], f"not in a cgroup v2 hierarchy: {text.strip()}")


def read_flat(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError as e:
        raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], f"cannot read {path}: {e}")


def parse_keyvals(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            try:
                out[parts[0]] = int(parts[1])
            except ValueError:
                out[parts[0]] = parts[1]
    return out


def loadavg() -> list[float]:
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def meminfo_selected() -> dict:
    out = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, rest = line.partition(":")
            if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree", "Dirty", "Writeback"):
                out[k] = rest.strip()
    except OSError:
        pass
    return out


def cgroup_snapshot(cg: Path) -> dict:
    stat_txt = read_flat(cg / "memory.stat")
    stat = parse_keyvals(stat_txt)
    selected = {
        k: stat.get(k)
        for k in (
            "anon", "file", "file_mapped", "file_dirty", "file_writeback",
            "pgfault", "pgmajfault", "workingset_refault_anon",
            "workingset_refault_file", "workingset_activate_file",
            "workingset_restore_file",
        )
    }
    return {
        "path": str(cg),
        "memory_max": read_flat(cg / "memory.max"),
        "memory_high": read_flat(cg / "memory.high"),
        "memory_swap_max": read_flat(cg / "memory.swap.max"),
        "memory_oom_group": read_flat(cg / "memory.oom.group"),
        "memory_current": read_flat(cg / "memory.current"),
        "memory_peak": int(read_flat(cg / "memory.peak")),
        "memory_events": parse_keyvals(read_flat(cg / "memory.events")),
        "memory_stat_selected": selected,
        "memory_stat": stat,
        "memory_pressure": read_flat(cg / "memory.pressure"),
        "cpu_stat": parse_keyvals(read_flat(cg / "cpu.stat")),
        "cgroup_procs": read_flat(cg / "cgroup.procs").split(),
        "loadavg": loadavg(),
        "meminfo": meminfo_selected(),
    }


def process_tree_pids(root_pid: int) -> set[int]:
    children: dict[int, list[int]] = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return {root_pid}
    for name in names:
        if not name.isdigit():
            continue
        try:
            data = Path(f"/proc/{name}/stat").read_text()
            rp = data.rfind(")")
            if rp < 0:
                continue
            fields = data[rp + 2:].split()
            ppid = int(fields[1])
        except (OSError, ValueError, IndexError):
            continue
        children.setdefault(ppid, []).append(int(name))
    out = {root_pid}
    stack = [root_pid]
    while stack:
        p = stack.pop()
        for c in children.get(p, []):
            if c not in out:
                out.add(c)
                stack.append(c)
    return out


def assert_only_launched_tree(cg: Path, root_pid: int) -> list[int]:
    want = "0::" + "/" + str(cg.relative_to("/sys/fs/cgroup"))
    try:
        got = Path(f"/proc/{root_pid}/cgroup").read_text().strip()
    except OSError as e:
        raise Refusal(REFUSAL_NAMES["cgroup_membership"], f"cannot read /proc/{root_pid}/cgroup: {e}")
    if got != want:
        raise Refusal(REFUSAL_NAMES["cgroup_membership"], f"pid {root_pid} is in {got}, not dedicated cgroup {want}")
    procs = [int(x) for x in read_flat(cg / "cgroup.procs").split()]
    allowed = process_tree_pids(root_pid)
    foreign = [p for p in procs if p not in allowed]
    if foreign:
        raise Refusal(
            REFUSAL_NAMES["cgroup_membership"],
            f"cgroup {cg} contains non-launched pid(s) {foreign}; only the launched tree is allowed",
            {"cgroup_procs": procs, "launched_tree": sorted(allowed), "foreign": foreign},
        )
    return procs


def configure_cgroup(cg: Path) -> dict:
    if not (cg / "memory.max").exists():
        raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], f"{cg} has no memory.max (memory controller not delegated)")
    targets = {
        "memory.max": str(CGROUP_MEMORY_MAX_BYTES),
        "memory.high": str(CGROUP_MEMORY_HIGH_BYTES),
        "memory.swap.max": str(CGROUP_MEMORY_SWAP_MAX),
        "memory.oom.group": str(CGROUP_MEMORY_OOM_GROUP),
    }
    for name, target in targets.items():
        p = cg / name
        try:
            p.write_text(target + "\n")
        except OSError as e:
            raise Refusal(
                REFUSAL_NAMES["cgroup_config"],
                f"cannot set {p} to {target}: {e}",
            )
        got = read_flat(p)
        if got != target:
            raise Refusal(
                REFUSAL_NAMES["cgroup_config"],
                f"{p} is {got}, expected {target}",
            )
    return {k: read_flat(cg / k) for k in targets}


def rlimit_prefix(as_bytes: int = RLIMIT_AS_BYTES, data_bytes: int = RLIMIT_DATA_BYTES) -> list[str]:
    if not PRLIMIT.exists():
        raise Refusal(REFUSAL_NAMES["rlimit"], f"missing {PRLIMIT}; cannot enforce RLIMIT_AS/DATA backstop")
    return [
        str(PRLIMIT),
        f"--as={as_bytes}:{as_bytes}",
        f"--data={data_bytes}:{data_bytes}",
        "--",
    ]


def _unique_unit(prefix: str) -> str:
    return f"xstk2-1tb-w3-{prefix}-{os.getpid()}-{int(time.time() * 1000)}"


def _systemd_run_prefix(unit: str) -> list[str]:
    if not shutil.which("systemd-run"):
        raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], "systemd-run not found; cannot create a delegated user scope")
    return [
        "systemd-run", "--user", "--scope", "--quiet", "--collect",
        "--unit", unit,
        "-p", f"MemoryMax={CGROUP_MEMORY_MAX_BYTES}",
        "-p", f"MemoryHigh={CGROUP_MEMORY_HIGH_BYTES}",
        "-p", f"MemorySwapMax={CGROUP_MEMORY_SWAP_MAX}",
        "--",
    ]


def cgroup_capability_probe() -> dict:
    cg = cgroup_v2_path()
    controllers = read_flat(Path("/sys/fs/cgroup/cgroup.controllers")).split()
    if "memory" not in controllers:
        raise Refusal(REFUSAL_NAMES["cgroup_unavailable"], f"memory controller not in {controllers}")
    unit = _unique_unit("probe")
    cp = subprocess.run(_systemd_run_prefix(unit) + ["/bin/true"], capture_output=True, text=True, timeout=60)
    if cp.returncode != 0:
        raise Refusal(
            REFUSAL_NAMES["cgroup_unavailable"],
            f"delegated user scope probe failed rc={cp.returncode}: {cp.stderr.strip()}",
        )
    return {
        "available": True,
        "method": "systemd-run --user --scope",
        "current_cgroup": str(cg),
        "controllers": controllers,
        "memory_max": CGROUP_MEMORY_MAX_BYTES,
        "memory_high": CGROUP_MEMORY_HIGH_BYTES,
        "memory_swap_max": CGROUP_MEMORY_SWAP_MAX,
        "memory_oom_group": CGROUP_MEMORY_OOM_GROUP,
    }


def cgroup_probe_inner() -> dict:
    cg = cgroup_v2_path()
    if str(cg) == "/sys/fs/cgroup" or not cg.name.startswith("xstk2-1tb-w3-") or not cg.name.endswith(".scope"):
        raise Refusal(REFUSAL_NAMES["cgroup_membership"], f"probe must run in a dedicated xstk2-1tb-w3-*.scope, got {cg}")
    procs_before = assert_only_launched_tree(cg, os.getpid())
    if procs_before != [os.getpid()]:
        raise Refusal(REFUSAL_NAMES["cgroup_membership"], f"dedicated probe scope has extra pids {procs_before}")
    controls = configure_cgroup(cg)
    child = subprocess.run(
        rlimit_prefix() + [
            sys.executable, "-c",
            "import json,resource;"
            "print(json.dumps({'RLIMIT_AS':list(resource.getrlimit(resource.RLIMIT_AS)),"
            "'RLIMIT_DATA':list(resource.getrlimit(resource.RLIMIT_DATA))}))",
        ],
        capture_output=True, text=True, timeout=60,
    )
    if child.returncode != 0:
        raise Refusal(
            REFUSAL_NAMES["rlimit"],
            f"RLIMIT_AS/DATA probe child failed rc={child.returncode}: {child.stderr.strip()}",
        )
    try:
        rlim = json.loads(child.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as e:
        raise Refusal(REFUSAL_NAMES["rlimit"], f"RLIMIT probe output invalid: {e}: {child.stdout!r}")
    if rlim.get("RLIMIT_AS") != [RLIMIT_AS_BYTES, RLIMIT_AS_BYTES] or rlim.get("RLIMIT_DATA") != [RLIMIT_DATA_BYTES, RLIMIT_DATA_BYTES]:
        raise Refusal(REFUSAL_NAMES["rlimit"], f"RLIMIT child limits {rlim} do not match backstop")
    assert_only_launched_tree(cg, os.getpid())
    snap = cgroup_snapshot(cg)
    events = snap["memory_events"]
    if events.get("oom", 0) or events.get("oom_kill", 0) or events.get("oom_group_kill", 0):
        raise Refusal(REFUSAL_NAMES["cgroup_oom"], f"probe cgroup recorded OOM events: {events}")
    return {
        "schema": PROBE_SCHEMA,
        "ok": True,
        "launched_1tb_build": False,
        "cgroup": snap,
        "controls": controls,
        "rlimit_child": rlim,
        "rlimit_expected": {"RLIMIT_AS": [RLIMIT_AS_BYTES, RLIMIT_AS_BYTES], "RLIMIT_DATA": [RLIMIT_DATA_BYTES, RLIMIT_DATA_BYTES]},
    }


def run_cgroup_probe() -> dict:
    cgroup_capability_probe()
    unit = _unique_unit("cgroupprobe")
    cp = subprocess.run(
        _systemd_run_prefix(unit) + [sys.executable, str(Path(__file__).resolve()), "--mode", "cgroup-probe"],
        capture_output=True, text=True, timeout=120,
    )
    if cp.returncode != 0:
        raise Refusal(
            REFUSAL_NAMES["cgroup_config"],
            f"cgroup probe failed rc={cp.returncode}: {cp.stderr.strip()[-2000:]}",
        )
    try:
        return json.loads(cp.stdout.strip())
    except ValueError as e:
        raise Refusal(REFUSAL_NAMES["cgroup_config"], f"cgroup probe returned invalid JSON: {e}: {cp.stdout!r}")


def resolve_geometry(args) -> tuple[int, int, int, int]:
    """Resolve preflight geometry from explicit flags or the docs-map manifest."""
    n = args.n
    docs = args.docs
    if docs is None and args.docs_map:
        mpath = resolve_path(Path(args.docs_map)) / "MANIFEST.json"
        if not mpath.is_file():
            raise Refusal(
                REFUSAL_NAMES["input"],
                f"--docs-map {args.docs_map} has no MANIFEST.json; pass --docs explicitly",
            )
        try:
            man = json.loads(mpath.read_text())
            docs = int(man["doc_count"])
            corpus_bytes = int(man["corpus_bytes"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise Refusal(REFUSAL_NAMES["input"], f"cannot derive docs-map geometry from {mpath}: {e}")
        if args.corpus:
            try:
                raw_size = resolve_path(Path(args.corpus)).stat().st_size
            except OSError as e:
                raise Refusal(REFUSAL_NAMES["input"], f"cannot stat --corpus {args.corpus}: {e}")
            if raw_size != corpus_bytes:
                raise Refusal(
                    REFUSAL_NAMES["input"],
                    f"raw corpus {raw_size} B != docs-map MANIFEST corpus_bytes {corpus_bytes} B (exact map required)",
                )
        if n is None:
            projected_tokens = (corpus_bytes * 2_454_373_233) // 10_000_000_000
            n = projected_tokens + docs + 1
    if n is None:
        n = REFERENCE_N
    if docs is None:
        docs = REFERENCE_D
    m = args.m if args.m is not None else projected_mk(n)[0]
    k = args.k if args.k is not None else projected_mk(n)[1]
    return n, docs, m, k


# --------------------------------------------------------------- preflight

def preflight_record(out_path: Path, scratch_path: Path, n: int, d: int, m: int, k: int,
                     workers: int, cgroup_probe: dict | None = None) -> dict:
    paths = validate_paths(out_path, scratch_path)
    if cgroup_probe is None:
        cgroup_probe = cgroup_capability_probe()
    out_bytes = paths["output"]
    scratch_bytes = paths["scratch"]
    out_fs = statvfs_record(Path(out_bytes))
    scratch_fs = statvfs_record(Path(scratch_bytes))
    same_filesystem = out_fs["device"] == scratch_fs["device"]
    free_min = min(out_fs["avail_bytes"], scratch_fs["avail_bytes"])
    fit = fit_record(n, d, m, k, SIGMA, workers,
                     scratch_fs["avail_bytes"], out_fs["avail_bytes"], same_filesystem)
    strategy = {
        "output": out_fs,
        "scratch": scratch_fs,
        "same_filesystem": same_filesystem,
        "free_bytes_min": free_min,
        "allowed_root_filesystems": {str(r): statvfs_record(r) for r in ALLOWED_ROOTS},
        "scratch_required_free_bytes": fit["projections"]["scratch_required_free_bytes"],
        "output_required_free_bytes": fit["projections"]["output_required_free_bytes"],
        "required_free_bytes": fit["projections"]["required_free_bytes"],
        "free_space_safety_margin_pct": FREE_SPACE_SAFETY_MARGIN_PCT,
        "ok": fit["checks"]["free_space_available"],
    }
    record = {
        "schema": PREFLIGHT_SCHEMA,
        "resource_policy": policy_record(),
        "attempt_cgroup": {
            "memory_max_bytes": CGROUP_MEMORY_MAX_BYTES,
            "memory_high_bytes": CGROUP_MEMORY_HIGH_BYTES,
            "memory_swap_max": CGROUP_MEMORY_SWAP_MAX,
            "memory_oom_group": CGROUP_MEMORY_OOM_GROUP,
            "rlimit_as_bytes": RLIMIT_AS_BYTES,
            "rlimit_data_bytes": RLIMIT_DATA_BYTES,
        },
        "cgroup_v2": cgroup_probe,
        "geometry": fit["geometry"],
        "projections": fit["projections"],
        "fit": fit,
        "paths": paths,
        "free_space": strategy,
        "refusal_names": {
            **REFUSAL_NAMES,
            "product": PRODUCT_REFUSAL_NAMES,
            "retired_product": RETIRED_PRODUCT_REFUSAL_NAMES,
        },
        "operator_decision_points": OPERATOR_DECISION_POINTS,
        "page_cache_caveat": (
            "cgroup v2 memory.max counts file-backed page cache and mapped scratch; "
            "512 GiB is an attempt cap, not an anonymous-only RSS cap. Record memory.peak, "
            "memory.stat workingset_refault_file/pgmajfault and memory.pressure before "
            "claiming any S2/S3 working-set feasibility."
        ),
        "output_state": {
            "exists": Path(out_bytes).exists(),
            "partial_exists": Path(paths["output_partial"]).exists(),
        },
        "launched_1tb_build": False,
    }
    if not fit["ok"]:
        f = fit["failures"][0]
        raise Refusal(
            f["code"],
            f"{f['product_code']}: {f['detail']}",
            {"preflight": record, "product_code": f["product_code"]},
        )
    record["status"] = "ADMITTED"
    return record


def write_json(path: Path | None, obj: dict) -> None:
    text = json.dumps(obj, indent=1, sort_keys=True) + "\n"
    if path is None:
        print(text, end="")
        return
    p = resolve_path(path)
    if not is_under_allowed_root(p):
        raise Refusal(REFUSAL_NAMES["path"], f"--out-json {p} is outside the allowed roots {ALLOWED_ROOTS_TEXT}")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(p)
    print(text, end="")


def assert_refusal(fn, expected_code: str) -> dict:
    try:
        fn()
    except Refusal as e:
        if e.code != expected_code:
            raise AssertionError(f"expected {expected_code}, got {e.code}: {e}")
        return {"code": e.code, "message": str(e)}
    raise AssertionError(f"expected refusal {expected_code}, but call succeeded")


def run_self_test() -> dict:
    base = Path(tempfile.mkdtemp(prefix="xstk2-1tb-w3-selftest-", dir=str(ALLOWED_ROOT)))
    try:
        out_dir = base / "out"
        out_dir.mkdir()
        out = out_dir / "index.xstk2"
        scratch = base / "scratch-build"
        cg_cap = cgroup_capability_probe()
        pre = preflight_record(
            out, scratch, REFERENCE_N, REFERENCE_D, REFERENCE_M, REFERENCE_K,
            DEFAULT_WORKERS, cgroup_probe=cg_cap,
        )
        proj = pre["projections"]
        assert pre["schema"] == PREFLIGHT_SCHEMA
        assert pre["resource_policy"]["name"] == POLICY_NAME
        assert pre["resource_policy"]["fixed_output_cap_bytes"] is None
        assert pre["resource_policy"]["fixed_scratch_cap_bytes"] is None
        assert pre["resource_policy"]["fixed_stage_rss_cap_bytes"] is None
        assert pre["resource_policy"]["fixed_tree_rss_cap_bytes"] is None
        assert pre["resource_policy"]["fixed_wall_cap_s"] is None
        assert pre["resource_policy"]["free_space_safety_margin_pct"] == 10
        assert pre["attempt_cgroup"]["memory_max_bytes"] == 549_755_813_888
        assert proj["output_bytes"] == 621_830_535_837
        assert proj["scratch_peak_bytes"] == 3_801_851_229_466
        assert proj["wall_s"] == 347_573
        assert proj["declared_max_stage_credit_bytes"] == 34_359_738_368
        assert proj["projected_tree_rss_bytes"] == 36_507_222_016
        assert proj["formula_required_free_bytes"] == 4_866_049_941_834
        assert proj["required_free_bytes"] == 4_866_049_941_834
        assert pre["fit"]["ok"] is True
        assert pre["free_space"]["ok"] is True
        probe = run_cgroup_probe()
        assert probe["schema"] == PROBE_SCHEMA and probe["ok"] is True
        assert probe["controls"]["memory.max"] == str(CGROUP_MEMORY_MAX_BYTES)
        assert probe["controls"]["memory.high"] == str(CGROUP_MEMORY_HIGH_BYTES)
        assert probe["controls"]["memory.swap.max"] == "0"
        assert probe["controls"]["memory.oom.group"] == "1"
        snap = probe["cgroup"]
        assert snap["memory_peak"] > 0
        assert snap["memory_events"].get("oom", 0) == 0
        assert snap["memory_events"].get("oom_kill", 0) == 0
        assert "workingset_refault_file" in snap["memory_stat_selected"]
        assert "pgmajfault" in snap["memory_stat_selected"]
        assert "some avg10=" in snap["memory_pressure"]
        assert isinstance(snap["loadavg"], list)
        assert probe["rlimit_child"]["RLIMIT_AS"] == [RLIMIT_AS_BYTES, RLIMIT_AS_BYTES]
        assert probe["rlimit_child"]["RLIMIT_DATA"] == [RLIMIT_DATA_BYTES, RLIMIT_DATA_BYTES]

        tested = []

        def check_refusal(fn, code):
            tested.append(assert_refusal(fn, code))

        check_refusal(
            lambda: validate_paths(Path("/tmp/xstk2-1tb-evil.xstk2"), Path("/tmp/xstk2-1tb-evil-scratch")),
            REFUSAL_NAMES["path"],
        )
        # nvme1n1/erikg is now an operator-approved root; nvme3 (and every
        # other root) stays refused.
        bad_root_out = Path("/mnt/nvme3n1/erikg/xstk2-1tb-w3-nope.xstk2")
        check_refusal(lambda: validate_paths(bad_root_out, scratch), REFUSAL_NAMES["path"])
        nvme1_out = Path("/mnt/nvme1n1/erikg/xstk2-1tb-w3-selftest-nvme1/out/index.xstk2")
        nvme1_scratch = Path("/mnt/nvme1n1/erikg/xstk2-1tb-w3-selftest-nvme1/scratch-build")
        nvme1_paths = validate_paths(nvme1_out, nvme1_scratch)
        assert nvme1_paths["allowed_roots"] == [str(r) for r in ALLOWED_ROOTS]
        assert nvme1_paths["under_allowed_root"] is True
        nvme1_pre = preflight_record(
            nvme1_out, nvme1_scratch, REFERENCE_N, REFERENCE_D, REFERENCE_M, REFERENCE_K,
            DEFAULT_WORKERS, cgroup_probe=cg_cap,
        )
        assert nvme1_pre["fit"]["ok"] is True
        assert nvme1_pre["paths"]["allowed_roots"] == [str(r) for r in ALLOWED_ROOTS]
        assert nvme1_pre["free_space"]["allowed_root_filesystems"]["/mnt/nvme1n1/erikg"]["avail_bytes"] > 0
        assert nvme1_pre["free_space"]["allowed_root_filesystems"]["/mnt/nvme2n1/erikg"]["avail_bytes"] > 0
        existing = out_dir / "existing.xstk2"
        existing.write_bytes(b"existing")
        check_refusal(lambda: validate_paths(existing, scratch), REFUSAL_NAMES["output_exists"])
        nonempty = base / "nonempty-scratch"
        nonempty.mkdir()
        (nonempty / "partial").write_text("x")
        check_refusal(lambda: validate_paths(out, nonempty), REFUSAL_NAMES["scratch_nonempty"])
        required = pre["projections"]["required_free_bytes"]
        low_free = fit_record(
            REFERENCE_N, REFERENCE_D, REFERENCE_M, REFERENCE_K, SIGMA,
            DEFAULT_WORKERS, required - 1, required - 1, True,
        )
        check_refusal(lambda: require_fit(low_free), REFUSAL_NAMES["free_space"])
        # The 1 TB reference geometry itself exceeds the retired default
        # output/scratch/stage/wall ceilings and is admitted on physical free
        # space alone; the same holds for a synthetic geometry past every
        # retired profile ceiling.
        assert pre["fit"]["ok"] is True
        retired_floor = {n: pre["projections"][n] for n in (
            "output_bytes", "scratch_peak_bytes", "wall_s")}
        assert retired_floor["output_bytes"] > 80_000_000_000
        assert retired_floor["scratch_peak_bytes"] > 256_000_000_000
        uncapped = fit_record(
            280_000_000_000, 180_000_000, 9_000_000_000, 9_000_000_000, SIGMA,
            1, 10_000_000_000_000, 10_000_000_000_000, True,
        )
        assert uncapped["ok"] is True
        assert uncapped["projections"]["output_bytes"] > 700_000_000_000
        assert uncapped["projections"]["wall_s"] > 432_000
        assert uncapped["checks"]["no_fixed_output_cap"] is True
        assert uncapped["checks"]["no_fixed_wall_cap"] is True
        # Invalid geometry stays a fail-closed correctness refusal.
        bad_geom = fit_record(1, 1, 1, 1, SIGMA, 1, 10**15, 10**15, True)
        check_refusal(lambda: require_fit(bad_geom), REFUSAL_NAMES["input"])
        return {
            "schema": SELFTEST_SCHEMA,
            "ok": True,
            "launched_1tb_build": False,
            "preflight": pre,
            "cgroup_probe": probe,
            "refusals_tested": tested,
            "notes": [
                "No xsa build process was launched; only a tiny scoped RLIMIT/cgroup probe child ran.",
                "No fixed output/scratch/stage/tree/wall product caps; physical disk fit + cgroup/RLIMIT enforcement.",
                "Page-cache/refault caveat and S2/S3 working-set risk remain operator decision points.",
            ],
        }
    finally:
        shutil.rmtree(base, ignore_errors=True)


# ----------------------------------------------------------------- run mode

def build_product_command(args) -> list[str]:
    if args.xsa is None:
        raise Refusal(REFUSAL_NAMES["input"], "--xsa is required for run mode")
    xsa = resolve_path(Path(args.xsa))
    if not xsa.is_file():
        raise Refusal(REFUSAL_NAMES["input"], f"xsa binary {xsa} does not exist")
    for label, val in (
        ("--tokenizer", args.tokenizer), ("--tokenizer-config", args.tokenizer_config),
        ("--corpus", args.corpus), ("--docs-map", args.docs_map),
    ):
        if val is None:
            raise Refusal(REFUSAL_NAMES["input"], f"{label} is required for run mode")
        p = resolve_path(Path(val))
        if not p.exists():
            raise Refusal(REFUSAL_NAMES["input"], f"{label} path {p} does not exist")
    cmd = [
        str(xsa), "token-build", "--input-mode", "builtin-tokenizer",
        "--tokenizer", str(resolve_path(Path(args.tokenizer))),
        "--tokenizer-config", str(resolve_path(Path(args.tokenizer_config))),
        "--corpus", str(resolve_path(Path(args.corpus))),
        "--docs-map", str(resolve_path(Path(args.docs_map))),
        "-o", str(resolve_path(Path(args.output))),
        "-T", str(resolve_path(Path(args.scratch))),
        "-j", str(args.threads),
        "--exec-range-ranks", "0",
    ]
    if args.validate_against_tier1:
        cmd.extend(["--validate-against-tier1", str(resolve_path(Path(args.validate_against_tier1)))])
    return rlimit_prefix() + cmd


def run_uncapped_build(cmd: list[str], *, out_path: Path, scratch_dir: Path,
                       logs_dir: Path, tag: str, poll_s: float = 2.0) -> dict:
    """Run the build with telemetry only and no fixed resource caps.

    Physical memory is enforced by the dedicated cgroup scope + RLIMIT
    backstops; the operator/gate may stop the process group explicitly.  No
    fixed output/scratch/RSS/wall kill thresholds are applied.
    """
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdout_log = logs_dir / f"{tag}.stdout.log"
    stderr_log = logs_dir / f"{tag}.stderr.log"
    full = ["/usr/bin/time", "-v"] + [str(x) for x in cmd]
    t0 = time.time()
    load_start = wbr.loadavg()
    df_start = subprocess.run(["df", "-B1", "/tmp", "/mnt/nvme2n1", "/mnt/nvme1n1"], capture_output=True, text=True).stdout
    peaks = {
        "tree_rss_kb": 0,
        "tree_pss_kb": 0,
        "max_proc_rss_kb": 0,
        "scratch_bytes": 0,
        "scratch_dir_walk_bytes": 0,
        "scratch_unlinked_or_mapped_bytes": 0,
        "out_partial_bytes": 0,
        "max_concurrent_procs": 0,
        "main_rss_kb": 0,
        "main_pss_kb": 0,
    }
    samples = []
    stop_evt = threading.Event()
    operator_stop = {"stopped": False, "reason": None}
    partial_path = Path(str(out_path) + ".partial")
    with open(stdout_log, "w") as fo, open(stderr_log, "w") as fe:
        proc = subprocess.Popen(full, stdout=fo, stderr=fe, start_new_session=True)
        pgid = proc.pid

        def monitor():
            while not stop_evt.is_set():
                t = time.time() - t0
                pids = wbr.proc_group_pids(pgid)
                rss = 0
                pss = 0
                max_rss = 0
                for pid in pids:
                    r = wbr.proc_status_kb(pid, "VmRSS:")
                    p = wbr.proc_pss_kb(pid)
                    rss += r
                    pss += p
                    if r > max_rss:
                        max_rss = r
                main_rss = wbr.proc_status_kb(proc.pid, "VmRSS:")
                main_pss = wbr.proc_pss_kb(proc.pid)
                ext = wbr.proc_group_scratch_extents(pgid, scratch_dir) if scratch_dir.exists() else {
                    "total_bytes": 0, "dir_walk_bytes": 0,
                    "unlinked_or_mapped_extra_bytes": 0, "extent_count": 0}
                scratch_b = ext["total_bytes"]
                partial_b = partial_path.stat().st_size if partial_path.exists() else 0
                out_b = out_path.stat().st_size if out_path.exists() else 0
                peaks["tree_rss_kb"] = max(peaks["tree_rss_kb"], rss)
                peaks["tree_pss_kb"] = max(peaks["tree_pss_kb"], pss)
                peaks["max_proc_rss_kb"] = max(peaks["max_proc_rss_kb"], max_rss)
                peaks["main_rss_kb"] = max(peaks["main_rss_kb"], main_rss)
                peaks["main_pss_kb"] = max(peaks["main_pss_kb"], main_pss)
                peaks["scratch_bytes"] = max(peaks["scratch_bytes"], scratch_b)
                peaks["scratch_dir_walk_bytes"] = max(peaks["scratch_dir_walk_bytes"], ext["dir_walk_bytes"])
                peaks["scratch_unlinked_or_mapped_bytes"] = max(
                    peaks["scratch_unlinked_or_mapped_bytes"],
                    ext["unlinked_or_mapped_extra_bytes"],
                )
                peaks["out_partial_bytes"] = max(peaks["out_partial_bytes"], partial_b)
                peaks["max_concurrent_procs"] = max(peaks["max_concurrent_procs"], len(pids))
                samples.append({
                    "t_s": round(t, 2),
                    "loadavg": wbr.loadavg(),
                    "procs": len(pids),
                    "tree_rss_kb": rss,
                    "tree_pss_kb": pss,
                    "max_proc_rss_kb": max_rss,
                    "main_rss_kb": main_rss,
                    "main_pss_kb": main_pss,
                    "scratch_bytes": scratch_b,
                    "scratch_dir_walk_bytes": ext["dir_walk_bytes"],
                    "scratch_unlinked_or_mapped_bytes": ext["unlinked_or_mapped_extra_bytes"],
                    "scratch_extent_count": ext["extent_count"],
                    "out_partial_bytes": partial_b,
                    "out_bytes": out_b,
                })
                stop_evt.wait(poll_s)

        th = threading.Thread(target=monitor, daemon=True)
        th.start()
        try:
            try:
                rc = proc.wait()
            except KeyboardInterrupt:
                operator_stop["stopped"] = True
                operator_stop["reason"] = "operator SIGINT"
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except OSError:
                    pass
                rc = proc.wait()
        finally:
            stop_evt.set()
            th.join(timeout=5)
    wall_s = time.time() - t0
    stderr_text = stderr_log.read_text(errors="replace")
    stdout_text = stdout_log.read_text(errors="replace")
    time_v = wbr.parse_time_v(stderr_text)
    journal = wbr.build_metrics_from_stderr(stderr_text)
    out_bytes = out_path.stat().st_size if out_path.exists() else 0
    out_sha = wbr.sha256_file(out_path) if out_path.exists() and out_path.is_file() else None
    scratch_final = wbr.tree_bytes(scratch_dir) if scratch_dir.exists() else 0
    df_end = subprocess.run(["df", "-B1", "/tmp", "/mnt/nvme2n1", "/mnt/nvme1n1"], capture_output=True, text=True).stdout
    ledger = wbr.reported_scratch_ledger_peaks(stderr_text)
    return {
        "tag": tag,
        "command": [str(x) for x in cmd],
        "full_command": full,
        "rc": rc,
        "wall_s": round(wall_s, 3),
        "time_v": time_v,
        "journal": journal,
        "out_path": str(out_path),
        "out_bytes": out_bytes,
        "out_sha256": out_sha,
        "scratch_dir": str(scratch_dir),
        "scratch_peak_bytes": peaks["scratch_bytes"],
        "scratch_dir_walk_peak_bytes": peaks["scratch_dir_walk_bytes"],
        "scratch_unlinked_or_mapped_peak_bytes": peaks["scratch_unlinked_or_mapped_bytes"],
        "scratch_reported_ledger_peak_bytes": ledger["scratch_peak_bytes"],
        "scratch_reported_ledger": ledger,
        "scratch_final_bytes": scratch_final,
        "monitor_peaks": peaks,
        "monitor_samples_count": len(samples),
        "monitor_sample_interval_s": poll_s,
        "monitor_samples": samples,
        "operator_stop": operator_stop,
        "loadavg_start": load_start,
        "loadavg_end": wbr.loadavg(),
        "df_start": df_start,
        "df_end": df_end,
        "stdout_log": str(stdout_log),
        "stderr_log": str(stderr_log),
        "stdout_tail": stdout_text[-2000:],
        "stderr_tail": stderr_text[-4000:],
        "nproc": os.cpu_count(),
    }


def run_in_scope(args) -> int:
    cg = cgroup_v2_path()
    if str(cg) == "/sys/fs/cgroup" or not cg.name.startswith("xstk2-1tb-w3-run-") or not cg.name.endswith(".scope"):
        raise Refusal(
            REFUSAL_NAMES["cgroup_membership"],
            f"in-scope run must be inside a dedicated xstk2-1tb-w3-run-*.scope, got {cg}",
        )
    procs_at_entry = assert_only_launched_tree(cg, os.getpid())
    if procs_at_entry != [os.getpid()]:
        raise Refusal(REFUSAL_NAMES["cgroup_membership"], f"scope must contain only the runner at entry, got {procs_at_entry}")
    controls = configure_cgroup(cg)
    before = cgroup_snapshot(cg)
    n = args.n if args.n is not None else REFERENCE_N
    d = args.docs if args.docs is not None else REFERENCE_D
    m = args.m if args.m is not None else projected_mk(n)[0]
    k = args.k if args.k is not None else projected_mk(n)[1]
    pre = preflight_record(
        Path(args.output), Path(args.scratch), n, d, m, k, args.threads,
        cgroup_probe={"available": True, "method": "in-scope", "current_cgroup": str(cg)},
    )
    out_path = Path(pre["paths"]["output"])
    scratch_path = Path(pre["paths"]["scratch"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scratch_path.mkdir(parents=True, exist_ok=True)
    logs_dir = resolve_path(Path(args.logs_dir)) if args.logs_dir else (resolve_path(out_path.parent) / "logs")
    if not is_under_allowed_root(logs_dir):
        raise Refusal(REFUSAL_NAMES["path"], f"logs dir {logs_dir} is outside the allowed roots {ALLOWED_ROOTS_TEXT}")
    logs_dir.mkdir(parents=True, exist_ok=True)
    cmd = build_product_command(args)
    limits = {
        "cgroup_memory_max_bytes": CGROUP_MEMORY_MAX_BYTES,
        "cgroup_memory_high_bytes": CGROUP_MEMORY_HIGH_BYTES,
        "cgroup_memory_swap_max": CGROUP_MEMORY_SWAP_MAX,
        "cgroup_memory_oom_group": CGROUP_MEMORY_OOM_GROUP,
        "rlimit_as_bytes": RLIMIT_AS_BYTES,
        "rlimit_data_bytes": RLIMIT_DATA_BYTES,
        "fixed_output_cap_bytes": None,
        "fixed_scratch_cap_bytes": None,
        "fixed_stage_or_tree_rss_cap_bytes": None,
        "fixed_wall_cap_s": None,
    }
    membership_errors: list[str] = []
    stop = threading.Event()

    def membership_watch():
        while not stop.is_set():
            try:
                assert_only_launched_tree(cg, os.getpid())
            except Refusal as e:
                membership_errors.append(str(e))
                return
            stop.wait(1.0)

    watcher = threading.Thread(target=membership_watch, daemon=True)
    watcher.start()
    try:
        rec = run_uncapped_build(
            cmd, out_path=out_path, scratch_dir=scratch_path,
            logs_dir=logs_dir, tag="xstk2_1tb_build", poll_s=2.0,
        )
    finally:
        stop.set()
        watcher.join(timeout=5)
    assert_only_launched_tree(cg, os.getpid())
    if membership_errors:
        raise Refusal(REFUSAL_NAMES["cgroup_membership"], membership_errors[0])
    after = cgroup_snapshot(cg)
    events = after["memory_events"]
    oom = events.get("oom", 0) or events.get("oom_kill", 0) or events.get("oom_group_kill", 0)
    ok = rec.get("rc") == 0 and not oom
    result = {
        "schema": RUN_SCHEMA,
        "resource_policy": policy_record(),
        "cgroup": {"controls": controls, "before": before, "after": after},
        "rlimits": {"as_bytes": RLIMIT_AS_BYTES, "data_bytes": RLIMIT_DATA_BYTES},
        "preflight": pre,
        "limits": limits,
        "run": rec,
        "ok": ok,
        "launched_1tb_build": True,
    }
    if oom:
        result["refusal"] = {
            "code": REFUSAL_NAMES["cgroup_oom"],
            "memory_events": events,
        }
    write_json(Path(args.result_json) if args.result_json else None, result)
    return 0 if ok else 1


def run_outer(args) -> int:
    out = resolve_path(Path(args.output))
    scratch = resolve_path(Path(args.scratch))
    n, d, m, k = resolve_geometry(args)
    # Fail closed on paths/fit/cgroup before creating the attempt scope.
    preflight_record(out, scratch, n, d, m, k, args.threads)
    build_product_command(args)
    if args.result_json:
        rp = resolve_path(Path(args.result_json))
        if not is_under_allowed_root(rp):
            raise Refusal(REFUSAL_NAMES["path"], f"--result-json {rp} is outside the allowed roots {ALLOWED_ROOTS_TEXT}")
        rp.parent.mkdir(parents=True, exist_ok=True)
    inner = [
        sys.executable, str(Path(__file__).resolve()), "--mode", "in-scope-run",
        "--output", str(out), "--scratch", str(scratch),
        "--n", str(n), "--docs", str(d), "--m", str(m), "--k", str(k),
        "--threads", str(args.threads),
    ]
    for flag, val in (
        ("--xsa", args.xsa), ("--corpus", args.corpus), ("--docs-map", args.docs_map),
        ("--tokenizer", args.tokenizer), ("--tokenizer-config", args.tokenizer_config),
        ("--validate-against-tier1", args.validate_against_tier1),
        ("--logs-dir", args.logs_dir), ("--result-json", args.result_json),
    ):
        if val:
            inner.extend([flag, str(val)])
    unit = _unique_unit("run")
    cp = subprocess.run(_systemd_run_prefix(unit) + inner)
    return cp.returncode


# --------------------------------------------------------------------- CLI

def make_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["plan", "dry-run", "self-test", "run", "cgroup-probe", "in-scope-run"], default="plan")
    ap.add_argument("--output", default=str(ALLOWED_ROOT / "xstk2-1tb-w3/out/index.xstk2"))
    ap.add_argument("--scratch", default=str(ALLOWED_ROOT / "xstk2-1tb-w3/scratch-build"))
    ap.add_argument("--n", type=int, default=None)
    ap.add_argument("--docs", type=int, default=None)
    ap.add_argument("--m", type=int, default=None)
    ap.add_argument("--k", type=int, default=None)
    ap.add_argument("--threads", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--xsa", default=str(ROOT / "xsa/target/release/xsa"))
    ap.add_argument("--corpus", default=None)
    ap.add_argument("--docs-map", dest="docs_map", default=None)
    ap.add_argument("--tokenizer", default=None)
    ap.add_argument("--tokenizer-config", dest="tokenizer_config", default=None)
    ap.add_argument("--validate-against-tier1", dest="validate_against_tier1", default=None)
    ap.add_argument("--logs-dir", dest="logs_dir", default=None)
    ap.add_argument("--result-json", dest="result_json", default=None)
    ap.add_argument("--out-json", dest="out_json", default=None)
    return ap


def main() -> int:
    args = make_parser().parse_args()
    try:
        if args.mode == "cgroup-probe":
            print(json.dumps(cgroup_probe_inner(), sort_keys=True))
            return 0
        if args.mode == "self-test":
            result = run_self_test()
            write_json(Path(args.out_json) if args.out_json else None, result)
            return 0
        if args.mode == "in-scope-run":
            return run_in_scope(args)
        if args.mode == "run":
            return run_outer(args)
        # plan / dry-run
        n, d, m, k = resolve_geometry(args)
        rec = preflight_record(Path(args.output), Path(args.scratch), n, d, m, k, args.threads)
        write_json(Path(args.out_json) if args.out_json else None, rec)
        return 0
    except Refusal as e:
        out = {
            "schema": PREFLIGHT_SCHEMA,
            "status": "REFUSED",
            "resource_policy": policy_record(),
            "refusal": {"code": e.code, "message": str(e), "detail": e.detail},
            "launched_1tb_build": False,
        }
        try:
            write_json(Path(args.out_json) if args.out_json else None, out)
        except Exception:
            print(json.dumps(out, indent=1, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
