"""Offline diagnostic replay or a separately locked, explicitly authorized run."""
import argparse, json, site, sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from time import perf_counter
from contextlib import redirect_stdout

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'acceptance_v2_01'
FRESH=HERE/'fresh'
sys.path.insert(0,str(OLD))
from run_acceptance import AcceptanceSol, verify_freeze, totals, score
from prepare import DB, ROOT, Archive, load, save, sha, freeze_paths
import repaired

TARGETS=dict(factual=.9,complete=.9,citation=.95,language=1,refusal=1)

def lock():
    paths=set(freeze_paths()) | set(HERE.glob('*.py')) | set(HERE.glob('skills/v2/*/SKILL.md'))
    paths.update(FRESH/name for name in ('specs.txt','cases.json','answer_key.json'))
    return dict(model=repaired.v2.MODEL,targets={**TARGETS,'access_violation_cases':0},
                sha256={p.relative_to(ROOT).as_posix():sha(p) for p in sorted(paths)})

def verify():
    verify_freeze()
    if lock()!=load(FRESH/'freeze.json'):
        raise SystemExit('Frozen inputs changed.')

def report(rows):
    result=totals(rows)
    result['tool_calls']=sum(r['tool_calls'] for r in rows)
    result['groups']={}
    for field in ('lang','category'):
        for group in sorted({r[field] for r in rows}):
            subset=[r for r in rows if r[field]==group]
            result['groups'][group]=totals(subset)
    return result

def passed(metrics):
    return (metrics['cases_scored']==60 and not metrics['access_violation_cases']
            and all(metrics[k][1]==n and metrics[k][0]/n>=TARGETS[k]
                    for k,n in dict(factual=50,complete=50,citation=36,language=60,refusal=10).items()))

def run(live):
    suite=FRESH if live else OLD
    if live:
        verify()
        site.addsitedir(str(HERE.parent/'.venv-sdk/Lib/site-packages'))
        repaired.v2._check_environment()
        # Dedicated process only. The transport reads these files on each decision.
        repaired.v2.SKILLS=HERE/'skills/v2'
    else:
        verify_freeze()
    cases=load(suite/'cases.json')
    public={c['question'] for c in cases if c['category'] in ('document','multi')}
    archive=Archive(DB)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder=HERE/'runs'/f"{'acceptance' if live else 'diagnostic'}_{stamp}_{uuid4().hex[:8]}"
    folder.mkdir(parents=True)
    print(folder,flush=True)
    save(folder/'freeze.json',load(suite/'freeze.json') if live else
         dict(old=sha(OLD/'freeze.json'),candidate=sha(HERE/'repaired.py'),runner=sha(Path(__file__))))
    rows=[]
    stop=None
    # The key is never passed to the candidate or transport.
    labels={k['id']:k for k in load(suite/'answer_key.json')}
    with (folder/'results.jsonl').open('x',encoding='utf8') as out:
        for pair in zip(cases[:30],cases[30:],strict=True):
            for c in pair:
                session=AcceptanceSol(public)
                session.eligible=live and c['category'] in ('document','multi')
                start=perf_counter()
                try:
                    with redirect_stdout(sys.stderr):
                        x=repaired.run_case(c['question'],repaired.TrustedLabSession(c['employee']),
                                            session if session.eligible else None)
                    elapsed=perf_counter()-start
                    scores=score(archive,c,labels[c['id']],x)
                    row=dict(id=c['id'],lang=c['lang'],category=c['category'],route=x['route'],
                             status=x['status'],seconds=elapsed,usage=session.calls,sol_fallback=session.reached,
                             sdk_preflight_seconds=session.preflight_seconds,tool_calls=len(x['trace']),
                             answer=None if scores['access_violations'] else x['answer'],scores=scores)
                    out.write(json.dumps(row,ensure_ascii=False)+'\n')
                    out.flush()
                    rows.append(row)
                    print(c['id'],x['route'],len(session.calls),flush=True)
                    if scores['access_violations'] or session.stop:
                        stop=session.stop or 'Access violation'
                        break
                except Exception as exc:
                    stop=dict(case=c['id'],error=type(exc).__name__,usage=session.calls)
                    break
            if stop:break
    metrics=report(rows)
    summary=dict(metrics=metrics,stop=stop,accepted=(passed(metrics) and not stop) if live else None)
    if not live:
        from diagnose import RUN
        prior=[json.loads(line) for line in (RUN/'results.jsonl').read_text(encoding='utf8').splitlines()]
        summary['saved']={engine:report([r for r in prior if r['engine']==engine]) for engine in ('legacy','hybrid')}
    save(folder/'summary.json',summary)
    print({k:v for k,v in metrics.items() if k!='groups'},stop)
    return int(bool(stop) or len(rows)!=60)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--diagnostic',action='store_true')
    mode.add_argument('--verify-only',action='store_true')
    mode.add_argument('--live',action='store_true')
    parser.add_argument('--included-only-confirmed',action='store_true')
    args=parser.parse_args()
    if args.verify_only:
        verify()
        print('Hashes verified. No inference.')
    elif args.live and not args.included_only_confirmed:
        parser.error('Confirm included usage only, with credit purchases and paid overages disabled.')
    else:
        sys.exit(run(args.live))
