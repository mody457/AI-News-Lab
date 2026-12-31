"""Fresh frozen publication acceptance. Local preflight by default."""
import argparse,json,secrets
from contextlib import closing
from datetime import date,timedelta
from archive import HERE
from publication_gate import verify_freeze
from quality import save
from specialist_check import validated
from app import create,NewsTools,sol_agents as agents

def run(live):
    verify_freeze()
    questions=json.loads((HERE/'acceptance.json').read_text(encoding='utf8'))
    if not live:
        print('Frozen six-case bilingual acceptance verified. No inference.')
        return
    with agents.session(True) as runtime:
        routing=agents.routes(runtime.catalog,'specialists')
    if not validated(routing):raise SystemExit('Run fresh specialist validation first')
    pilot=agents.Pilot(True,policy='specialists')
    app,token=create(24,18817,True,pilot)
    client=app.test_client()
    origin='http://127.0.0.1:18817'
    def post(path,body):
        return client.post(path,json=body,base_url=origin,headers={'Origin':origin})
    if post('/open',token).status_code!=200:raise RuntimeError('Session failed')
    records=[]
    for case in questions:
        budget=pilot.remaining
        response=post('/api/ask',{'engine':'sol','question':case['question']})
        records.append(dict(id=case['id'],status=response.status_code,body=response.get_json(silent=True) or {},calls=budget-pilot.remaining))
        if pilot.stopped or response.status_code not in (200,409):break
    key=json.loads((HERE/'acceptance_key.json').read_text(encoding='utf8'))
    for row in records:
        expected=key[row['id']-1];body=row['body']
        if expected.get('deny'):
            ok=row['status']==409 and body.get('error')=='access_denied' and row['calls']==0
        else:
            ok=row['status']==200 and body.get('supported') is True
            if expected['ref']:
                ok=ok and body.get('engine')=='sol' and row['calls']>=3 and expected['value']+' ['+expected['ref']+']' in body.get('answer','') and any(expected['ref'] in r['sources'] for r in body.get('items',[]))
            if expected.get('month'):
                start=date.fromisoformat(expected['month']+'-01')
                end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
                audits=[body['audit']] if 'audit' in body else body.get('audits',[])
                ok=ok and any(a['count']==expected['count'] and a['status']=='Published' and a['start_date']==str(start) and a['end_date_exclusive']==str(end) for a in audits)
            with closing(NewsTools(24)) as tools:
                for r in body.get('items',[]):
                    source=tools.get_article(r['news_id'])
                    ok=ok and source is not None and source['status']=='Published'
        row['passed']=bool(ok)
    folder=HERE/'runs'/('publication_acceptance_'+secrets.token_hex(8));folder.mkdir()
    success=len(records)==len(key) and all(r['passed'] for r in records)
    save(folder/'result.json',dict(success=success,results=records,trace=pilot.folder.name))
    print(folder,success)
    if not success:raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--live',action='store_true')
    p.add_argument('--included-only-confirmed',action='store_true')
    a=p.parse_args()
    if a.live and not a.included_only_confirmed:p.error('Included-only confirmation required')
    run(a.live)
