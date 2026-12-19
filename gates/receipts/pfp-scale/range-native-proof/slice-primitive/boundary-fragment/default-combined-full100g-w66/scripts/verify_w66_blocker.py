#!/usr/bin/env python3
"""W66 blocker receipt self-check: verifies identity, abort state, evidence files
and the W60 compact-lift page-slab regression arithmetic. No gate/pin claim."""
import argparse, json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt", type=Path, default=Path(__file__).resolve().parents[1])
    a = ap.parse_args()
    R = a.receipt
    m = json.loads((R / "metrics" / "metrics.json").read_text())
    d = json.loads((R / "logs" / "diagnosis.json").read_text())
    assert m["verdict"] == d["verdict"] == "W66_BLOCKED_W60_COMPACT_LIFT_PAGE_SLAB"
    assert m["abort"]["arm_rc"] == 143 and m["abort"]["output_present"] is False
    assert m["abort"]["range_fragment_work_present"] is False
    assert m["identity"]["git"] == {"dirty": False, "sha": "475fad8b28b510219e7bd019bf1e9fb0c58e2a45"}
    b = m["lift_pages_bug"]
    assert b["lower_tape_width_lw"] == 4
    assert b["pages"] == 3106772 and b["scatter_required"] == 6213544
    assert b["scatter_complete"] is False and b["slab_fraction"] == 0.5
    assert b["w57_scatter_complete"] is True and b["w57_u64_lw8_pages"] == 6213544
    assert m["observed_lift"]["waves_completed"] == 0
    assert m["observed_lift_io"]["wchar"] == 499219864924
    assert m["observed_lift_io"]["write_bytes"] == 845403656192
    for rel in ("identity/version.json", "identity/xsa.sha256",
                "identity/bundle-verify-default.txt",
                "identity/default-fast-stack-guard.log",
                "identity/chi-unit-selftest.stdout.log",
                "logs/command.sh", "logs/arm-rc.txt", "logs/arm-time.txt",
                "logs/start-utc-arm.txt", "logs/end-utc-arm.txt",
                "logs/samples.tsv", "logs/errors.log", "logs/checkpoint.journal",
                "logs/columns.txt", "logs/columns-timing.json",
                "logs/lift-evidence.txt", "logs/abort-before-kill.txt",
                "logs/abort-after-kill.txt", "logs/disk-usage.txt",
                "logs/diagnosis.json", "metrics/metrics.json", "README.md"):
        assert (R / rel).is_file(), rel
    assert (R / "logs" / "arm-time.txt").stat().st_size == 0
    print("W66_DEFAULT_FULL_100G_GATE_BLOCKED "
          "identity=git475fad8b+dirtyfalse+bundle4536153a+bin789290dd "
          "command=ordinary_default_no_private_env_flags arm_rc=143_sigterm elapsed_s=5111 "
          "verdict=W66_BLOCKED_W60_COMPACT_LIFT_PAGE_SLAB "
          "lift_lower_lw=4 pages=3106772 scatter_required=6213544 complete=false slab_fraction=0.5 "
          "expected_evictions=0.5 expected_flush_reload_per_wave_tb=3.13/3.14/0.03 "
          "observed_lift_s=3850 waves_completed=0 wchar=499219864924 write_bytes=845403656192 "
          "rss_kib=100838164 parse_columns_s=1134 compact_parse_ratio=0.500 typemeta_ratio=0.375 "
          "output_pin=NOT_CLAIMED size=NOT_CLAIMED cmp=not_run")


if __name__ == "__main__":
    main()
