"""Read-only Linux host preflight. No secrets, target names or global configs read.
Use only for an explicitly assigned deployment inspection. Values are measurements,
not approval. Include ALL dedicated paths, including package staging and snapshots.
"""
import argparse,json,os,pathlib,shutil
M=1024*1024

def tree(path):
    if not path.exists():return 0
    if path.is_symlink():raise ValueError('symlink in accounting root')
    count=0;size=0
    for base,dirs,files in os.walk(path,followlinks=False):
        for name in dirs+files:
            count+=1
            if count>20000:raise ValueError('entry bound')
            p=pathlib.Path(base)/name
            if p.is_symlink():raise ValueError('symlink in accounting tree')
            size+=p.stat().st_size if p.is_file() else 0
    return size

def evaluate(used,free,available,peak,proxy,margin,stage):
    if min(used,free,available,peak,proxy,margin,stage)<0:raise ValueError('negative budget')
    # Preserve the full documented allocations, not just today's small DB.
    disk=max(used,128*M+512*M+32*M+64*M+512*M)+800*M+stage
    return {'incremental_disk_forecast_bytes':disk,'disk_pass':disk<=2048*M and free>=stage+256*M,
            'memory_envelope_pass':peak+proxy<=256*M,
            'headroom_pass':available>=peak+proxy+margin}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app-peak-mib',type=int,required=True);p.add_argument('--proxy-mib',type=int,required=True)
    p.add_argument('--margin-mib',type=int,required=True);p.add_argument('--staging-mib',type=int,default=0)
    p.add_argument('paths',nargs='+',type=pathlib.Path);a=p.parse_args()
    paths=[v.resolve(strict=True) for v in a.paths]
    if any(x==y or x in y.parents or y in x.parents for i,x in enumerate(paths) for y in paths[i+1:]):raise ValueError('overlapping accounting roots')
    mem=dict((v.split(':')[0],int(v.split()[1])*1024) for v in pathlib.Path('/proc/meminfo').read_text().splitlines())
    free=min(shutil.disk_usage(x).free for x in paths);used=sum(tree(x) for x in paths)
    result=evaluate(used,free,mem['MemAvailable'],a.app_peak_mib*M,a.proxy_mib*M,a.margin_mib*M,a.staging_mib*M)
    result.update({'used_bytes':used,'available_bytes':mem['MemAvailable'],'free_bytes':free,'margin_bytes':a.margin_mib*M})
    print(json.dumps(result,indent=2));raise SystemExit(0 if all(result[k] for k in ['disk_pass','memory_envelope_pass','headroom_pass']) else 1)
