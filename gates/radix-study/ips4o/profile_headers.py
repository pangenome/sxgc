"""Instrument a private include copy of the pinned upstream; never used for timed arms."""
from pathlib import Path
import shutil
import sys

src, dst = map(Path, sys.argv[1:])
shutil.copytree(src, dst)


def after(header, anchor, addition):
    path = dst / "ips4o" / (header + ".hpp")
    text = path.read_text()
    assert text.count(anchor) == 1, (header, anchor)
    path.write_text(text.replace(anchor, anchor + "\n    " + addition))


# Sample selection is executed once per partition node (one thread for parallel nodes).
after("sampling", "// Select the sample", "++ips_counts().nodes; ips_counts().partition += n; ips_counts().samples += num_samples;")
after("base_case", "inline void baseCaseSort(It begin, It end, Comp&& comp) {", "ips_counts().leaf += end - begin;")
after("buffers", "void writeTo(const int i, typename Cfg::iterator dest) {", "ips_counts().flushed += Cfg::kBlockSize;")
after("buffers", "void readFrom(iterator src) {", "ips_counts().block(src, Cfg::kBlockSize, false);")
after("buffers", "void writeTo(iterator dest) {", "ips_counts().block(dest, Cfg::kBlockSize, true);")
