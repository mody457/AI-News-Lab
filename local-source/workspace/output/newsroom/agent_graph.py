"""Local LangGraph execution of authorized newsroom tasks."""
from typing import TypedDict
import hashlib,sys
from pathlib import Path
GRAPH_HASH=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
from archive import HERE
sys.path.append(str(HERE/'.qa/Lib/site-packages'))
from langgraph.graph import StateGraph,START,END
from langsmith import tracing_context
import sol_agents as agents
from sol_agents import (scope,tasks,backend,require,analytics,exact,re,WORD,research,
                        project,Unsupported,verify_claims,count_answer,arabic)

class State(TypedDict,total=False):
    items:list
    pools:list
    previous:list
    steps:list
    position:int
    attempt:int
    result:dict

def workflow(tools,q,decide,semantic,events,span=None):
    def ask(role,**data):
        scope(tools,q)
        def operation():return decide(role,dict(question=q,**data))
        return span(role,operation) if span else operation()
    def orchestrate(state):
        plan=ask('Orchestrator')
        items=tasks(q,plan)
        event=dict(role='Orchestrator',plan=plan,graph_sha256=GRAPH_HASH)
        effective=[]
        for item in items:
            if item['delegate']=='Research' and len(item['goals'])==1:
                bounds=backend.count_scope(item['part'])
                if bounds and bounds.get('status')=='Published':
                    item=dict(item,delegate='Analytics',goals=['count'])
            effective.append(item)
        if effective!=items:
            event['effective_tasks']=effective
        items=effective
        events.append(event)
        return dict(items=items,pools=[{} for _ in items],steps=[],previous=[],position=0,attempt=0)
    def dispatch(state):
        i=state['position']
        items,pools,previous,steps=(state[k] for k in ('items','pools','previous','steps'))
        item=items[i]
        role=item['delegate']
        request=ask(role,task=item,previous_queries=previous)
        if role=='Analytics':
            bounds=backend.count_scope(item['part'])
            require(bounds,'unsupported_count_scope')
            result=analytics(tools,request,bounds)
            output=result
            pools[i]['A'+str(i+1)]=('aggregate',dict(facts={'count':str(result['count'])},bounds=bounds))
        else:
            exact(request,('tool','query'))
            query=request['query']
            require(type(query) is str and query not in previous and
                    set(query.casefold().split())<=set(re.findall(WORD,q.casefold())))
            rows=research(tools,request,semantic,item)
            previous.append(query)
            result={'results':rows}
            output=[r['news_id'] for r in rows]
            pools[i]={s['record_id']:r for r in rows for s in r['sources']} | pools[i]
        args={k:v for k,v in request.items() if k!='tool'}
        events.append(dict(role=role,task=i,tool=request['tool'],arguments=args,output=output))
        steps.append(dict(tool=request['tool'],arguments=args,result=result))
        return dict(position=i+1,pools=pools,previous=previous,steps=steps)
    def evidence(state):
        items,pools,steps,attempt=(state[k] for k in ('items','pools','steps','attempt'))
        research_ids=[i for i,t in enumerate(items) if t['delegate']=='Research']
        groups=[]
        context={}
        for i,item in enumerate(items):
            cards=pools[i]
            if i in research_ids:
                cards,_=project(item['part'],[(item['part'],item['goals'])],pools[i].values())
                cards={f'T{i+1}'+k:v for k,v in cards.items()}
            groups.append(cards)
            shown=0
            for alias,(key,card) in cards.items():
                if i in research_ids:
                    row=pools[i][key]
                    part=item['part']
                    facts={f:v for f,v in card['facts'].items()
                           if (f!='measurement' or backend.unit_ok(part,row))
                           and backend.subject_score(part,row,f=='location')>=2}
                    if not facts:continue
                    card=dict(card,facts=facts)
                context[alias]=dict(task=i+1,**card)
                shown+=1
                if shown>=max(2,5//len(items)):break
        events.append(dict(role='Evidence',context=context,sources={a:v[0] for group in groups for a,v in group.items() if a in context}))
        retry=not attempt and len(research_ids)==1 and len(items)==1 and getattr(decide,'remaining',lambda:3)()>=3
        reply=ask('Evidence',tasks=items,evidence=context,can_search_again=retry)
        exact(reply,('tool','claims'))
        if reply==dict(tool='abstain',claims=[]):
            events.append(dict(role='Evidence',tool='abstain'))
            raise Unsupported()
        if reply['tool']=='search_again':
            require(retry and reply['claims']==[])
            events.append(dict(role='Evidence',tool='search_again'))
            return dict(position=research_ids[0],attempt=1)
        claims=reply['claims']
        require(reply['tool']=='cite' and type(claims) is list and len(claims)==sum(len(t['goals']) for t in items))
        lines=[]
        offset=0
        for i,item in enumerate(items):
            fields=item['goals']
            subset=claims[offset:offset+len(fields)]
            offset+=len(fields)
            for claim in subset:
                exact(claim,('field','value','evidence'))
                require(type(claim['evidence']) is str and claim['evidence'] in context)
            part=item['part']
            text=verify_claims(part,[(part,[f]) for f in fields],pools[i],groups[i],fields,dict(tool='cite',claims=subset))
            if i not in research_ids:
                result=steps[i]['result']
                require(result==tools.count_news(**steps[i]['arguments']) and int(text[0][1])==result['count'])
                text=count_answer(result,arabic(q))
            lines.append(text)
        events.append(dict(role='Evidence',tool='cite',claims=claims))
        return dict(result=dict(answer='\n'.join(lines),status='completed',route='count' if len(items)==1 and not research_ids else 'sol',trace=steps))


    def route(state):
        if state.get('result'):return END
        i=state['position']
        return state['items'][i]['delegate'] if i<len(state['items']) else 'Evidence'
    graph=StateGraph(State)
    graph.add_node('Orchestrator',orchestrate)
    graph.add_node('Research',dispatch)
    graph.add_node('Analytics',dispatch)
    graph.add_node('Evidence',evidence)
    graph.add_edge(START,'Orchestrator')
    for role in ('Orchestrator','Research','Analytics'):
        graph.add_conditional_edges(role,route,['Research','Analytics','Evidence'])
    graph.add_conditional_edges('Evidence',route,['Research',END])
    return graph.compile()

def run(tools,q,decide,semantic,events,span=None):
    with tracing_context(enabled=False):
        return workflow(tools,q,decide,semantic,events,span).invoke({},config={'recursion_limit':9})['result']
