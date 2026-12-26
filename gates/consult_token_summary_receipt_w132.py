#!/usr/bin/env python3
"""Build the W132 token consult summary/count/scoped receipt from final bench report."""
import hashlib,json,os,shutil,subprocess,sys,time
from pathlib import Path
ROOT=Path('/home/erikg/sxgc'); BENCH=Path('/mnt/nvme2n1/erikg/w132-consult-summary-bench')
REC=ROOT/'gates/receipts/architecture-b/token-space-index/consult-token-summary-w132'
XSA=ROOT/'xsa/target/release/xsa'; OLD=Path('/mnt/nvme2n1/erikg/xstk2-100gb-gate/bin/xsa-w130-53a17c35')
DIR=Path('/mnt/nvme2n1/erikg/w131-consult-test')
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(cmd,**kw):
    r=subprocess.run(cmd,capture_output=True,text=True,**kw)
    if r.returncode!=0:
        print('FAIL',cmd,r.returncode,r.stderr[:2000]); sys.exit(1)
    return r
def main():
    if REC.exists(): shutil.rmtree(REC)
    (REC/'logs').mkdir(parents=True)
    report=json.loads((BENCH/'bench_report.json').read_text())
    # tests
    t1=run(['python3',str(ROOT/'xsa/tests/consult_token_summary.py'),str(XSA)])
    (REC/'logs/consult_token_summary_test.log').write_text(t1.stdout+t1.stderr)
    t2=run(['python3',str(ROOT/'xsa/tests/consult_token.py'),str(XSA)])
    (REC/'logs/consult_token_test.log').write_text(t2.stdout+t2.stderr)
    # byte v3/v4 identity vs original W130 binary
    IDX='/mnt/nvme2n1/erikg/w131-int-work/byte100m/out/index.sxi2'; RAW='/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw'
    lines=[]
    for v in ('v3','v4'):
        extra=['--rows-v4'] if v=='v4' else []
        a=DIR/f'receipt_new_{v}.bin'; b=DIR/f'receipt_old_{v}.bin'
        for x in (a,Path(str(a)+'.journal'),b,Path(str(b)+'.journal')):
            if x.exists(): x.unlink()
        run([str(XSA),'consult','--container',IDX,'--corpus',RAW,'--windows',str(DIR/'bcmp.jsonl'),'--output',str(a),'--left','8','-j','1',*extra])
        run([str(OLD),'consult','--container',IDX,'--corpus',RAW,'--windows',str(DIR/'bcmp.jsonl'),'--output',str(b),'--left','8','-j','1',*extra])
        sa,sb=sha(a),sha(b); lines.append(f'{v} new={sa} old_w130={sb} identical={sa==sb}')
        assert sa==sb
    (REC/'logs/byte_v3_v4_pins.log').write_text('\n'.join(lines)+'\n')
    shutil.copy2(BENCH/'bench_report.json',REC/'bench_report.json')
    shutil.copy2(ROOT/'docs/consult-token-interface.md',REC/'interface_contract.md')
    # compact README summary
    scales=report['scales']; batch=report['batch']; canon=report['canonical_parity']
    def mb(x): return round(x/1048576,2)
    readme=[]
    readme.append('# W132 — `xsa consult` token exact summary/top-k/ladder/count/scoped ops (v6/XTQC1)')
    readme.append('')
    readme.append(f"- **Pinned binary:** `/home/erikg/sxgc/xsa/target/release/xsa` SHA-256 `{sha(XSA)}`")
    readme.append(f"- **Main commit:** `{subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()}`")
    readme.append(f"- **Contract:** `CONSULT.md` SHA-256 `{sha(ROOT/'CONSULT.md')}`; compact `docs/consult-token-interface.md`.")
    readme.append('- **Scope:** development-only token consult interface for online LM adapter experiments; no production/serving/scale/G4/Pile/Tier2-100GB claim; read-only assets; no Tier1/Tier2/raw/map/index mutation.')
    readme.append('')
    readme.append('## Operations added (same `xsa consult` command; byte SXI2 v3/v4 untouched)')
    readme.append('- XTQC1 `0x05 SUMMARY_PTR`, `0x06 SUMMARY_QUERY`, `0x07 EXTEND_SUMMARY`, `0x08 LADDER_SUMMARY` (one request returns exact summaries for suffix depths 1..16/configurable), `0x09 COUNT_PTR` (exact next-symbol count O(wavelet ranks)), `0x0A SUMMARY_PTR_SCOPED` (exclude-source/doc-restrict/exclude-doc-source).')
    readme.append('- Batch v6 `--summary [--top-k K<=64]` exact fixed-size summary rows; v5 full-histogram default unchanged; no silent truncation. Explicit `--top-k` requires `--summary`; token v1 exclusions/caps same as v5.')
    readme.append('- Exact summary core: status, raw/content/sep support, distinct, entropy Q32.32 over full histogram, top1/top2, singleton, Simpson Q32.32, exact sum_count_sq lo/hi, boundary_fraction Q32.32, optional top-k (-count,symbol asc, includes SEP, never TERM).')
    readme.append('- Refusals: top_k>64 `CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`; bad flags `CONSULT_TOKEN_SCOPE_FLAGS_REFUSED`; doc scope required/cap `CONSULT_TOKEN_DOC_SCOPE_REQUIRED`/`CONSULT_TOKEN_DOC_SCOPE_REFUSED`; ladder depths `CONSULT_TOKEN_LADDER_DEPTHS_REFUSED`; count TERM/out-of-vocab `CONSULT_TOKEN_COUNT_SYMBOL_REFUSED`; `--top-k` without `--summary` `CONSULT_TOKEN_SUMMARY_FLAG_REQUIRED`.')
    readme.append('')
    readme.append('## Parity')
    bad=0
    for tag,v in canon.items():
        bad+=v['parity_bad']; readme.append(f"- Canonical 122 patterns {tag}: v5 vs v6 topk8 parity bad={v['parity_bad']}; v5 wall {v['v5']['wall_s']}s out {v['v5']['out_bytes']}B; v6 wall {v['v6']['wall_s']}s out {v['v6']['out_bytes']}B.")
    for name,s in scales.items():
        bad+=s['parity_bad']; readme.append(f"- Online {name}: {s['full_queries']} full vs summary + {s['ladders']} ladder ({s['ladder_entries']} entries) + {s['counts']} COUNT; parity bad={s['parity_bad']}.")
    for name,b in batch.items():
        bad+=b['parity_bad']; readme.append(f"- Batch real windows {name}: {b['windows']} windows v5 vs v6 parity bad={b['parity_bad']}.")
    assert bad==0
    readme.append('')
    readme.append('## Measured cost (read-only, host load recorded in bench_report.json)')
    readme.append('| scale | open s | online full 128q wall s | online summary 128q wall s | ladder 8 req wall s | count 120 wall s | full reply B | summary reply B | batch v5 wall s / out B | batch v6 wall s / out B | peak RSS online KB |')
    readme.append('|---|---:|---:|---:|---:|---:|---:|---:|---|---|---:|')
    for name in ('100MB','1GB','10GB','100GB'):
        s=scales[name]; b=batch[name]
        readme.append(f"| {name} | {s['open_s']} | {s['full_total_wall_s']} | {s['summary_total_wall_s']} | {s['ladder_total_wall_s']} | {s['count_total_wall_s']} | {s['full_total_reply_bytes']} | {s['summary_total_reply_bytes']} | {b['v5']['wall_s']} / {b['v5']['out_bytes']} | {b['v6']['wall_s']} / {b['v6']['out_bytes']} | {s['hwm_end_kb']} |")
    readme.append('')
    readme.append('## Bottleneck finding')
    def fmt(x): return f'{x:,.0f}'
    d1=[scales[n]['per_depth']['1'] for n in ('100MB','1GB','10GB','100GB')]
    nb=' / '.join(fmt(x['nsym_mean']) for x in d1); rb=' / '.join(fmt(x['full_reply_mean']) for x in d1)
    opens=' / '.join(f"{scales[n]['open_s']}s" for n in ('100MB','1GB','10GB','100GB'))
    readme.append(f'- Shallow wide histograms dominate query cost: depth-1 mean branches `{nb}` and full reply mean `{rb} B` across 100MB/1GB/10GB/100GB; depths >=3 are near-empty on these real suffix contexts.')
    s100=scales['100GB']
    readme.append(f"- Persistent online session: **index open/validation dominates total session wall** at 10GB/100GB (opens `{opens}` here vs 100GB all {s100['full_queries']} full queries {s100['full_total_wall_s']}s, summaries {s100['summary_total_wall_s']}s, ladders {s100['ladder_requests']} req {s100['ladder_total_wall_s']}s, {s100['counts']} COUNT calls {s100['count_total_wall_s']}s). Summary/ladder mainly removes 12B/branch serialization and Python branch parsing (reply bytes drop ~200x; batch output bytes drop ~40-200x), while exact summary still traverses every present branch server-side (entropy/Simpson/distinct need all counts).")
    readme.append('- Appending a new token via `EXTEND_SUMMARY`/`EXTEND` is O(1) FM ranks and cheap; `COUNT_PTR` is ~O(wavelet levels) and exact for observed-token surprise; `SUMMARY_PTR_SCOPED` supports online exclude-source/doc-restrict/exclude-doc-source with exact enumeration caps.')
    readme.append('')
    readme.append('## Honest limits / non-claims')
    readme.append('- `--summary` selects v6 and is explicit; v5 full default unchanged; token batch v1 remains JSONL-only, no `--resume`, sequential per window (`-j` recorded), no byte-span mapping/read/excerpt API (Emender handles token-map excerpts).')
    readme.append('- Online scoped summary requires explicit doc_id/own_symbol; doc-scope caps default 1024/8192; above cap refused by name. Online session query timings include high shared-host load (see loadavg in bench_report.json); one run per scale, not a serving claim.')
    readme.append('- No Tier1/Tier2/raw/map/index asset mutation; no production/serving/scale/G4/Pile/Tier2-100GB claim.')
    (REC/'README.md').write_text('\n'.join(readme)+'\n')
    ident={'schema':'sxgc-consult-token-summary-w132-identity-v1','lane':'W132-CONSULT-TOKEN-SUMMARY',
           'binary':str(XSA),'binary_sha256':sha(XSA),'git_head':subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
           'consult_md_sha256':sha(ROOT/'CONSULT.md'),'interface_doc_sha256':sha(ROOT/'docs/consult-token-interface.md'),
           'bench_report_sha256':sha(BENCH/'bench_report.json'),'parity_bad_total':bad,
           'tests':{'consult_token_summary_py':'pass','consult_token_py':'pass','byte_v3_v4_identical_vs_w130':True,'parity_bad_total':0},
           'notes':['Same xsa consult command; XSTK2 self-dispatch; byte SXI2 v3/v4 unchanged','XTQC1 0x05-0x0A + batch v6 summary; full v5 unchanged','Development-only; no serving/scale/G4/Pile/Tier2-100GB claim; assets read-only']}
    (REC/'identity.json').write_text(json.dumps(ident,indent=1,sort_keys=True)+'\n')
    files=[p for p in sorted(REC.rglob('*')) if p.is_file() and p.name!='MANIFEST.sha256']
    (REC/'MANIFEST.sha256').write_text('\n'.join(f'{sha(p)}  {p.relative_to(REC)}' for p in files)+'\n')
    print('receipt',REC,'files',len(files),'binary',ident['binary_sha256'],'bad',bad)
if __name__=='__main__': main()
