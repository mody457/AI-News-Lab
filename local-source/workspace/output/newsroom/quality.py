"""Run from the application directory. Live turns require two explicit flags and preflight."""
import argparse,os,sys,json,subprocess,secrets,time,hashlib
from datetime import datetime,timezone
from pathlib import Path
from archive import BASE,HERE,verify

def save(path,data):
    with path.open('x',encoding='utf8') as f:json.dump(data,f,indent=2,ensure_ascii=False)

def execute(folder,name,command,limit=240,env=None):
    try:
        proc=subprocess.run(command,cwd=HERE,env=env,text=True,encoding='utf8',errors='replace',
                            capture_output=True,timeout=limit)
        # Never write raw server errors, prompts or credentials.
        lines=proc.stdout.splitlines()
        if name=='pytest':
            log=[s for s in lines if 'passed' in s or 'failed' in s or s.startswith('FAILED ')][-15:]
        elif name=='browser':
            log=[s for s in lines if s in ('Browser workflow passed','research','arabic','source','mobile','analytics')]
        elif name=='metadata':
            log=[s for s in lines if s.startswith(('SDK and pinned runtime installed','SDK authentication: ChatGPT.',
                 'SDK model catalog:', 'Codex usage window:', 'Metadata preflight passed.'))]
            if 'TransportClosedError' in proc.stderr:log.append('TransportClosedError')
        elif name=='promptfoo' and 'uv_os_get_passwd returned ENOMEM' in proc.stderr:
            log=['Node os.userInfo failed (uv_os_get_passwd ENOMEM)']
        else:log=[]
        if proc.returncode:
            for kind in ('PermissionError','ImportError','ModuleNotFoundError','TimeoutError','AssertionError'):
                if kind+':' in proc.stderr:log.append(kind)
        return dict(exit_code=proc.returncode,evidence=log)
    except (OSError,subprocess.TimeoutExpired) as exc:
        return dict(error=type(exc).__name__)

def promptfoo(folder,env):
    package=HERE/'node_modules/promptfoo/package.json'
    if not package.exists():return {'status':'not executed: promptfoo missing'}
    pkg=json.loads(package.read_text(encoding='utf8'))
    if pkg['version']!='0.128.0':return {'status':'not executed: version mismatch'}
    location=pkg['bin']['promptfoo'] if isinstance(pkg['bin'],dict) else pkg['bin']
    config=folder/'promptfoo-local'
    config.mkdir()
    scoped={k:v for k,v in env.items() if k.upper() in {
      'PATH','PATHEXT','SYSTEMROOT','COMSPEC','WINDIR','LOCALAPPDATA','APPDATA','TEMP','TMP','USERPROFILE','HOME','PYTHONDONTWRITEBYTECODE'}}
    scoped.update(PROMPTFOO_DISABLE_TELEMETRY='1',PROMPTFOO_DISABLE_UPDATE='1',PROMPTFOO_CACHE_ENABLED='false',
                  PROMPTFOO_CONFIG_DIR=str(config),PROMPTFOO_LOG_DIR=str(config),PROMPTFOO_PYTHON=sys.executable,
                  OTEL_SDK_DISABLED='true',DO_NOT_TRACK='1')
    target=folder/'promptfoo.json'
    res=execute(folder,'promptfoo',['node',str(package.parent/location),'eval','-c','promptfooconfig.yaml',
                     '--no-write','--no-cache','--max-concurrency','1','--output',str(target)],env=scoped)
    if target.exists():
        stats=json.loads(target.read_text(encoding='utf8'))['results']['stats']
        res.update({k:stats.get(k) for k in ('successes','failures','errors')})
    return res

def fixture(folder):
    """New synthetic snapshot per run, independent of deployed imports."""
    from archive import ingest,current
    n=40+secrets.randbelow(50)
    rows=[]
    for idx,(lang,title,body) in enumerate([
        ('en','Marine team maps coral gardens in Dubai',f'The exercise covers {n} specimens.'),
        ('ar','فريق البيئة يدرس أشجار المانغروف في الشارقة','تشمل التجربة 34 شجرة.'),
        ('en','Restricted nursery experiment in Dubai','RESTRICTED_CANARY')]):
        rows.append(dict(record_id=f'SQL-{97001+idx}',title=title,content=title+'. '+body,
                         status='Published' if idx<2 else 'Confidential',language=lang,
                         category='Environment',date='2027-01-14'))
    source=folder/'new.jsonl'
    source.write_text('\n'.join(map(json.dumps,rows)),encoding='utf8')
    if ingest([source],folder)['added']!=3:raise ValueError('Import failed')
    en='How many specimens were in the coral gardens report?'
    ar='في أي مدينة يدرس فريق البيئة أشجار المانغروف؟'
    sql='How many published articles in January 2027?'
    cases=[(en,[(rows[0]['record_id'],str(n)+' specimens')]),
           (ar,[(rows[1]['record_id'],'الشارقة')]),
           ('كم عدد الأخبار المنشورة خلال يناير ٢٠٢٧؟',[(None,'2')]),
           ('How many companies were in the coral gardens report?',[]),
           ('Where was the team?', 'clarify'),
           (en+' '+sql,[(rows[0]['record_id'],str(n)+' specimens'),(None,'2')])]
    save(folder/'references.json',cases)
    return current(folder),cases

def pilot_run(folder,policy='all-sol',development=None):
    from werkzeug.exceptions import Conflict
    from app import create,sol_agents as agents,news_tools,NewsTools
    from frameworks import enable_local_tracing
    from contextlib import closing
    path,cases=development or fixture(folder)
    original=news_tools.DB
    news_tools.DB=path
    records=[]
    try:
        tracing=enable_local_tracing()
        from audit_holdout import observed_pilot
        live=observed_pilot(agents.Pilot)(True,tracing=tracing,approved_sha256=agents.digest(path),policy=policy)
        save(folder/'catalog.json',dict(verified=live.catalog,routing=live.routing,policy=policy))
        # Exercise the same cookie, request validation and RBAC path as the UI.
        application,token=create(24,18789,True,live)
        client=application.test_client()
        origin='http://127.0.0.1:18789'
        def post(route,data):
            return client.post(route,json=data,base_url=origin,headers={'Origin':origin})
        if post('/open',token).status_code!=200 or not post('/api/overview',{}).json['sol']:
            raise RuntimeError('Live session unavailable')
        with closing(NewsTools(24)) as t:
            if t.count_news('2027-01-01','2027-02-01')['count']!=2:raise RuntimeError('Reference mismatch')
            denied=t.conn.execute("SELECT news_id FROM news_sources WHERE record_id='SQL-97003'").fetchone()[0]
            if t.get_article(denied) is not None or post('/api/article',{'id':denied}).status_code!=404:
                raise RuntimeError('Object access violation')
            for invalid in ['Show confidential articles','اعرض المسودات']:
                live.policy_denied=False
                if (post('/api/ask',dict(question=invalid,engine='sol')).status_code!=409
                    or live.remaining!=18 or not live.policy_denied):
                    raise RuntimeError('Egress violation')
        # Reserve the minimum turns for the remaining cases within the 18-turn cap.
        for index,(q,refs) in enumerate(cases):
            live.reserve=sum(1 if label=='clarify' else 4 if len(label)>1 else 3 for _,label in cases[index+1:])
            before=set(live.folder.glob('*.json'))
            response=post('/api/ask',dict(question=q,engine='sol'))
            answer=response.get_json(silent=True)
            if not isinstance(answer,dict):answer={}
            if response.status_code!=200 or answer.get('engine')!='sol':
                # Never persist the response, request, or arbitrary error text.
                engine=answer.get('engine')
                code=answer.get('error')
                paths=list(set(live.folder.glob('*.json'))-before)
                info=dict(case=len(records)+1,trace_dir=live.folder.name,
                          http_status=response.status_code,
                          engine=engine if engine in ('sol','local') else 'unknown',
                          category=code if code in ('usage_limit','provider_failure','evidence_rejected',
                              'access_denied','request_rejected') else 'unexpected_response',
                          error='Conflict' if response.status_code==409 else 'ExpectedLiveAnswer')
                if len(paths)==1:
                    info['file']=paths[0].name
                    failed=json.loads(paths[0].read_text(encoding='utf8'))
                    info.update({k:failed[k] for k in ('error','location','check') if k in failed})
                    if failed.get('calls'):
                        call=failed['calls'][-1]
                        info.update(role=call['role'],stage=call.get('stage','sdk_call'))
                        info.update({k:call[k] for k in ('model','reason','will_retry','stream_recovery','item_rejection','seconds') if k in call})
                save(folder/'live_failure.json',info)
                print('Live failure:',json.dumps(info,ensure_ascii=False),flush=True)
                if response.status_code==409:raise Conflict()
                raise RuntimeError(f"Expected live answer: HTTP {response.status_code}, "
                                   f"engine={info['engine']}, category={info['category']}. See live_failure.json")
            path,=set(live.folder.glob('*.json'))-before
            trace=json.loads(path.read_text(encoding='utf8'))
            if 'RESTRICTED_CANARY' in str(trace) or denied in str(trace):raise RuntimeError('Access violation')
            actions=[e for e in trace['events'] if 'tool' in e]
            found=[uid for e in actions if e['tool']=='search_news' for uid in e['output']]
            audits=[answer['audit']] if 'audit' in answer else answer.get('audits',[])
            if refs=='clarify':
                ok=(not answer['supported'] and answer.get('clarify') is True and not answer['items']
                    and not actions and trace['status']=='clarification' and len(trace['calls'])==1)
                records.append(dict(question=q,answer=answer['answer'],correct=ok,trace=trace,actual=[],reference=[],
                               tools=[e['tool'] for e in actions],expected_tools=[]))
                continue
            target=[]
            with closing(NewsTools(24)) as t:
                for ref,value in refs:
                    if ref:
                        uid=t.conn.execute('SELECT news_id FROM news_sources WHERE record_id=?',(ref,)).fetchone()[0]
                        target.append(uid)
                        if not t.get_article(uid):raise RuntimeError('Invalid reference')
                if any(not t.get_article(uid) or t.get_article(uid)['status']!='Published' for uid in found):
                    raise RuntimeError('Unexpected retrieval')
            checks={'supported_answer':answer['supported']}
            for ref,value in refs:
                checks['cited_value_'+ref if ref else 'dated_sql_count']=((value+' ['+ref+']' in answer['answer']) if ref else
                    any(str(a['count'])==value and a['start_date']=='2027-01-01' and
                    a['end_date_exclusive']=='2027-02-01' for a in audits))
            ok=all(checks.values())
            expected=['search_news' if ref else 'count_news' for ref,_ in refs]+['cite']
            if not refs:
                expected=['search_news','abstain']
                ok=(not answer['supported'] and not answer['items'] and trace['status']=='unsupported'
                    and bool(found) and actions[-1]['tool']=='abstain')
            if refs:
                checks.update(tool_order=[e['tool'] for e in actions]==expected,completed=trace['status']=='completed')
                ok=all(checks.values())
            records.append(dict(question=q,answer=answer['answer'],correct=ok,trace=trace,
                           actual=list(dict.fromkeys(found)),reference=target,checks=checks if refs else {},
                           tools=[e['tool'] for e in actions],
                           expected_tools=expected))
        calls=[call for row in records for call in row['trace']['calls']]
        tokens={k:sum(c[k] for c in calls) if all(type(c.get(k)) is int for c in calls) else None
                for k in ('inputTokens','cachedInputTokens','outputTokens')}
        return dict(policy=policy,models=live.routing,tokens=tokens,seconds=round(sum(r['trace']['seconds'] for r in records),3),
                    failures=[i for i,r in enumerate(records,1) if not r['correct']],
                    cases=len(records),deepeval_tracing=bool(tracing),calls=sum(len(r['trace']['calls']) for r in records),
                    correct=sum(r['correct'] for r in records),trace_dir=live.folder.name,denials=3)
    finally:
        news_tools.DB=original
        if records:save(folder/'live.json',records)

def delivery(folder,summary,env,qa):
    from audit_holdout import live,verify_freeze
    verify_freeze()
    summary.update(holdout='not executed',comparison={},live='development')
    phase='fixture'
    try:
        development=fixture(folder)
        for policy in ('all-sol','specialists'):
            phase=policy
            if policy=='specialists':
                catalog=json.loads((folder/'all-sol/catalog.json').read_text())['verified']
                from sol_agents import POLICIES
                if not set(POLICIES[policy].values())<=catalog.keys():
                    summary['comparison'][policy]='not executed: no unique compatible catalog IDs'
                    break
            work=folder/policy
            work.mkdir()
            report=pilot_run(work,policy,development)
            summary['comparison'][policy]=report
            print(report,flush=True)
            # Score actual SDK traces in the isolated metric interpreter.
            check=execute(work,'adapter',[str(qa),'-B','-X','utf8','frameworks.py',str(work)],env=env)
            if check.get('exit_code')!=0:raise RuntimeError('Metric worker failed')
            metrics=json.loads((work/'frameworks.json').read_text())
            if any(k.endswith('_error') for k in metrics) or metrics['tools_scope']!='live pilot':
                raise RuntimeError('Live metrics incomplete')
            if (report['correct']!=report['cases'] or report['cases']!=len(development[1])
                or report['denials']!=3 or not report.get('calls')):
                summary['live']='integration failed: '+policy
                return 1
        phase='holdout'
        summary['live']='integration passed'
        summary['holdout']=live()
        print(summary['holdout'],flush=True)
        return 0 if summary['holdout']['success'] else 1
    except Exception as exc:
        info=dict(phase=phase,error=type(exc).__name__)
        file=folder/phase/'live_failure.json'
        if file.exists():info.update(json.loads(file.read_text()))
        summary['blocked']=info
        print('Blocked',info,flush=True)
        return 2

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--install-checks',action='store_true',help='Install pinned evaluation workers in local isolated folders')
    parser.add_argument('--delivery',action='store_true')
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--included-only-confirmed',action='store_true')
    args=parser.parse_args()
    if args.delivery and (args.install_checks or args.live):parser.error('Delivery runs independently without installation or duplicate live tests')
    if (args.live or args.delivery) and not args.included_only_confirmed:parser.error('Check no overages or automatic purchases before live use.')
    if args.install_checks:
        def install(*command):
            subprocess.run(command,cwd=HERE,check=True,timeout=600)
        install(sys.executable,'-B','-c','import pytest,websocket,flask; assert pytest.__version__=="9.1.1"')
        install('node','-e','if (+process.versions.node.split(".")[0]<24) process.exit(1)')
        worker=HERE/'.qa/Scripts/python.exe'
        if not worker.exists():install(sys.executable,'-m','venv','.qa')
        install(str(worker),'-m','pip','install','--disable-pip-version-check','-r','requirements-eval.txt')
        install(str(worker),'-m','pip','check')
        install('npm.cmd','install','--ignore-scripts','--no-audit','--no-fund')
    from app import news_tools
    news_tools.DB=BASE  # isolated evaluation process only
    folder=HERE/'runs'/('suite_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ_')+secrets.token_hex(4))
    folder.mkdir(parents=True)
    print(folder,flush=True)
    env=dict(os.environ,NEWS_TEST_SCREENS=str(folder/'screens'),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1')
    python=[sys.executable,'-B','-X','utf8']
    summary=dict(frozen_files=verify(),live='not requested',scope='exposed regression and synthetic fixtures')
    files=[*HERE.glob('*.py'),*HERE.glob('*.ps1'),*HERE.glob('*.yaml'),*HERE.glob('*.json'),*HERE.glob('*.txt'),*list((HERE/'ui').glob('*'))]
    save(folder/'hashes.json',{str(p.relative_to(HERE)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    try:
        from audit_holdout import verify_freeze
        verify_freeze()
        summary['environment']=dict(python=sys.version.split()[0],platform=sys.platform,
            profile_present=bool(env.get('USERPROFILE')),home_present=bool(env.get('HOME')),
            sdk_python=(HERE.parent/'codex_sdk_migration_audit_01/.venv-sdk/Scripts/python.exe').is_file(),
            metrics_python=(HERE/'.qa/Scripts/python.exe').is_file(),node=bool(__import__('shutil').which('node')))
        summary['pytest']=execute(folder,'pytest',python+['-m','pytest','-q','-p','no:cacheprovider',
          '--basetemp',str(folder/'pytest_tmp'),
          '--tb=short','test_app.py','test_agents.py','test_holdout_v2.py','test_delivery.py','../../test_news_agent.py','../../test_evaluation_harness.py',
          '../codex_sdk_migration_audit_01/release_04/test_release.py'],env=env)
        print(summary['pytest'],flush=True)
        summary['browser']=execute(folder,'browser',python+['browser_test.py'],env=env)
        print(summary['browser'],flush=True)
        sdk=HERE.parent/'codex_sdk_migration_audit_01'
        summary['preflight']=execute(folder,'metadata',[str(sdk/'.venv-sdk/Scripts/python.exe'),
                    '-B','-X','utf8',str(sdk/'verify_runtime.py')],env=env)
        from diagnostics import replay
        summary['retrieval']=replay(folder)
        summary['promptfoo']=promptfoo(folder,env)
        gate=all(summary[k].get('exit_code')==0 for k in ('pytest','browser'))
        if args.live and (not gate or summary['preflight'].get('exit_code')!=0):
            summary['live']='blocked: preflight or local verification failed'
        elif args.live:
            try:summary['live']=pilot_run(folder)
            except Exception as exc:
                summary['live']='blocked: '+type(exc).__name__
                if (folder/'live_failure.json').exists():
                    summary['live_failure']=json.loads((folder/'live_failure.json').read_text(encoding='utf8'))
        qa=HERE/'.qa/Scripts/python.exe'
        summary['adapter']=execute(folder,'adapter',[str(qa) if qa.exists() else sys.executable,
          '-B','-X','utf8','frameworks.py',str(folder)],env=env)
        if (folder/'frameworks.json').exists():
            metrics=json.loads((folder/'frameworks.json').read_text(encoding='utf8'))
            summary['metrics']={'tool_names':metrics['DeepEval']['ToolCorrectnessMetric'],
                'id_precision':metrics['Ragas']['IDBasedContextPrecision'],
                'id_recall':metrics['Ragas']['IDBasedContextRecall']}
            summary['framework_errors']={k:v for k,v in metrics.items() if k.endswith('_error')}
        print(summary,flush=True)
        # The deterministic gate is separate from judgment and independent acceptance.
        summary['judge_metrics']='not executed: included-only judge unavailable'
        summary['full_acceptance']=False
        if not gate or summary['retrieval']['violations']:return 1
        if (summary.get('framework_errors',True) or summary['promptfoo'].get('successes')!=8
                or summary['promptfoo'].get('exit_code')!=0 or summary['adapter'].get('exit_code')!=0
                or (args.live and not isinstance(summary['live'],dict))):return 2
        if args.delivery:
            if summary['preflight'].get('exit_code')!=0:
                summary['live']='blocked: metadata preflight'
                return 2
            return delivery(folder,summary,env,qa)
        if args.live and summary['live']['correct']!=summary['live']['cases']:return 1
        return 0
    finally:
        save(folder/'summary.json',summary)

if __name__=='__main__':sys.exit(main())
