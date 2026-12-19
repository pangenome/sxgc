#!/usr/bin/env python3
"""W66 blocker diagnosis: W60 compact-lift Scatter page-slab under-sizing at 100 GB.

Merged main 475fad8b runs W60 compact columns (XSCIDS01 lower tape with packed
width lw=4) into pfp_lift.  `pages = ceildiv(c.n * lw, PAGE)` is used for BOTH
the lower read caches and the Scatter IdPage slab, but Scatter needs
`ceildiv(c.n, PAGE/8)` IdPages (8-byte encoded destination slots).  With the
legacy u64 tape (W57, lw=8) the two coincided and `Scatter.complete` was true
(no evictions).  With compact lw=4 the slab is half-sized -> complete=false ->
~50% page evictions, each flushing/reading a 2 KB page (write amplification).

Emits machine-readable evidence; exits non-zero if the expected arithmetic or
the recorded partial evidence does not match.
"""
import argparse, json, re, struct, sys
from datetime import datetime, timezone
from pathlib import Path

PAGE = 4096
IDPAGE_SLOTS = PAGE // 8  # 512
W57_WAVE_UNITS = [1528987427, 1532445972, 12925417]  # W57 PFP_LIFT_LANES wave_units
W57_LIFT_TOTAL_S = 1307.386


def header(path, n=64):
    return open(path, "rb").read(n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=Path, default=Path("/mnt/nvme1n1/erikg/w66/100g-default"))
    ap.add_argument("--receipt", type=Path, default=Path(__file__).resolve().parents[1])
    a = ap.parse_args()
    W, R = a.arm, a.receipt
    D = W / "scratch" / ".xsa-pfp-9664dd677c7f5b31"
    out = {}

    # identity / guard / selftest
    ident = json.loads((R / "identity" / "version.json").read_text())
    assert ident["git"] == {"dirty": False, "sha": "475fad8b28b510219e7bd019bf1e9fb0c58e2a45"}, ident["git"]
    assert ident["bundle"] == "4536153a41e7dc5e2ab6346282a336ad8f6774c7b84ff5573fdc62fd1976687e"
    assert ident["source_sha256"] == "5865f991b2174ed0936c24317ec3ebb46f83d768b2f203617ca0cdc2f4643de3"
    assert (R / "identity" / "xsa.sha256").read_text().split()[0] == \
        "789290dd6ef6834858c95f0cf78871ff61e1d276739d86fdafe33760d155fa85"
    bv = (R / "identity" / "bundle-verify-default.txt").read_text()
    assert "files_checked 49" in bv and "manifest_matches_expected True" in bv and "mismatches []" in bv
    guard = (R / "identity" / "default-fast-stack-guard.log").read_text()
    assert guard.startswith("DEFAULT_FAST_STACK_GUARD_PASS gates=5")
    selftest = (R / "identity" / "chi-unit-selftest.stdout.log").read_text()
    assert "CHI_CHUNKS_SELFTEST_PASS" in selftest and "fanin_merges=3 fd_cache_peak=64" in selftest
    out["identity"] = {"git": ident["git"], "bundle": ident["bundle"], "source_sha256": ident["source_sha256"]}

    # command shape: ordinary default, no private env/flags
    cmd = (R / "logs" / "command.sh").read_text()
    for off in ("XSA_BUILD_", "PFP_", "ONE_EXPANSION_", "--pfp", "--range-native",
                "--expected-sha", "--expected-size"):
        assert off not in cmd, off
    for need in ("env -i PATH=/usr/bin:/bin HOME=/home/erikg", "taskset -c 0-255",
                 "/tmp/w66-target-default/release/xsa build",
                 "/mnt/nvme2n1/erikg/pile-head100.txt",
                 "--docs-map /mnt/nvme2n1/erikg/pilemap100",
                 "-T $W/scratch", "-o $W/out/index"):
        assert need in cmd, need
    out["command"] = "ordinary default xsa build, no private env/flags"

    # abort state: rc=143 (SIGTERM at supervisor decision B), no output, no range-fragment work
    assert (R / "logs" / "arm-rc.txt").read_text().strip() == "143"
    assert not (W / "out" / "index").exists()
    assert not (D / "range-fragment-work").exists()
    assert not (D / "index").exists()
    assert (R / "logs" / "arm-time.txt").stat().st_size == 0  # GNU time killed before writing
    elapsed = int((R / "logs" / "end-epoch.txt").read_text()) - int((R / "logs" / "start-epoch.txt").read_text())
    out["abort"] = {"arm_rc": 143, "elapsed_s": elapsed, "output_present": False,
                    "range_fragment_work_present": False, "gnu_time_written": False}

    # compact W60 column headers (the lower tape width is the trigger)
    h = header(D / "columns" / "parse.u64")
    assert h[:8] == b"XSCIDS01"
    lm, lk, lw = struct.unpack_from("<QQQ", h, 8)
    assert (lm, lk, lw) == (3181334488, 2062573925, 4), (lm, lk, lw)
    t = header(D / "columns" / "typemeta")
    assert t[:8] == b"XSCTYP01"
    inv = header(D / "columns" / "inverse")
    assert inv[:8] == b"XSCINV01"
    im, iw = struct.unpack_from("<QQ", inv, 8)
    h1 = header(D / "columns" / "level-1" / "parse.u64")
    assert h1[:8] == b"XSCIDS01"
    m1, k1, lw1 = struct.unpack_from("<QQQ", h1, 8)
    c = open(D / "columns" / "level-1" / "census", "rb").read()
    cn, cm, ck, cowned, cmax = struct.unpack_from("<QQQQQ", c, 0)
    assert (m1, k1, lw1) == (102360138, 98154385, 4)
    assert cn == lm and cowned == 3074358816
    out["columns"] = {
        "parse.u64": {"magic": "XSCIDS01", "m": lm, "k": lk, "width": lw,
                      "bytes": (D / "columns" / "parse.u64").stat().st_size},
        "typemeta": {"magic": "XSCTYP01", "bytes": (D / "columns" / "typemeta").stat().st_size},
        "inverse": {"magic": "XSCINV01", "m": im, "width": iw,
                    "transient_extent": (D / "columns" / "inverse").stat().st_size},
        "level1.parse.u64": {"magic": "XSCIDS01", "m": m1, "k": k1, "width": lw1},
        "level1.census": {"n": cn, "m": cm, "k": ck, "owned": cowned, "max_id": cmax},
    }
    assert out["columns"]["parse.u64"]["bytes"] == 64 + lm * 4
    assert out["columns"]["inverse"]["transient_extent"] == 64 + lm * 8  # never compacted to 4 B

    # lift.cpp line 176-177: pages = ceildiv(c.n*lw, PAGE); ip = min(pages, room/(3*sizeof(IdPage)))
    pages = -(-(cn * lw) // PAGE)
    required = -(-cn // IDPAGE_SLOTS)
    pages_u64_w57 = -(-(cn * 8) // PAGE)
    slab_fraction = pages / required
    out["lift_pages"] = {
        "lower_tape_width_lw": lw,
        "pages_formula": "ceil(c.n * lw / 4096)",
        "pages": pages,
        "scatter_required_idpages": "ceil(c.n / 512)",
        "scatter_required": required,
        "slab_fraction": slab_fraction,
        "scatter_complete": pages >= required,
        "w57_u64_lw8_pages": pages_u64_w57,
        "w57_scatter_complete": pages_u64_w57 >= required,
        "expected_eviction_fraction_uniform": 1.0 - slab_fraction,
    }
    assert pages == 3106772 and required == 6213544 and pages_u64_w57 == 6213544
    assert not (pages >= required) and (pages_u64_w57 >= required)

    # expected flush amplification for the W57 wave partition (2048 B = 512*4 per evicted page)
    flush_bytes = [int((1.0 - slab_fraction) * u * 2 * (IDPAGE_SLOTS * 4)) for u in W57_WAVE_UNITS]
    out["predicted_eviction_io_bytes"] = {
        "wave_units_w57": W57_WAVE_UNITS,
        "per_eviction_bytes": IDPAGE_SLOTS * 4,
        "wave_flush_bytes": flush_bytes,
        "wave_flush_tb": [b / 1e12 for b in flush_bytes],
        "total_flush_tb": sum(flush_bytes) / 1e12,
    }

    # observed partial lift counters (captured before the explicit abort kill)
    ev = {}
    for line in (R / "logs" / "abort-before-kill.txt").read_text().splitlines():
        m = re.match(r"^(rchar|wchar|syscr|syscw|read_bytes|write_bytes):\s+(\d+)", line)
        if m:
            ev[m.group(1)] = int(m.group(2))
    out["observed_lift_io_before_abort"] = ev
    assert ev.get("wchar", 0) > 400_000_000_000 and ev.get("write_bytes", 0) > 700_000_000_000
    lift_elapsed = 64 * 60 + 2  # ps ETIME at 21:06:06 for pfp_lift started 20:02:04
    out["observed_lift"] = {
        "started_utc": "2026-12-19T20:02:04Z", "aborted_utc": "2026-12-19T21:06:14Z",
        "elapsed_s": 3850, "waves_completed": 0, "pids": {"wrapper": 1238673, "time": 1238678,
        "xsa": 1238679, "pfp_lift": 1265250},
        "vmhwm_kib": 100838164, "threads": 4,
        "expand_wchar_gb": (ev["wchar"] - 49189741056) / 1e9,
        "expand_wchar_mb_per_s": (ev["wchar"] - 49189741056) / 59.0 / 60.0 / 1e6,
        "w57_lift_time_s": W57_LIFT_TOTAL_S,
    }
    out["errors_log_tail"] = (R / "logs" / "errors.log").read_text().splitlines()[-1]
    out["xsa_shape_lift"] = out["errors_log_tail"]
    assert "choice=resident" in out["xsa_shape_lift"] and "reason=footprint_fits_grant" in out["xsa_shape_lift"]
    # no wave completed: no PFP_LIFT_LANES line in the partial stage log
    assert "PFP_LIFT_LANES" not in (R / "logs" / "errors.log").read_text()
    out["verdict"] = "W66_BLOCKED_W60_COMPACT_LIFT_PAGE_SLAB"
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
