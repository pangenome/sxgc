#!/usr/bin/env python3
"""Produce all four byte-PFP columns in a fresh directory (no product journal)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from run import attempt, clamp_workspace, identity, sync

MEMBERS = ('parse.u64', 'phrases.ref', 'histogram', 'vocab')


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as src:
        while block := src.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def project(binary, raw, output, leaf):
    if output.exists():
        raise FileExistsError(output)
    raw_before = identity(raw)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.typed-') as scratch:
        work = Path(scratch)
        cols = work/'columns'
        cols.mkdir()
        scan, named, types = (work/(s+'.tt') for s in ('scan', 'named', 'types'))
        digest = hashlib.sha256()
        # Hash the very bytes supplied to the scanner, not a second walk of RAW.
        with attempt(work, 'scan') as (_, private), raw.open('rb') as src:
            cmd = [binary, 'scan', '/dev/stdin', scan, private, str(leaf), cols/'histogram']
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, preexec_fn=clamp_workspace) as child:
                with child.stdin as feed:
                    while block := src.read(1 << 20):
                        digest.update(block)
                        feed.write(block)
                if child.wait():
                    raise subprocess.CalledProcessError(child.returncode, cmd)
        if identity(raw) != raw_before:
            raise RuntimeError('RAW changed during scan')

        def stage(name, src, dst, *side_outputs):
            with attempt(work, name) as (_, private):
                result = subprocess.run([binary, name, src, dst, private, str(leaf), *side_outputs],
                                        preexec_fn=clamp_workspace, check=True, text=True,
                                        stdout=subprocess.PIPE)
                return dict(field.split('=') for field in result.stdout.split())

        stats = stage('name', scan, named, cols/'phrases.ref')
        scan.unlink()
        stage('tape', named, cols/'parse.u64')
        stage('types', named, types)
        named.unlink()
        stage('vocab', types, cols/'vocab')
        types.unlink()

        # The byte parser has no on-disk census. The builder derives K from
        # refs length and authenticates paths, sizes and SHA-256s itself.
        n, m, k, owned = (int(stats[f]) for f in ('raw_bytes', 'occurrences', 'words', 'owned_offsets'))
        outputs = {p: dict(bytes=(cols/p).stat().st_size, sha256=sha256(cols/p)) for p in MEMBERS}
        if (n != raw_before[3] or not 0 < k <= m <= n or outputs['phrases.ref']['bytes'] != 24*k
                or outputs['parse.u64']['bytes'] != 8*m or outputs['histogram']['bytes'] != 2048
                or sum(struct.unpack('<256Q', (cols/'histogram').read_bytes())) != n
                or outputs['vocab']['bytes'] != 8*(k+1) + owned + 8*(k-1)):
            raise ValueError('inconsistent projected column geometry')
        manifest = dict(naming='typed', n=n, m=m, k=k, owned_offsets=owned,
                        raw=dict(path=raw_before[0], bytes=n, sha256=digest.hexdigest()),
                        outputs=outputs)
        (cols/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        for path in cols.iterdir():
            sync(path)
        sync(cols)
        os.rename(cols, output)
        sync(output.parent)
        return manifest


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('raw', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--leaf-bytes', type=int, default=16 << 20)
    a = p.parse_args()
    project(a.binary.resolve(), a.raw, a.output, a.leaf_bytes)
