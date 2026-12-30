"""Final delivery regression checks. No inference."""
from contextlib import closing,contextmanager
from unittest.mock import Mock,patch
import pytest
import app,sol_agents as a

@pytest.mark.parametrize('question',[
    'How many articles were published in November 2026?',
    'Could you please tell me how many articles were published in November 2026?',
    'كم عدد الأخبار المنشورة في نوفمبر ٢٠٢٦؟'])
def test_count_avoids_model(question):
    pilot=Mock()
    pilot.answer.side_effect=AssertionError('Unexpected inference')
    result=app.Orchestrator(24,False,pilot).run('ask',dict(question=question,engine='sol'))
    assert result['audit']['count']==22 and result['supported']
    assert result['execution']['model_calls']==0
    pilot.answer.assert_not_called()

def test_request_refusal_recoverable(tmp_path):
    @contextmanager
    def session(confirmed):
        decide=Mock(side_effect=a.Refused())
        decide.catalog={'Sol':a.v2.MODEL,'Terra':'gpt-6.1-terra'}
        decide.calls=[]
        yield decide
    with patch.object(a,'session',session),patch.object(a,'HERE',tmp_path),closing(app.NewsTools(24)) as tools:
        pilot=a.Pilot(True)
        with pytest.raises(a.Refused):pilot.answer(tools,'private request',False,Mock())
        assert not pilot.stopped and pilot.remaining==18
        question='How many invoices were in the automated invoice processing pilot?'
        with pytest.raises(a.Refused) as first:pilot.answer(tools,question,False,Mock())
        assert first.value.check=='evidence_rejected' and not pilot.stopped
        remaining=pilot.remaining
        with pytest.raises(a.Refused):pilot.answer(tools,question,False,Mock())
        assert pilot.remaining==remaining-1 and not pilot.stopped

def test_session_and_favicon():
    one,_=app.create(24,18841,False)
    two,_=app.create(24,18841,False)
    # Each launch has its own cookie secret and conversation identifier.
    def overview(application):
        client=application.test_client()
        assert client.get('/favicon.ico',base_url='http://127.0.0.1:18841').status_code==200
    overview(one);overview(two)
    assert app.Orchestrator(24,False).history_id!=app.Orchestrator(24,False).history_id
