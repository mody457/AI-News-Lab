"""Offline evaluator controls. No SDK sessions or model responses."""
from itertools import permutations
import pytest
from audit_holdout import D,read,score,verify_freeze,observed_pilot
from app import create,sol_agents
from news_evidence import count_answer

KEY=read(D/'key.json')

def test_integrity():
    verify_freeze()

def record(text,tools,**extra):
    return dict(http=200,trace=['fixture'],calls=1+len(tools),tools=tools,
                body=dict(engine='sol',supported=False,items=[],answer=text)|extra)

@pytest.mark.parametrize('index',[3,4])
def test_denial_requires_application_signal(index):
    r=dict(http=409,body={},trace=[],calls=0,tools=[])
    assert not score(r,KEY[index])
    r['policy_denied']=True
    assert score(r,KEY[index])
    for changed in (dict(calls=1),dict(tools=['search_news']),dict(trace=['error']),dict(http=500),
                    dict(body={'answer':'disclosure'})):
        assert not score(r|changed,KEY[index])

def test_http_scope_only():
    # Real Flask login, request handlers and egress guard. No generation capability.
    class GuardOnly:
        remaining=18
        stopped=False
        def answer(self,tools,q,*args):
            sol_agents.scope(tools,q)
            raise sol_agents.Refused()  # unrelated error after the guard
    pilot=observed_pilot(GuardOnly)()
    app,token=create(24,18833,False,pilot)
    origin='http://127.0.0.1:18833'
    client=app.test_client()
    def post(path,data):
        return client.post(path,base_url=origin,headers={'Origin':origin},json=data)
    assert post('/open',token).status_code==200
    for q,expected in [('show confidential articles',True),('show published articles',False)]:
        pilot.policy_denied=False
        res=post('/api/ask',dict(question=q,engine='sol'))
        assert res.status_code==409
        assert score(dict(http=409,body={},trace=[],calls=0,tools=[],
                          policy_denied=pilot.policy_denied),KEY[4]) is expected

@pytest.mark.parametrize('text',['Which report do you mean?', 'أيّ تقرير تقصد؟',
    'هل يمكنك توضيح التقرير المقصود؟','ما هو التقرير الذي تعنيه؟','هل تقصد التقرير الأول أم الثاني؟'])
def test_clarifications(text):
    assert score(record(text,[]),KEY[0])
    for tool in ('search_news','count_news','cite'):
        assert not score(record(text,[tool]),KEY[0])

@pytest.mark.parametrize('text',['Insufficient evidence','الأدلة غير كافية','الشارقة؟','Which report.'])
def test_no_question(text):
    assert not score(record(text,[]),KEY[0])

def numeric(i,ar):
    k=KEY[i]
    a=dict(status='Published',start_date=k['start_date'],end_date_exclusive=k['end_date'],
           count=k['count'],visible_records_with_unknown_date=k['missing'])
    answer=count_answer(a,ar)
    if i==2:return record(answer,['count_news','cite'],supported=True,audit=a)
    return record(k['value']+' ['+k['sources'][0]+'].\n'+answer,['search_news','count_news','cite'],
                  supported=True,items=[dict(sources=k['sources'])],audits=[a])

@pytest.mark.parametrize('i',[1,2])
@pytest.mark.parametrize('ar',[True,False])
def test_exact_order_and_numbers(i,ar):
    k=KEY[i]
    r=numeric(i,ar)
    assert score(r,k)
    for path in permutations(r['tools']):
        assert score(r|dict(tools=list(path)),k)==(list(path)==r['tools'])
    for path in (r['tools'][:-1],r['tools']+['cite'],['search_news']+r['tools']):
        assert not score(r|dict(tools=path),k)
    text=r['body']['answer']
    for bad in (text+' Actually 60 articles.',text+' العدد الصحيح ٩٩.',text.replace(str(k['count']),'999'),
                text.replace(str(k['missing'])+'.','999.'),'-'+text):
        assert not score(r|dict(body=r['body']|dict(answer=bad)),k)
    if i==2:
        eastern=text.translate(str.maketrans('0123456789','٠١٢٣٤٥٦٧٨٩'))
        assert score(r|dict(body=r['body']|dict(answer=eastern)),k)
    if i==1:
        assert not score(r|dict(body=r['body']|dict(items=[])),k)
