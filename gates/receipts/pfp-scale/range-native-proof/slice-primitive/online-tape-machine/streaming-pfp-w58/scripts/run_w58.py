#!/usr/bin/env python3
"""Reproduce the W58 bounded fixture + 100 MB experiment.

Usage: run_w58.py RAW_100M TOOLS_BUNDLE WORKDIR [--skip-rows]
TOOLS_BUNDLE is the extracted xsa stage bundle (pfp_parse/stream_rank/pfp_lift/pfp_rows).
"""
import argparse, hashlib, json, os, random, shutil, struct, subprocess as sp, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = 8
def trigger(word):
    h = 1469598103934665603
    for b in word:
        h = ((h ^ b) * 1099511628211) & ((1 << 64) - 1)
    return h % 31 == 0

def run(cmd, **kw):
    p = sp.run([str(x) for x in cmd], capture_output=True, **kw)
    if p.returncode:
        sys.stderr.write(p.stderr.decode(errors='replace')[-4000:])
        raise SystemExit(f'command failed: {cmd}')
    return p

def sha(path):
    h = hashlib.sha256(); h.update(Path(path).read_bytes()); return h.hexdigest()

def build_fixture(path):
    witness = ((b'a' + 15 * b'b') * 5)[:70] + b'Z'
    rnd = random.Random(732).randbytes(4096)
    rnd = bytes(b if b != 255 else 0 for b in rnd)
    pat = b'common-tail!' + b'xy' * 10
    text = witness + rnd + pat * 20 + rnd[:1024] + b'Z' * 32 + b'AB\x00CD\x1eEF\xffGHaaabbbab'.replace(b'\xff', b'\xfe')
    assert 0xff not in text
    Path(path).write_bytes(text)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('raw'); ap.add_argument('tools'); ap.add_argument('work')
    ap.add_argument('--skip-rows', action='store_true')
    a = ap.parse_args()
    work = Path(a.work); tools = Path(a.tools)
    if work.exists(): shutil.rmtree(work)
    work.mkdir(parents=True)
    bin_dir = work / 'bin'; bin_dir.mkdir()
    run(['g++', '-O3', '-std=c++20', '-pthread', HERE / 'online_pfp_lab.cpp', '-o', bin_dir / 'online_pfp_lab', '-lcrypto'])
    run(['g++', '-O3', '-std=c++20', HERE / 'oracle_view.cpp', '-o', bin_dir / 'oracle_view', '-lcrypto'])
    lab = bin_dir / 'online_pfp_lab'; oracle = bin_dir / 'oracle_view'

    def oracle_pipeline(raw, out, rows, target, workers=1):
        cols = out / 'cols'; cols.mkdir(parents=True)
        run([tools / 'pfp_parse', raw, cols, workers, 268435456, 4294967296])
        run([tools / 'stream_rank', 'inverse', cols / 'parse.u64', cols / 'inverse', workers, 268435456])
        run([tools / 'pfp_parse', 'vocab-buckets', raw, cols, 1073741824])
        if rows is not None:
            env = dict(os.environ, XSA_PFP_KEEP_COLUMNS='1')
            with open(rows, 'wb') as f:
                run([tools / 'pfp_rows', raw, cols, workers, 1073741824, 1073741824], stdout=f, env=env)
        l2 = out / 'level2'; l2.mkdir()
        run([tools / 'pfp_parse', 'ids', cols / 'parse.u64', l2, workers, 268435456, 4294967296])
        return cols, l2

    results = {}
    # ---------------- fixture ----------------
    fx = work / 'fixture'; fx.mkdir()
    rawf = fx / 'fixture.bin'; build_fixture(rawf)
    f_or = fx / 'oracle'; f_or.mkdir()
    fcols, fl2 = oracle_pipeline(rawf, f_or, f_or / 'rows.bin' if not a.skip_rows else None, 2173)
    f_lab = fx / 'lab'; f_lab.mkdir(); (f_lab / 'cols').mkdir()
    run([lab, 'scan', rawf, f_lab / 'starts.u64', f_lab / 'histogram', f_lab / 'scan.json'])
    run([lab, 'types', rawf, f_lab / 'starts.u64', f_lab / 'cols', 67108864, 2173,
         f_lab / 'types.json', '--write-columns', '--write-meta', '--dump-keys', f_lab / 'keys_lab.bin'])
    run([lab, 'keys', rawf, f_lab / 'cols/vocab', '-', 2173, f_lab / 'root_hist.bin',
         f_lab / 'keys.json', '--meta', f_lab / 'cols/typemeta', '--dump-keys', f_lab / 'keys_lab2.bin'])
    run([oracle, rawf, fcols / 'parse.u64', fcols / 'inverse', fcols / 'phrases.ref', fcols / 'vocab',
         2173, f_lab / 'root_hist_oracle.bin', f_lab / 'keys_oracle.bin', f_lab / 'oracle.json'])
    for name in ('parse.u64', 'phrases.ref', 'vocab'):
        assert sha(f_lab / 'cols' / name) == sha(fcols / name), f'fixture {name} mismatch'
    assert (f_lab / 'root_hist.bin').read_bytes() == (f_lab / 'root_hist_oracle.bin').read_bytes()
    assert (f_lab / 'keys_lab.bin').read_bytes() == (f_lab / 'keys_oracle.bin').read_bytes()
    l2out = run([sys.executable, HERE / 'level2_check.py', fl2, f_lab / 'types.json'])
    brute = run([sys.executable, HERE / 'fixture_check.py', rawf, fcols])
    results['fixture'] = json.loads(l2out.stdout); results['fixture']['brute'] = json.loads(brute.stdout)

    # ---------------- 100 MB ----------------
    raw = Path(a.raw)
    o100 = work / 'oracle100'; o100.mkdir()
    cols, l2 = oracle_pipeline(raw, o100, o100 / 'rows.bin' if not a.skip_rows else None, 11053391)
    # target for 1-worker 1 GiB pfp_rows is slots/2 = 11,053,391 (see PFP_RADIX log).
    l100 = work / 'lab100'; l100.mkdir(); (l100 / 'cols').mkdir()
    run([lab, 'scan', raw, l100 / 'starts.u64', l100 / 'histogram', l100 / 'scan.json'])
    run([lab, 'types', raw, l100 / 'starts.u64', l100 / 'cols', 1073741824, 11053391,
         l100 / 'types-col.json', '--write-columns'])
    for name in ('parse.u64', 'phrases.ref', 'vocab'):
        assert sha(l100 / 'cols' / name) == sha(cols / name), f'100m {name} mismatch'
    # Online no-columns run writes only vocab + typemeta; remove the columns first.
    shutil.rmtree(l100 / 'cols'); (l100 / 'cols').mkdir()
    run([lab, 'types', raw, l100 / 'starts.u64', l100 / 'cols', 1073741824, 11053391,
         l100 / 'types.json', '--write-meta'])
    run([lab, 'keys', raw, l100 / 'cols/vocab', '-', 11053391, l100 / 'root_hist.bin',
         l100 / 'keys.json', '--meta', l100 / 'cols/typemeta', '--no-digest'])
    run([lab, 'keys', raw, l100 / 'cols/vocab', '-', 11053391, l100 / 'root_hist2.bin',
         l100 / 'keys-digest.json', '--meta', l100 / 'cols/typemeta'])
    run([oracle, raw, cols / 'parse.u64', cols / 'inverse', cols / 'phrases.ref', cols / 'vocab',
         11053391, l100 / 'root_hist_oracle.bin', '-', l100 / 'oracle.json'])
    assert (l100 / 'root_hist.bin').read_bytes() == (l100 / 'root_hist_oracle.bin').read_bytes()
    oj = json.loads((l100 / 'oracle.json').read_text()); kj = json.loads((l100 / 'keys-digest.json').read_text())
    assert oj['key_digest_sha256'] == kj['key_digest_sha256']
    l2out = run([sys.executable, HERE / 'level2_check.py', l2, l100 / 'types.json'])
    results['100m'] = {
        'root_hist_equal': True,
        'key_digest_equal': oj['key_digest_sha256'],
        'level2': json.loads(l2out.stdout),
        'oracle_view': oj,
        'lab_scan': json.loads((l100 / 'scan.json').read_text()),
        'lab_types': json.loads((l100 / 'types.json').read_text()),
        'lab_keys': json.loads((l100 / 'keys.json').read_text()),
    }
    (work / 'summary.json').write_text(json.dumps(results, indent=2))
    print(json.dumps({'fixture_ok': True, '100m_ok': True,
                      '100m_key_digest': results['100m']['key_digest_equal']}))

if __name__ == '__main__':
    main()
