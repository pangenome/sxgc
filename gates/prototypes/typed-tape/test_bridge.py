#!/usr/bin/env python3
"""Oracle gate for the four projected columns. Emits a JSON receipt on stdout."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys

from bridge import MEMBERS, sha256


def difference(name, expected, actual):
    """Decode the first differing wire field, including a truncated final field."""
    with expected.open('rb') as left, actual.open('rb') as right:
        pos = 0
        while True:
            a, b = left.read(65536), right.read(65536)
            if a != b:
                pos += next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                break
            if not a:
                raise ValueError('cmp reported unequal identical streams')
            pos += len(a)
        at = pos // 8 * 8
        if name == 'phrases.ref':
            field = f"ID {pos//24} {('start', 'stride', 'count')[(pos//8)%3]}"
        elif name == 'parse.u64':
            field = f'ordinal {pos//8} ID'
        elif name == 'histogram':
            field = f'byte-bin {pos//8} count'
        else:
            left.seek(0)
            if pos < int.from_bytes(left.read(8), 'little'):
                field = f'vocab offset[{pos//8}]'
            else:
                at, field = pos, 'vocab payload byte'
        size = 1 if field == 'vocab payload byte' else 8

        def value(f):
            f.seek(at)
            data = f.read(size)
            return str(int.from_bytes(data, 'little')) if len(data) == size else f'EOF after {data.hex()}'
        return f'{name} byte {pos} (zero-based), {field}: oracle={value(left)} projected={value(right)}'


def gate(binary, oracle, verifier, raw, work, leaf):
    if not 0 < raw.stat().st_size <= 100000503:
        raise ValueError('this gate accepts only fixtures up to 100000503 bytes')
    work.mkdir()
    expected, actual = work/'oracle', work/'projected'
    expected.mkdir()
    commands = []

    def run(args, check=True):
        cmd = list(map(str, args))
        result = subprocess.run(cmd, capture_output=True, text=True)
        commands.append(dict(command=shlex.join(cmd), exit=result.returncode))
        if check and result.returncode:
            raise RuntimeError(f'{commands[-1]}\n{result.stdout}\n{result.stderr}')
        return result

    parse = run([oracle, raw, expected, 4, 536870912, 2147483648])
    vocab = run([oracle, 'vocab', raw, expected])
    typed = run([sys.executable, '-B', Path(__file__).with_name('bridge.py'), binary, raw, actual,
                 '--leaf-bytes', leaf])
    manifest = json.loads((actual/'manifest.json').read_text())
    comparisons = {}
    for name in MEMBERS:
        l, r = expected/name, actual/name
        result = run(['cmp', l, r], check=False)
        if result.returncode == 1:
            raise ValueError(difference(name, l, r))
        result.check_returncode()
        comparisons[name] = dict(cmp_exit=0, bytes=l.stat().st_size, oracle_sha256=sha256(l),
                                 projected_sha256=manifest['outputs'][name]['sha256'])
        if (comparisons[name]['oracle_sha256'] != comparisons[name]['projected_sha256']
                or comparisons[name]['bytes'] != manifest['outputs'][name]['bytes']):
            raise ValueError('incorrect manifest for '+name)
    verification = run([verifier, raw, actual])
    facts = {k: int(v) for k, v in (field.split('=') for field in verification.stdout.split())}
    if (any(manifest[k] != facts[k] for k in ('n', 'm', 'k', 'owned_offsets'))
            or sha256(raw) != manifest['raw']['sha256']):
        raise ValueError('incorrect manifest census or RAW digest')
    return dict(raw=manifest['raw'], verification=facts, comparisons=comparisons, commands=commands,
                oracle_log=(parse.stderr+vocab.stderr).splitlines(),
                projection_log=(typed.stdout+typed.stderr).splitlines())


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('binary', 'oracle', 'verifier', 'raw', 'fresh_dir'):
        p.add_argument(arg, type=Path)
    p.add_argument('--leaf-bytes', type=int, default=655720)
    a = p.parse_args()
    print(json.dumps(gate(a.binary, a.oracle, a.verifier, a.raw, a.fresh_dir, a.leaf_bytes), indent=2))
