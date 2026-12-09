"""Average complete 1 s iostat -d -x -y -t intervals, excluding setup/verification."""
from datetime import datetime
import gzip
from pathlib import Path
import re
import sys


def summarize(path, start, stop):
    rows = []
    epoch = None
    text = gzip.decompress(path.read_bytes()).decode() if path.suffix == ".gz" else path.read_text()
    for line in text.splitlines():
        if re.match(r"\d\d/\d\d/\d{4}", line):
            epoch = datetime.strptime(line.strip(), "%m/%d/%Y %I:%M:%S %p").timestamp()
        elif line.startswith("Device"):
            columns = line.split()
        elif line.startswith("nvme0n1 ") and epoch is not None and start + 2 <= epoch <= stop:
            rows.append(dict(zip(columns[1:], map(float, line.split()[1:]))))
    if not rows:
        return "no complete sample"
    fields = [sum(row[k] for row in rows) / len(rows) for k in ("r/s", "rkB/s", "w/s", "wkB/s")]
    ri, rk, wi, wk = fields
    return (f"samples={len(rows)} r/s={ri:.1f} rkB/s={rk:.1f} w/s={wi:.1f} wkB/s={wk:.1f} "
            f"rw_ios_per_decimal_MB={(ri+wi)*1e6/(1024*(rk+wk)):.2f}" if rk+wk else f"samples={len(rows)} no device IO")


if __name__ == "__main__":
    path = Path(sys.argv[1]); print(summarize(path, float(sys.argv[2]), float(sys.argv[3])))
