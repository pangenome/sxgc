#!/usr/bin/env python3
"""Compare xsa --plan-only against the sorter's budget function; no construction."""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

binary = Path(sys.argv[1]).resolve()
sorter = Path(__file__).resolve().parents[1] / 'runtime/tools/binbwt/scatter_sort.cpp'
with tempfile.TemporaryDirectory(prefix='tape-plan-width-') as tmp:
    d = Path(tmp)
    # Call the production C++ derivation in isolation (no survey, scan or sort).
    source = d / 'budget.cpp'
    source.write_text(f'''#define main scatter_sort_main
#include "{sorter}"
#undef main
int main(int, char **argv) {{
    g_wave_key_bytes = std::stoull(argv[1]);
    const u64 n = std::stoull(argv[2]);
    const auto b = tape_budget_plan(8ull<<30, 22, 22, 4000000, n,
                                    2*n, wavekey_rec_bytes(), 16ull<<30);
    std::printf("%llu %llu %llu\\n", (unsigned long long)b.bytes_per_row,
                (unsigned long long)b.rows_per_band, (unsigned long long)b.rows_per_wave);
}}
''')
    probe = d / 'budget'
    subprocess.run(['g++', '-std=c++17', '-ffunction-sections', '-Wl,--gc-sections',
                    '-pthread', source, '-o', probe, '-latomic'], check=True)
    raw = d / 'sparse'
    # Both sides of the min: the larger input exercises budget geometry, the
    # smaller one the record-width-dependent disk window (including refusals).
    for n in (30_000_000_001, 150_000_001):  # includes END
        with raw.open('wb') as f:
            f.truncate(n-1)
        (d / 'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 1, 64, 1, n-1, 1, 0, 0, 0))
        for k in (1, 4, 8, 16, 64, 1024):
            cpp = tuple(map(int, subprocess.check_output([probe, str(k), str(n)]).split()))
            for lce in ('0', '1'):
                text = subprocess.check_output([binary, 'build', '--plan-only', '--tape', '--input', raw,
                       '--docs-map', d, '--scratch', d / 'scratch', '--memory-gb', '16', '--threads', '22'],
                       env=dict(os.environ, XSA_WAVE_KEY_BYTES=str(k), XSA_LCE_VERIFY=lce), text=True)
                rust = tuple(int(re.search(r'\b'+f+r'=(\d+)', text)[1]) for f in
                             ('bytes_per_row', 'rows_per_band', 'rows_per_wave'))
                assert rust == cpp, (k, lce, rust, cpp)
                print(f'n={n} K={k} lce_verify={lce} planner={rust} sorter={cpp}')
