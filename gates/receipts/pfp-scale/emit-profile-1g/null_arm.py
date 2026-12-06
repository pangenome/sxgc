# Measurement control, not a product: send the identical, fully expanded producer
# bytes to /dev/null. Equivalent argv to the ordinary single-chain producer.
import argparse,os,sys
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('-m',required=True,choices=['48G']);p.add_argument('-j',type=int,required=True);p.add_argument('work',type=Path);p.add_argument('raw',type=Path);a=p.parse_args();w=a.work; arm=w/'null';(arm/'columns').mkdir(parents=True)
cols,=list((w/'48G'/'scratch').glob('.xsa-pfp-*/columns'))
for name in ('phrases.ref','parse.u64','inverse','histogram'): os.link(cols/name,arm/'columns'/name)
n=a.raw.stat().st_size;cap=max(65536,2*n)-max(16384,n//8)-2048-(n+8)//8;cmd=[w/'tools'/'pfp_rows',a.raw,arm/'columns',a.j,48<<30,cap,'--checkpoint',arm/'checkpoint','--witness-budget-file',arm/'witness'];os.environ.update(EP_SAMPLES=str(arm/'pc'),EP_POSTS=str(arm/'ef'),XSA_PFP_KEEP_COLUMNS='1');print('NULL_ARM',list(map(str,cmd)),file=sys.stderr,flush=True);os.execv(cmd[0],list(map(str,cmd)))
