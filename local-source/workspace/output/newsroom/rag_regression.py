"""Offline replay of exposed regression traces and integration parity on development queries."""
from contextlib import closing
import hashlib,json,time,secrets,subprocess
import app,retrieval as rag,rag_eval
from archive import BASE,HERE
from quality import save

def replay():
    if app.news_tools.DB!=BASE:raise ValueError('Original snapshot required')
    old=HERE/'runs/suite_20261230T142904Z_dd2e6961/regression.json'
    dev=HERE/'runs/retrieval_7c49bd3b90ff8e/retrieval.json'
    folder=HERE/'runs'/('rag_regression_'+secrets.token_hex(6))
    folder.mkdir()
    print(folder,flush=True)
    methods={k:[] for k in ('before','baseline_replay','after','old_semantic','new_search','development')}
    meta={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
          (old,dev,HERE/'retrieval.py',HERE/'app.py',HERE/'sol_agents.py',HERE/'rag_regression.py',HERE/'rag_eval.py')}
    with closing(app.NewsTools(24)) as t:
        visible={r['news_id'] for r in rag.corpus(t)}
        def search(q,base):
            start=time.perf_counter()
            pool,selected=rag.search(t,q)
            ranked=[x['news_id'] for x in pool]
            actual=[x['news_id'] for x in selected]
            assert set(actual)<=set(ranked)<=visible
            return dict(base,actual=actual,ranked=ranked,ms=1000*(time.perf_counter()-start))
        start=time.perf_counter()
        rag.model()
        meta['model_seconds']=time.perf_counter()-start
        dev_cases=rag_eval.cases(t)[0]
        meta['cold_search_ms']=search(dev_cases[0]['query'],{})['ms']
        for c,prior in zip(dev_cases,json.loads(dev.read_text(encoding='utf8'))['methods'][rag.SELECTED],strict=True):
            new=search(c['query'],c)
            assert all(new[k]==prior[k] for k in new if k!='ms')
            methods['development'].append(new)
        for r in json.loads(old.read_text(encoding='utf8')):
            if 'reference' not in r:continue
            q=r['question']
            base=dict(id=r['id'],lang=r['language'],reference=r['reference'])
            assert set(r['reference'])<=visible
            methods['before'].append(dict(base,actual=r['actual'],ranked=r['actual'],ms=1000*r['seconds']))
            methods['old_semantic'].append(dict(base,actual=r['semantic'][:5],ranked=r['semantic'],ms=None))
            # Time the unmodified baseline with the same already loaded CPU model.
            start=time.perf_counter()
            original=app.backend.run_case(q,app.backend.TrustedLabSession(t.employee_id),semantic=True)
            elapsed=1000*(time.perf_counter()-start)
            previous=list(dict.fromkeys(x['news_id'] for step in original['trace'] for x in step['result'].get('results',[])))
            assert previous==r['actual'] and original['answer']==r['answer']
            methods['baseline_replay'].append(dict(base,actual=previous,ranked=previous,ms=elapsed))
            start=time.perf_counter()
            res=app.ResearchAgent().answer(t,q,True)
            elapsed=1000*(time.perf_counter()-start)
            checked=app.EvidenceAgent().check(t,res)
            actual=list(dict.fromkeys(x['news_id'] for step in res['trace'] for x in step['result'].get('results',[])))
            assert all(t.get_article(uid) for uid in actual)
            methods['after'].append(dict(base,actual=actual,ranked=actual,ms=elapsed,route=res['route'],
                   supported=checked['supported'],same_answer=checked['answer']==r['answer']))
            methods['new_search'].append(search(q,base))
    print('changed or unsupported',[(r['id'],r['route']) for r in methods['after'] if not (r['supported'] and r['same_answer'])])
    for old_name,new_name in (('before','after'),('old_semantic','new_search')):
        for a,b in zip(methods[old_name],methods[new_name],strict=True):
            if not (set(a['reference'])&set(a['actual']))<=set(b['actual']):
                raise AssertionError('Regression: lost reference for '+str(a['id']))
    save(folder/'retrieval.json',dict(meta=meta,methods=methods))
    subprocess.run([str(HERE/'.qa/Scripts/python.exe'),'-B','-X','utf8','rag_eval.py',str(folder)],check=True)

if __name__=='__main__':replay()
