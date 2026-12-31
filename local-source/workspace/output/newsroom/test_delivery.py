"""No inference. Protocol fixtures and negative controls for the delivery gate."""
from types import SimpleNamespace
from unittest.mock import Mock,patch
import json,site
import pytest
import app,quality,audit_holdout
from app import sol_agents as a

def row(name,label):
    return dict(model=name,displayName=label,hidden=False,inputModalities=['text'],
                supportedReasoningEfforts=[{'reasoningEffort':'low'}])

def test_catalog_is_not_a_fallback():
    sol=row(a.v2.MODEL,'Sol')
    one=row('gpt-6.1-terra','Terra')
    two=row('gpt-6-luna','Luna')
    catalog=a.resolve_catalog([sol,one,two])
    assert set(a.routes(catalog,'all-sol').values())=={a.v2.MODEL}
    assert a.routes(catalog,'specialists')==dict(Orchestrator=a.v2.MODEL,Research=one['model'],
        Analytics='gpt-6-luna',Evidence=one['model'])
    for unusable in ([],[dict(two,hidden=True)],[dict(two,model='fixture-b')],
                     [dict(two,inputModalities=['image'])],[dict(two,supportedReasoningEfforts=[])],
                     [two,two],[dict(two,model='gpt-5.6-luna')]):
        with pytest.raises(a.Refused):a.routes(a.resolve_catalog([sol,one,*unusable]),'specialists')
    with pytest.raises(a.Refused):a.routes(dict(catalog,Luna=one['model']),'specialists')
    for unusable in ([],[dict(one,hidden=True)],[dict(one,inputModalities=['image'])],
                     [dict(one,supportedReasoningEfforts=[])],[dict(one,model='fixture-other')]):
        with pytest.raises(a.Refused):a.routes(a.resolve_catalog([sol,two,*unusable]),'specialists')
    with pytest.raises(a.Refused):a.resolve_catalog([one,two])

def test_analytics_pins_luna_on_thread_and_turn():
    site.addsitedir(str(a.SDK))
    from openai_codex import Thread
    client=Mock()
    started=dict(thread=dict(id='fake',ephemeral=True,modelProvider='openai'),
                 model='gpt-6-luna',modelProvider='openai',approvalPolicy='never',
                 sandbox=dict(type='readOnly',networkAccess=False),instructionSources=[])
    started['isolatedDynamicTools']=True
    client.request.return_value=SimpleNamespace(root=started)
    agent=a.Sol(client,'test',dict(a.APPROVED_MODELS))
    agent.routing=a.routes(agent.catalog,'specialists')
    reply=SimpleNamespace(status=SimpleNamespace(value='completed'),usage=None,items=[],
        final_response='{"tool":"count_news","status":"Published","start_date":"2026-11-01","end_date":"2026-12-01"}')
    with patch.object(a,'quota'),patch.object(Thread,'turn') as turn,patch.object(a,'collect',return_value=reply):
        assert agent('Analytics',{})['tool']=='count_news'
        method,params=client.request.call_args.args
        assert method=='thread/start' and params['model']==turn.call_args.kwargs['model']=='gpt-6-luna'
        assert params['isolatedDynamicTools'] is True and params['dynamicTools']==params['environments']==[]
        assert params['developerInstructions']
        assert agent.calls[0]['isolated_dynamic_tools'] is True
        for unconfirmed in (None,False,1):
            started['isolatedDynamicTools']=unconfirmed
            with pytest.raises(a.Refused) as error:agent('Analytics',{})
            assert error.value.check=='thread_isolation_unconfirmed'
        started['isolatedDynamicTools']=True
        assert agent.calls[0]['sdk_thread_model']=='gpt-6-luna'
        started['model']='gpt-6.1-terra'
        with pytest.raises(a.Refused) as error:agent('Analytics',{})
        assert error.value.check=='provider_model_changed'
        turn.assert_called_once()

def test_metadata_only_reads_all_pages_without_inference(capsys):
    from contextlib import contextmanager
    from specialist_check import catalog_only
    site.addsitedir(str(a.SDK))
    client=Mock()
    client.model_list.return_value={'data':[row(a.v2.MODEL,'Sol'),row('gpt-6.1-terra','Terra')],'nextCursor':'page2'}
    client.request.return_value={'data':[row('gpt-6-luna','PRIVATE_CANARY')]}
    @contextmanager
    def metadata():
        yield client,None
    with patch.object(a,'_authenticated_client',metadata),patch.object(a.v2,'as_wire',lambda x:x):
        catalog_only()
        output=capsys.readouterr().out
        assert 'Luna (gpt-6-luna): compatible' in output and 'PRIVATE_CANARY' not in output
        assert client.request.call_args.args==('model/list',{'cursor':'page2','includeHidden':False})
        client.request.return_value={'data':[]}
        with pytest.raises(SystemExit,match='No fallback'):catalog_only()
        assert 'not_listed' in capsys.readouterr().out
    assert all(call.args[0]!='thread/start' for call in client.request.call_args_list)

@pytest.mark.parametrize('status,code,category',[
    (503,'provider_failure','provider_failure'),(429,'usage_limit','usage_limit'),
    (200,'PRIVATE_CANARY','unexpected_response')])
def test_live_failure_is_sanitized(tmp_path,status,code,category):
    from contextlib import contextmanager
    @contextmanager
    def simulated(confirmed):
        yield SimpleNamespace(catalog=dict(a.APPROVED_MODELS))
    original=app.Orchestrator.run
    def respond(self,action,data):
        if action=='ask' and data['question'].startswith('How many specimens'):
            return dict(engine='local',error=code,answer='PRIVATE_CANARY'),status
        return original(self,action,data)
    with patch.object(a,'session',simulated),patch.object(a,'HERE',tmp_path),patch.object(
            app.Orchestrator,'run',respond),patch('frameworks.enable_local_tracing',return_value=None):
        with pytest.raises(RuntimeError,match=f'HTTP {status}'):
            quality.pilot_run(tmp_path,'specialists')
    data=(tmp_path/'live_failure.json').read_text()
    assert 'PRIVATE_CANARY' not in data
    report=json.loads(data)
    assert (report['http_status'],report['engine'],report['category'])==(status,'local',category)

def sdk_error(reason,will_retry=True):
    from openai_codex.generated.v2_all import ErrorNotification
    error=ErrorNotification.model_validate(dict(threadId='t',turnId='u',willRetry=will_retry,
        error=dict(message='SENSITIVE_DIAGNOSTIC',codexErrorInfo=reason)))
    return SimpleNamespace(method='error',payload=error)

@pytest.mark.parametrize('reason,expected',[
    ('serverOverloaded','serverOverloaded'),
    ({'responseStreamDisconnected':{'httpStatusCode':None}},'responseStreamDisconnected'),
])
def test_sdk_recovers_once_on_the_same_turn(reason,expected):
    site.addsitedir(str(a.SDK))
    from openai_codex.generated.v2_all import TurnCompletedNotification,ItemCompletedNotification
    item=ItemCompletedNotification.model_validate(dict(threadId='t',turnId='u',
          completedAtMs=1,item=dict(id='i',type='agentMessage',text='recovered')))
    done=TurnCompletedNotification.model_validate(dict(threadId='t',turn=dict(id='u',items=[],status='completed')))
    def stream():
        yield sdk_error(reason)
        yield SimpleNamespace(method='item/completed',payload=item)
        yield SimpleNamespace(method='turn/completed',payload=done)
    log={}
    assert a.collect(SimpleNamespace(id='u',stream=stream),log).final_response=='recovered'
    assert log==dict(stage='provider_recovery',stream_recovery=expected)

@pytest.mark.parametrize('reason,will_retry,prior,allow_recovery,check',[
    ('serverOverloaded',False,[],True,'sdk_error_event'),
    ('serverOverloaded',True,['retry'],True,'sdk_error_event'),
    ('serverOverloaded',True,[],False,'sdk_error_event'),
    ('serverOverloaded',True,['answer'],True,'sdk_error_event'),
    ({'responseStreamDisconnected':{'httpStatusCode':429}},True,[],True,'sdk_error_event'),
    ('usageLimitExceeded',True,[],True,'sdk_error_event'),
    ('unauthorized',True,[],True,'sdk_error_event'),
    ('serverOverloaded',True,['retry','rerouted'],True,'provider_model_changed'),
])
def test_sdk_rejects_recovery_outside_policy(reason,will_retry,prior,allow_recovery,check):
    site.addsitedir(str(a.SDK))
    def stream():
        for step in prior:
            if step=='retry':
                yield sdk_error('serverOverloaded')
            elif step=='answer':
                yield SimpleNamespace(method='item/agentMessage/delta',payload=None)
            else:
                yield SimpleNamespace(method='model/rerouted',payload=None)
        yield sdk_error(reason,will_retry)
        pytest.fail('Read past a blocked SDK event')
    log={}
    with pytest.raises(a.Refused) as err:
        a.collect(SimpleNamespace(id='u',stream=stream),log,allow_recovery=allow_recovery)
    assert err.value.check==check
    assert 'SENSITIVE_DIAGNOSTIC' not in str(log)
    assert ('stream_recovery' in log)==('retry' in prior)

@pytest.mark.parametrize('unexpected_item',[False,True])
def test_mixed_specialists_recover_from_sol_overload(tmp_path,unexpected_item):
    from contextlib import contextmanager
    from openai_codex import Thread
    from openai_codex.generated.v2_all import TurnCompletedNotification,ItemCompletedNotification
    from specialist_check import failed_conditions
    path,cases=quality.fixture(tmp_path)
    question,refs=cases[-1]
    research=cases[0][0]
    analytics=question[len(research)+1:]
    replies=[
        dict(tasks=[dict(delegate='Research',part=research,goals=['measurement']),
                    dict(delegate='Analytics',part=analytics,goals=['count'])]),
        dict(tool='search_news',query='coral gardens'),
        dict(tool='count_news',status='Published',start_date='2027-01-01',end_date='2027-02-01'),
        dict(tool='cite',claims=[
            dict(evidence='T1E1',field='measurement',value=refs[0][1]),
            dict(evidence='A2',field='count',value='2')]),
    ]
    models=[]
    def turn(_thread,_message,*,model,**kwargs):
        index=len(models)
        models.append(model)
        turn_id=str(index)
        item=ItemCompletedNotification.model_validate(dict(threadId='t',turnId=turn_id,
            completedAtMs=1,item=dict(id='i',type='agentMessage',text=json.dumps(replies[index]))))
        done=TurnCompletedNotification.model_validate(dict(threadId='t',
            turn=dict(id=turn_id,items=[],status='completed')))
        def stream():
            if index==0:
                error=sdk_error('serverOverloaded')
                error.payload.turn_id=turn_id
                yield error
            if index==2 and unexpected_item:
                plan=ItemCompletedNotification.model_validate(dict(threadId='t',turnId=turn_id,
                    completedAtMs=2,item=dict(id='plan',type='plan',text='CANARY')))
                yield SimpleNamespace(method='item/completed',payload=plan)
            yield SimpleNamespace(method='item/completed',payload=item)
            yield SimpleNamespace(method='turn/completed',payload=done)
        return SimpleNamespace(id=turn_id,stream=stream)

    client=Mock()
    def thread_start(method,params,*,response_model):
        assert method=='thread/start' and params['isolatedDynamicTools'] is True
        assert params['dynamicTools']==params['environments']==[]
        return response_model.model_validate(dict(isolatedDynamicTools=True,
            thread=dict(id='t',ephemeral=True,modelProvider='openai'),
            model=params['model'],modelProvider='openai',approvalPolicy='never',
            sandbox=dict(type='readOnly',networkAccess=False),instructionSources=[]))
    client.request.side_effect=thread_start
    @contextmanager
    def simulated(confirmed):
        assert confirmed is True
        yield a.Sol(client,'test-only',dict(a.APPROVED_MODELS))

    original_create=app.create
    def keyword_app(employee,port,semantic,pilot):
        return original_create(employee,port,False,pilot)
    with patch.object(a,'session',simulated),patch.object(a,'HERE',tmp_path),patch.object(
            a,'quota'),patch.object(Thread,'turn',turn),patch.object(app,'create',keyword_app),patch(
            'frameworks.enable_local_tracing',return_value=None):
        if unexpected_item:
            with pytest.raises(RuntimeError,match='HTTP 503'):
                quality.pilot_run(tmp_path,'specialists',(path,[(question,refs)]))
            diagnostic=(tmp_path/'live_failure.json').read_text()
            assert 'CANARY' not in diagnostic
            info=json.loads(diagnostic)
            assert info['role']=='Analytics'
            assert info['item_rejection']==dict(reason='unexpected_item_type',item_type='plan')
            assert models==['gpt-6.2-sol','gpt-6.1-terra','gpt-6-luna']
            return
        report=quality.pilot_run(tmp_path,'specialists',(path,[(question,refs)]))
    row,=json.loads((tmp_path/'live.json').read_text(encoding='utf8'))
    assert row['trace']['calls'][0]['stream_recovery']=='serverOverloaded'
    assert client.request.call_count==4
    assert models==['gpt-6.2-sol','gpt-6.1-terra','gpt-6-luna','gpt-6.1-terra']
    assert failed_conditions(report,row,a.routes(a.APPROVED_MODELS,'specialists'))==[]


@pytest.mark.parametrize('items,expected',[
    ([{'type':'functionCallOutput','name':a.v2.EXTERNAL_NAME,'output':'CANARY'}],
     {'reason':'external_output_mismatch','item_type':'functionCallOutput','output_shape':'text'}),
    ([{'type':'functionCallOutput','name':a.v2.EXTERNAL_NAME,'output':[{'text':'CANARY'}]}],
     {'reason':'external_output_mismatch','item_type':'functionCallOutput','output_shape':'content_list'}),
    ([{'type':'functionCallOutput','name':'CANARY','output':'approved'}],
     {'reason':'external_name_mismatch','item_type':'functionCallOutput','output_shape':'text'}),
    ([{'type':'functionCallOutput','name':a.v2.EXTERNAL_NAME,'output':'approved','isSteer':True}],
     {'reason':'unexpected_external_steer','item_type':'functionCallOutput','output_shape':'text'}),
    ([{'type':'functionCallOutput','name':a.v2.EXTERNAL_NAME,'output':'approved'}]*2,
     {'reason':'repeated_external_delivery','item_type':'functionCallOutput'}),
    ([{'type':'CANARY'}],{'reason':'unexpected_item_type','item_type':'unknown'}),
])
def test_item_rejection_reports_only_static_metadata(items,expected):
    def wrap(item):
        return SimpleNamespace(model_dump=lambda **kw:item)
    wire=list(map(wrap,items))
    with pytest.raises(a.v2.Blocked):a.v2.validate_items(wire,'approved')
    assert a.item_rejection(wire,'approved')==expected

@pytest.mark.parametrize('unsafe',[False,True])
def test_analytics_probe_uses_one_luna_turn_and_keeps_guard(tmp_path,capsys,unsafe):
    from contextlib import contextmanager
    from openai_codex import Thread
    import specialist_check
    client=Mock()
    def wire(data):
        return SimpleNamespace(model_dump=lambda **kw:data)
    def thread_start(method,params,*,response_model):
        assert method=='thread/start' and params['isolatedDynamicTools'] is True
        assert params['dynamicTools']==params['environments']==[]
        return response_model.model_validate(dict(isolatedDynamicTools=True,
            thread=dict(id='test',ephemeral=True,modelProvider='openai'),
            model=params['model'],modelProvider='openai',approvalPolicy='never',
            sandbox=dict(type='readOnly',networkAccess=False),instructionSources=[]))
    client.request.side_effect=thread_start
    @contextmanager
    def simulated(confirmed):
        assert confirmed is True
        yield a.Sol(client,'test',dict(a.APPROVED_MODELS))
    turn=SimpleNamespace(status=SimpleNamespace(value='completed'),usage=None,
        items=[wire(dict(type='commandExecution',command='CANARY'))] if unsafe else [],
        final_response='{"tool":"count_news","status":"Published","start_date":"2026-11-01","end_date":"2026-12-01"}')
    with patch.object(specialist_check,'session',simulated),patch.object(specialist_check,'HERE',tmp_path),patch.object(
            a,'quota'),patch.object(Thread,'turn') as request,patch.object(a,'collect',return_value=turn):
        if unsafe:
            with pytest.raises(SystemExit) as error:specialist_check.probe_analytics()
            assert error.value.code==1
        else:
            specialist_check.probe_analytics()
    request.assert_called_once()
    assert request.call_args.kwargs['model']==client.request.call_args.args[1]['model']=='gpt-6-luna'
    assert 'invoice pilot' in request.call_args.args[0].content
    rendered=capsys.readouterr().out
    assert 'CANARY' not in rendered
    record=json.loads(rendered.removeprefix('Analytics probe: '))
    assert record['sdk_thread_model']=='gpt-6-luna' and record['isolated_dynamic_tools'] is True
    if unsafe:
        assert record['stage']=='item_validation'
        assert record['item_rejection']==dict(reason='unexpected_item_type',item_type='commandExecution')
    else:
        assert (record['status'],record['stage'],record['count'])==('passed','json_decoded',22)
    assert not list(tmp_path.iterdir())


def test_sdk_success_stream():
    site.addsitedir(str(a.SDK))
    from openai_codex.generated.v2_all import TurnCompletedNotification,ItemCompletedNotification
    item=ItemCompletedNotification.model_validate(dict(threadId='t',turnId='u',
          completedAtMs=1,item=dict(id='i',type='agentMessage',text='ok')))
    done=TurnCompletedNotification.model_validate(dict(threadId='t',turn=dict(id='u',items=[],status='completed')))
    def stream():
        yield SimpleNamespace(method='item/completed',payload=item)
        yield SimpleNamespace(method='turn/completed',payload=done)
    assert a.collect(SimpleNamespace(id='u',stream=stream),{}).final_response=='ok'

@pytest.mark.parametrize('q',['Which city was the project in?','أين كان التقرير؟'])
def test_clarify_ends_before_tools(q):
    from contextlib import closing
    from jsonschema import validate
    plan=dict(tasks=[dict(delegate='Clarify',part=q,goals=[])])
    validate(plan,a.SCHEMA['Orchestrator'])
    with closing(app.NewsTools(24)) as t:
        decide=Mock(return_value=plan)
        with pytest.raises(a.Clarification):
            a.run(t,q,decide,False,[])
        decide.assert_called_once()
    with pytest.raises(a.Refused):a.tasks(q,{'tasks':plan['tasks']*2})

def test_integration_failure_blocks_holdout(tmp_path):
    result=dict(correct=0,cases=1,denials=3)
    def metric(*args,**kwargs):
        quality.save(tmp_path/'all-sol/frameworks.json',{'tools_scope':'live pilot'})
        return {'exit_code':0}
    with patch.object(audit_holdout,'live') as acceptance,patch.object(quality,'fixture',return_value=(None,[1])),patch.object(
        quality,'pilot_run',return_value=result) as runner,patch.object(quality,'execute',metric):
        state={}
        assert quality.delivery(tmp_path,state,{},'qa')==1
        assert state['holdout']=='not executed'
        runner.assert_called_once()
        acceptance.assert_not_called()

@pytest.mark.parametrize('specialists',[True,False])
def test_holdout_gate_requires_real_profile_results(tmp_path,specialists):
    profiles=[]
    def profile(folder,policy,development):
        profiles.append(policy)
        ids={'Sol':'fixture'}
        if specialists:ids.update(Terra='gpt-6.1-terra',Luna='gpt-6-luna')
        quality.save(folder/'catalog.json',{'verified':ids})
        quality.save(folder/'frameworks.json',{'tools_scope':'live pilot'})
        return dict(correct=1,cases=1,denials=3,calls=3)
    with patch.object(audit_holdout,'live',return_value={'success':True}) as acceptance,patch.object(
        quality,'fixture',return_value=(None,[1])),patch.object(quality,'pilot_run',profile),patch.object(
        quality,'execute',return_value={'exit_code':0}):
        assert quality.delivery(tmp_path,{}, {},'qa')==0
        assert profiles==(['all-sol','specialists'] if specialists else ['all-sol'])
        acceptance.assert_called_once()

def test_delivery_requires_spending_confirmation(monkeypatch):
    import sys
    monkeypatch.setattr(sys,'argv',['quality.py','--delivery'])
    with pytest.raises(SystemExit):quality.main()
