#!/usr/bin/env python3
"""Wide row-emission lanes and shard fan-out without a large corpus.

The 8,192-byte fixture plans hundreds of jobs, so pfp_rows runs waves with
more than 64 lanes and can split into more than 64 shard sinks.  It also checks
the other half of --band-sinks: a request larger than a one-job plan is clamped
to that job count, never padded with empty bands.

Usage: python3 -BE pfp_wide_lanes.py BUNDLE_DIR
"""
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile

from pfp_parse import run
from pfp_rows import expected


def marks_bytes(m):
    """Marks::bytes: 8 * sum(ceil(m / 64^i)) bytes (i = 1.. until 1)."""
    total = 0
    while True:
        m = (m + 63) // 64
        total += 8 * m
        if m <= 1:
            return total


def decode_rows(data):
    rows = []
    for p, h, tag in struct.iter_unpack('<III', data):
        assert tag >> 31 == 1
        rows.append((p | ((tag >> 9) & 2047) << 32,
                     h | ((tag >> 20) & 2047) << 32, tag & 511))
    return rows


def main(tools):
    affinity = len(os.sched_getaffinity(0))
    if affinity <= 64:
        print(f'SKIP wide lanes: {affinity} CPUs available, need more than 64')
        return
    roomy = 512 << 20

    def prepare(root, text):
        root.mkdir(parents=True)
        raw = root / 'raw'
        raw.write_bytes(text)
        cols = root / 'cols'
        cols.mkdir()
        run([tools / 'pfp_parse', raw, cols, 1, roomy, roomy])
        run([tools / 'stream_rank', 'inverse', cols / 'parse.u64', cols / 'inverse', 1, roomy])
        run([tools / 'pfp_parse', 'vocab', raw, cols])
        return raw, cols

    def emit(root, raw, cols, workers, requested_sinks):
        work = root / f'work-{workers}-{requested_sinks}'
        shutil.copytree(cols, work)
        sink_glob = root / f'rows-{workers}-{requested_sinks}.%d'
        manifest = root / f'bands-{workers}-{requested_sinks}.json'
        cmd = [tools / 'pfp_rows', raw, work, workers, roomy, roomy]
        if requested_sinks:
            cmd += ['--band-sinks', requested_sinks,
                    '--band-sink-glob', sink_glob, '--band-manifest', manifest]
        got = subprocess.run(list(map(str, cmd)), capture_output=True, timeout=300)
        assert got.returncode == 0, got.stderr.decode()
        return got.stderr, sink_glob, manifest

    text = random.Random(733).randbytes(8192).replace(b'\xff', b'\x00')
    widths = sorted({w for w in (65, 128, min(256, affinity)) if w <= affinity})
    with tempfile.TemporaryDirectory(prefix='pfp-wide-lanes-') as tmp:
        base = Path(tmp)
        for width in widths:
            root = base / f'wide-{width}'
            raw, cols = prepare(root / 'input', text)
            stderr, sink_glob, manifest_path = emit(root, raw, cols, width, width)
            lanes = [int(x) for x in re.findall(
                rb'PFP_ORDER_WAVE .* lanes=(\d+)', stderr)]
            assert lanes and max(lanes) == width and max(lanes) > 64, lanes
            split = next(line for line in stderr.splitlines()
                         if line.startswith(b'PFP_SHARD_SPLIT '))
            fields = dict(field.split(b'=', 1) for field in split.split()[1:])
            assert int(fields[b'shards']) == width, split
            assert int(fields[b'groups']) == width, split
            manifest = json.loads(manifest_path.read_text())
            assert manifest['rows'] == len(text) + 1
            assert len(manifest['groups']) == width
            produced = b''.join(Path(str(sink_glob).replace('%d', str(k))).read_bytes()
                                for k in range(width))
            assert decode_rows(produced) == list(expected(text))
            positions = int(next(line for line in stderr.splitlines()
                                 if line.startswith(b'PFP_ROWS parse_positions=')
                                 ).split()[1].split(b'=')[1])
            per_lane = marks_bytes(positions)
            print(f'PASS wide row lanes: lanes={width} shards={width} '
                  f'parse_positions={positions} marks_bytes_per_lane={per_lane} '
                  f'marks_bytes_total={per_lane * width} rows={len(text) + 1}')

        # A one-job plan asked for 256 bands must stay one band: no synthetic
        # empty shard, and no refusal because the plan is smaller.
        root = base / 'one-job'
        raw1, cols1 = prepare(root / 'input', b'x')
        stderr1, _, manifest1_path = emit(root, raw1, cols1, 1, 256)
        split1 = next(line for line in stderr1.splitlines()
                      if line.startswith(b'PFP_SHARD_SPLIT '))
        fields1 = dict(field.split(b'=', 1) for field in split1.split()[1:])
        assert int(fields1[b'shards']) == 1, split1
        assert int(fields1[b'groups']) == 1, split1
        assert len(json.loads(manifest1_path.read_text())['groups']) == 1
        print('PASS --band-sinks clamps to job count: requested=256 jobs=1 shards=1')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())