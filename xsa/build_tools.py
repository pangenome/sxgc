#!/usr/bin/env python3
"""Build every packaged stage offline, entirely below Cargo OUT_DIR."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]).resolve()
VERSION = sys.argv[2]

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def run(*args, cwd=None, env=None):
    print('+', ' '.join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), cwd=cwd, env=env, check=True)

# SOURCE PROVENANCE, NOT A HASH GATE. There is no checked-in source digest
# file: git records the sources, and a hand-maintained duplicate of what git
# already knows broke every merge that touched a covered file (stale digest ->
# refused build, with a manual regeneration step in the loop). What is left is
# ONE digest of the exact first-party source bytes this build compiles,
# computed here on every build and recorded in the installed MANIFEST.sha256:
# an in-checkout launch compares this with the same tree digest before building.
SOURCE_TREES = ('runtime', 'vendor', 'src')
SOURCE_FILES = ('build.rs', 'build_tools.py')

# Product stages are executed by xsa; qualification verifiers are offline
# arbiters of a published artifact that no route runs. Only the product is
# built by default: XSA_BUILD_QUALIFIERS=1 opts the verifiers back in.
QUALIFIERS = os.environ.get('XSA_BUILD_QUALIFIERS') == '1'

def source_tree_digest():
    files = sorted(p for d in SOURCE_TREES for p in (ROOT/d).rglob('*') if p.is_file())
    files += [ROOT/n for n in SOURCE_FILES]
    tree = hashlib.sha256()
    for p in files:
        tree.update(str(p.relative_to(ROOT)).encode()+b'\0'+digest(p).encode()+b'\n')
    return tree.hexdigest()

def git_identity():
    try:
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                                      stderr=subprocess.DEVNULL, text=True).strip()
        status = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=normal'],
                                         cwd=ROOT)
        return {'sha': sha, 'dirty': bool(status)}
    except (FileNotFoundError, subprocess.CalledProcessError):
        return {'sha': None, 'dirty': None}


def bundle_features(bundle):
    def scan(path, origin, marker, yes='present', no='absent'):
        return {'value': yes if marker.encode() in path.read_bytes() else no,
                'derived_from': f'{origin}:{path.name}', 'marker': marker}
    parse = bundle/'pfp_parse'
    launcher = ROOT/'src/build_pfp.rs'
    return {
        'typed_naming': scan(bundle/'typed_tape', 'stage_bytes', 'usage: typed_tape'),
        'naming': scan(parse, 'stage_bytes', 'naming=msd_radix', 'msd_radix', 'merge'),
        'vocab': scan(parse, 'stage_bytes', 'PFP_VOCAB'),
        'rows': scan(bundle/'pfp_rows', 'stage_bytes', 'PFP_ROWS_FLOOR', 'file_backed', 'resident'),
        'session': scan(OUT/'libsession_phrase.a', 'stage_bytes', 'SESSION_CLOSE'),
        'consumers': scan(launcher, 'launcher_source', 'PFP_CHILD_USAGE'),
        'resume': scan(launcher, 'launcher_source', 'RESUME_ADOPT stage='),
        'shards': scan(launcher, 'launcher_source', 'SHARD_PROCESSES shards='),
        'plans': scan(ROOT/'src/plan.rs', 'launcher_source', 'XSA_PLAN v='),
    }

# No rebuild uses an old partial source/build tree.
work = Path(tempfile.mkdtemp(prefix='stages-', dir=OUT))
deps = work/'deps'; deps.mkdir()
with tarfile.open(ROOT/'vendor/native.tar.xz') as archive:
    archive.extractall(deps, filter='data')
repo = work/'repo'; shutil.copytree(ROOT/'runtime', repo)
# This build compiles stages, not upstream projects. Only the rpfbwt checkout is
# configured - for the sdsl/divsufsort trees the bundled finisher links against;
# its own binary is not a stage. The applied patch keeps that checkout's
# configure identical to the one that produced those trees.
run('patch', '-p1', '--batch', '-i', repo/'bit6/patches/rpfbwt_emit_tails.patch', cwd=deps/'rpfbwt')
# Prevent ambient Git checkout identity from entering version metadata.
p = deps/'rpfbwt/CMakeLists.txt'
text = re.sub(r'execute_process\(.*?OUTPUT_STRIP_TRAILING_WHITESPACE\)', '', p.read_text(), flags=re.S)
pin = json.loads((repo/'tools/upstream.lock.json').read_text())['rpfbwt']['commit']
p.write_text('set(GIT_BRANCH "vendored")\nset(GIT_COMMIT_HASH "'+pin+'")\n'+text)
jobs = str(max(1, min(4, int(os.environ.get('BUILD_JOBS', os.environ.get('NUM_JOBS', '2'))))))
env = dict(os.environ, BUILD_JOBS=jobs, CARGO_BUILD_JOBS=jobs,
           SXI_DEPS=str(deps), SXI_RPFBWT_BUILD=str(work/'rpfbwt-build'))
oe_flags = ['-DONE_EXPANSION_PROTOTYPE'] if os.environ.get('XSA_BUILD_ONE_EXPANSION_PROTOTYPE') == '1' else []
# Private W10 prototype gate: default build has no parallel Route refinement.
parallel_route_flags = (['-DPFP_PARALLEL_ROUTE_REFINE']
                        if os.environ.get('XSA_BUILD_PARALLEL_ROUTE_REFINE') == '1' else [])
# Private W15 prototype gate: default build has no compressed chi witness chunks.
compressed_chi_flags = (['-DPFP_COMPRESSED_CHI_CHUNKS']
                        if os.environ.get('XSA_BUILD_COMPRESSED_CHI_CHUNKS') == '1' else [])
repair_ledger_flags = (['-DXSA_BUILD_REPAIR_LEDGER']
                       if os.environ.get('XSA_BUILD_REPAIR_LEDGER') == '1' else [])
# Private W21 prototype gate: default build has no paged Route directory path.
paged_route_flags = (['-DPFP_PAGED_ROUTE_DIRECTORY']
                     if os.environ.get('XSA_BUILD_PAGED_ROUTE_DIRECTORY') == '1' else [])
# Private W46 prototype gate: default build has no wide-lane accounting policy.
wide_lane_flags = (['-DPFP_WIDE_LANE_ACCOUNTING']
                   if os.environ.get('XSA_BUILD_WIDE_LANE_ACCOUNTING') == '1' else [])
if oe_flags or compressed_chi_flags or repair_ledger_flags or paged_route_flags:
    env['SXI_EXTRA_CXXFLAGS'] = ' '.join(oe_flags + compressed_chi_flags + repair_ledger_flags + paged_route_flags)
# Nested Cargo must not inherit the outer jobserver or target settings.
for name in ('CARGO_MAKEFLAGS', 'MAKEFLAGS', 'MFLAGS', 'CARGO_ENCODED_RUSTFLAGS'):
    env.pop(name, None)
flags = ['-DCMAKE_BUILD_TYPE=Release', '-DFETCHCONTENT_FULLY_DISCONNECTED=ON']
flags += [f'-DFETCHCONTENT_SOURCE_DIR_{p.name.upper()}={p}' for p in sorted(deps.iterdir())]
run('cmake', '-S', deps/'rpfbwt', '-B', work/'rpfbwt-build', *flags, env=env)
# Only the dependency libraries, never the rpfbwt binary: xsa_finish links
# gsacak64.o + libsdsl.a + libdivsufsort{64,}.a out of this tree.
run('cmake', '--build', work/'rpfbwt-build', '-j', jobs, '--target',
    'sdsl', 'divsufsort', 'divsufsort64', env=env)
bundle = work/'bundle'; bundle.mkdir()
# Pile-builder v2 fused finish (xsa_finish): same gate build as rpfbwt_endpoints
# (sdsl + divsufsort via the isolated rpfbwt deps); the v2 front door
# (xsa build --v2-pipeline) runs it concurrent with the v2-emission merge.
run('bash', repo/'tools/build_slim_dump.sh', bundle/'xsa_finish', 'bit6/xsa_finish.cpp', env=env)
# Link only the ordered-row entry of the very same finisher into stream-finish.
# The CLI main is excluded, so unrelated piece-based stages are not pulled into Rust.
includes = [repo/'bit6/pfp_ds_vendor', deps/'pfp_ds/include', deps/'spdlog/include',
            deps/'gsacak', deps/'teratools/src/include', deps/'sdsl/include',
            work/'rpfbwt-build/_deps/divsufsort-build/include']
run('g++', '-DM64=1', '-DXSA_ROW_LIBRARY', '-O2', '-std=c++17', '-fPIC',
    *oe_flags, *compressed_chi_flags, *repair_ledger_flags, *['-I'+str(p) for p in includes],
    '-c', repo/'bit6/xsa_finish.cpp', '-o', work/'row_finish.o', env=env)
run('ar', 'rcs', OUT/'librow_finish.a', work/'row_finish.o')
shutil.copyfile(work/'rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a', OUT/'libsdsl.a')
# Bounded phrase naming: raw -> text-order lexical IDs + dictionary refs/census.
run('g++', '-O3', '-std=c++20', '-fopenmp', repo/'pfp/parse.cpp', '-o', bundle/'pfp_parse', env=env)
run('g++', '-O3', '-std=c++20', repo/'pfp/typed/typed_tape.cpp', '-lz', '-o', bundle/'typed_tape', env=env)
# Sort only the deepest ID tape; lift through the measured parse levels.
run('g++', '-O3', '-std=c++20', '-fopenmp', repo/'pfp/lift.cpp', '-o', bundle/'pfp_lift', env=env)
run('g++', '-O3', '-std=c++20', '-fopenmp', repo/'rolling/parse64.cpp', '-o', bundle/'stream_rank', env=env)
run('g++', '-O3', '-std=c++20', '-fopenmp', '-pthread', repo/'pfp/rows.cpp',
    *parallel_route_flags,
    *paged_route_flags,
    *wide_lane_flags,
    '-lcrypto', '-o', bundle/'pfp_rows', env=env)
# Private range-native execution core.  It embeds the same pfp_rows source;
# the xsa command supplies plan/wires/exec and keeps orchestration in Rust.
run('g++', '-O3', '-std=c++20', '-fopenmp', '-pthread', repo/'pfp/range_native.cpp',
    *parallel_route_flags,
    *paged_route_flags,
    *wide_lane_flags,
    '-lcrypto', '-o', bundle/'range_native', env=env)
# Boundary-fragment range executor: includes the exact finisher/row writer code
# and the range-native planner; internal stage only, same build path.
run('g++', '-O3', '-std=c++20', '-fopenmp', '-pthread',
    *oe_flags,
    *parallel_route_flags,
    *compressed_chi_flags,
    *repair_ledger_flags,
    *paged_route_flags,
    *wide_lane_flags,
    '-I', repo/'bit6/pfp_ds_vendor', '-I', deps/'pfp_ds/include',
    '-I', deps/'spdlog/include', '-I', deps/'gsacak',
    '-I', deps/'teratools/src/include', '-I', deps/'sdsl/include',
    '-I', work/'rpfbwt-build/_deps/divsufsort-build/include',
    '-I', repo/'runtime', '-I', repo,
    repo/'pfp/range_fragment.cpp',
    work/'rpfbwt-build/gsacak64.o',
    work/'rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a',
    work/'rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort.a',
    work/'rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort64.a',
    '-lcrypto', '-o', bundle/'range_fragment', env=env)
# Pieces gate (check_pieces): C, no deps. Replaces the Python M2 checker
# (struct.unpack over GB-scale columns, 58s at 100MB, RAM = full columns);
# streams band-by-band so it stays O(band) at pile scale.
run('gcc', '-O2', '-std=c11', '-Wall', '-Wextra', repo/'bit6/check_pieces.c',
    '-o', bundle/'check_pieces', env=env)
# External construction chain: libsais chunk front end + externalized cross-LCP
# merge (gate flags: -O3 front end; -O2 -mcx16 -pthread -latomic merge with the
# cpuid cx16 startup gate; pool knobs CROSS_* stay env-pass-through).
run('gcc', '-O3', '-I', repo/'bit6', '-c', repo/'bit6/third_party/libsais/token-libsais.c',
    '-o', work/'token-libsais.o', env=env)
# Session phrase retrieval uses the already compiled libsais object for seed.
rope = repo/'session/third_party/ropebwt3'
session_objects = [work/'token-libsais.o']
for src in (repo/'session/session.c', rope/'rope.c', rope/'rle.c'):
    obj = work/(src.stem + '.o')
    run('gcc', '-O3', '-std=c11', '-fPIC', '-I', rope,
        '-I', repo/'bit6/third_party/libsais', '-c', src, '-o', obj, env=env)
    session_objects.append(obj)
run('ar', 'rcs', OUT/'libsession_phrase.a', *session_objects)
for vendor, license_name in [(rope, 'LICENSE.txt'), (repo/'bit6/third_party/libsais', 'LICENSE')]:
    notice = bundle/'licenses'/vendor.name
    notice.mkdir(parents=True)
    for name in (license_name, 'PROVENANCE.md'):
        shutil.copyfile(vendor/name, notice/name)
run('g++', '-O3', '-std=c++17', repo/'bit6/chunk_frontend.cpp', work/'token-libsais.o',
    '-o', bundle/'chunk_frontend', env=env)
run('g++', '-O2', '-mcx16', '-std=c++17', '-pthread', repo/'bit6/cross_lcp_merge.cpp',
    '-o', bundle/'cross_lcp_merge', '-latomic', env=env)
# THE TAPE PRODUCER (scatter_sort) is a bundle tool, not a hand-built side
# binary: one build produces everything a run needs, and the manifest hashes it.
# The tape route emits key-ordered bands with --tape-bands (plus --lcp-out for
# the adjacent-rank LCP column); cross_lcp_merge consumes the stream and
# xsa_finish builds the container, exactly as for the bin route.
run('g++', '-O2', '-std=c++17', '-pthread', repo/'tools/binbwt/scatter_sort.cpp',
    '-o', bundle/'scatter_sort', '-latomic', env=env)
# THE VERIFIERS. Offline arbiters of a published artifact; no xsa route executes
# them, so they are not part of an ordinary build. XSA_BUILD_QUALIFIERS=1 adds
# them to the same manifest-covered bundle.
if QUALIFIERS:
    run('bash', repo/'tools/build_slim_dump.sh', bundle/'rpfbwt_endpoints',
        'bit6/rpfbwt_endpoints.cpp', env=env)
    run('g++', '-O3', '-std=c++17', '-fopenmp', repo/'bit6/sxi_text_audit.cpp',
        '-o', bundle/'sxi_text_audit', env=env)
    run('g++', '-O3', '-std=c++17', '-fopenmp', repo/'bit6/phi_inverse_heads.cpp',
        '-o', bundle/'phi_inverse_heads', env=env)
    run('g++', '-O2', '-std=c++17', repo/'tools/binbwt/stream_vs_bwt.cpp',
        '-o', bundle/'stream_vs_bwt', env=env)
    run('g++', '-O2', '-std=c++17', repo/'tools/binbwt/sa_check.cpp',
        '-o', bundle/'sa_check', env=env)
# Retain dependency notices with the installed binary as well as source archives.
for p in sorted(deps.rglob('*')):
    if p.is_file() and p.name.lower().startswith(('license', 'copying', 'notice', 'copyright')):
        dest = bundle/'licenses'/'native'/p.relative_to(deps)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
files = {str(p.relative_to(bundle)): digest(p) for p in sorted(bundle.rglob('*')) if p.is_file()}
manifest = {'format': 'xsa-install-v1', 'package': {'name': 'xsa', 'version': VERSION},
            'git': git_identity(), 'features': bundle_features(bundle),
            'source_sha256': source_tree_digest(),
            'upstreams': json.loads((ROOT/'vendor/native-provenance.json').read_text()),
            'files': files}
(bundle/'MANIFEST.sha256').write_text(json.dumps(manifest, sort_keys=True, indent=2)+'\n')
# The bundle says what it contains, so a build log answers "is the verifier in
# here?" without extracting the cache and reading the manifest.
stages = ','.join(sorted(n for n in files if '/' not in n and n != 'MANIFEST.sha256'))
print(f'BUILD_BUNDLE stages={stages} qualifiers='
      + ('on' if QUALIFIERS else 'off (XSA_BUILD_QUALIFIERS=1 adds the verifiers)'), flush=True)
# Generated Rust embeds bytes directly; no runtime tar dependency or build paths.
lines = ['pub const FILES: &[(&str, &[u8], &str)] = &[']
for p in sorted(bundle.rglob('*')):
    if p.is_file() and p.name != 'MANIFEST.sha256':
        lines.append(f'({json.dumps(str(p.relative_to(bundle)))}, include_bytes!({json.dumps(str(p), ensure_ascii=False)}), "{digest(p)}"),')
lines += ['];', f'pub const MANIFEST: &[u8] = include_bytes!({json.dumps(str(bundle/"MANIFEST.sha256"), ensure_ascii=False)});']
(OUT/'bundled_tools.rs').write_text('\n'.join(lines)+'\n')
