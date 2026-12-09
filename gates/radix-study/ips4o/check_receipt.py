"""Check measured outputs against independent banked multiset/cap/size/tie receipts."""
from pathlib import Path
import re
import sys

logs = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("logs")
previous = Path(__file__).resolve().parents[2] / "receipts/radix-kernel-study.log"
prior_runs = previous.read_text().split("[pin-")


def field(text, name):
    return re.search(rf"\b{name}=(\S+)", text)[1]


for case, prev, teams in [("cold", "small-base", (1, 8)), ("resident", "full-ram-base", (1, 8, 16, 32))]:
    ref = next(s for s in prior_runs if s.startswith(prev + "]"))
    groups = None
    for team in teams:
        run = (logs / f"{case}-{team}.log").read_text()
        for key in ("fingerprint", "records", "memory_max", "total_pages", "permitted_cpus"):
            assert field(run, key) == field(ref, key), (case, team, key)
        assert int(field(run, "workers")) == team
        resident = int(field(run, "resident_pages"))
        if case == "cold":
            assert resident <= 1
        else:
            assert resident == int(field(run, "total_pages"))
            assert field(run, "major") == field(run, "procR") == field(run, "procW") == "0"
        tied = int(field(run, "equal16_records")), int(field(run, "equal16_groups"))
        assert 0 < 2*tied[1] <= tied[0] <= int(field(run, "records"))
        assert groups is None or groups == tied
        groups = tied
    for label in (f"control-{case}-8", f"repeat-{case}-8"):
        run = (logs / f"{label}.log").read_text()
        for key in ("fingerprint", "records", "memory_max", "total_pages", "permitted_cpus"):
            assert field(run, key) == field(ref, key), (label, key)
        assert int(field(run, "workers")) == 8
        if case == "cold":
            assert int(field(run, "resident_pages")) <= 1
        else:
            assert field(run, "resident_pages") == field(run, "total_pages")
            assert field(run, "major") == field(run, "procR") == field(run, "procW") == "0"
        if label.startswith("repeat-"):
            assert (int(field(run, "equal16_records")), int(field(run, "equal16_groups"))) == groups
    profile = (logs / f"profile-{case}.log").read_text()
    assert field(profile, "fingerprint") == field(ref, "fingerprint")
    assert (int(field(profile, "equal16_records")), int(field(profile, "equal16_groups"))) == groups
    assert 0 < int(field(profile, "tied_compares")) < int(field(profile, "compares"))
    assert int(field(profile, "partition_records")) > int(field(ref, "records"))
    levels = re.findall(r"^depth=.+$", profile, re.M)
    assert len(levels) == 15
    if case == "resident":
        assert levels == re.findall(r"^depth=.+$", ref, re.M)
        assert groups[0] == 206008805  # independent 10 GB prefix-width census
    print(case, "validated against prior gate; tied records/groups:", *groups)
