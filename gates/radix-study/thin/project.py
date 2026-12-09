"""Arithmetic only: decimal TB, combined process bytes distinct from logical mass."""
import re
from pathlib import Path

here = Path(__file__).resolve().parent
logs = here / "logs"


def value(text, name):
    return float(re.search(rf"\b{name}=(\S+)", text)[1])


def read(name):
    return (logs / (name + ".log")).read_text()


curve = (here.parent / "ips4o/logs/profile-resident.log").read_text()
full = value(curve, "records")
small = value(read("cold-sort24"), "records")
pile = 1.61e12/40
levels = [value(line, "shuffle") * pile/full*40/1e12 for line in curve.splitlines() if line.startswith("depth=")]
assert len(levels) == 15
print("Depth: fat40, inline24, hypothetical-inline16 TB")
for d, mass in enumerate(levels, 1):
    print(f"{d:2d} {mass:.4f} {mass*.6:.4f} {mass*.4:.4f}")
mass = sum(levels); shallow = sum(levels[:7])*.4
unit = pile/1e12
replay = read("replay-full")
stores = value(replay, "run_record_stores")*24*unit/full
print(f"fat={mass:.3f} inline24={mass*.6:.3f} hypothetical_inline16={mass*.4:.3f} k1_only={shallow:.3f} A_deep_stores={stores:.3f}")
print(f"A_fallback_k2_useful_read={value(replay, 'k2_lookups')*8*unit/full:.3f} A_redecorate_write={24*unit:.3f}")
print(f"routed_R={88*unit:.3f} routed_W={40*unit:.3f} direct_gather_R={40*unit:.3f} direct_gather_W={16*unit:.3f} probe_R={56*unit:.3f}")
print("Cold path: seconds, local record-rate extrapolated hours (plus 19 h for restart), projected process IO TB")
for name, stages in {
    "control": ["control40"], "B sort only": ["sort24"], "B routed": ["sort24", "permute"],
    "B windows": ["sort24", "gather"], "B indirect": ["sort24", "probe-full"],
    "A k1 only": ["sort16"], "A prefix complete": ["sort16", "fallback"], "A routed": ["sort16", "fallback", "permute-a"],
}.items():
    runs = [read("cold-" + stage) for stage in stages]
    sec = sum(value(s,"wall") for s in runs); io = sum(value(s,c) for s in runs for c in ("procR", "procW"))
    h = sec*pile/small/3600
    print(f"{name}: {sec:.3f}s {h:.2f}h restart={19+h:.2f}h io={io*pile/small/1e12:.2f}TB")
