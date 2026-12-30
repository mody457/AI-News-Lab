"""Run official local-only metrics in an isolated interpreter. No API provider configuration."""
import asyncio, json, os, sys, statistics
from pathlib import Path
from importlib import metadata

DEEP=('PlanQualityMetric','PlanAdherenceMetric','ToolCorrectnessMetric','ArgumentCorrectnessMetric',
      'TaskCompletionMetric','StepEfficiencyMetric','AnswerRelevancyMetric','FaithfulnessMetric')
RAG=('IDBasedContextPrecision','IDBasedContextRecall','ContextPrecision','ContextRecall','Faithfulness','FactualCorrectness')

def protect():
    os.environ.update(DEEPEVAL_TELEMETRY_OPT_OUT='YES',DEEPEVAL_DISABLE_DOTENV='1',RAGAS_DO_NOT_TRACK='true',
                      OTEL_SDK_DISABLED='true',HF_HUB_OFFLINE='1',DO_NOT_TRACK='1')
    # This process only consumes previously collected, sanitized local records.
    def offline(event,args):
        if event in ('socket.connect','socket.getaddrinfo','socket.sendto'):
            raise PermissionError('Network is disabled in metric workers')
    sys.addaudithook(offline)

def version(name,pin):
    try:return metadata.version(name)==pin
    except metadata.PackageNotFoundError:return False

def enable_local_tracing():
    """Only used by the dedicated live evaluation process. No network from Python.

    Codex communicates with its own checked app server over stdio. Only already
    approved public cases enter the tracing context. Never capture SDK objects.
    """
    target=Path(__file__).resolve().parent/'.qa/Lib/site-packages'
    if target.exists():sys.path.append(str(target))
    if not version('deepeval','4.3.3'):return None
    protect()
    from deepeval.tracing import observe,update_current_trace
    from deepeval.test_case import ToolCall
    def wrap(name,fn):
        # Keep runtime clients, raw service responses and DB handles out of spans.
        def action():
            return fn()
        action.__name__=name
        return observe()(action)()
    def trace(question,fn):
        def workflow():
            response,steps=fn()
            tools=[ToolCall(name=e['tool'],input_parameters=e.get('arguments',{}))
                   for e in steps if 'tool' in e]
            update_current_trace(input=question,output=response['answer'],tools_called=tools)
            return response
        return wrap('Newsroom',workflow)
    return trace,wrap

def tool_scores(rows):
    import deepeval.metrics as metrics
    from deepeval.test_case import LLMTestCase, ToolCall
    from deepeval.models import DeepEvalBaseLLM
    class NoProvider(DeepEvalBaseLLM):
        def load_model(self):return self
        def get_model_name(self):return 'offline-disabled'
        def generate(self,*args,**kwargs):raise PermissionError('No judge')
        async def a_generate(self,*args,**kwargs):raise PermissionError('No judge')
    # No available_tools (optimality judge), explanations or external telemetry.
    metric=metrics.ToolCorrectnessMetric(should_exact_match=True,include_reason=False,model=NoProvider())
    values=[]
    for sample in rows:
        calls=[ToolCall(name=s) for s in sample['tools']]
        expected=[ToolCall(name=s) for s in sample['expected_tools']]
        test=LLMTestCase(input=sample['question'],actual_output=sample['answer'],
                         tools_called=calls,expected_tools=expected)
        metric.measure(test)
        values.append(float(metric.score))
    return dict(score=statistics.mean(values),scores=values,n=len(values),scope='exact ordered tool names',
                available=[k for k in DEEP if hasattr(metrics,k)])

async def contexts(rows):
    from ragas import SingleTurnSample
    from ragas.metrics import IDBasedContextPrecision,IDBasedContextRecall
    from ragas.metrics import collections
    metrics=[IDBasedContextPrecision(),IDBasedContextRecall()]
    scores=[]
    for sample in rows:
        item=SingleTurnSample(retrieved_context_ids=sample['actual'],reference_context_ids=sample['reference'])
        scores.append([float(await m.single_turn_ascore(item)) for m in metrics])
    return dict(n=len(scores),scores=scores,precision=statistics.mean(s[0] for s in scores),
                recall=statistics.mean(s[1] for s in scores),available=[k for k in RAG[2:] if hasattr(collections,k)])

def evaluate(folder):
    # Windows asyncio builds its private wakeup socket pair using connect().
    # Initialize only the stdlib loop before the audit hook. All framework
    # imports and execution still run with every network operation denied.
    with asyncio.Runner() as runner:
        runner.get_loop()
        return _evaluate(folder,runner)

def _evaluate(folder,runner):
    protect()
    rows=[] if (folder/'live.json').exists() else json.loads((folder/'regression.json').read_text(encoding='utf8'))
    # Permit semantic escalation when the independently labelled sources are absent.
    docs=[dict(r,expected_tools=['search_lexical']+([] if set(r['reference'])<=set(r['keyword'][:5])
               else ['search_news'])) for r in rows if 'reference' in r]
    tools=docs
    if (folder/'live.json').exists():
        tools=json.loads((folder/'live.json').read_text(encoding='utf8'))
    if tools is not docs:docs=[r for r in tools if r.get("reference")]
    report={'tools_scope':'live pilot' if tools is not docs else 'local document regression',
            'judge_policy':'not executed: no verified included judge',
            'DeepEval':{k:'not executed' for k in DEEP},'Ragas':{k:'not executed' for k in RAG}}
    for package,pin in [('deepeval','4.3.3'),('ragas','0.4.4')]:
        if not version(package,pin):
            report[package+'_error']='missing or mismatched '+pin
            continue
        try:
            if package=='deepeval':
                report['DeepEval']['ToolCorrectnessMetric']=tool_scores(tools)
            else:
                result=runner.run(contexts(docs))
                for name,key in zip(RAG,('precision','recall')):
                    report['Ragas'][name]=dict(score=result[key],n=result['n'])
                report['ragas_detail']=result
        except Exception as exc:
            report[package+'_error']=type(exc).__name__
    with (folder/'frameworks.json').open('x',encoding='utf8') as f:
        json.dump(report,f,indent=2,allow_nan=False)
    print({k:v for k,v in report.items() if k.endswith('_error')})

if __name__=='__main__':
    evaluate(Path(sys.argv[1]).resolve())
