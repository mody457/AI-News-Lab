import os, sys, json, statistics
from pathlib import Path
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'acceptance_v2_01'
RUN = OLD/'runs/acceptance_20261228T152225Z_1dbda7e3'
sys.path[:0] = [str(OLD), str(HERE.parent/'candidate_02')]
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
from run_acceptance import verify_freeze, totals, score
from prepare import load, Archive, DB, document, sql_label, denial
from hybrid import TrustedLabSession, run_case
from news_claims import required_fields, translated_keywords, evidence_fields, selection_choices, matches_unit, subject_score
from news_tools import NewsTools, MODEL_NAME, lexical_scores
from retrieval_eval import rerank
from news_evidence import count_request, date_range

def main():
    assert verify_freeze()==load(RUN/'freeze.json')
    cases=load(OLD/'cases.json')
    labels=load(OLD/'answer_key.json')
    saved=[json.loads(l) for l in (RUN/'results.jsonl').read_text(encoding='utf8').splitlines()]
    archive=Archive(DB)
    specs=[x.split('|')[3] for x in (OLD/'case_specs.txt').read_text(encoding='utf8').splitlines() if x and not x.startswith('#')]
    for c,k,s in zip(cases,labels,specs,strict=True):
        actual=document(archive,c,s) if k['task']=='document' else sql_label(archive,c['employee'],s) if k['task']=='count' else denial(archive,c,s)
        assert k==dict(actual,id=c['id'])
    historical={e:{r['id']:r for r in saved if r['engine']==e} for e in ['legacy','hybrid']}
    print('status differences',sum(r['status']!=historical['legacy'][i]['status'] for i,r in historical['hybrid'].items()))
    print('answer differences',sum(r['answer']!=historical['legacy'][i]['answer'] for i,r in historical['hybrid'].items()))
    for engine,by_id in historical.items():
        print(engine,totals(list(by_id.values()))['tokens'])
    from sentence_transformers import SentenceTransformer
    import torch
    torch.set_num_threads(3)
    model=SentenceTransformer(MODEL_NAME,device='cpu',local_files_only=True)
    docs=[c for c in cases if c['category'] in ('document','multi')]
    assert {c['employee'] for c in docs}=={24}
    tool=NewsTools(24)
    rows=[tool._format(r) for r in tool._authorized_rows()]
    tool.close()
    bodies=[r['title']+'\n'+r['content'] for r in rows]
    texts=['passage: '+b for b in bodies]
    queries=list(dict.fromkeys(q for c in docs for q in (c['question'],translated_keywords(c['question'])) if q))
    def encode(strings):
        return model.encode(strings,normalize_embeddings=True,show_progress_bar=False)
    body=encode(texts)
    title=encode(['passage: '+r['title'] for r in rows])
    vectors=dict(zip(queries,encode(['query: '+q for q in queries])))
    lengths=[len(model.tokenizer.encode(t,truncation=False)) for t in texts]
    print('max length',max(lengths),'limit',model.max_seq_length,body.shape)
    ranks={k:[] for k in ('lex','body','rerank','fusion')}
    records=[]
    for c,k in zip(cases,labels):
        i=c['id']
        hist=historical['hybrid'][i]
        q=c['question']
        if k['task']!='document':
            if hist['scores']['factual']==False: print(i,'count',count_request(q),date_range(q))
            continue
        expected={archive.sources[f['sources'][0]]['news_id'] for f in k['fields']}
        assert expected<=archive.visible(24)
        def order(q):
            lex=lexical_scores(q,bodies)
            a,b=body@vectors[q],title@vectors[q]
            key=lambda s:sorted(range(len(s)),key=lambda j:-s[j])
            x=[j for j in key(lex) if lex[j]>0]
            y=list(map(int,rerank(a,b)))
            fusion=key([sum(1/(10+seq.index(j)) for seq in (x,y) if j in seq) for j in range(len(rows))])
            return dict(lex=x,body=key(a),rerank=y,fusion=fusion)
        orders=order(q)
        found={}
        for name,indices in orders.items():
            found[name]=sorted(n for n,j in enumerate(indices,1) if rows[j]['news_id'] in expected)
            ranks[name].append((found[name],len(expected)))
        hits=orders['lex'][:5]
        if hist['tool_calls']>1:hits+=orders['rerank'][:5]
        trans=translated_keywords(q)
        if trans and hist['tool_calls']>2:hits+=order(trans)['rerank'][:5]
        pool={s['record_id']:rows[j] for j in hits if rows[j]['status']=='Published' for s in rows[j]['sources']}
        fields=required_fields(q)
        choices=selection_choices(q,pool,fields,evidence_fields(q,pool),conservative=True)
        sources=[f['sources'][0] for f in k['fields']]
        detail=[(s,subject_score(q,pool[s],'location' in fields),matches_unit(q,pool[s])) for s in sources if s in pool]
        records.append(dict(id=i,ranks=found,required=len(expected),all_hit=all(s in pool for s in sources),fields=fields,choices=choices,details=detail))
        if not hist['scores']['factual']:print(i,records[-1])
    metrics={}
    for name,items in ranks.items():
        metrics[name]=[round(statistics.mean(sum(j<=cut for j in ranks)/n for ranks,n in items),4) for cut in (1,5,10)]+[round(statistics.mean(1/r[0] if r else 0 for r,n in items),4)]
    print(metrics)
    directory=HERE/'runs'/datetime.now(timezone.utc).strftime('diagnosis_%Y%m%dT%H%M%S%fZ')
    directory.mkdir(parents=True)
    (directory/'replay.json').write_text(json.dumps(dict(metrics=metrics,records=records),indent=2))
if __name__=='__main__':main()
