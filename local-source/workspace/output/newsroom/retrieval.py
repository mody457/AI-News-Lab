"""Read-only published archive search. No persistent vectors or model downloads."""
import re, threading, unicodedata
from functools import lru_cache
from news_tools import ACCESS_SQL,MODEL_NAME,lexical_scores

def corpus(tools):
    return tools.conn.execute("SELECT n.* "+ACCESS_SQL+
        " AND n.status='Published' ORDER BY n.news_id",(tools.employee_id,)).fetchall()

def normalized(s):
    s=unicodedata.normalize('NFKC',s.casefold())
    s=re.sub(r'[\u064b-\u065f\u0670ـ]','',s).translate(str.maketrans('أإآى','اااي'))
    return re.sub(r'\b[وفب]?ال(?=[ء-ي]{3})','',s)

def clauses(query):
    parts=re.split(r'\s+(?:and\s+|و(?=[ء-ي]))',query,flags=re.I)
    return [part for part in parts if len(part.split())>=2][:3] if len(parts)>1 else []

@lru_cache(maxsize=1)
def model():
    from news_agent import PUBLIC_MODELS
    # The release uses weak references. Hold one CPU model, never employee vectors, here.
    encoder=PUBLIC_MODELS.get(MODEL_NAME)
    if encoder is None:
        import torch
        from sentence_transformers import SentenceTransformer
        torch.set_num_threads(min(3,torch.get_num_threads()))
        encoder=SentenceTransformer(MODEL_NAME,device='cpu',local_files_only=True)
        PUBLIC_MODELS[MODEL_NAME]=encoder
    return encoder

def embed(text):
    return model().encode(text,normalize_embeddings=True,show_progress_bar=False,batch_size=16)

def passages(row,chunk):
    title=row['title']
    body=row['content']
    if chunk:
        for sentence in re.split(r'(?<=\.)\s+',body):
            yield 'passage: '+title+'\n'+sentence
    else:
        yield 'passage: '+title+'\n'+body

class Index:
    def __init__(self,rows,chunk=False):
        self.titles=[normalized(r['title']) for r in rows]
        self.bodies=[r['title']+'\n'+r['content'] for r in rows]
        self.languages=[r['language'] for r in rows]
        self.keys=[r['news_id'] for r in rows]
        self.chunk=chunk
        self.vec=None

    def build(self,rows):
        import numpy as np
        self.starts=[]
        bodies=[]
        for r in rows:
            self.starts.append(len(bodies))
            bodies.extend(passages(r,self.chunk))
        self.title_vec=embed(['passage: '+r['title'] for r in rows])
        self.vec=embed(bodies)
        self.starts=np.array(self.starts)

    def rank(self,q,method):
        if method=='keyword':
            scores=lexical_scores(q,self.bodies)
            ids=sorted(range(len(scores)),key=lambda i:-scores[i])
            order=[i for i in ids[:5] if scores[i]>0]
            return order,order
        import numpy as np
        split=clauses(q) if method in ('adaptive','split','balanced','centered','diverse','coverage','guarded','focused') else []
        if method=='focused':
            # Supplement verbose questions with a short topic window. Use it
            # for bilingual candidate generation, not for evidence verification.
            tail=re.findall(r'[^\W\d_]+',q)
            if not split and len(tail)>=3:split=[ ' '.join(tail[-2:]) ]
        vectors=embed(['query: '+x for x in [q,*split]])
        b=np.maximum.reduceat(self.vec@vectors.T,self.starts,axis=0).T
        t=vectors@self.title_vec.T
        if method in ('body','chunks','title'):
            pool=np.argsort(-b[0],kind='stable')[:20]
            scores=b[0] if method!='title' else .7*t[0]+.3*b[0]
            order=sorted(pool,key=lambda i:(-scores[i],i))[:5]
            return order,order
        # Fuse normalized lexical overlap and multilingual similarity. Score
        # independent clauses separately so secondary subjects keep a slot.
        lex=np.array([lexical_scores(normalized(s),self.titles) for s in [q,*split]])
        semantic=.7*t+.3*b
        scores=semantic+.10*lex
        if method in ('balanced','centered','diverse','coverage','guarded','focused'):
            # Remove language-specific background similarity before blending.
            scores=.7*b+.3*t
            for lang in sorted(set(self.languages),key=str):
                mask=np.array([x==lang for x in self.languages])
                if mask.sum()>=5:
                    scores[:,mask]-=np.median(scores[:,mask],axis=1)[:,None]
            scores+=.07*lex
        if method=='focused' and len(split)==1 and max(lex[0])>=.32:
            scores=scores[:1]
        best=scores.max(axis=0)
        order=list(np.argsort(-best,kind='stable')[:5])
        if method in ('coverage','guarded','focused'):
            # For ambiguous or cross-language queries keep an independent lead
            # per language, per subject. Don't let one language exhaust top-k.
            priority=set()
            for j,line in enumerate(scores):
                if method=='focused' and len(split)==1 and j and max(lex[0])>=.32:continue
                priority.add(int(np.argmax(line)))
                if j==0 and len(split)>=2:continue
                if method=='focused' and max(lex[j])>=.18 and line.max()>=.085:continue
                if method=='guarded' and max(lex[j])>=.32 and lex[j,int(np.argmax(line))]>=.32:continue
                for lang in set(self.languages):
                    group=[i for i,x in enumerate(self.languages) if x==lang]
                    priority.add(max(group,key=lambda i:line[i]))
            order=sorted(range(len(best)),key=lambda i:(i not in priority,-best[i],i))[:5]
            keep=set(priority)
            for line in scores:
                peak=float(max(line))
                if peak<.045:return order,order
                keep.update(i for i in order if peak-line[i]<=.033)
            return order,[i for i in order if i in keep]
        if method in ('centered','diverse'):
            keep=set()
            for line in scores:
                peak=float(max(line))
                if peak<.045:return order,order
                keep.update(i for i in order if peak-line[i]<=.033)
                if method=='diverse' and peak<.095:
                    for lang in set(self.languages):
                        top=next((i for i in order if self.languages[i]==lang),None)
                        if top is not None:keep.add(top)
            return order,[i for i in order if i in keep]
        if method not in ('adaptive','filtered'):return order,order
        # Preserve near-ties and keep the full set on low confidence.
        keep=set()
        for line in scores:
            peak=float(max(line))
            if peak<.81:return order,order
            keep.update(i for i in order if peak-line[i]<=.035)
        return order,[i for i in order if i in keep]

# One in-process index. Re-authorize and compare the complete ordered input
# before every reuse, even if the path and employee have not changed.
_lock=threading.Lock()
_cached=None
SELECTED='guarded'

def search(tools,query):
    global _cached
    if not isinstance(query,str) or not query.strip() or len(query)>500:
        raise ValueError('Invalid search')
    rows=corpus(tools)
    if not rows:return [],[]
    key=(tools.employee_id,tuple((r['news_id'],r['language'],r['title'],r['content']) for r in rows))
    with _lock:
        if _cached is None or _cached[0]!=key:
            _cached=None
            idx=Index(rows)
            idx.build(rows)
            _cached=key,idx
        order,keep=_cached[1].rank(query,SELECTED)
    ranked=[]
    selected=[]
    for i in order:
        row=tools.get_article(rows[i]['news_id'])
        if not row or row['status']!='Published' or any(row[k]!=rows[i][k] for k in ('title','content','language')):
            raise PermissionError('Visibility or archive changed during retrieval')
        ranked.append(row)
        if i in keep:selected.append(row)
    return ranked,selected

def local_document(tools,q):
    """Published document fast path only. Delegate other intents to the frozen runtime."""
    import candidate04 as backend
    if (len(q)>300 or backend.v2.NEWS_ID.search(q) or backend.count_scope(q) is not None
        or re.search(r'\b(?:\d{4}|confidential|drafts?|مسودة|مسودات|السرية|سري)\b',backend.normalize(q))):
        return None
    parts=backend.plan(q)
    if not parts or any('person' in fields for _,fields in parts):return None
    if len(parts)>1 and any(re.search(pattern,q,re.I) for pattern in backend.SOURCE.values()):
        return None
    def resolve(rows):
        return backend.resolve(q,parts,{s['record_id']:row for row in rows for s in row['sources']})
    # Avoid paying embedding startup for unambiguous lexical hits. The same
    # minimum subject test is required by release_04 for every supported field.
    docs=corpus(tools)
    if not docs:return None
    order,_=Index(docs).rank(q,'keyword')
    lexical=[tools.get_article(docs[i]['news_id']) for i in order]
    if any(not r or r['status']!='Published' for r in lexical):raise PermissionError('Archive changed')
    for method in ('keyword','hybrid'):
        if method=='keyword':
            pool=lexical
            selected=[r for r in pool if any(backend.subject_score(p,r,'location' in fields)>=2
                                             for p,fields in parts)]
        else:
            pool,selected=search(tools,q)
        if not selected:continue
        answer=resolve(selected)
        # Dropping a competing source must not resolve an ambiguity or change a fact.
        if answer and answer==resolve(pool):
            return dict(status='completed',route='published_'+method,answer=answer,
                trace=[dict(tool='search_news',arguments={'query':q},employee=tools.employee_id,
                            result=dict(method=method,results=selected,
                                        ranked_ids=[r['news_id'] for r in pool]))])
    return None
