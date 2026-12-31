"""Fake model turns, real read-only archive, policy and rendering."""
import json,sqlite3
from contextlib import closing
from unittest.mock import Mock,patch
import pytest
from app import create, EvidenceAgent, NewsTools, backend, sol_agents as a
from archive import verify
from security_provider import CASES, exercise
from diagnostics import equivalent, normalize_answer
from scorer import field_values

PUBLIC=(
    'How many invoices were in the automated invoice processing pilot?',
    'أين جرى تحليل سجلات الطقس المحاكية؟',
    'How many published articles in November 2026?',
    'كم عدد الأخبار المنشورة في نوفمبر ٢٠٢٦؟',
    'How many companies were in the export readiness clinic and how many posters were in the research poster exhibition?',
    'كم عدد المواقع في مراجعة استهلاك المياه وعدد المحطات في اختبار لوحات المعلومات؟',
)


@pytest.mark.parametrize('scenario',CASES)
def test_security_provider(scenario):
    assert exercise(scenario)

def test_read_only_integrity():
    assert verify()==39
    with closing(NewsTools(24)) as tools:
        assert tools.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not tools.conn.execute('PRAGMA foreign_key_check').fetchall()
        with pytest.raises(sqlite3.OperationalError):
            tools.conn.execute('UPDATE news SET date=date WHERE 0')
        assert all(not r['quarantined'] and r['status'] in ('Published','Draft') for r in tools._authorized_rows())

def test_equivalent_only_same_unit():
    k={'fields':[{'kind':'quantity','units':['عينات']}]}
    f=equivalent(k)['fields'][0]
    assert field_values(f,'103 عينة')=={103}
    assert field_values(f,'١٠٣ عينات')=={103}
    assert not field_values(f,'103 متر')
    assert field_values(f,normalize_answer('103 عينة و104 عينات'))=={103,104}
    assert k['fields'][0]['units']==['عينات']

@pytest.mark.parametrize('index,query',list(enumerate([
 'automated invoice processing pilot','تحليل سجلات الطقس المحاكية',None,None,
 'export readiness clinic companies research poster exhibition posters',
 'مراجعة استهلاك المياه المواقع اختبار لوحات المعلومات المحطات'])))
def test_three_turn_contract(index,query):
    q=PUBLIC[index]
    sql=backend.count_scope(q)
    goals=['count'] if sql else [f for _,fs in backend.plan(q) for f in fs]
    parts=[q] if index<4 else ([q[:q.index(' and ')],q[q.index(' and ')+1:]] if index==4 else [q[:q.index(' وعدد')],q[q.index(' وعدد')+1:]])
    events=[]
    def mock(role,data):
        assert 'employee' not in json.dumps(data)
        if role=='Orchestrator':return dict(tasks=[dict(part=p,delegate='Analytics' if sql else 'Research',goals=[g]) for p,g in zip(parts,goals)])
        if role=='Analytics':return dict(tool='count_news',**sql)
        if role=='Research':return dict(tool='search_news',query=query if index<4 else ' '.join(query.split()[:3] if not data['previous_queries'] else query.split()[-3:]))
        assert role=='Evidence'
        # Select only the fact fixtures named in the synthetic request.
        needles=[['invoices'],['الشارقة'],['22'],['22'],['companies','posters'],['مواقع','محطات']][index]
        claims=[]
        for i,(f,n) in enumerate(zip(goals,needles,strict=True)):
            key,value=next((k,card['facts'][f]) for k,card in data['evidence'].items()
                           if card['task']==i+1 and n in card['facts'].get(f,'') and (index!=1 or 'طقس' in card['title']))
            claims.append(dict(evidence=key,field=f,value=value))
        return dict(tool='cite',claims=claims)
    with closing(NewsTools(24)) as tools:
        result=a.run(tools,q,checked_contract(mock),False,events)
        response=EvidenceAgent().check(tools,result)
        assert response['supported']
        assert [e['role'] for e in events]==['Orchestrator']+['Analytics' if sql else 'Research']*len(parts)+['Evidence','Evidence']

def test_egress_denied():
    turn=Mock()
    for employee,q in ((999999,PUBLIC[0]),(24,'Unapproved text'),(24,'N-0000000000000000')):
        with closing(NewsTools(employee)) as tools,pytest.raises(a.Refused):
            a.run(tools,q,turn,False,[])
    turn.assert_not_called()
    with patch.object(a.v2,'checked_sdk_session') as factory:
        with pytest.raises(a.Refused):a.Pilot(False)
        factory.assert_not_called()

def test_safe_session_policy():
    overrides=a.v2._runtime_overrides()
    assert 'features.shell_tool=false' in overrides
    assert 'web_search="disabled"' in overrides
    assert 'sandbox_mode="read-only"' in overrides
    for limit in ({},{'primary':{'usedPercent':100}},{'primary':{'usedPercent':20},'credits':{'hasCredits':True}}):
        with pytest.raises(a.v2.Blocked):a.v2.check_quota({'rateLimits':limit})
    from verify_runtime import deny_request
    with pytest.raises(a.v2.Blocked):deny_request('tool/call',{})

def test_wrong_arguments_and_outputs():
    with closing(NewsTools(24)) as tools:
        args=backend.count_scope(PUBLIC[2])
        with pytest.raises(a.Refused):a.analytics(tools,dict(args,tool='count_news',status='Draft'),args)
        with patch.object(tools,'count_news',return_value=dict(args,end_date_exclusive=args['end_date'],count=True,visible_records_with_unknown_date=0)):
            with pytest.raises(a.Refused):a.analytics(tools,dict(args,tool='count_news'),args)
        with pytest.raises(a.Refused):
            a.run(tools,PUBLIC[0],lambda *_:dict(delegate='Analytics',goals=['count']),False,[])
        for value,key in [('999 invoices','T1E1'),('139 invoices','E999')]:
            seq=iter([dict(tasks=[dict(part=PUBLIC[0],delegate='Research',goals=['measurement'])]),
                      dict(tool='search_news',query='automated invoice processing'),
                      dict(tool='cite',claims=[dict(field='measurement',value=value,evidence=key)])])
            with pytest.raises(a.Refused):a.run(tools,PUBLIC[0],lambda *_:next(seq),False,[])

def test_separate_sessions():
    app,token=create(24,18666,False)
    other,other_token=create(42,18667,False)
    def post(client,port,path,data):
        origin='http://127.0.0.1:'+str(port)
        return client.post(path,base_url=origin,json=data,headers={'Origin':origin})
    client=app.test_client()
    assert post(client,18666,'/open',token).status_code==200
    assert post(client,18666,'/api/ask',dict(question=PUBLIC[0],engine='sol')).status_code==403
    second=other.test_client()
    assert post(second,18667,'/open',token).status_code==403
    second.set_cookie('news_18667',client.get_cookie('news_18666',domain='127.0.0.1').value,domain='127.0.0.1')
    assert post(second,18667,'/api/overview',{}).status_code==403
    assert post(second,18667,'/open',other_token).status_code==200
    assert post(second,18667,'/api/overview',{}).json['employee']==42

def test_right_value_wrong_article():
    q=PUBLIC[1]
    with closing(NewsTools(24)) as tools:
        rows=a.research(tools,dict(tool='search_news',query='تحليل سجلات الطقس المحاكية'),False)
        parts=backend.plan(q)
        cards,pool=a.project(q,parts,rows)
        wrong=next(k for k,(_,item) in cards.items() if 'طقس' not in item['title'] and item['facts'].get('location')=='الشارقة')
        reply=dict(tool='cite',claims=[dict(field='location',value='الشارقة',evidence=wrong)])
        with pytest.raises(a.Refused):a.verify_claims(q,parts,pool,cards,['location'],reply)

def test_sdk_boundary():
    import site
    from types import SimpleNamespace as NS
    site.addsitedir(str(a.SDK))
    from openai_codex import Thread,ApprovalMode,ExternalMessage
    def wire(data):
        return NS(model_dump=lambda **kwargs:data)
    client=Mock()
    limits=NS(root={'rateLimits':{'primary':{'usedPercent':15}}})
    started=dict(thread=dict(id='test',ephemeral=True,modelProvider='openai'),
        sandbox=dict(type='readOnly',networkAccess=False),instructionSources=[],approvalPolicy='never',
        serviceTier='default',modelProvider='openai',model=a.v2.MODEL)
    started['isolatedDynamicTools']=True
    client.request.side_effect=lambda method,*args,**kw:NS(root=started) if method=='thread/start' else limits
    sol=a.Sol(client,'test-only',{'Sol':a.v2.MODEL})
    sol.routing=a.routes(sol.catalog,'all-sol')
    response=NS(usage=wire({'total':{'inputTokens':100,'cachedInputTokens':30,'outputTokens':12}}),
        status=NS(value='completed'),items=[wire({'type':'agentMessage'})],final_response=json.dumps(dict(tasks=[dict(delegate='Research',part=PUBLIC[0],goals=['measurement'])])))
    with patch.object(Thread,'turn') as mocked,patch.object(a,'collect',return_value=response):
        assert a.tasks(PUBLIC[0],sol('Orchestrator',{'question':PUBLIC[0]}))[0]['delegate']=='Research'
        assert isinstance(mocked.call_args.args[0],ExternalMessage)
        assert mocked.call_args.kwargs['approval_mode']==ApprovalMode.deny_all
        assert sol.calls[0]['cachedInputTokens']==30
        started['sandbox']['networkAccess']=True
        with pytest.raises(a.Refused):sol('Orchestrator',{'question':PUBLIC[0]})
        mocked.assert_called_once()
        started['sandbox']['networkAccess']=False
        response.items=[wire({'type':'commandExecution'})]
        with pytest.raises(a.v2.Blocked):sol('Orchestrator',{'question':PUBLIC[0]})

def test_stopped_no_retry_no_secret(tmp_path):
    from contextlib import contextmanager
    @contextmanager
    def fail_session(confirmed):
        cb=Mock(side_effect=ValueError('SENSITIVE_TEST_CANARY'))
        cb.catalog=dict(a.APPROVED_MODELS)
        cb.calls=[]
        yield cb
    with patch.object(a,'session',fail_session),patch.object(a,'HERE',tmp_path),closing(NewsTools(24)) as t:
        pilot=a.Pilot(True)
        for _ in range(2):
            with pytest.raises(a.Refused):pilot.answer(t,PUBLIC[0],False,Mock())
        record,=pilot.folder.glob('*.json')
        text=record.read_text(encoding='utf8')
        assert 'SENSITIVE_TEST_CANARY' not in text and json.loads(text)['status']=='blocked'

def test_api_agent_path(tmp_path):
    from contextlib import contextmanager
    @contextmanager
    def fake(confirmed):
        cb=Mock(side_effect=[dict(tasks=[dict(part=PUBLIC[2],delegate='Analytics',goals=['count'])]),
                            dict(tool='count_news',**backend.count_scope(PUBLIC[2])),
                            dict(tool='cite',claims=[dict(evidence='A1',field='count',value='22')])])
        cb.catalog=dict(a.APPROVED_MODELS)
        cb.calls=[]
        yield cb
    with patch.object(a,'session',fake),patch.object(a,'HERE',tmp_path):
        pilot=a.Pilot(True,3)
        app,token=create(24,18790,False,pilot)
        client=app.test_client()
        def post(route,data):
            origin='http://127.0.0.1:18790'
            return client.post(route,json=data,base_url=origin,headers={'Origin':origin})
        assert post('/open',token).status_code==200
        assert post('/api/ask',dict(engine='sol',question='private request')).status_code==409
        data=dict(question=PUBLIC[2])
        assert post('/api/ask',data).json['audit']['count']==22
        assert post('/api/ask',data).status_code==200
        assert pilot.remaining==3
        with closing(NewsTools(24)) as tools:
            pilot.answer(tools,PUBLIC[2],False,EvidenceAgent().check)
        assert pilot.remaining==0
        with closing(NewsTools(42)) as t,pytest.raises(a.Refused):
            pilot.answer(t,PUBLIC[2],False,Mock())

@pytest.mark.parametrize('misrouted',[None,'summary','measurement','date','location'])
def test_snapshot_and_mixed_delegation(tmp_path,misrouted):
    from quality import fixture
    path,cases=fixture(tmp_path)
    with patch.object(a.news_tools,'DB',path),closing(NewsTools(24)) as tools:
        with pytest.raises(a.Refused):a.Pilot(True)
        q,refs=cases[-1]
        en=cases[0][0]
        sql=q[len(en)+1:]
        with patch.object(a,'session') as start,patch.object(a,'HERE',tmp_path):
            start.return_value.__enter__.return_value.catalog=dict(a.APPROVED_MODELS)
            pilot=a.Pilot(True,approved_sha256=a.digest(path))
            pilot.check_archive()
            pilot.approved='0'*64
            with pytest.raises(a.Refused):pilot.check_archive()
        with pytest.raises(a.Refused):a.scope(tools,'RESTRICTED_CANARY')
        events=[]
        def script(role,data):
            if role=='Orchestrator':
                return dict(tasks=[dict(part=en,delegate='Research',goals=['measurement']),
                                   dict(part=sql,delegate='Research' if misrouted else 'Analytics',goals=[misrouted] if misrouted else ['count'])])
            if role=='Analytics':return dict(tool='count_news',status='Published',start_date='2027-01-01',end_date='2027-02-01')
            if role=='Research':return dict(tool='search_news',query='coral gardens')
            return dict(tool='cite',claims=[dict(field='measurement',evidence='T1E1',value=refs[0][1]),
                                           dict(field='count',evidence='A2',value='2')])
        with patch.object(backend,'plan',side_effect=AssertionError),patch.object(backend,'resolve',side_effect=AssertionError):
            result=a.run(tools,q,checked_contract(script),False,events)
        answer=EvidenceAgent().check(tools,result)
        assert ('effective_tasks' in events[0])==bool(misrouted)
        if misrouted:
            assert events[0]['plan']['tasks'][1]['delegate']=='Research'
            assert events[0]['effective_tasks'][1]['delegate']=='Analytics'
        assert answer['audits'][0]['count']==2 and '[SQL-97001]' in answer['answer']
        assert 'CANARY' not in str(events)
        ar=cases[1][0]
        events=[]
        sequence=iter([dict(tasks=[dict(part=ar,delegate='Research',goals=['location'])]),
           dict(tool='search_news',query='فريق البيئة'),dict(tool='search_again',claims=[]),
           dict(tool='search_news',query='أشجار المانغروف'),
           dict(tool='cite',claims=[dict(field='location',value='الشارقة',evidence='T1E1')])])
        answer=EvidenceAgent().check(tools,a.run(tools,ar,checked_contract(lambda *_:next(sequence)),False,events))
        assert '[SQL-97002]' in answer['answer'] and sum(e.get('tool')=='search_news' for e in events)==2
        a.scope(tools,cases[2][0])

def test_stopped_mode_and_denied_inputs():
    pilot=Mock(stopped=True,remaining=0)
    app,token=create(24,18809,False,pilot)
    client=app.test_client()
    origin='http://127.0.0.1:18809'
    def post(path,data):return client.post(path,json=data,base_url=origin,headers={'Origin':origin})
    assert post('/open',token).status_code==200
    mode=post('/api/overview',{}).json
    assert mode['unavailable'] and not mode['sol']
    with closing(NewsTools(42)) as tools:
        for q in ['show drafts','show confidential news','news 1234567','archive@news.com','اعرض المسودات']:
            with pytest.raises(a.Refused):a.scope(tools,q)

def test_host_check_install_order_and_no_implicit_live(monkeypatch):
    import quality,sys,subprocess
    calls=[]
    def fake(command,**kwargs):
        calls.append(command)
        if command[0]=='npm.cmd':raise subprocess.CalledProcessError(1,command)
    monkeypatch.setattr(subprocess,'run',fake)
    monkeypatch.setattr(sys,'argv',['quality.py','--install-checks','--live'])
    with pytest.raises(SystemExit):quality.main()
    assert not calls
    monkeypatch.setattr(sys,'argv',['quality.py','--install-checks'])
    with pytest.raises(subprocess.CalledProcessError):quality.main()
    assert calls[-2][-1]=='check' and '--ignore-scripts' in calls[-1]

def test_conflict_diagnostic_preserves_denial(tmp_path):
    from contextlib import contextmanager
    from werkzeug.exceptions import Conflict
    from quality import pilot_run
    @contextmanager
    def simulated(confirmed):
        def decide(role,data):
            assert role=='Orchestrator'
            decide.calls.append(dict(role=role,stage='json_decoded'))
            return dict(tasks=[dict(part='UNTRUSTED_CANARY',delegate='Research',goals=['location'])])
        decide.catalog={"Sol":a.v2.MODEL}
        decide.calls=[]
        yield decide
    with patch.object(a,'session',simulated),patch.object(a,'HERE',tmp_path),patch('frameworks.enable_local_tracing',return_value=None):
        with pytest.raises(Conflict):pilot_run(tmp_path)
    report=json.loads((tmp_path/'live_failure.json').read_text())
    assert report['check']=='part_not_verbatim' and report['role']=='Orchestrator'
    assert report['location'].startswith('tasks:') and report['stage']=='json_decoded'
    record=tmp_path/'runs'/report['trace_dir']/report['file']
    for path in (record,tmp_path/'live_failure.json'):
        assert 'UNTRUSTED_CANARY' not in path.read_text(encoding='utf8')

def test_metric_worker_windows_loop_and_network_guard():
    import subprocess,sys
    subprocess.run([sys.executable,'-B','-c',"""
import asyncio, socket, frameworks
from unittest.mock import patch
def exercise(folder,runner):
    frameworks.protect()
    assert runner.run(asyncio.sleep(0,result=42))==42
    for event in ('socket.connect','socket.getaddrinfo','socket.sendto'):
        try: frameworks.sys.audit(event)
        except PermissionError: continue
        raise AssertionError(event)
with patch.object(frameworks,'_evaluate',exercise):
    frameworks.evaluate(None)
"""],check=True,cwd=a.HERE)


def checked_contract(script):
    from jsonschema import Draft202012Validator
    def check(role,data):
        schema=a.output_schema(role,data)
        Draft202012Validator.check_schema(schema)
        assert len(a.v2.json_text(data).encode())<=a.v2.MAX_PAYLOAD_BYTES
        reply=script(role,data)
        Draft202012Validator(schema).validate(reply)
        return reply
    return check

@pytest.mark.parametrize('role',['Research','Analytics'])
@pytest.mark.parametrize('field',['measurement','location','date','summary','count'])
def test_delegate_schema_agrees_with_validator(role,field):
    from jsonschema import Draft202012Validator
    q='What is the article date?'
    plan=dict(tasks=[dict(delegate=role,goals=[field],part=q)])
    allowed=field in a.FIELDS[role]
    assert Draft202012Validator(a.SCHEMA['Orchestrator']).is_valid(plan)==allowed
    if allowed:assert a.tasks(q,plan)==plan['tasks']
    else:
        with pytest.raises(a.Refused):a.tasks(q,plan)

def test_evidence_missing_and_untrusted_card(tmp_path):
    from quality import fixture
    from jsonschema import Draft202012Validator
    path,cases=fixture(tmp_path)
    q=next(q for q,refs in cases if not refs)
    events=[]
    def script(role,data):
        if role=='Orchestrator':return dict(tasks=[dict(delegate='Research',goals=['measurement'],part=q)])
        if role=='Research':return dict(tool='search_news',query='coral gardens')
        assert role=='Evidence' and data['evidence']=={}
        schema=Draft202012Validator(a.output_schema(role,data))
        assert not schema.is_valid(dict(tool='cite',claims=[]))
        return dict(tool='abstain',claims=[])
    with patch.object(a.news_tools,'DB',path),closing(NewsTools(24)) as t:
        with pytest.raises(a.Unsupported):a.run(t,q,checked_contract(script),False,events)
        assert events[-1]['tool']=='abstain'
        assert events[1]['output'] and events[2]['context']=={}

def test_specialist_schema_limits():
    from jsonschema import Draft202012Validator
    for role,request in [('Research',dict(tool='search_news',query='new report',employee_id=42)),
                         ('Research',dict(tool='search_news',query='a;ls')),
                         ('Analytics',dict(tool='count_news',start_date='January',end_date='2027-02-01',status='Published')),
                         ('Analytics',dict(tool='count_news',start_date='2027-01-01',end_date='2027-02-01',status='Confidential'))]:
        assert not Draft202012Validator(a.SCHEMA[role]).is_valid(request)
    payload=dict(tasks=[dict(goals=['measurement'])],evidence={'T1E1':{}},can_search_again=False)
    schema=Draft202012Validator(a.output_schema('Evidence',payload))
    assert not schema.is_valid(dict(tool='search_again',claims=[]))
    for key,field in [('T1E1','count'),('T9E9','measurement')]:
        assert not schema.is_valid(dict(tool='cite',claims=[dict(evidence=key,field=field,value='0')]))
