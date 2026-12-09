"""Summarize exact-window /sys/block counters and complete-second iostat separately."""
from pathlib import Path
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from iostat_summary import summarize

logs = Path(__file__).with_name("logs")
for path in sorted(logs.glob("*.iostat.gz")):
    label = path.name.removesuffix(".iostat.gz")
    run = dict(re.findall(r"(\w+)=(\S+)", (logs / f"{label}.log").read_text()))
    wall = float(run["wall"])
    mb = (int(run["devR"]) + int(run["devW"])) / 1e6
    ios = int(run["rios"]) + int(run["wios"])
    density = f'{ios/mb:.2f}' if mb else 'n/a'
    print(f'{label}: device_MB/s={mb/wall:.2f} device_IOS/MB={density} '
          f'proc_GB={int(run["procR"])/1e9:.3f}/{int(run["procW"])/1e9:.3f} '
          f'cpu_pct={100*float(run["cpu"])/wall:.1f} maj/s={int(run["major"])/wall:.1f}')
    print(summarize(path, int(run["begin_epoch"]), int(run["end_epoch"])))

for path in sorted(logs.glob("profile-*.log")):
    text = path.read_text()
    values = {k: int(v) for k, v in re.findall(r"\b(\w+)=(\d+)\b", text)}
    n = values["records"]
    print(path.stem, "equivalent extents (sum of record populations / n)")
    radix = [sum(map(int, re.findall(rf"\b{k}=(\d+)", text))) / n for k in ("census", "shuffle", "leaf")]
    print("radix census=%.4f shuffle=%.4f leaf=%.4f" % tuple(radix))
    print("ips4o", *(f"{k}={values[k]/n:.4f}" for k in ("partition_records", "leaf_records", "sample_records", "flushed_records")))
    for direction in ("read", "write"):
        blocks = values[f"{direction}_blocks"]
        adjacent = values[f"forward_adjacent_{direction}s"]
        print(f"permuted_{direction}={blocks*values['block_records']/n:.4f} extent forward_adjacent_{direction}={100*adjacent/blocks:.3f}%")
    print("equal_prefix_comparison_share=%.3f%%" % (100*values["tied_compares"]/values["compares"]))
