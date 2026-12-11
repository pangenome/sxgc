#!/usr/bin/env python3
"""Single-writer stage driver. Inputs must remain immutable during a run."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import resource
from pathlib import Path
import subprocess
import tempfile
import time


def identity(path):
    s = path.stat()
    return [str(path.resolve()), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# Bound native VM (including allocator retention); never raise a caller's tighter limit.
def clamp_workspace():
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = 32 << 30
    if soft == resource.RLIM_INFINITY or soft > cap:
        resource.setrlimit(resource.RLIMIT_AS, (cap, hard))


@contextmanager
def attempt(root, stage):
    with tempfile.TemporaryDirectory(prefix=stage+'-', dir=root) as path:
        temp = Path(path)
        private = temp/'private'
        private.mkdir()
        try:
            yield temp, private
        finally:
            # An interrupted radix pass may have millions of flat segment files.
            # Don't let TemporaryDirectory's recursive cleanup list them in RAM.
            with os.scandir(private) as entries:
                for entry in entries:
                    os.unlink(entry.path)


def build(binary, raw, root, leaf):
    root.mkdir(exist_ok=True, parents=True)
    exe = hashlib.sha256(binary.read_bytes()).hexdigest()
    for stage, src, dst in [('scan', raw, 'scan.tt'), ('name', root/'scan.tt', 'named.tt'),
                            ('types', root/'named.tt', 'types.tt'), ('vocab', root/'types.tt', 'vocab'),
                            ('tape', root/'named.tt', 'parse.u64')]:
        output, receipt = root/dst, root/(stage+'.json')
        binding = dict(stage=stage, executable_sha256=exe, leaf_bytes=leaf, input=identity(src))
        if output.is_file() and receipt.is_file():
            try:
                previous = json.loads(receipt.read_text())
            except (ValueError, UnicodeError):
                previous = None
            if (isinstance(previous, dict) and previous.get('binding') == binding
                    and previous.get('output') == identity(output)):
                print('adopt', stage, flush=True)
                continue
        start = time.monotonic()
        with attempt(root, stage) as (temp, private):
            work = temp/'output'
            result = subprocess.run([binary, stage, src, work, private, str(leaf)], check=True,
                                    stdout=subprocess.PIPE, text=True, preexec_fn=clamp_workspace)
            if binding['input'] != identity(src):
                raise RuntimeError('upstream changed during '+stage)
            sync(work)
            os.replace(work, output)
            sync(root)
            data = dict(binding=binding, output=identity(output), seconds=time.monotonic()-start,
                        counters=dict(x.split('=') for x in result.stdout.split()))
            rec = temp/'receipt'
            rec.write_text(json.dumps(data, indent=2)+'\n')
            sync(rec)
            os.replace(rec, receipt)
            sync(root)
            print(stage, f"{data['seconds']:.6f}", result.stdout.strip(), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('raw', type=Path)
    p.add_argument('output_dir', type=Path)
    p.add_argument('--leaf-bytes', type=int, default=16 << 20)
    a = p.parse_args()
    build(a.binary.resolve(), a.raw, a.output_dir, a.leaf_bytes)
