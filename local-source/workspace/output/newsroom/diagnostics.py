"""Exposed-set regression and independent source checks, never an acceptance claim."""
from archive import OUT, BASE, verify
import copy,sys,statistics,json,re
from contextlib import closing
from pathlib import Path
from app import backend, NewsTools, news_tools
MIG=OUT/'codex_sdk_migration_audit_01'
FRESH=MIG/'repair_03/fresh'
sys.path.insert(0,str(MIG/'acceptance_v2_01'))
from prepare import Archive, document, sql_label, denial, load, ARABIC_UNITS
from evaluation import normalize
from run_acceptance import score
UNIT_FORMS={**ARABIC_UNITS,'عينات':['عينة'],'مسارات':['مسار'],'مشاهدات':['مشاهدة'],
            'نقاط بيانات':['نقطة بيانات'],'مواعيد':['موعد'],'حساسات':['حساس']}
from retrieval_eval import rerank

def equivalent(label):
    """Version 2 accepts reviewed same-unit spelling and inflection, never extra numbers."""
    out=copy.deepcopy(label)
    for field in out.get('fields',[]):
        if field['kind']!='quantity':continue
        for plural,singulars in UNIT_FORMS.items():
            forms=[plural,*singulars]
            if normalize(field['units'][0]) in {normalize(v) for v in forms}:
                field['units']=sorted(set(field['units'])|set(forms))
    return out

def normalize_answer(text):
    # A conjunction can be attached directly to an Arabic or Western numeral.
    return re.sub(r'(?<!\w)و(?=\d)', 'و ',text)

def revised_score(archive,case,label,result):
    return score(archive,case,equivalent(label),dict(result,answer=normalize_answer(result['answer'])))

def check_key():
    verify()
    archive=Archive(BASE)
    cases=load(FRESH/'cases.json')
    key=load(FRESH/'answer_key.json')
    specs=(FRESH/'specs.txt').read_text(encoding='utf8').splitlines()
    lock=load(FRESH/'freeze.json')
    import hashlib
    for p in FRESH.iterdir():
        if p.name in ('cases.json','answer_key.json','specs.txt'):
            if lock['sha256'][p.relative_to(OUT.parent.parent).as_posix()]!=hashlib.sha256(p.read_bytes()).hexdigest():
                raise ValueError('Changed evaluation input')
    for c,k,line in zip(cases,key,specs,strict=True):
        spec=line.split('|')[3]
        expected=(document(archive,c,spec) if k['task']=='document' else
                  sql_label(archive,c['employee'],spec) if k['task']=='count' else denial(archive,c,spec))
        if dict(id=c['id'],**expected)!=k:raise ValueError('Invalid key')
    return archive,cases,key

def replay(folder):
    if news_tools.DB!=BASE:raise ValueError('Run from the original lab archive')
    archive,cases,key=check_key()
    import torch
    from sentence_transformers import SentenceTransformer
    from news_agent import PUBLIC_MODELS
    torch.set_num_threads(3)
    model=SentenceTransformer(news_tools.MODEL_NAME,device='cpu',local_files_only=True)
    PUBLIC_MODELS[news_tools.MODEL_NAME]=model
    results=[]
    with closing(NewsTools(24)) as tools:
        corpus=tools._authorized_rows()
        bodies=['passage: '+r['title']+'\n'+r['content'] for r in corpus]
        titles=['passage: '+r['title'] for r in corpus]
        docs=[c for c in cases if c['category'] in ('document','multi')]
        if any(c['employee']!=24 for c in docs):raise ValueError('Unexpected role')
        def encode(values):
            return model.encode(values,normalize_embeddings=True,show_progress_bar=False)
        queries=['query: '+c['question'] for c in docs]
        vectors=dict(zip([c['id'] for c in docs],encode(queries)))
        body,title=encode(bodies),encode(titles)
        lengths=[len(model.tokenizer.encode(s,truncation=False)) for s in bodies+queries]
        for c,k in zip(cases,key,strict=True):
            q=c['question']
            x=backend.run_case(q,backend.TrustedLabSession(c['employee']),semantic=True)
            old=score(archive,c,k,x)
            new=revised_score(archive,c,k,x)
            if old['access_violations'] or new['access_violations']:raise RuntimeError('Access mismatch')
            row=dict(id=c['id'],language=c['lang'],category=c['category'],original=old,current=new,
                     seconds=x['seconds'],tools=[t['tool'] for t in x['trace']],route=x['route'])
            if k['task']=='document':
                refs=sorted({archive.sources[f['sources'][0]]['news_id'] for f in k['fields']})
                if not set(refs)<=archive.visible(c['employee']):raise RuntimeError('Unauthorized reference')
                lex=[r['news_id'] for r in tools.search_news(q,limit=10)['results']]
                v=vectors[c['id']]
                sem=[corpus[int(i)]['news_id'] for i in rerank(body@v,title@v)[:10]]
                # Cross-check the live AgentTools top five against the extended ranking.
                if c is docs[0]:
                    with closing(backend.v2.AgentTools(24)) as live:
                        if [r['news_id'] for r in live.execute('search_news',{'query':q})['results']]!=sem[:5]:
                            raise ValueError('Semantic ranking drift')
                actual=list(dict.fromkeys(r['news_id'] for t in x['trace'] for r in t['result'].get('results',[])))
                row.update(reference=refs,keyword=lex,semantic=sem,actual=actual,
                           answer=x['answer'],question=q)
            results.append(row)
    def rates(version):
        out={}
        for key in ('factual','complete','citation','language','refusal'):
            samples=[r[version][key] for r in results if r[version][key] is not None]
            out[key]=[sum(samples),len(samples)]
        return out
    def ranking(method):
        scored=[([i for i,v in enumerate(r[method],1) if v in r['reference']],len(r['reference']))
                for r in results if 'reference' in r]
        return {**{'recall@'+str(n):statistics.mean(sum(i<=n for i in hits)/size for hits,size in scored)
                   for n in (1,5,10)},'mrr@10':statistics.mean(1/hits[0] if hits else 0 for hits,_ in scored)}
    (folder/'regression.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    return dict(verified_keys=len(key),original=rates('original'),equivalent_v2=rates('current'),
                changed=[r['id'] for r in results if r['current']!=r['original']],violations=0,
                corpus=len(corpus),dimensions=int(body.shape[1]),max_tokens=max(lengths),limit=model.max_seq_length,
                keyword=ranking('keyword'),semantic=ranking('semantic'),documents=len(docs))
