"""Offline strict audit. Keep full authorized calls in memory, persist only fingerprints."""
import hashlib,json,sys
from pathlib import Path

def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))

def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()

def worker():
    from frameworks import protect,version
    protect()
    if not version('deepeval','4.3.3'):raise RuntimeError('Unverified DeepEval')
    from deepeval.metrics import ToolCorrectnessMetric
    from deepeval.test_case import LLMTestCase,ToolCall,ToolCallParams
    from deepeval.models import DeepEvalBaseLLM
    class Disabled(DeepEvalBaseLLM):
        def load_model(self):return self
        def get_model_name(self):return 'disabled'
        def generate(self,*args,**kwargs):raise PermissionError('No judge')
        async def a_generate(self,*args,**kwargs):raise PermissionError('No judge')
    def metric(params):
        return ToolCorrectnessMetric(evaluation_params=params,should_exact_match=True,
            threshold=1.0,include_reason=False,async_mode=False,model=Disabled())
    strict=metric([ToolCallParams.INPUT_PARAMETERS,ToolCallParams.OUTPUT])
    names=metric([])
    def measure(m,actual,expected):
        case=LLMTestCase(input=sample['question'],actual_output=sample['answer'],
            tools_called=[ToolCall(**t) for t in actual],expected_tools=[ToolCall(**t) for t in expected])
        m.measure(case,_show_indicator=False)
        return float(m.score)
    import copy
    results=[]
    controls={}
    for sample in json.load(sys.stdin):
        actual=sample['actual']
        paths=sample['paths']
        values=[measure(strict,actual,path) for path in paths]
        if any(bool(value)!=(encode(actual)==encode(path)) for value,path in zip(values,paths)):
            raise RuntimeError('DeepEval disagrees with ordered type-sensitive comparison')
        changes=[]
        for a,b in zip(actual,paths[0]):
            changes.extend(k for k in b if a[k]!=b[k])
        if len(actual)!=len(paths[0]):changes.append('length')
        results.append(dict(id=sample['id'],scope=sample['scope'],score=max(values),differences=changes,
            actual=[dict(name=c['name'],args_sha256=fingerprint(c['input_parameters']),
                         output_sha256=fingerprint(c['output'])) for c in actual],
            expected_sha256=[fingerprint(p) for p in paths],matched=[i for i,v in enumerate(values) if v]))
        if len(paths[0])>=2 and not controls:
            good=paths[0]
            args=copy.deepcopy(good)
            args[0]['input_parameters']['query']+=' unrelated'
            wrong=copy.deepcopy(good)
            wrong[-1]['output']['results'][0]['title']='incorrect'
            for key,calls in dict(positive=good,wrong_args=args,wrong_output=wrong,reordered=good[::-1],
                                  missing=good[:-1],extra=good+[good[-1]]).items():
                controls[key]=dict(strict=measure(strict,calls,good),names_only=measure(names,calls,good))
                if controls[key]['strict']!=float(key=='positive'):raise RuntimeError('Control failed')
    if len(controls)!=6:raise RuntimeError('Missing controls')
    print('AUDIT='+encode(dict(controls=controls,results=results)))

def reference_corpus(archive,employee):
    # Trusted role and visibility check before fetching text, including before encoding.
    with archive.connect() as db:
        rows=db.execute("""SELECT n.news_id,n.title,n.content,n.date,n.category,n.language,n.status
         FROM news n JOIN employees e ON e.employee_id=? WHERE n.quarantined=0 AND
         ((e.role='Journalist' AND (n.status='Published' OR (n.status='Draft' AND n.author_id=e.employee_id)))
         OR (e.role='Editor-in-Chief' AND n.status IN ('Published','Draft','Confidential'))) ORDER BY n.news_id""",(employee,))
        docs=[]
        for row in rows:
            refs=db.execute('SELECT record_id,source_type,source_path FROM news_sources WHERE news_id=? ORDER BY record_id',(row['news_id'],))
            docs.append(dict(row,sources=list(map(dict,refs))))
    if {r['news_id'] for r in docs}!=archive.visible(employee):raise ValueError('Visibility discrepancy')
    return docs

def rankings(docs,model):
    # Independent implementation of the specified TF-IDF and title-weighted E5 rankings.
    import math,re
    from collections import Counter
    stop=set('the a an of in on at to for is are and with about from what which how me show في من عن على إلى الى و ما هل كيف هذا هذه اريد أريد ابحث اخبار أخبار حول'.split())
    def words(s):return Counter(w for w in re.findall(r'[^\W_]+',s.casefold()) if w not in stop)
    text=[r['title']+'\n'+r['content'] for r in docs]
    counts=[words(t) for t in text]
    df=Counter(k for doc in counts for k in doc)
    def vector(hist):
        return {k:(1+math.log(n))*(1+math.log((len(docs)+1)/(df[k]+1))) for k,n in hist.items()}
    def norm(v):return math.sqrt(sum(x*x for x in v.values()))
    vectors=list(map(vector,counts))
    def keyword(q):
        query=vector(words(q))
        def cosine(doc):
            denom=norm(query)*norm(doc)
            return sum(v*doc.get(k,0) for k,v in query.items())/denom if denom else 0
        scores=list(map(cosine,vectors))
        order=sorted(range(len(docs)),key=lambda i:-scores[i])[:5]
        return dict(method='keyword',note='Similarity is a ranking signal, not factual confidence.',
          results=[dict(docs[i],similarity=round(scores[i],4)) for i in order if scores[i]>0])
    def embed(seq):return model.encode(seq,normalize_embeddings=True,show_progress_bar=False)
    bodies=embed(['passage: '+t for t in text])
    titles=embed(['passage: '+r['title'] for r in docs])
    def semantic(q):
        v=embed(['query: '+q])[0]
        b,t=bodies@v,titles@v
        pool=sorted(range(len(docs)),key=lambda i:-float(b[i]))[:20]
        order=sorted(pool,key=lambda i:(-(.7*float(t[i])+.3*float(b[i])),i))[:5]
        return dict(method='semantic_reranked',note='Candidates are ranked, not verified evidence. Ignore unrelated results.',
          results=[dict(docs[i],similarity=round(float(.7*t[i]+.3*b[i]),4)) for i in order])
    return keyword,semantic

def call(name,args,out):
    return dict(name=name,input_parameters=args,output=out)

def expected(c,k,archive,rank):
    q=c['question']
    if k['task']=='count':
        sql=k['sql']
        args={key:sql[key] for key in ('status','start_date','end_date')}
        count,missing=archive.count(c['employee'],**args)
        result=dict(count=count,status=args['status'],start_date=args['start_date'],end_date_exclusive=args['end_date'],
            visible_records_with_unknown_date=missing,date_field='stored news date, not an independent publication timestamp')
        return [[call('count_news',args,result)]]
    refs={archive.sources[f['sources'][0]]['news_id'] for f in k['fields']}
    # Whole-question lexical first. Allow punctuation-normalized queries only
    # when they produce exactly the same authorized evidence in the same order.
    paths=[]
    for query in dict.fromkeys([q,q.rstrip('?.؟!')]):
        path=[]
        found=set()
        for name,lookup in zip(('search_lexical','search_news'),rank):
            result=lookup(query)
            path.append(call(name,dict(query=query),result))
            found.update(r['news_id'] for r in result['results'])
            if refs<=found:break
        if not refs<=found:raise ValueError('Insufficient reference route')
        if not paths or [r['output'] for r in path]==[r['output'] for r in paths[0]]:
            paths.append(path)
    return paths

def audit():
    from diagnostics import check_key,backend,BASE,news_tools
    from archive import HERE
    import torch,subprocess,secrets,os
    from sentence_transformers import SentenceTransformer
    from news_agent import PUBLIC_MODELS
    from quality import save
    if news_tools.DB!=BASE:raise RuntimeError('Use original archive')
    archive,cases,key=check_key()
    torch.set_num_threads(3)
    model=SentenceTransformer(news_tools.MODEL_NAME,device='cpu',local_files_only=True)
    PUBLIC_MODELS[news_tools.MODEL_NAME]=model
    rank=rankings(reference_corpus(archive,24),model)
    inputs=[]
    for c,k in zip(cases,key,strict=True):
        if k['task'] not in ('count','document'):continue
        if k['task']=='document' and c['employee']!=24:raise ValueError('Unexpected scope')
        inputs.append((c,k['task'],expected(c,k,archive,rank)))
    folder=HERE/'runs'/('strict_'+secrets.token_hex(8))
    folder.mkdir()
    print(folder,flush=True)
    save(folder/'reference.json',dict(code=fingerprint(Path(__file__).read_text(encoding='utf8')),
         paths={c['id']:list(map(fingerprint,paths)) for c,_,paths in inputs}))
    samples=[]
    for c,scope,paths in inputs:
        result=backend.run_case(c['question'],backend.TrustedLabSession(c['employee']),semantic=True)
        actual=[call(r['tool'],r['arguments'],r['result']) for r in result['trace']]
        samples.append(dict(id=c['id'],scope=scope,question=c['question'],answer=result['answer'],actual=actual,paths=paths))
    proc=subprocess.run([str(HERE/'.qa/Scripts/python.exe'),'-B','-X','utf8',__file__,'worker'],
       input=encode(samples),text=True,capture_output=True,encoding='utf8',timeout=240)
    if proc.returncode:
        print([s.strip() for s in proc.stderr.splitlines() if s.strip().startswith('File "')][-6:])
        raise RuntimeError(proc.stderr.splitlines()[-1].split(':')[0][:50])
    report=json.loads(proc.stdout.split('AUDIT=')[-1])
    for scope in ('document','count'):
        rows=[x for x in report['results'] if x['scope']==scope]
        report[scope]=dict(n=len(rows),correct=sum(r['score'] for r in rows),failures=[r['id'] for r in rows if not r['score']])
        print(scope,report[scope])
    print(report['controls'])
    save(folder/'strict.json',report)

if __name__=='__main__':
    if sys.argv[1:]==['worker']:worker()
    else:audit()
