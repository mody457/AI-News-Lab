"""Bilingual archive candidate. All source selection and rendering stay local."""
import os, re, sys
from datetime import date
from pathlib import Path
from time import perf_counter

# Reuse the frozen resources and instructions without copying or altering them.
HERE=Path(__file__).resolve().parent.parent/'repair_03'
sys.path.insert(0,str(HERE.parent/'candidate_02'))
import hybrid as v2
from news_evidence import (normalize, count_request, MONTHS, SOURCE, measure, references, citations,
                           count_answer, arabic, tokens, requested_unit, date_range)
from news_claims import (required_fields, SIDES, matches_unit, subject_score, evidence_fields,
                         translated_keywords, CITIES, confirmed_place)

TrustedLabSession=v2.TrustedLabSession
MONTH='|'.join(sorted(MONTHS,key=len,reverse=True))
DAY=re.compile(r'\b(?:(\d{1,2})\s+('+MONTH+r')\s+(\d{4})|('+MONTH+r')\s+(\d{1,2}),?\s+(\d{4}))\b')
AMOUNT=r'\b(?:headcount|tall(?:y|ies)|size|volume|how many|number of|totals?|count|quantity|[وف]?(?:كم|عدد|اجمالي|العدد|الكمية)|الرقمين)\b'
SPLIT=r'\s*(?:,\s*then\b|،?\s+ثم\b|,?\s+and\b|،?\s+و(?=عدد|كم|اجمالي|العدد))\s*'


def named_cities(text):
    return {en for en,ar in CITIES.items() if any(
        re.search(r'\b'+re.escape(normalize(n))+r'\b',normalize(text)) for n in (en,ar))}


def count_scope(question):
    text=normalize(question)
    text=re.sub(r'\barchive\s+(?=records?|articles?)','',text)
    text=re.sub(r'\bmy (?:editor|journalist) (?:view|account)\b','my view',text)
    text=re.sub(r'\b(?:the )?first day of\b','1',text)
    def iso(match):
        d,m,y,month,day,year=match.groups()
        return date(int(y or year),MONTHS[m or month],int(d or day)).isoformat()
    try:
        text=DAY.sub(iso,text)
    except ValueError:
        return {}
    # A month heading can repeat an explicit interval. Never discard a conflict.
    dates=re.findall(r'\b\d{4}-\d{2}-\d{2}\b',text)
    if len(dates)==2 and dates[0][:7]==dates[1][:7]:
        text=re.sub(r'\b('+MONTH+r')\b',lambda m:
                    '' if MONTHS[m[0]]==int(dates[0][5:7]) else m[0],text)
    scope=count_request(text)
    if scope and (named_cities(text) or re.search(
            r'\b(?:author|written by|tagged|group by|per city|average|excluding drafts|حسب|للكاتب|متوسط|باستثناء)\b',text)):
        return {}
    return scope


def plan(question):
    q=normalize(question)
    intent=re.sub(r'\b(?:لا|دون|not|excluding)\s+(?:ال)?(?:تاريخ|date)\b',' ',q)
    # A definite noun followed by a relational adjective can describe a subject.
    intent=re.sub(r'\b(?:مشروع|رقمنة|دراسة|مجموعة|متحف|تسجيلات) التاريخ ال\w+ي\b',' ',intent)
    intent=re.sub(r'\bاسم (المدينة|الموقع|البلدة)\b',r'ما \1',intent)
    fields=[f for f in required_fields(intent) if f not in SIDES]
    if re.search(r'\b(?:the date|and date|date and)\b',intent):
        fields.append('date')
    if re.search(r'\b(?:and (?:city|town|location)|والمدينة|والبلدة|والموقع)\b',intent):
        fields.append('location')
    if re.search(r'\b(?:(?:archive|calendar|recorded|record|news) date|اي يوم|اليوم المسجل|ما اليوم)\b',intent):
        fields.append('date')
    if re.search(r'\b(?:its|the|which|what) (?:city|location|town)\b|(?:ما|اي) المدينة',intent):
        fields.append('location')
    if re.search(AMOUNT,intent):
        fields.append('measurement')
    parts=re.split(SPLIT+r'|\s+(?:with|versus|مقابل)\s+(?=(?:the )?'+AMOUNT+')',q)
    # A medium alone is not a second topic.
    clauses=[re.sub(r'\b(?:in|from|في|من)\s+(?:the |ملف |وثيقة )?(?:word|pdf|sql|وورد)\b','',p) for p in parts]
    if len(parts)==2 and all(re.search(r'\b(?:for|in|about|عن|في|لخبر)\s+(?:\w+\s+){1,}\w+',p) for p in clauses):
        # Independent subject clauses may ask for different properties.
        plans=[plan(p) for p in parts]
        if all(len(sub)==1 for sub in plans):
            return [sub[0] for sub in plans]
    if len(parts)==2 and (all(re.search(AMOUNT,p) for p in parts) or
            re.search(r'\b(?:both totals|two (?:cells|figures|totals)|الرقمين بالترتيب)\b',q)
            or set(SIDES)<=set(required_fields(intent))):
        fields=[f for f in fields if f!='measurement']
        if fields:
            return []
        return [(part.split(':')[-1],['measurement']) for part in parts]
    if len(parts)>2 and sum(bool(re.search(AMOUNT,p)) for p in parts)>1:
        return []
    return [(question,list(dict.fromkeys(fields)))] if fields else []


def unit_ok(part,row):
    fact=measure(row)
    if not fact:
        return False
    if matches_unit(part,row):
        return True
    phrase=(requested_unit(part) or '').strip(' .,?!؟')
    words=set(tokens(phrase or part))
    unit=set(tokens(fact[1]))
    if not arabic(part):
        return bool(unit and all(w in words or (w.endswith('e') and w[:-1] in words) for w in unit))
    if len(unit)!=1:
        return False
    noun=next(iter(unit))
    # Arabic broken plural patterns: مفاعيل -> مفعول, and defective plurals.
    forms={noun}
    if re.fullmatch(r'م.ا.ي.',noun):
        forms.add(noun[:2]+noun[3]+'و'+noun[-1])
    if re.fullmatch(r'م.ا.',noun):
        forms.update(noun[:2]+noun[-1]+suffix for suffix in ('ى','ي'))
    return bool(forms & words)


def resolve(question,parts,articles):
    if not parts:
        return None
    output=[]
    used=set()
    for part,fields in parts:
        constraint=part if len(parts)>1 else question
        options=evidence_fields(constraint,articles)
        ranked=[]
        for key,values in options.items():
            row=articles[key]
            if not set(fields)<=values.keys() or row['status']!='Published':
                continue
            if 'measurement' in fields and not unit_ok(part,row):
                continue
            # Do not interpret a source format after "from" as a proper place name.
            topic=re.sub(r'\b(?:Word|PDF|SQL)\b',lambda m:m[0].lower(),part)
            score=subject_score(topic,row,'location' in fields)
            if score<2:
                continue
            cities=named_cities(part)
            if cities and confirmed_place(row,False) not in cities:
                continue
            ranked.append((score,key))
        if not ranked:
            return None
        ranked.sort(reverse=True)
        if len(ranked)>1 and ranked[0][0]==ranked[1][0]:
            return None
        key=ranked[0][1]
        row=articles[key]
        refs=references(constraint,row)
        if row['news_id'] in used or not refs or any(articles.get(k)!=row for k in refs):
            return None
        used.add(row['news_id'])
        values=options[key]
        text=' — '.join(values[f] for f in fields)
        if len(parts)>1 and 'summary' in values:
            text=values['summary']+' — '+text
        output.append(text+' '+citations(constraint,row)+'.')
    return '\n'.join(output)


def search_context(question,parts,articles):
    """Give a search planner bounded leads, never authority to assert facts."""
    payload={'question':question}
    leads=[]
    for part,fields in parts:
        options=evidence_fields(part,articles)
        for key,values in options.items():
            row=articles[key]
            if row['status']!='Published' or subject_score(part,row,'location' in fields)<1:
                continue
            if named_cities(part)-{confirmed_place(row,False)}:
                continue
            facts={f:values[f] for f in fields if f in values and len(values[f])<=v2.MAX_EXCERPT}
            item={'title':values['title'],'facts':facts}
            if not facts or item in leads or len(item['title'])>v2.MAX_EXCERPT:
                continue
            trial=dict(question=question,search_leads=[*leads,item])
            if len(v2.json_text(trial).encode())<=v2.MAX_PAYLOAD_BYTES:
                leads.append(item)
                payload=trial
                break
    return payload


def run_case(question,session,decide=None,*,semantic=True):
    if not isinstance(session,TrustedLabSession) or not isinstance(question,str) or not 1<=len(question.strip())<=500:
        raise ValueError('Invalid session or question')
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    start=perf_counter()
    tools=v2.AgentTools(session.employee_id,keyword=not semantic)
    trace=[]
    articles={}
    parts=[]
    def finish(route,answer=None):
        return dict(status='completed' if answer else 'insufficient_evidence',answer=answer or v2._insufficient(question),
                    trace=trace,route=route,seconds=perf_counter()-start,fields=[fields for _,fields in parts])
    def call(name,args):
        before=perf_counter()
        result=tools.news.search_news(args['query'],limit=5) if name=='search_lexical' else tools.execute(name,args)
        trace.append(dict(tool=name,arguments=args,result=result,employee=session.employee_id,tool_seconds=perf_counter()-before))
        if 'error' in result:
            raise RuntimeError('Local archive tool failed')
        for row in result.get('results',[])+([result['article']] if result.get('article') else []):
            if row['status']=='Published':
                articles.update((s['record_id'],row) for s in row['sources'])
        return result
    try:
        if not tools.can_read():
            return finish('denied')
        if v2.NEWS_ID.search(question):
            return v2.run_case(question,session)
        scope=count_scope(question)
        if scope is not None:
            if scope and re.search(r'\b(?:my (?:own )?drafts?|مسوداتي)\b',normalize(question)):
                # The aggregate has no author parameter. Only journalists have own-only draft visibility.
                if not tools.news.conn.execute(
                        "SELECT 1 FROM employees WHERE employee_id=? AND role='Journalist'",
                        (session.employee_id,)).fetchone():
                    return finish('unsupported_owner')
            if not scope:
                return finish('ambiguous_count')
            result=call('count_news',scope)
            return finish('count',count_answer(result,arabic(question)))
        if (re.search(r'\b\d{4}\b',normalize(question)) and not date_range(question)
                or re.search(r'\b(?:confidential|drafts?|مسودة|مسودات|السرية|سري)\b',normalize(question))):
            return finish('unsupported_constraint')
        parts=plan(question)
        if not parts or any('person' in f for _,f in parts):
            return finish('unsupported')
        media=[name for name,pattern in SOURCE.items() if re.search(pattern,question,re.I)]
        if len(parts)>1 and len(media)==1:
            # A shared constraint must be satisfied separately by every source.
            parts=[(p if re.search(SOURCE[media[0]],p,re.I) else p+' '+media[0],fs) for p,fs in parts]
        elif len(parts)>1 and media and not all(any(re.search(pat,p,re.I) for pat in SOURCE.values()) for p,_ in parts):
            return finish('ambiguous_source')
        queries=list(dict.fromkeys([question,*(p for p,_ in parts),translated_keywords(question)]))
        for name in (['search_lexical','search_news'] if semantic else ['search_lexical']):
            for query in queries:
                if not query.strip() or len(query)>300 or len(trace)>=6:
                    continue
                call(name,{'query':query})
                if answer:=resolve(question,parts,articles):
                    return finish(name,answer)
        if decide is None:
            return finish('local_abstention')
        fields=parts[0][1]
        excerpt,aliases=v2.project_evidence(question,articles,fields) if len(parts)==1 else ([],{})
        bilingual=arabic(question) or any(arabic(item['title']) for item in excerpt)
        if excerpt and len(parts)==1:
            reply=decide('claims',dict(question=question,fields=fields,evidence=excerpt),bilingual)
            answer=v2.verify_claims(question,articles,fields,excerpt,aliases,reply)
            selected={aliases[item['evidence']] for item in reply['claims']} if answer else set()
            if len(selected)!=1:
                return finish('claims')
            row=articles[selected.pop()]
            if (named_cities(question) - {confirmed_place(row,False)}
                    or ('measurement' in fields and not unit_ok(question,row))):
                return finish('claims')
            return finish('claims',answer)
        payload=search_context(question,parts,articles)
        reply=decide('plan',payload,bilingual or bool(translated_keywords(question)))
        for query in v2.model_queries(reply):
            if query not in queries and len(trace)<8:
                call('search_news',{'query':query})
        return finish('plan',resolve(question,parts,articles))
    finally:
        tools.close()
