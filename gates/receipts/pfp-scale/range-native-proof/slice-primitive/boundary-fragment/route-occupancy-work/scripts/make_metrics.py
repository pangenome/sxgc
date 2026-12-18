import json,re,sys,os
def parse_stage(p):
    txt=open(p,errors='replace').read()
    def fields(prefix):
        ls=[s for s in txt.splitlines() if s.startswith(prefix+' ')]
        if not ls: return {}
        return dict(t.split('=',1) for t in ls[-1].split()[1:])
    cons=fields('PFP_ROUTE_CONSTRUCTION phase=final')
    dirf=fields('PFP_ROUTE_DIRECTORY phase=final')
    floors=[s for s in txt.splitlines() if s.startswith('PFP_ROWS_FLOOR phase=route ')]
    peak=0
    for s in floors:
        d=dict(t.split('=',1) for t in s.split()[1:]); peak=max(peak,int(d['anonymous_bytes']))
    return cons,dirf,peak
def row(root,arm,grant,label):
    base=os.path.join(root,arm)
    res=json.load(open(os.path.join(root,'result.json')))
    # find record matching arm label? result.json list
    rec=next(x for x in res if x['label']==label)
    rb=rec['route_build']; rp=rec['route_phases']; p=rec['sampled_peak']
    cons,dirf,peak=parse_stage(os.path.join(base,'work/range-fragment/logs/stages.stderr'))
    rcpu=float(rb['cpu_s']); rwall=float(rb['wall_s'])
    return dict(arm=label,grant=grant,
      wall_s=round(rec['wall_s'],2), route_wall_s=round(rwall,2), route_cpu_s=round(rcpu,2),
      avg_cores_route=round(rcpu/rwall,2),
      avg_cores_total=round((float(rec['user_s'])+float(rec['sys_s']))/rec['wall_s'],2),
      root_census_s=round(float(rp['root_census_s']),3), root_plan_s=round(float(rp['root_plan_s']),3),
      root_encode_s=round(float(rp['root_encode_s']),3), refine_s=round(float(rp['refine_s']),3),
      decode_s=round(float(rp['refine_decode_s']),3), encode_s=round(float(rp['refine_encode_s']),3),
      refine_splits=rp['refine_splits'], refine_parents=rp['refine_parents'],
      posting_peak=int(rec['radix']['posting_peak']), posting_extent=int(rec['radix']['posting_extent']),
      page_loads=int(cons.get('page_loads',0)), evictions=int(cons.get('evictions',0)),
      dir_page_loads=int(dirf.get('page_loads',0)), dir_evictions=int(dirf.get('evictions',0)),
      work_credit_bytes=int(cons.get('work_credit_bytes',0)), bounded_floor_bytes=int(cons.get('bounded_floor_bytes',0)),
      peak_route_floor_bytes=peak, maxrss_kib=rec['maxrss_kib_time'],
      pss_anon_kib=p.get('Pss_Anon',0), pss_file_kib=p.get('Pss_File',0),
      plan_s=round(float(rec['plan_phases'].get('plan_s',0)),2),
      credit_peak=int(dict(t.split('=',1) for t in [s for s in open(os.path.join(base,'work/range-fragment/logs/stages.stderr'),errors='replace').read().splitlines() if s.startswith('PFP_ROUTE_PARALLEL ')][-1].split()[1:])['credit_peak']),
      load_start=rec['load_start'], load_end=rec['load_end'])
rows=[]
for root,prefix in [('/mnt/nvme1n1/erikg/w27/base2','base2'),('/mnt/nvme1n1/erikg/w27/final10g2','final10g2')]:
    for g in ('g1G','g4G'):
        rows.append(row(root,f'{prefix}-{g}','1073741824' if g=='g1G' else '4294967296',f'{prefix}-{g}'))
cols=list(rows[0].keys())
print('\t'.join(cols))
for r in rows: print('\t'.join(str(r[c]) for c in cols))
