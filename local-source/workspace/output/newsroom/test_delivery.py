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
    two=row('fixture-b','Luna')
    catalog=a.resolve_catalog([sol,one])
    assert set(a.routes(catalog,'all-sol').values())=={a.v2.MODEL}
    assert a.routes(catalog,'specialists')==dict(Orchestrator=a.v2.MODEL,Research=one['model'],
        Analytics=one['model'],Evidence=one['model'])
    for unusable in ([],[dict(one,hidden=True)],[dict(one,inputModalities=['image'])],
                     [dict(one,supportedReasoningEfforts=[])],[dict(one,model='fixture-other')]):
        with pytest.raises(a.Refused):a.routes(a.resolve_catalog([sol,two,*unusable]),'specialists')
    with pytest.raises(a.Refused):a.resolve_catalog([one,two])

def test_sdk_overload_stops_before_retry():
    site.addsitedir(str(a.SDK))
    from openai_codex.generated.v2_all import ErrorNotification
    error=ErrorNotification.model_validate(dict(threadId='t',turnId='u',willRetry=True,
        error=dict(message='SENSITIVE_DIAGNOSTIC',codexErrorInfo='serverOverloaded')))
    def stream():
        yield SimpleNamespace(method='error',payload=error)
        pytest.fail('Continued retry stream')
    log={}
    with pytest.raises(a.Refused) as err:a.collect(SimpleNamespace(id='u',stream=stream),log)
    assert err.value.check=='sdk_error_event'
    assert log==dict(reason='serverOverloaded',stage='provider_error',will_retry=True)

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
        if specialists:ids.update(Terra='gpt-6.1-terra')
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
