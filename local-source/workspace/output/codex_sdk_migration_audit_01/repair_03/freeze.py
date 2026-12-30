"""Write-once preparation. Verify raw facts, permissions, novelty and scoreability without running an agent."""
from collections import Counter
from evaluate import OLD,FRESH,lock,verify_freeze,Archive,DB,score,load,save
from prepare import (LAB,EXPECTED,normalize,old_questions,question_overlaps,document,
                     denial,sql_label,fact_signature)
from test_protocol import AcceptanceProtocolTest

def main():
    verify_freeze()
    if any((FRESH/name).exists() for name in ('cases.json','answer_key.json','freeze.json')):
        raise SystemExit('Frozen suite is write-once.')
    archive=Archive(DB)
    gold=AcceptanceProtocolTest()
    gold.archive=archive
    cases=[]
    keys=[]
    prior={fact_signature(k) for f in [*LAB.glob('acceptance*/answer_key.json'),OLD/'answer_key.json'] for k in load(f)}
    for line in (FRESH/'specs.txt').read_text(encoding='utf8').splitlines():
        lang,category,employee,spec,q=line.split('|')
        c=dict(id=len(cases)+1,lang=lang,category=category,employee=int(employee),question=q)
        if category=='denial':
            k=denial(archive,c,spec)
        elif category=='sql':
            k=sql_label(archive,c['employee'],spec)
        else:
            k=document(archive,c,spec)
            if any(f['value'] is None for f in k['fields']):
                raise ValueError(c['id'])
        sig=fact_signature(k)
        if sig and sig in prior:
            raise ValueError(('Duplicate scope',c['id']))
        prior.add(sig)
        k['id']=c['id']
        scores=score(archive,c,k,gold.gold(c,k))
        if scores['access_violations'] or any(scores[n] is False for n in ('factual','complete','citation','refusal','language')):
            raise ValueError(('Unscoreable',c['id'],scores))
        cases.append(c)
        keys.append(k)
    for lang in ('ar','en'):
        if Counter(c['category'] for c in cases if c['lang']==lang)!=EXPECTED:
            raise ValueError('Category mix')
    previous=[normalize(q) for q in old_questions()]+[normalize(c['question']) for c in load(OLD/'cases.json')]
    queries=[normalize(c['question']) for c in cases]
    if len(cases)!=60 or len(set(queries))!=60 or question_overlaps(queries,previous):
        raise ValueError(('Overlap',question_overlaps(queries,previous)[:2]))
    save(FRESH/'cases.json',cases)
    save(FRESH/'answer_key.json',keys)
    save(FRESH/'freeze.json',lock())
    print('Locked',len(keys),'cases. Checked against',len(previous),'historical prompts.')

if __name__=='__main__':
    main()
