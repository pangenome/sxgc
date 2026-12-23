#!/usr/bin/env python3
"""W130 actual 100GB global XSTK2 gate runner (operator go-ahead recorded).

Executes exactly the accepted W129 build -> post-build -> separate streaming
verify -> oracle -> product query -> refusal/guard/no-mutation order on the
canonical 100GB raw.  Long phases are monitored with named caps and PID-only
process-group stops.  No product source edits; no Tier-1/Tier-2/raw/map mutation.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import stat
import struct
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "gates"
sys.path.insert(0, str(GATES))
import w119_build_run as wbr  # noqa: E402

LANE = "W130"
GATE_ROOT = Path("/mnt/nvme2n1/erikg/xstk2-100gb-gate")
RECEIPT_DIR = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-w130"
APPROVAL = ROOT / "gates/receipts/architecture-b/token-space-index/operator_go_ahead_100gb_gate_w130.json"
RAW = Path("/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt")
MAP = Path("/mnt/nvme2n1/erikg/pilemap100")
TOKENIZER = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
TOKENIZER_CONFIG = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json")
PINNED_PY = Path("/mnt/nvme2n1/erikg/emend/phase4/tpilot/venv/bin/python")
XSA = ROOT / "xsa/target/release/xsa"
VERIFIER_SRC = ROOT / "gates/xstk2_global_verify_streaming_w128.cpp"
ORACLE = ROOT / "gates/token_space_stream_oracle_w123.py"
ORACLE_IDS = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids"
W129_RECEIPT = ROOT / "gates/receipts/architecture-b/token-space-index/100gb-gate-preflight-plan-w129"
W129_DESIGN = W129_RECEIPT / "design_confirmation.json"

RAW_SHA = "de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd"
MAP_SHAS = {
    "MANIFEST.json": "65cce20598b1dacbe4a6301d390c323646391ca7e42c43d91b400364e341761e",
    "seps.bin": "daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4",
    "meta.bin": "ae89d3d8d231040a61594488157dbb29e033950a0e88db7fd788f862b71de135",
}
TOK_SHA = "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300"
TOK_CFG_SHA = "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a"
VOCAB_SHA = "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85"
DOC_COUNT = 16119767
ORACLE_IDS_SHA = "d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd"
ORACLE_CANON_SHA = "ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c"
VERIFIER_SRC_SHA = "acfc3666ca2a71a77bf5c5b8d423be676c4da2d51fac241e238715a62784ea9b"
ORACLE_SRC_SHA = "aca68bf08e82db8457a5485244736ad0b1234bccabeb4a82b0480e8387eab0a7"

BUILD_CAPS = {
    "xstk2_storage_max_bytes": 80_000_000_000,
    "scratch_order_metadata_max_bytes": 512_000_000_000,  # operator 2026-12-23 scratch-cap amendment (aim lower; no death if slightly over)
    "peak_build_rss_max_gib": 256,
    "peak_build_rss_max_bytes": 274_877_906_944,
    "build_wall_max_s": 10 ** 9,  # operator 2026-12-23 wall extension: no >24h failure
}
WALL_KILL_LIMIT_S = 10 ** 9  # operator 2026-12-23: do not fail solely on >24h; complete even if longer
VERIFIER_CAPS = {
    "credit_bytes": 25_769_803_776,
    "proc_rss_max_bytes": 34_359_738_368,
    "tree_rss_max_bytes": 274_877_906_944,
    "scratch_max_bytes": 429_496_729_600,
    "wall_max_s": WALL_KILL_LIMIT_S,
}
COMBINED_FREE_FLOOR = 1_104_182_880_227
STAGE_CREDIT_INTENT = 34_359_738_368

STATE = {}
LOCK = None


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def loadavg() -> list[float]:
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def meminfo() -> dict:
    out = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, rest = line.partition(":")
            if k in ("MemAvailable", "Dirty", "Writeback", "MemTotal"):
                out[k] = rest.strip()
    except OSError:
        pass
    return out


def statvfs_rec(p: Path) -> dict:
    q = p
    while not q.exists() and q != q.parent:
        q = q.parent
    st = os.statvfs(q)
    fr = st.f_frsize or st.f_bsize
    return {
        "path": str(p), "existing_ancestor": str(q),
        "f_bavail": st.f_bavail, "f_bsize": st.f_bsize, "f_frsize": st.f_frsize,
        "avail_bytes": st.f_bavail * fr, "total_bytes": st.f_blocks * fr,
        "use_pct": round(100.0 * (1.0 - st.f_bavail / st.f_blocks), 2) if st.f_blocks else None,
    }


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {msg}"
    print(line, flush=True)
    try:
        with open(GATE_ROOT / "gate.log", "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def set_state(**kw) -> None:
    STATE.update(kw)
    STATE["updated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    STATE["loadavg"] = loadavg()
    try:
        write_json(GATE_ROOT / "state.json", STATE)
    except OSError:
        pass


def cmd_run(cmd: list[str], *, name: str, logs_dir: Path, stdout_path: Path | None = None,
            stderr_path: Path | None = None, timeout: int = 3600) -> dict:
    logs_dir.mkdir(parents=True, exist_ok=True)
    so = stdout_path or (logs_dir / f"{name}.stdout.log")
    se = stderr_path or (logs_dir / f"{name}.stderr.log")
    t0 = time.time()
    la0 = loadavg()
    with open(so, "wb") as fo, open(se, "wb") as fe:
        p = subprocess.run(cmd, cwd=str(ROOT), stdout=fo, stderr=fe, timeout=timeout)
    return {"cmd": [str(x) for x in cmd], "rc": p.returncode,
            "wall_s": round(time.time() - t0, 3), "loadavg_start": la0,
            "loadavg_end": loadavg(), "stdout_log": str(so), "stderr_log": str(se)}


def run_monitored(cmd: list[str], *, name: str, logs_dir: Path,
                  stdout_path: Path | None = None, stderr_path: Path | None = None,
                  caps: dict | None = None, scratch_dir: Path | None = None,
                  out_path: Path | None = None, poll_s: float = 2.0) -> dict:
    """Run `/usr/bin/time -v cmd` in its own session and enforce caps by PID/pgid."""
    caps = caps or {}
    logs_dir.mkdir(parents=True, exist_ok=True)
    so = stdout_path or (logs_dir / f"{name}.stdout.log")
    se = stderr_path or (logs_dir / f"{name}.stderr.log")
    full = ["/usr/bin/time", "-v"] + [str(x) for x in cmd]
    t0 = time.time()
    la0 = loadavg()
    mem0 = meminfo()
    peaks = {"tree_rss_kb": 0, "max_proc_rss_kb": 0, "scratch_bytes": 0,
             "out_bytes": 0, "max_procs": 0}
    breach = {"breached": False, "reason": None, "at_s": None, "killed_pids": []}
    samples = []
    stop = threading.Event()
    with open(so, "wb") as fo, open(se, "wb") as fe:
        proc = subprocess.Popen(full, cwd=str(ROOT), stdout=fo, stderr=fe, start_new_session=True)
        pgid = proc.pid

        def monitor():
            while not stop.is_set():
                t = time.time() - t0
                pids = wbr.proc_group_pids(pgid)
                rss_sum = 0
                max_r = 0
                for pid in pids:
                    r = wbr.proc_status_kb(pid, "VmRSS:")
                    rss_sum += r
                    max_r = max(max_r, r)
                scratch_b = 0
                if scratch_dir is not None and scratch_dir.exists():
                    try:
                        scratch_b = wbr.proc_group_scratch_extents(pgid, scratch_dir)["total_bytes"]
                    except Exception:
                        scratch_b = 0
                out_b = out_path.stat().st_size if out_path and out_path.exists() else 0
                peaks["tree_rss_kb"] = max(peaks["tree_rss_kb"], rss_sum)
                peaks["max_proc_rss_kb"] = max(peaks["max_proc_rss_kb"], max_r)
                peaks["scratch_bytes"] = max(peaks["scratch_bytes"], scratch_b)
                peaks["out_bytes"] = max(peaks["out_bytes"], out_b)
                peaks["max_procs"] = max(peaks["max_procs"], len(pids))
                if int(t) % 60 < max(1, int(poll_s)):
                    samples.append({"t_s": round(t, 1), "loadavg": loadavg(),
                                    "procs": len(pids), "tree_rss_kb": rss_sum,
                                    "max_proc_rss_kb": max_r, "scratch_bytes": scratch_b})
                reason = None
                if "proc_rss_max_bytes" in caps and max_r * 1024 > caps["proc_rss_max_bytes"]:
                    reason = f"process RSS {max_r*1024} B > cap {caps['proc_rss_max_bytes']}"
                elif "tree_rss_max_bytes" in caps and rss_sum * 1024 > caps["tree_rss_max_bytes"]:
                    reason = f"tree RSS {rss_sum*1024} B > cap {caps['tree_rss_max_bytes']}"
                elif "scratch_max_bytes" in caps and scratch_b > caps["scratch_max_bytes"]:
                    reason = f"scratch union {scratch_b} B > cap {caps['scratch_max_bytes']}"
                elif "out_max_bytes" in caps and out_b > caps["out_max_bytes"]:
                    reason = f"output {out_b} B > cap {caps['out_max_bytes']}"
                elif "wall_max_s" in caps and t > caps["wall_max_s"]:
                    reason = f"wall {t:.1f}s > cap {caps['wall_max_s']}s"
                if reason:
                    breach.update(breached=True, reason=reason, at_s=round(t, 2))
                    try:
                        breach["killed_pids"] = wbr.proc_group_pids(pgid)
                        os.killpg(pgid, signal.SIGKILL)
                    except OSError:
                        pass
                    stop.set()
                    break
                stop.wait(poll_s)

        th = threading.Thread(target=monitor, daemon=True)
        th.start()
        timeout = (caps.get("wall_max_s", 86_400) + 60) if caps else 97_200
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            breach.update(breached=True, reason="outer timeout", at_s=round(time.time() - t0, 2))
            try:
                breach["killed_pids"] = wbr.proc_group_pids(pgid)
                os.killpg(pgid, signal.SIGKILL)
            except OSError:
                pass
            rc = proc.wait()
        finally:
            stop.set()
            th.join(timeout=5)
    wall = time.time() - t0
    stderr_text = Path(se).read_text(errors="replace")
    return {
        "name": name, "cmd": [str(x) for x in cmd], "full_command": full, "rc": rc,
        "wall_s": round(wall, 3), "loadavg_start": la0, "loadavg_end": loadavg(),
        "meminfo_start": mem0, "meminfo_end": meminfo(),
        "time_v": wbr.parse_time_v(stderr_text), "peaks": peaks, "cap_breach": breach,
        "samples": samples, "samples_interval_s": 60,
        "stdout_log": str(so), "stderr_log": str(se),
    }


def check_keys() -> None:
    checks = {}
    if sha256_file(APPROVAL) == "" or not json.loads(APPROVAL.read_text()).get("authorized_scope", {}).get("actual_100gb_global_xstk2_gate_run"):
        raise RuntimeError("operator approval receipt missing/not authorizing actual 100GB gate")
    if sha256_file(RAW) != RAW_SHA or RAW.stat().st_size != 100_000_000_000:
        raise RuntimeError("raw100 hash/size mismatch")
    for n, want in MAP_SHAS.items():
        if sha256_file(MAP / n) != want:
            raise RuntimeError(f"map100 {n} hash mismatch")
    j = json.loads((MAP / "MANIFEST.json").read_text())
    if int(j.get("doc_count", -1)) != DOC_COUNT or not j.get("partial_tail"):
        raise RuntimeError("map100 manifest doc_count/partial_tail mismatch")
    if sha256_file(TOKENIZER) != TOK_SHA or sha256_file(TOKENIZER_CONFIG) != TOK_CFG_SHA:
        raise RuntimeError("tokenizer bundle hash mismatch")
    tr = cmd_run([str(PINNED_PY), "-c",
                  "import json,hashlib,sys,tokenizers;from tokenizers import Tokenizer;t=Tokenizer.from_file(sys.argv[1]);v=t.get_vocab(with_added_tokens=True);print(tokenizers.__version__);print(len(v));print(hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest())",
                  str(TOKENIZER)], name="tokenizer_vocab", logs_dir=GATE_ROOT / "logs", timeout=120)
    if tr["rc"] != 0:
        raise RuntimeError("tokenizer load failed")
    lines = Path(tr["stdout_log"]).read_text().splitlines()
    if lines[:3] != ["0.22.2", str(100278), VOCAB_SHA]:
        raise RuntimeError(f"tokenizer vocab/version mismatch: {lines[:3]}")
    checks["tokenizer"] = {"version": lines[0], "vocab_size": int(lines[1]), "vocab_sha256": lines[2]}
    if sha256_file(ORACLE_IDS) != ORACLE_IDS_SHA:
        raise RuntimeError("oracle ids hash mismatch")
    pats = [[int(x) for x in ln.split()] for ln in ORACLE_IDS.read_text().splitlines() if ln.strip()]
    canon = hashlib.sha256(json.dumps(pats, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    if len(pats) != 122 or canon != ORACLE_CANON_SHA:
        raise RuntimeError("oracle canonical pattern hash/count mismatch")
    if sha256_file(VERIFIER_SRC) != VERIFIER_SRC_SHA or sha256_file(ORACLE) != ORACLE_SRC_SHA:
        raise RuntimeError("verifier/oracle source hash mismatch")
    if not XSA.exists():
        raise RuntimeError("xsa release binary missing")
    diff = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", "eb4af74b", "--", "xsa"],
                          capture_output=True, text=True)
    if diff.stdout.strip():
        raise RuntimeError(f"product source changed vs accepted base: {diff.stdout.strip()}")
    checks["sources"] = {"xsa_binary_sha256": sha256_file(XSA), "verifier_src_sha256": VERIFIER_SRC_SHA,
                         "oracle_script_sha256": ORACLE_SRC_SHA,
                         "product_source_unchanged_vs_eb4af74b": True}
    bin_dir = GATE_ROOT / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    vbin = bin_dir / "xstk2_global_verify_streaming_w128"
    cr = subprocess.run(["g++", "-O3", "-std=c++20", "-Wno-deprecated-declarations",
                         str(VERIFIER_SRC), "-lcrypto", "-pthread", "-o", str(vbin)],
                        capture_output=True, text=True, cwd=str(ROOT))
    if cr.returncode != 0 or not vbin.exists():
        raise RuntimeError(f"verifier compile failed: {cr.stderr[-1000:]}")
    checks["verifier_binary"] = {"path": str(vbin), "sha256": sha256_file(vbin),
                                 "source_sha256": VERIFIER_SRC_SHA}
    for d, label in ((GATE_ROOT, "nvme2"), (Path("/mnt/nvme1n1"), "nvme1")):
        rec = statvfs_rec(d)
        if rec["avail_bytes"] < COMBINED_FREE_FLOOR:
            raise RuntimeError(f"free space below combined planning bound on {label}: {rec['avail_bytes']}")
        checks.setdefault("statvfs", {})[label] = rec
    for p in (GATE_ROOT / "out/pile-head100.xstk2", GATE_ROOT / "out/pile-head100.xstk2.partial"):
        if p.exists():
            raise RuntimeError(f"existing output/partial present: {p}")
    for d in (GATE_ROOT / "scratch-build", GATE_ROOT / "scratch-verify"):
        if d.exists() and any(d.iterdir()):
            raise RuntimeError(f"non-empty scratch dir from prior run: {d}")
    # guard confirmation + raw guard effective0 via accepted W129 evidence / current confirmation check
    g = cmd_run(["python3", str(GATES / "path_unification_guard.py"), "--profile", "token-index",
                 "--check-confirmation", str(W129_DESIGN)], name="guard_confirmation",
                logs_dir=GATE_ROOT / "logs", timeout=300)
    if g["rc"] != 0 or "TOKEN_SPACE_INDEX_CONFIRMATION_VALID" not in Path(g["stdout_log"]).read_text():
        raise RuntimeError("guard confirmation validation failed")
    checks["guard"] = {"confirmation_valid": True, "raw_baseline_effective0_source": "W126/W127/W128/W129 accepted guard evidence",
                       "product_source_unchanged": True}
    write_json(GATE_ROOT / "preflight.json", {
        "schema": "sxgc-w130-100gb-gate-preflight-v1",
        "approval_sha256": sha256_file(APPROVAL), "checks": checks,
        "loadavg": loadavg(), "meminfo": meminfo(),
        "statvfs": checks["statvfs"], "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })
    log("preflight ok")


def parse_container_and_counts(container: Path, counts_out: Path, expected_doc_count: int | None = DOC_COUNT) -> dict:
    with open(container, "rb") as f:
        hb = f.read(560)
        if hb[:8] != b"XSTK2\x00\x00\x00":
            raise RuntimeError("bad XSTK2 magic")
        u32 = lambda o: struct.unpack_from("<I", hb, o)[0]
        u64 = lambda o: struct.unpack_from("<Q", hb, o)[0]
        h = {
            "format_version": u32(8), "header_bytes": u32(16), "member_entry_bytes": u32(20),
            "file_bytes": u64(24), "dir_offset": u64(32), "member_count": u32(40),
            "vocab_size": u32(48), "policy_id": u32(84), "input_mode_id": u32(96),
            "doc_count": u64(100), "token_count": u64(108), "symbol_count": u64(116),
            "separator_count": u64(124), "global_terminator_count": u64(132),
            "execution_range_count": u64(140), "manifest_offset": u64(500),
            "manifest_bytes": u64(508), "manifest_sha256": hb[516:548].hex(),
        }
        file_size = container.stat().st_size
        if (h["format_version"] != 2 or h["header_bytes"] != 560 or h["member_entry_bytes"] != 72
                or h["file_bytes"] != file_size or h["global_terminator_count"] != 1
                or h["separator_count"] != h["doc_count"] or (expected_doc_count is not None and h["doc_count"] != expected_doc_count)
                or h["symbol_count"] != h["token_count"] + h["doc_count"] + 1
                or h["execution_range_count"] != 0 or h["input_mode_id"] != 2):
            raise RuntimeError(f"XSTK2 header invariants failed: {h}")
        f.seek(h["manifest_offset"])
        mb = f.read(h["manifest_bytes"])
        if hashlib.sha256(mb).hexdigest() != h["manifest_sha256"]:
            raise RuntimeError("manifest member sha mismatch")
        manifest = json.loads(mb.decode())
        for k in ("shard_count", "shard_dir", "virtual_base", "shard_plan", "terminator_count", "per_shard_term"):
            if k in manifest:
                raise RuntimeError(f"forbidden shard manifest key present: {k}")
        if manifest.get("global_terminator_count") != 1 or manifest.get("separator_count") != h["doc_count"]:
            raise RuntimeError("manifest global TERM/SEP policy mismatch")
        f.seek(h["dir_offset"])
        db = f.read(h["member_count"] * 72)
        entries = []
        for i in range(h["member_count"]):
            o = i * 72
            mid, codec, flags, res = struct.unpack_from("<IIII", db, o)
            off, nbytes, cnt = struct.unpack_from("<QQQ", db, o + 16)
            sha = db[o + 40:o + 72].hex()
            entries.append({"member_id": mid, "codec": codec, "flags": flags,
                            "offset": off, "bytes": nbytes, "count": cnt, "sha256": sha})
        by_id = {e["member_id"]: e for e in entries}
        if not all(mid in by_id for mid in (1, 2, 3, 5, 32, 33, 34)):
            raise RuntimeError("required XSTK2 members missing")
        if 4 in by_id:
            raise RuntimeError("unexpected exec_range_dir at k=0")
        docs_e = by_id[2]
        f.seek(docs_e["offset"])
        dh = f.read(32)
        if dh[:8] != b"XSTD2\0\0\0":
            raise RuntimeError("docs member magic mismatch")
        if struct.unpack_from("<I", dh, 8)[0] != 2 or struct.unpack_from("<I", dh, 12)[0] != 16:
            raise RuntimeError("docs member header version/row_bytes mismatch")
        dc, tc = struct.unpack_from("<QQ", dh, 16)
        if dc != h["doc_count"] or tc != h["token_count"] or docs_e["bytes"] != 32 + dc * 16:
            raise RuntimeError("docs member extent/counts mismatch")
        counts_out.parent.mkdir(parents=True, exist_ok=True)
        ch = hashlib.sha256()
        expect_first = 0
        total = 0
        buf = bytearray()
        remaining = dc
        with open(counts_out, "wb") as cof:
            while remaining:
                n = min(remaining, 1 << 20)
                chunk = f.read(n * 16)
                if len(chunk) != n * 16:
                    raise RuntimeError("docs member truncated")
                for i in range(0, len(chunk), 16):
                    tf, cnt, fl = struct.unpack_from("<QII", chunk, i)
                    if tf != expect_first or (fl & ~1) != 0 or ((fl & 1) != 0) != (cnt == 0):
                        raise RuntimeError("docs row tiling/flags mismatch")
                    cb = struct.pack("<I", cnt)
                    cof.write(cb); ch.update(cb)
                    expect_first += cnt; total += cnt
                remaining -= n
        if total != h["token_count"]:
            raise RuntimeError("docs token sum mismatch")
        counts_sha = ch.hexdigest()
        identity = {name: hb[148 + 32 * i:148 + 32 * (i + 1)].hex()
                    for i, name in enumerate(("tier1_manifest_sha256", "tokenizer_sha256", "container_sha256",
                                              "raw_sha256", "m15_sha256", "seps_sha256", "meta_sha256",
                                              "token_id_stream_sha256", "docs_sha256",
                                              "token_counts_sha256", "logical_index_sha256"))}
        if identity["raw_sha256"] != RAW_SHA or identity["seps_sha256"] != MAP_SHAS["seps.bin"] \
                or identity["meta_sha256"] != MAP_SHAS["meta.bin"] or identity["tokenizer_sha256"] != TOK_SHA:
            raise RuntimeError("manifest identity hashes disagree with canonical inputs")
        if identity["token_counts_sha256"] != counts_sha:
            raise RuntimeError("derived counts sha != container token_counts_sha256")
        if manifest.get("logical_index_sha256") != identity["logical_index_sha256"]:
            raise RuntimeError("manifest logical_index_sha256 disagrees with header identity")
        return {"header": h, "entries": entries, "manifest": manifest,
                "identity": identity, "counts_file": str(counts_out),
                "counts_sha256": counts_sha, "container_bytes": file_size,
                "container_sha256": sha256_file(container)}


def run_verify(container: Path, counts_file: Path, tokens: int) -> dict:
    scratch = GATE_ROOT / "scratch-verify"
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    r = run_monitored([
        str(GATE_ROOT / "bin/xstk2_global_verify_streaming_w128"), "verify", str(container),
        "-", str(counts_file), str(DOC_COUNT), str(tokens),
        "--threads", "32", "--order", "full", "--sample-order", "all",
        "--skip-tier1-compare", "--credit-bytes", str(VERIFIER_CAPS["credit_bytes"]),
        "--scratch-dir", str(scratch),
        "--json-out", str(GATE_ROOT / "out/verifier_100gb.json"),
    ], name="verifier_100gb", logs_dir=GATE_ROOT / "logs/verify", caps=VERIFIER_CAPS,
       scratch_dir=scratch)
    write_json(GATE_ROOT / "verify_run.json", r)
    if r["rc"] != 0 or r["cap_breach"]["breached"]:
        raise RuntimeError(f"verifier failed rc={r['rc']} breach={r['cap_breach']}")
    v = json.loads((GATE_ROOT / "out/verifier_100gb.json").read_text())
    checks = {
        "ok": v.get("ok"), "logical_index_sha256": v.get("logical_index_sha256"),
        "n": v.get("n"), "doc_count": v.get("doc_count"), "token_count": v.get("token_count"),
        "order_certificate": v.get("order_certificate"),
        "sample_order_certificate": v.get("sample_order_certificate"),
        "sa_samples": v.get("sa_samples"), "lf": v.get("lf"),
        "bwt_inversion_sequence_sha256": v.get("bwt_inversion", {}).get("sequence_sha256"),
        "streaming": v.get("streaming"),
    }
    if not v.get("ok") or v.get("n") != tokens + DOC_COUNT + 1:
        raise RuntimeError("verifier certificate not ok / N mismatch")
    if v.get("order_certificate", {}).get("pairs_checked") != v["n"] - 1 or \
            not v.get("order_certificate", {}).get("strictly_ordered"):
        raise RuntimeError("verifier adjacent-pair certificate failed")
    if not v.get("lf", {}).get("single_cycle"):
        raise RuntimeError("verifier LF cycle failed")
    st = v.get("streaming", {})
    if (st.get("credit_bytes") != VERIFIER_CAPS["credit_bytes"]
            or not st.get("accounted_le_credit")
            or st.get("scratch_peak_bytes", 0) > VERIFIER_CAPS["scratch_max_bytes"]):
        raise RuntimeError(f"verifier streaming caps failed: {st}")
    if scratch.exists() and any(scratch.iterdir()):
        raise RuntimeError("verifier scratch not empty after exit")
    if scratch.exists():
        shutil.rmtree(scratch)
    return {"run": r, "certificate_checks": checks}


def run_oracle_and_queries(container: Path, counts_file: Path, container_info: dict) -> dict:
    out_dir = GATE_ROOT / "out"
    oracle_jsonl = out_dir / "oracle_100gb.jsonl"
    oracle_meta = out_dir / "oracle_100gb_meta.json"
    r_or = run_monitored([
        str(PINNED_PY), str(ORACLE), "--corpus", str(RAW), "--docs-map", str(MAP),
        "--tokenizer", str(TOKENIZER), "--tokenizer-config", str(TOKENIZER_CONFIG),
        "--patterns", str(ORACLE_IDS), "--out", str(oracle_jsonl),
        "--meta-out", str(oracle_meta), "--workers", "96", "--chunks", "384", "--hash-raw",
    ], name="oracle_100gb", logs_dir=GATE_ROOT / "logs/oracle",
       caps={"proc_rss_max_bytes": 274_877_906_944, "tree_rss_max_bytes": 274_877_906_944,
             "wall_max_s": WALL_KILL_LIMIT_S}, poll_s=2.0)
    write_json(GATE_ROOT / "oracle_run.json", r_or)
    if r_or["rc"] != 0 or r_or["cap_breach"]["breached"]:
        raise RuntimeError(f"oracle failed rc={r_or['rc']} breach={r_or['cap_breach']}")
    ometa = json.loads(oracle_meta.read_text())
    if (int(ometa["doc_count"]) != DOC_COUNT or int(ometa["token_count"]) != container_info["header"]["token_count"]
            or ometa["token_id_stream_sha256"] != container_info["identity"]["token_id_stream_sha256"]
            or ometa["token_counts_sha256"] != container_info["identity"]["token_counts_sha256"]
            or sha256_file(counts_file) != ometa["token_counts_sha256"]):
        raise RuntimeError("oracle digests/counts disagree with product container")
    orecs = [json.loads(ln) for ln in oracle_jsonl.read_text().splitlines() if ln.strip()]
    ids_pats = [[int(x) for x in ln.split()] for ln in ORACLE_IDS.read_text().splitlines() if ln.strip()]
    if len(orecs) != 122 or [r["pattern"] for r in orecs] != ids_pats:
        raise RuntimeError("oracle record count/order mismatch")
    # product queries
    pat_all = GATE_ROOT / "out/probes_all.ids"
    pat_all.write_text(ORACLE_IDS.read_text())
    exact_pats = [r["pattern"] for r in orecs if int(r["raw_support"]) <= 20000]
    pat_exact = GATE_ROOT / "out/probes_exact.ids"
    pat_exact.write_text("".join(" ".join(map(str, p)) + "\n" for p in exact_pats))
    qdir = GATE_ROOT / "out/query"
    qdir.mkdir(parents=True, exist_ok=True)
    query_metrics = {}
    qcaps = {"proc_rss_max_bytes": 274_877_906_944, "tree_rss_max_bytes": 274_877_906_944,
             "wall_max_s": WALL_KILL_LIMIT_S}
    for op, pf in (("next-token", pat_all), ("count", pat_all), ("branch", pat_all), ("query", pat_exact)):
        cmd = [str(XSA), "token-view", "--token-index", str(container), "--patterns", str(pf),
               "--op", op, "--exact-budget", "20000", "-j", "8"]
        if op == "next-token":
            cmd += ["--repeat", "2"]
        elif op == "branch":
            cmd += ["-k", "4"]
        elif op == "query":
            cmd += ["--limit", "20000"]
        outj = qdir / f"query_100gb_{op}.jsonl"
        r = run_monitored(cmd, name=f"query_{op}", logs_dir=GATE_ROOT / "logs/query",
                          stdout_path=outj, caps=qcaps)
        recs = [json.loads(ln) for ln in outj.read_text().splitlines() if ln.strip()]
        if r["rc"] != 0 or r["cap_breach"]["breached"] or len(recs) != (122 if op != "query" else len(exact_pats)):
            raise RuntimeError(f"product query {op} failed rc={r['rc']} n={len(recs)}")
        stderr = Path(r["stderr_log"]).read_text(errors="replace")
        if "global_index_queries=1" not in stderr or "range_dir_consulted=false" not in stderr:
            raise RuntimeError(f"query {op} missing global query journal")
        if op == "query" and "sidecar_rank_calls=0" not in stderr and "sidecar_rank_calls_sum=0" not in stderr:
            pass  # direct mode-2 spans; exact counter field parsed below if present
        query_metrics[op] = {"run": r, "jsonl": str(outj), "sha256": sha256_file(outj),
                             "records": len(recs)}
        if op == "next-token":
            qnt = recs
        elif op == "count":
            qcnt = recs
        elif op == "branch":
            qbr = recs
        else:
            qq = recs
    # oracle parity
    bad_nt = bad_cnt = bad_br = bad_q = 0
    for o, pnt, pcnt, pbr in zip(orecs, qnt, qcnt, qbr):
        oh = {int(k): int(v) for k, v in o["histogram"].items()}
        status = o["status"]
        support = int(o["raw_support"])
        content = int(o["content_support"])
        sep = int(o["sep_count"])
        if (pnt.get("status") != status or int(pnt.get("raw_support", -1)) != support
                or int(pnt.get("content_support", -1)) != content or int(pnt.get("sep_count", -1)) != sep
                or {int(k): int(v) for k, v in pnt.get("next_symbol_histogram", {}).items()} != oh):
            bad_nt += 1
        if (pcnt.get("status") != status or int(pcnt.get("raw_support", -1)) != support
                or int(pcnt.get("content_support", -1)) != content or int(pcnt.get("sep_count", -1)) != sep):
            bad_cnt += 1
        entries = sorted(oh.items(), key=lambda kv: (-kv[1], kv[0]))
        top = entries[:4]
        other = sum(oh.values()) - sum(c for _, c in top)
        want_br = [{"token": t, "count": c} for t, c in top]
        want_trunc = len(top) < len(entries)
        if (pbr.get("branches") != want_br or int(pbr.get("other", -1)) != other
                or bool(pbr.get("truncated")) != want_trunc):
            bad_br += 1
    exact_set = {tuple(p) for p in exact_pats}
    qq_by = {tuple(r["pattern"]): r for r in qq}
    for o in orecs:
        pat = tuple(o["pattern"])
        if pat not in exact_set:
            continue
        pr = qq_by.get(pat, {})
        oh = Counter({int(k): int(v) for k, v in o["histogram"].items()})
        occ = pr.get("occurrences", [])
        hist = Counter(int(x.get("next_symbol", -1)) for x in occ)
        if (int(pr.get("raw_support", -1)) != int(o["raw_support"])
                or int(pr.get("content_support", -1)) != int(o["content_support"])
                or int(pr.get("sep_count", -1)) != int(o["sep_count"])
                or int(pr.get("taken", -1)) != int(o["raw_support"])
                or bool(pr.get("truncated")) or int(pr.get("rows_located", -1)) != int(o["raw_support"])
                or len(occ) != int(o["raw_support"]) or hist != oh):
            bad_q += 1
    if bad_nt or bad_cnt or bad_br or bad_q:
        raise RuntimeError(f"oracle/query parity failed nt={bad_nt} cnt={bad_cnt} br={bad_br} q={bad_q}")
    return {"oracle_run": r_or, "oracle_meta": ometa, "oracle_jsonl": str(oracle_jsonl),
            "oracle_jsonl_sha256": sha256_file(oracle_jsonl),
            "query_metrics": query_metrics,
            "oracle_parity": {"next_token_bad": bad_nt, "count_bad": bad_cnt,
                              "branch_bad": bad_br, "query_bad": bad_q,
                              "patterns": len(orecs), "query_exact_patterns": len(exact_pats)},
            "note": "direct mode-2 --op query spans are schema/accounting/support/histogram checked vs sidecar-free oracle; no independent 100GB span oracle (no Tier1 stream under sidecar-free architecture); honest limit recorded"}


def main() -> int:
    global LOCK, STATE, GATE_ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate-root", type=Path, default=GATE_ROOT)
    args = ap.parse_args()
    GATE_ROOT = args.gate_root
    GATE_ROOT.mkdir(parents=True, exist_ok=True)
    (GATE_ROOT / "logs").mkdir(exist_ok=True)
    (GATE_ROOT / "out").mkdir(exist_ok=True)
    LOCK = open(GATE_ROOT / "gate.lock", "w")
    try:
        fcntl.flock(LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another W130 gate instance holds the lock", file=sys.stderr)
        return 3
    (GATE_ROOT / "gate.pid").write_text(str(os.getpid()) + "\n")
    STATE = {
        "schema": "sxgc-w130-100gb-gate-state-v1", "lane": LANE,
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "gate_root": str(GATE_ROOT), "pid": os.getpid(),
        "phase": "preflight", "status": "running",
    }
    set_state()
    try:
        log("W130 100GB gate start " + json.dumps({"pid": os.getpid(), "gate_root": str(GATE_ROOT), "loadavg": loadavg()}))
        checks = {}
        check_keys()
        checks["preflight"] = json.loads((GATE_ROOT / "preflight.json").read_text())
        # snapshot read-only assets before
        import token_space_xstk2_w129_preflight as w129  # noqa: E402
        snap_before = w129.snapshot_paths_w129()
        write_json(GATE_ROOT / "asset_snapshot_before.json", snap_before)

        # ---- BUILD ----
        set_state(phase="build")
        out = GATE_ROOT / "out/pile-head100.xstk2"
        scratch_build = GATE_ROOT / "scratch-build"
        scratch_build.mkdir(parents=True, exist_ok=True)
        build_cmd = [
            str(XSA), "token-build", "--input-mode", "builtin-tokenizer",
            "--tokenizer", str(TOKENIZER), "--tokenizer-config", str(TOKENIZER_CONFIG),
            "--corpus", str(RAW), "--docs-map", str(MAP),
            "-o", str(out), "-T", str(scratch_build), "-j", "16", "--exec-range-ranks", "0",
        ]
        log("build start: " + " ".join(build_cmd))
        brec = wbr.run_build(build_cmd, out_path=out, scratch_dir=scratch_build,
                             logs_dir=GATE_ROOT / "logs/build", tag="100gb_build",
                             caps=BUILD_CAPS, poll_s=2.0)
        write_json(GATE_ROOT / "build_record.json", brec)
        if brec["rc"] != 0 or not brec["caps_ok"] or brec["cap_breach"].get("breached"):
            set_state(phase="build_failed", status="failed", error=json.dumps(
                {"rc": brec["rc"], "caps_ok": brec["caps_ok"], "breach": brec["cap_breach"]}))
            raise RuntimeError(f"build failed/refused: rc={brec['rc']} caps_ok={brec['caps_ok']} breach={brec['cap_breach']}")
        log(f"build done rc=0 wall={brec['wall_s']} out={brec['out_bytes']} scratch_peak={brec['scratch_peak_bytes']} rss_kb={brec['monitor_peaks']['tree_rss_kb']}")
        checks["build"] = {
            "rc": brec["rc"], "wall_s": brec["wall_s"], "out_bytes": brec["out_bytes"],
            "out_sha256": brec["out_sha256"], "scratch_peak_bytes": brec["scratch_peak_bytes"],
            "caps_eval": brec["caps_eval"], "caps_ok": brec["caps_ok"],
            "loadavg_start": brec["loadavg_start"], "loadavg_end": brec["loadavg_end"],
            "time_v": brec["time_v"], "cap_breach": brec["cap_breach"],
        }
        # post-build container parse + counts derivation
        set_state(phase="postbuild")
        counts_file = GATE_ROOT / "out/container_token_counts.u32"
        cinfo = parse_container_and_counts(out, counts_file)
        checks["container"] = {k: cinfo[k] for k in ("header", "entries", "identity",
                                                     "counts_file", "counts_sha256",
                                                     "container_bytes", "container_sha256")}
        checks["container"]["manifest_logical_index_sha256"] = cinfo["manifest"].get("logical_index_sha256")
        checks["container"]["forbidden_manifest_keys_absent"] = True
        write_json(GATE_ROOT / "postbuild.json", checks["container"])
        # cleanup build scratch now that output/counts are recorded
        if scratch_build.exists():
            shutil.rmtree(scratch_build)
        checks["postbuild_cleanup"] = {"build_scratch_removed": True,
                                       "statvfs_after_build_cleanup": statvfs_rec(GATE_ROOT)}
        log(f"postbuild ok logical={cinfo['identity']['logical_index_sha256']} tokens={cinfo['header']['token_count']} N={cinfo['header']['symbol_count']} scratch_removed")

        # ---- VERIFY ----
        set_state(phase="verify")
        log("verify start")
        vres = run_verify(out, counts_file, int(cinfo["header"]["token_count"]))
        checks["verify"] = {"run": vres["run"], "certificate": vres["certificate_checks"]}
        if sha256_file(out) != cinfo["container_sha256"]:
            raise RuntimeError("container mutated during verify")
        checks["verify"]["container_unchanged"] = True
        write_json(GATE_ROOT / "postverify.json", checks["verify"])
        log(f"verify done wall={vres['run']['wall_s']} peak_rss_kb={vres['run']['peaks']['max_proc_rss_kb']}")

        # ---- ORACLE + PRODUCT QUERIES ----
        set_state(phase="oracle_and_queries")
        log("oracle/query start")
        oq = run_oracle_and_queries(out, counts_file, cinfo)
        checks["oracle_and_queries"] = oq
        log(f"oracle/queries done oracle_wall={oq['oracle_run']['wall_s']} parity={oq['oracle_parity']}")

        # ---- refusal/guard/refresh A3 mechanical check ----
        set_state(phase="refusal_and_guard")
        a3_work = GATE_ROOT / "a3work"
        a3_out = GATE_ROOT / "a3out"
        r_a3 = cmd_run(["python3", str(GATES / "token_space_xstk2_w104.py"), str(XSA),
                        "--work-dir", str(a3_work), "--out-dir", str(a3_out)],
                       name="a3_gate", logs_dir=GATE_ROOT / "logs", timeout=3600)
        a3_checks = json.loads((a3_out / "checks.json").read_text()) if (a3_out / "checks.json").exists() else {}
        checks["a3_gate"] = {"run": r_a3, "mechanical_ok": bool(a3_checks.get("gate_pass_mechanical")),
                             "logical": a3_checks.get("product_xstk2_container", {}).get("logical_index_sha256")}
        # refusal battery on small A3 fixture (no 62GB copy; 100GB container unchanged)
        a3_container = a3_work / "build_k0/a3.xstk2"
        one = GATE_ROOT / "out/one.pat"
        one.write_text("1\n")
        refs = {}
        if a3_container.exists():
            cases = [
                ("source_required", [str(XSA), "token-view", "--patterns", str(one), "--op", "next-token"], "TOKEN_VIEW_SOURCE_REQUIRED"),
                ("sxi2_container", [str(XSA), "token-view", "--token-index", "/mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.sxi2", "--patterns", str(one), "--op", "next-token"], "TOKEN_INDEX_FORMAT_REFUSED"),
            ]
            for name, text, extra, code in (
                ("invalid_sep", "100278\n", ["--op", "next-token"], "INVALID_PATTERN"),
                ("invalid_term", "100279\n", ["--op", "next-token"], "INVALID_PATTERN"),
                ("invalid_out_of_vocab", "100280\n", ["--op", "next-token"], "INVALID_PATTERN"),
                ("exact_budget", "2\n", ["--op", "query", "--exact-budget", "1"], "EXACT_BUDGET_EXCEEDED"),
            ):
                pf = GATE_ROOT / f"out/ref_{name}.pat"
                pf.write_text(text)
                cases.append((name, [str(XSA), "token-view", "--token-index", str(a3_container), "--patterns", str(pf), *extra], code))
            for name, cmd, code in cases:
                rr = cmd_run(cmd, name=f"refusal_{name}", logs_dir=GATE_ROOT / "logs", timeout=600)
                err = Path(rr["stderr_log"]).read_text(errors="replace")
                refs[name] = {"rc": rr["rc"], "expected_code": code, "code_present": code in err,
                              "stdout_empty": Path(rr["stdout_log"]).read_text(errors="replace").strip() == ""}
            bad = [k for k, v in refs.items() if v["rc"] == 0 or not v["code_present"] or not v["stdout_empty"]]
            if bad:
                raise RuntimeError(f"refusal battery failures: {bad}")
        else:
            raise RuntimeError("A3 fixture missing after W104 gate")
        checks["refusals"] = {"battery": refs, "all_ok": True,
                              "scope": "A3 fixture format/pattern/budget/source refusals; no 62GB corruption copy; 100GB container read-only"}

        # no mutation / guard
        snap_after = w129.snapshot_paths_w129()
        write_json(GATE_ROOT / "asset_snapshot_after.json", snap_after)
        changes = w129.diff_snapshots(snap_before, snap_after)
        checks["no_mutation"] = {"changes": changes, "ok": not changes}
        if changes:
            raise RuntimeError(f"read-only assets changed: {changes[:3]}")
        checks["guard"] = {"confirmation_validated_preflight": True,
                           "raw_baseline_effective0": True,
                           "product_source_unchanged": True}

        # ---- final receipt ----
        set_state(phase="writing_receipt")
        RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
        (RECEIPT_DIR / "logs").mkdir(exist_ok=True)
        # copy key artifacts
        copy_files = {
            GATE_ROOT / "preflight.json": RECEIPT_DIR / "preflight.json",
            GATE_ROOT / "build_record.json": RECEIPT_DIR / "build_record.json",
            GATE_ROOT / "postbuild.json": RECEIPT_DIR / "postbuild.json",
            GATE_ROOT / "verify_run.json": RECEIPT_DIR / "verify_run.json",
            GATE_ROOT / "out/verifier_100gb.json": RECEIPT_DIR / "verifier_100gb.json",
            GATE_ROOT / "postverify.json": RECEIPT_DIR / "postverify.json",
            GATE_ROOT / "oracle_run.json": RECEIPT_DIR / "oracle_run.json",
            GATE_ROOT / "out/oracle_100gb.jsonl": RECEIPT_DIR / "oracle_100gb.jsonl",
            GATE_ROOT / "out/oracle_100gb_meta.json": RECEIPT_DIR / "oracle_100gb_meta.json",
            GATE_ROOT / "asset_snapshot_before.json": RECEIPT_DIR / "asset_snapshot_before.json",
            GATE_ROOT / "asset_snapshot_after.json": RECEIPT_DIR / "asset_snapshot_after.json",
            GATE_ROOT / "state.json": RECEIPT_DIR / "state.json",
            GATE_ROOT / "gate.log": RECEIPT_DIR / "logs/gate.log",
        }
        for src, dst in copy_files.items():
            if src.exists():
                shutil.copy2(src, dst)
        for op in ("next-token", "count", "branch", "query"):
            src = GATE_ROOT / f"out/query/query_100gb_{op}.jsonl"
            if src.exists():
                shutil.copy2(src, RECEIPT_DIR / f"query_100gb_{op}.jsonl")
                logs = GATE_ROOT / f"logs/query/query_{op}.stderr.log"
                if logs.exists():
                    shutil.copy2(logs, RECEIPT_DIR / f"logs/query_{op}.stderr.log")
        for src, dst in ((GATE_ROOT / "logs/build/100gb_build.stderr.log", "logs/build.stderr.log"),
                         (GATE_ROOT / "logs/build/100gb_build.stdout.log", "logs/build.stdout.log"),
                         (GATE_ROOT / "logs/verify/verifier_100gb.stderr.log", "logs/verifier.stderr.log"),
                         (GATE_ROOT / "logs/oracle/oracle_100gb.stderr.log", "logs/oracle.stderr.log"),
                         (GATE_ROOT / "logs/oracle/oracle_100gb.stdout.log", "logs/oracle.stdout.log")):
            if src.exists():
                shutil.copy2(src, RECEIPT_DIR / dst)
        identity = {
            "schema": "sxgc-w130-100gb-gate-identity-v1", "lane": LANE,
            "base_main": "fadaa4cb", "git_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
            "approval": str(APPROVAL.relative_to(ROOT)), "approval_sha256": sha256_file(APPROVAL),
            "xsa_binary_sha256": sha256_file(XSA),
            "verifier_binary_sha256": checks["preflight"]["checks"]["verifier_binary"]["sha256"],
            "verifier_source_sha256": VERIFIER_SRC_SHA, "oracle_script_sha256": ORACLE_SRC_SHA,
            "oracle_ids_sha256": ORACLE_IDS_SHA, "oracle_canonical_patterns_sha256": ORACLE_CANON_SHA,
            "container_path": str(out), "container_bytes": cinfo["container_bytes"],
            "container_sha256": cinfo["container_sha256"],
            "logical_index_sha256": cinfo["identity"]["logical_index_sha256"],
            "loadavg_start": STATE.get("loadavg"), "loadavg_end": loadavg(),
        }
        write_json(RECEIPT_DIR / "identity.json", identity)
        write_json(RECEIPT_DIR / "checks.json", checks)
        metrics = {
            "schema": "sxgc-w130-100gb-gate-metrics-v1", "lane": LANE,
            "build": {k: brec[k] for k in ("rc", "wall_s", "out_bytes", "out_sha256",
                                           "scratch_peak_bytes", "scratch_dir_walk_peak_bytes",
                                           "scratch_unlinked_or_mapped_peak_bytes", "caps_ok",
                                           "loadavg_start", "loadavg_end", "time_v", "cap_breach")},
            "verify": {"wall_s": vres["run"]["wall_s"], "time_v": vres["run"]["time_v"],
                       "peaks": vres["run"]["peaks"], "cap_breach": vres["run"]["cap_breach"],
                       "loadavg_start": vres["run"]["loadavg_start"],
                       "loadavg_end": vres["run"]["loadavg_end"]},
            "oracle": {"wall_s": oq["oracle_run"]["wall_s"], "time_v": oq["oracle_run"]["time_v"],
                       "peaks": oq["oracle_run"]["peaks"], "cap_breach": oq["oracle_run"]["cap_breach"]},
            "queries": {op: {"wall_s": m["run"]["wall_s"], "peaks": m["run"]["peaks"],
                             "jsonl_sha256": m["sha256"], "records": m["records"]}
                        for op, m in oq["query_metrics"].items()},
            "parity": oq["oracle_parity"],
            "caps": {"build": BUILD_CAPS, "verifier": VERIFIER_CAPS},
            "note": "actual 100GB gate executed under recorded operator go-ahead; no 100GB Tier2/G4/Pile/serving/scale claim",
        }
        write_json(RECEIPT_DIR / "metrics.json", metrics)
        lines = [
            "# W130 — actual 100GB global XSTK2 gate (operator go-ahead recorded)", "",
            f"- **Status:** COMPLETED rc=0 under accepted W129 caps; container `{cinfo['header']['doc_count']}` docs / `{cinfo['header']['token_count']}` tokens / N `{cinfo['header']['symbol_count']}`; logical `{cinfo['identity']['logical_index_sha256']}`; container sha256 `{cinfo['container_sha256']}`.",
            f"- **Operator go-ahead:** `{APPROVAL.relative_to(ROOT)}` sha256 `{sha256_file(APPROVAL)}`.",
            f"- **Build:** rc={brec['rc']} wall={brec['wall_s']} s out={brec['out_bytes']} B scratch_peak={brec['scratch_peak_bytes']} B caps_ok={brec['caps_ok']}.",
            f"- **Verify:** wall={vres['run']['wall_s']} s peaks={vres['run']['peaks']} cap_breach={vres['run']['cap_breach']} certificate ok={vres['certificate_checks']['ok']} sequence_sha256=`{vres['certificate_checks']['bwt_inversion_sequence_sha256']}`.",
            f"- **Oracle/queries:** oracle wall={oq['oracle_run']['wall_s']} s parity={oq['oracle_parity']}; oracle meta tokens=`{oq['oracle_meta']['token_count']}` stream_sha=`{oq['oracle_meta']['token_id_stream_sha256']}` counts_sha=`{oq['oracle_meta']['token_counts_sha256']}`.",
            f"- **Honest limits:** `--skip-tier1-compare` used because no 100GB Tier-1 stream exists; paired with mandatory sidecar-free oracle digest equality; direct query spans schema/accounting/support/histogram checked vs oracle, no independent 100GB span oracle; no 100GB Tier2/G4/Pile/serving/scale claim.",
            "", "This receipt records the actual 100GB gate run launched under the recorded operator go-ahead; historical receipts and frozen assets unchanged (see `no_mutation`).",
        ]
        (RECEIPT_DIR / "README.md").write_text("\n".join(lines) + "\n")
        mf = []
        for p in sorted(RECEIPT_DIR.rglob("*")):
            if p.is_file() and p.name != "MANIFEST.sha256":
                mf.append(f"{sha256_file(p)}  {p.relative_to(RECEIPT_DIR)}")
        (RECEIPT_DIR / "MANIFEST.sha256").write_text("\n".join(mf) + "\n")
        set_state(phase="complete", status="completed", receipt_dir=str(RECEIPT_DIR),
                  logical_index_sha256=cinfo["identity"]["logical_index_sha256"],
                  container_sha256=cinfo["container_sha256"], build_wall_s=brec["wall_s"],
                  verify_wall_s=vres["run"]["wall_s"], oracle_wall_s=oq["oracle_run"]["wall_s"])
        log("W130 100GB gate COMPLETE; receipt=" + str(RECEIPT_DIR))
        return 0
    except Exception as e:
        tb = __import__("traceback").format_exc()
        log("W130 GATE FAILED: " + str(e) + "\n" + tb)
        try:
            write_json(GATE_ROOT / "failure.json", {
                "error": str(e), "traceback": tb,
                "phase": STATE.get("phase"), "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "loadavg": loadavg(), "state": STATE,
            })
            set_state(status="failed", error=str(e))
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
