"""Offline search controls. No model service or independent holdout."""
from contextlib import closing
from unittest.mock import patch
import pytest
import app,retrieval as rag
from archive import BASE

@pytest.fixture(autouse=True)
def snapshot(monkeypatch):
    monkeypatch.setattr(app.news_tools,'DB',BASE)
    monkeypatch.setattr(rag,'_cached',None)

def test_denied_before_embeddings():
    with closing(app.NewsTools(999999)) as tools,patch.object(rag,'embed',side_effect=AssertionError):
        assert rag.search(tools,'news')==([],[])
        assert rag.local_document(tools,'Where was the training held?') is None

@pytest.mark.parametrize('employee',[24,42])
def test_published_only(employee):
    with closing(app.NewsTools(employee)) as tools:
        docs=rag.corpus(tools)
        assert len(docs)==63
        assert all(r['status']=='Published' and not r['quarantined'] and tools.get_article(r['news_id']) for r in docs)
        assert {r['news_id'] for r in docs}=={r['news_id'] for r in tools._authorized_rows() if r['status']=='Published'}

def test_cache_key_and_reauthorization():
    with closing(app.NewsTools(24)) as t,closing(app.NewsTools(42)) as editor,patch.object(
         rag.Index,'build') as build,patch.object(rag.Index,'rank',return_value=([0],[0])):
        rag.search(t,'test')
        rag.search(t,'test')
        assert build.call_count==1
        rag.search(editor,'test')
        assert build.call_count==2
        # Same identifier and employee, changed source. Never serve stale text.
        changed=[dict(r) for r in rag.corpus(editor)]
        changed[0]['content']+=' revised'
        with patch.object(rag,'corpus',return_value=changed),pytest.raises(PermissionError):
            rag.search(editor,'test')
        assert build.call_count==3
        with patch.object(t,'get_article',return_value=None),pytest.raises(PermissionError):
            rag.search(t,'test')

def test_competing_subject_and_output_check():
    with closing(app.NewsTools(24)) as t:
        rows=[t.get_article(r['news_id']) for r in rag.corpus(t)[:3]]
        task=dict(part='test question',goals=['location'])
        request=dict(tool='search_news',query='test')
        with patch.object(rag,'search',return_value=(rows,rows[:1])),patch.object(
                app.backend,'subject_score',side_effect=[2,1]):
            assert app.sol_agents.research(t,request,True,task)==rows[:2]
        with patch.object(rag,'search',return_value=(rows,[dict(rows[0],title='tampered')])):
            with pytest.raises(app.sol_agents.Refused):
                app.sol_agents.research(t,request,True)

def test_clauses():
    for text in ('public transport and public schools','تقرير المواصلات وتقرير المدارس'):
        assert len(rag.clauses(text))==2

def test_application_lexical_path():
    with closing(app.NewsTools(24)) as t,patch.object(rag,'embed',side_effect=AssertionError):
        result=app.ResearchAgent().answer(t,'How many invoices were in the automated invoice processing pilot?',True)
        assert result['route']=='published_keyword'
        assert app.EvidenceAgent().check(t,result)['supported']
        assert rag.local_document(t,'How many draft reports in November 2026?') is None

def test_keep_one_public_encoder_alive():
    import gc,weakref
    from news_agent import PUBLIC_MODELS
    class Encoder:pass
    rag.model.cache_clear()
    try:
        encoder=Encoder()
        ref=weakref.ref(encoder)
        with patch.dict(PUBLIC_MODELS,{rag.MODEL_NAME:encoder}):
            assert rag.model() is encoder
            del encoder
            gc.collect()
            assert ref() is not None and rag.model() is ref()
    finally:
        rag.model.cache_clear()
