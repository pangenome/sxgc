"""Offline checks of the thin arm against the independent fat-arm receipts."""
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
logs = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "logs"


def log(name):
    return (logs / (name + ".log")).read_text()


def field(s, name):
    return re.search(rf"\b{name}=(\S+)", s)[1]


def trial(name, cap, n, resident):
    s = log(name)
    assert int(field(s, "memory_max")) == cap and int(field(s, "records")) == n, name
    assert field(s, "affinity_checked") == "48-63" and int(field(s, "permitted_cpus")) == 16
    assert float(field(s, "wall")) >= float(field(s, "kernel")) > 0
    assert int(field(s, "end_epoch")) >= int(field(s, "begin_epoch"))
    pages = re.findall(r"resident_pages=(\d+) total_pages=(\d+)", s)
    assert pages and all(int(a) == int(b) if resident else int(a) <= 1 for a, b in pages), (name, pages)
    if resident:
        assert all(int(field(s, k)) == 0 for k in ("procR", "procW", "major")), name
    return s


for regime, size, reference in [("cold", "small", "cold"), ("ram", "full", "resident")]:
    resident = regime == "ram"
    cap = 16 << 30 if resident else 80 << 20
    prior = (here.parent / "ips4o/logs" / f"profile-{reference}.log").read_text()
    n = int(field(prior, "records")); expected = field(prior, "fingerprint")
    seed = log("split-" + size)
    assert int(field(seed, "records")) == n and field(seed, "fingerprint") == expected
    for width in (16, 24):
        s = trial(f"{regime}-sort{width}", cap, n, resident)
        assert int(field(s, "bytes")) == width*n and int(field(s, "workers")) == 8
        assert field(s, f"thin{width}") == field(seed, f"thin{width}")
        if width == 24:
            assert field(s, "tied_records") == field(prior, "equal16_records")
            assert field(s, "tied_groups") == field(prior, "equal16_groups")
    control = trial(f"{regime}-control40", cap, n, resident)
    assert field(control, "fingerprint") == expected
    a = log(f"{regime}-sort16")
    fallback = trial(f"{regime}-fallback", cap, n, resident)
    assert field(fallback, "thin24") == field(seed, "thin24")
    assert field(fallback, "k2_lookups") == field(a, "tied_records")
    assert field(fallback, "tied_groups") == field(a, "tied_groups")
    replay = log("replay-" + size)
    assert all(field(replay, k) == field(fallback, k) for k in ("records", "k2_comparisons", "k2_lookups"))
    assert int(field(replay, "run_record_stores")) > 0
    widecap = 24 << 30 if resident else cap
    gather = trial(f"{regime}-gather", widecap, n, resident)
    assert field(gather, "fingerprint") == expected and int(field(gather, "payload_lookups")) == n
    if not resident:
        for op in ("permute", "permute-a"):
            assert field(trial(f"cold-{op}", cap, n, False), "fingerprint") == expected
    probe = trial(f"{regime}-probe", widecap, n, resident)
    if not resident:
        assert int(field(probe, "lookups")) == 128*2048 < n
        probe = trial("cold-probe-full", cap, n, False)
    assert int(field(probe, "lookups")) == n and field(probe, "meta32") == field(seed, "meta32")
    print(f"{regime}: {n:,} rows; widths, caps, residency, prefix/tie counts, k2 replay, payload and probe fingerprints OK")
    if (logs / f"repeat-{regime}-control40.log").exists():
        for op, key, fingerprint in [("control40", "fingerprint", expected), ("sort24", "thin24", field(seed, "thin24"))]:
            assert field(trial(f"repeat-{regime}-{op}", cap, n, resident), key) == fingerprint
        if not resident:
            assert field(trial("repeat-cold-permute", cap, n, False), "fingerprint") == expected
        print(f"{regime}: serial control/thin repeat OK")
