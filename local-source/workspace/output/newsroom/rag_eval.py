"""Offline development retrieval matrix. No acceptance queries or judge."""
import sys,json,statistics,asyncio,subprocess,hashlib,time,secrets
from pathlib import Path

def metrics(folder):
    import frameworks
    with asyncio.Runner() as runner:
        runner.get_loop()
        frameworks.protect()
        assert frameworks.version('ragas','0.4.4')
        data=json.loads((folder/'retrieval.json').read_text(encoding='utf8'))
        report={}
        for name,rows in data['methods'].items():
            scores=runner.run(frameworks.contexts(rows))['scores']
            report[name]={}
            for lang in ('all','ar','en'):
                subset=[(r,s) for r,s in zip(rows,scores,strict=True) if lang=='all' or r['lang']==lang]
                def mean(fn):return round(statistics.mean(fn(r,s) for r,s in subset),5)
                def rec(r,k):return len(set(r['ranked'][:k])&set(r['reference']))/len(r['reference'])
                report[name][lang]=dict(n=len(subset),precision=round(statistics.mean(s[0] for r,s in subset if r['actual']),5),empty=sum(not r['actual'] for r,s in subset),recall=mean(lambda r,s:s[1]),
                    r1=mean(lambda r,s:rec(r,1)),r5=mean(lambda r,s:rec(r,5)),
                    mrr5=mean(lambda r,s:next((1/i for i,k in enumerate(r['ranked'][:5],1) if k in r['reference']),0)),
                    mean_ms=mean(lambda r,s:r['ms']) if all(r['ms'] is not None for r,s in subset) else None,misses=[r['id'] for r,s in subset if s[1]<1])
            print(name,report[name]['all'],flush=True)
        (folder/'metrics.json').write_text(json.dumps(report,indent=2,allow_nan=False))

def cases(tools):
    from archive import HERE
    import news_pipeline
    raw,counts,errors=news_pipeline.extract()
    if errors or len(raw)!=100:raise ValueError('Unexpected source corpus')
    docs={r['source']['record_id']:news_pipeline.normalize(r) for r in raw}
    result=[]
    for i,line in enumerate((HERE/'retrieval_dev.tsv').read_text(encoding='utf8').splitlines(),1):
        lang,refs,q=line.split('\t')
        ids=[]
        for ref in refs.split(','):
            uid=tools.conn.execute('SELECT news_id FROM news_sources WHERE record_id=?',(ref,)).fetchone()[0]
            row=tools.get_article(uid)
            if not row or row['status']!='Published' or any(row[k]!=docs[ref][k] for k in ('title','content','date')):
                raise ValueError('Source mismatch '+ref)
            ids.append(uid)
        result.append(dict(id=i,lang=lang,reference=ids,query=q))
    return result,dict(counts=counts,errors=len(errors))

def audit():
    from archive import BASE,HERE,verify
    from contextlib import closing
    import news_tools as nt,retrieval as rag
    verify()
    if nt.DB!=BASE:raise RuntimeError('Original snapshot required')
    d=HERE/'runs'/('retrieval_'+secrets.token_hex(7))
    d.mkdir()
    print(d,flush=True)
    with closing(nt.NewsTools(24)) as tools:
        qs,meta=cases(tools)
        docs=rag.corpus(tools)
        visible={r['news_id'] for r in docs}
        for employee in (24,42,999999):
            with closing(nt.NewsTools(employee)) as other:
                permitted={r['news_id'] for r in rag.corpus(other)}
                assert permitted==(visible if employee!=999999 else set())
        meta.update(published=len(docs),queries=len(qs),code={f:hashlib.sha256((HERE/f).read_bytes()).hexdigest()
            for f in ('retrieval.py','retrieval_dev.tsv','rag_eval.py')})
        start=time.perf_counter()
        model=rag.model()
        meta.update(load_seconds=time.perf_counter()-start,max_tokens=max(len(model.tokenizer.encode(
            next(rag.passages(r,False)),truncation=False)) for r in docs),limit=model.max_seq_length)
        methods={}
        for chunk in (False,True):
            idx=rag.Index(docs,chunk)
            start=time.perf_counter()
            idx.build(docs)
            meta['chunks' if chunk else 'whole']=dict(build_ms=(time.perf_counter()-start)*1000,
                vectors=len(idx.vec)+len(idx.title_vec),bytes=idx.vec.nbytes+idx.title_vec.nbytes)
            for name in (['chunks'] if chunk else ['keyword','body','title','hybrid','filtered','split','adaptive','balanced','centered','diverse','coverage','guarded','focused']):
                results=[]
                for c in qs:
                    start=time.perf_counter()
                    fresh=rag.corpus(tools)
                    assert [r['news_id'] for r in fresh]==idx.keys
                    order,keep=idx.rank(c['query'],name)
                    actual=[tools.get_article(idx.keys[i])['news_id'] for i in keep]
                    elapsed=(time.perf_counter()-start)*1000
                    assert set(actual)<=visible
                    results.append(dict(c,actual=actual,ranked=[idx.keys[i] for i in order],ms=round(elapsed,3)))
                methods[name]=results
        print(meta,flush=True)
        (d/'retrieval.json').write_text(json.dumps(dict(meta=meta,methods=methods),ensure_ascii=False),encoding='utf8')
    subprocess.run([str(HERE/'.qa/Scripts/python.exe'),'-B','-X','utf8',__file__,str(d)],check=True)

if __name__=='__main__':
    if len(sys.argv)>1:metrics(Path(sys.argv[1]))
    else:audit()
