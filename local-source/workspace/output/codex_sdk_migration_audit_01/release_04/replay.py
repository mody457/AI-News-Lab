"""Only offline. Keep both historical scoring protocols and data unchanged."""
import sys,json
from pathlib import Path
from datetime import datetime,timezone
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'repair_03'))
from evaluate import verify,report,score,FRESH,OLD,Archive,DB,load,save,sha
import candidate04 as agent

def replay():
    verify()
    archive=Archive(DB)
    folder=HERE/'runs'/datetime.now(timezone.utc).strftime('offline_%Y%m%dT%H%M%S%fZ')
    folder.mkdir(parents=True)
    original=FRESH.parent/'runs/acceptance_20261228T200133Z_63aeb467'
    if load(original/'freeze.json')!=load(FRESH/'freeze.json'):
        raise RuntimeError('Run hash mismatch')
    historical=[json.loads(s) for s in (original/'results.jsonl').read_text(encoding='utf8').splitlines()]
    summary={'saved':report(historical),'hashes':{p.name:sha(p) for p in HERE.glob('*.py')}}
    print(folder)
    for name,suite in [('latest',FRESH),('prior',OLD)]:
        rows=[]
        with (folder/(name+'.jsonl')).open('x',encoding='utf8') as out:
            for c,k in zip(load(suite/'cases.json'),load(suite/'answer_key.json'),strict=True):
                assert c['id']==k['id']
                x=agent.run_case(c['question'],agent.TrustedLabSession(c['employee']),decide=None)
                s=score(archive,c,k,x)
                row=dict(id=c['id'],category=c['category'],lang=c['lang'],usage=[],seconds=x['seconds'],
                         route=x['route'],scores=s,sol_fallback=False,tool_calls=len(x['trace']),
                         answer=None if s['access_violations'] else x['answer'])
                out.write(json.dumps(row,ensure_ascii=False)+'\n')
                rows.append(row)
                if s['access_violations']:raise RuntimeError('Access failure')
                if False in s.values():print(c['id'],x['route'],x['answer'],x.get('fields'),s,flush=True)
        metrics=summary[name]=report(rows)
        print(name,metrics['by_language'],metrics['latency_seconds'],metrics['tool_calls'])
    save(folder/'summary.json',summary)

if __name__=='__main__':
    import torch
    torch.set_num_threads(3)
    replay()
