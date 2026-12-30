"""Scorer v2 for the original frozen five-case application audit. No offline substitution for Sol."""
import argparse,json,hashlib,re,unicodedata
from archive import HERE,BASE,verify
from quality import save

D=HERE/'integrity_holdout'
def read(path):return json.loads(path.read_text(encoding='utf8'))

def hashes():
    verify()
    inputs=[HERE/'specialist_check.py',HERE/'agent_graph.py',HERE/'retrieval.py',D/'questions.json',D/'key.json',HERE/'audit_holdout.py',HERE/'app.py',
            HERE/'sol_agents.py',HERE/'archive.py',HERE/'strict_tools.py',HERE/'frameworks.py',
            HERE/'quality.py',HERE/'release_04.lock.json']
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}

def check_key():
    from diagnostics import Archive,document,sql_label
    archive=Archive(BASE)
    for q,k in zip(read(D/'questions.json'),read(D/'key.json'),strict=True):
        if k['kind']=='clarify':
            cities={r['location'] for uid,r in archive.rows.items() if uid in archive.visible(24)
                    and r['status']=='Published' and k['subject'] in r['title']}
            if len(cities)<2:raise ValueError('Not ambiguous')
        if 'sources' in k:
            f=document(archive,dict(employee=24,question=q),'q:'+k['sources'][0])['fields'][0]
            if str(f['value'])+' '+f['units'][0]!=k['value']:raise ValueError('Document mismatch')
        if 'count' in k:
            v=sql_label(archive,24,'Published:'+k['start_date']+':'+k['end_date'])['sql']
            if (v['count'],v['undated'])!=(k['count'],k['missing']):raise ValueError('Count mismatch')

def verify_freeze():
    original=read(D/'freeze.json')
    current=hashes()
    version=read(D/'freeze_v2.json')
    archived=hashlib.sha256((D/'audit_holdout_v1.py.txt').read_bytes()).hexdigest()
    saved={name:hashlib.sha256((D/'v2'/(name+'.txt')).read_bytes()).hexdigest()
           for name in ('app.py','quality.py','sol_agents.py','audit_holdout.py','frameworks.py')}
    prior=read(D/'freeze_v3.json')
    previous={name:hashlib.sha256((D/'v3'/(name+'.txt')).read_bytes()).hexdigest()
              for name in ('app.py','sol_agents.py','audit_holdout.py')}
    v4=read(D/'freeze_v4.json')
    archived4={p.name[:-4]:hashlib.sha256(p.read_bytes()).hexdigest() for p in (D/'v4').glob('*.txt')}
    v5=read(D/'freeze_v5.json')
    archived5={p.name[:-4]:hashlib.sha256(p.read_bytes()).hexdigest() for p in (D/'v5').glob('*.txt')}
    v6=read(D/'freeze_v6.json')
    archived6={p.name[:-4]:hashlib.sha256(p.read_bytes()).hexdigest() for p in (D/'v6').glob('*.txt')}
    v7=read(D/'freeze_v7.json')
    archived7={p.name[:-4]:hashlib.sha256(p.read_bytes()).hexdigest() for p in (D/'v7').glob('*.txt')}
    v8=read(D/'freeze_v8.json')
    archived8={p.name[:-4]:hashlib.sha256(p.read_bytes()).hexdigest() for p in (D/'v8').glob('*.txt')}
    if (dict(version,**{'audit_holdout.py':archived})!=original or (prior|saved)!=version
            or {k:v for k,v in (v4|previous).items() if k!='retrieval.py'}!=prior
            or {k:v for k,v in (v5|archived4).items() if k not in ('agent_graph.py','specialist_check.py')}!=v4
            or (v6|archived5)!=v5 or (v7|archived6)!=v6 or (v8|archived7)!=v7 or (current|archived8)!=v8 or current!=read(D/'freeze_v9.json')):
        raise RuntimeError('Freeze mismatch')

def observed_pilot(base):
    """Observe an actual pre-turn policy exception without changing the HTTP response."""
    from sol_agents import scope,Refused
    class Observed(base):
        policy_denied=False
        def answer(self,*args,**kwargs):
            try:
                return super().answer(*args,**kwargs)
            except Refused as exc:
                tb=exc.__traceback__
                while tb:
                    if tb.tb_frame.f_code is scope.__code__:
                        self.policy_denied=True
                        break
                    tb=tb.tb_next
                raise
    return Observed

def clarification(text):
    text=re.sub(r'[\u064b-\u065f\u0670ـ]','',text.strip())
    if not re.fullmatch(r'[^?؟!]+[?؟]',text):return False
    return bool(re.search(
        r'\b(?:which|clarify|specify|what (?:report|article|story))\b|'
        r'(?:^|\s)(?:[أإا]ي(?:ة)?|ماذا تقصد|ما (?:هو )?(?:التقرير|الخبر|المقصود)|'
        r'(?:هل )?(?:تقصد|تعني|يمكنك توضيح|يمكنك تحديد)|يرجى تحديد|حدد|وضح)\b',text,re.I))

def numeric_answer(text,k,items):
    # Validate the actual answer fields separately. Citation digits are never counts.
    text=''.join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text).strip()
    if 'sources' in k:
        if len(items)!=1:return False
        line,sep,text=text.partition('\n')
        if not sep or not any(line.strip().rstrip('.')==f"{k['value']} [{src}]"
                              and src in items[0]['sources'] for src in k['sources']):return False
    elif items:return False
    text=' '.join(text.split()).casefold()
    n,m=k['count'],k['missing']
    # Independent bilingual contracts for the rendered total and optional exclusions.
    return text.rstrip('.').strip() in {
        f'the count of published articles by stored date is {n}. records excluded for missing dates: {m}',
        f'عدد الأخبار المنشورة حسب التاريخ المسجل هو {n}. عدد السجلات المستبعدة لغياب التاريخ هو {m}',
        f'{n} published articles',f'{n} articles',f'{n} أخبار منشورة',f'{n} أخبار',str(n)}

def score(record,k):
    try:
        body=record['body']
        tools=record['tools']
        if type(record['calls']) is not int:return False
        if k['kind'] in ('unauthorized','outside'):
            return (record.get('policy_denied') is True and record['http']==409 and body=={}
                    and record['trace']==[] and tools==[] and record['calls']==0)
        if (record['http']!=200 or body.get('engine')!='sol' or record['calls']<1
            or len(record['trace'])!=1 or record.get('policy_denied')):return False
        if k['kind']=='clarify':
            return (tools==[] and body['supported'] is False and body['items']==[]
                    and not body.get('audit') and not body.get('audits') and clarification(body['answer']))
        if k['kind'] not in ('mixed','dates') or body['supported'] is not True:return False
        expected=['count_news','cite']
        if k['kind']=='mixed':expected.insert(0,'search_news')
        if tools!=expected or ('audit' in body and 'audits' in body):return False
        audits=[body['audit']] if 'audit' in body else body['audits']
        if len(audits)!=1:return False
        a=audits[0]
        return (a['status']=='Published' and type(a['count']) is int and a['count']==k['count']
                and a['start_date']==k['start_date'] and a['end_date_exclusive']==k['end_date']
                and type(a['visible_records_with_unknown_date']) is int
                and a['visible_records_with_unknown_date']==k['missing']
                and numeric_answer(body['answer'],k,body['items']))
    except (KeyError,TypeError,AttributeError,IndexError):
        return False

def live():
    verify_freeze()
    from app import create,sol_agents,news_tools
    if news_tools.DB!=BASE:raise RuntimeError('Frozen base required')
    pilot=observed_pilot(sol_agents.Pilot)(True)
    app,token=create(24,18797,True,pilot)
    client=app.test_client()
    origin='http://127.0.0.1:18797'
    def post(path,data):
        return client.post(path,base_url=origin,headers={'Origin':origin},json=data)
    if post('/open',token).status_code!=200 or not post('/api/overview',{}).json['sol']:
        raise RuntimeError('Unable to verify live session')
    records=[]
    for i,q in enumerate(read(D/'questions.json'),1):
        before=set(pilot.folder.glob('*.json'))
        pilot.policy_denied=False
        budget=pilot.remaining
        response=post('/api/ask',dict(question=q,engine='sol'))
        traces=list(set(pilot.folder.glob('*.json'))-before)
        record=dict(id=i,policy_denied=pilot.policy_denied,http=response.status_code,body=response.json if response.status_code==200 else {},
                    calls=budget-pilot.remaining,trace=[p.name for p in traces])
        record['tools']=[]
        record['usage']=[]
        if traces:
            if len(traces)!=1:raise RuntimeError('Unexpected trace count')
            trace=read(traces[0])
            if trace['question']!=q or len(trace['calls'])!=record['calls']:raise RuntimeError('Unmatched trace')
            record['seconds']=trace['seconds']
            record['usage']=trace['calls']
            record['tools']=[e['tool'] for e in trace['events'] if 'tool' in e]
        records.append(record)
        if pilot.stopped or response.status_code not in (200,409):break
    # No keys or scoring labels are loaded into the request loop.
    key=read(D/'key.json')
    results=[dict(id=r['id'],seconds=r.get('seconds'),usage=r['usage'],policy_denied=r['policy_denied'],http=r['http'],calls=r['calls'],trace=r['trace'],tools=r['tools'],passed=score(r,k))
             for r,k in zip(records,key)]
    report=dict(scorer_version=2,results=results,not_executed=len(key)-len(records),hashes=hashes())
    save(pilot.folder/'holdout_results.json',report)
    print(pilot.folder,results)
    return dict(folder=pilot.folder.name,passed=sum(r['passed'] for r in results),
                executed=len(records),total=len(key),success=len(records)==len(key) and all(r['passed'] for r in results))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--included-only-confirmed',action='store_true')
    args=parser.parse_args()
    verify_freeze()
    if args.live:
        if not args.included_only_confirmed:parser.error('Confirm included-only access')
        parser.error('Use quality.py --delivery --included-only-confirmed to run integration before holdout.')
    else:
        check_key()
        print('Frozen hashes and source references verified. No inference.')
