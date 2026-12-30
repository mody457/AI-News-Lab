"""Newsroom local pilot. One launch, one trusted lab identity."""
import argparse, re, secrets, threading, time, webbrowser
from contextlib import closing
from datetime import date,timedelta
from flask import Flask,request,abort,jsonify
from werkzeug.serving import make_server
from archive import HERE, current, verify

verify()
import news_tools
import candidate04 as backend
import sol_agents
from news_tools import ACCESS_SQL,NewsTools
news_tools.DB=current()
compute=threading.BoundedSemaphore(1)

def public(row):
    return {**row,'sources':[x['record_id'] for x in row['sources']]}

class ResearchAgent:
    def browse(self,tools,filters):
        query=filters.get('query','').strip()
        if len(query)>200:
            abort(400)
        clause=ACCESS_SQL
        args=[tools.employee_id]
        for field in ('language','status','category'):
            if filters.get(field):
                clause+=' AND n.'+field+'=?'
                args.append(filters[field])
        if query:
            clause+=' AND (instr(lower(n.title),lower(?)) OR instr(lower(n.content),lower(?)))'
            args.extend([query,query])
        page=filters.get('page',0)
        if type(page)!=int or not 0<=page<=1000000:
            abort(400)
        total=tools.conn.execute('SELECT count(*) '+clause,args).fetchone()[0]
        rows=tools.conn.execute('SELECT n.news_id,n.title,n.language,n.category,n.status,n.date '+clause+
                                ' ORDER BY n.date DESC,n.news_id LIMIT 12 OFFSET ?',args+[page*12])
        # Only fetch full text after the user opens the authorized record.
        items=[]
        for row in rows:
            refs=tools.conn.execute('SELECT record_id FROM news_sources WHERE news_id=? ORDER BY record_id',
                                    (row['news_id'],))
            items.append(dict(row,sources=[ref[0] for ref in refs]))
        return dict(total=total,items=items)

    def answer(self,tools,q,semantic):
        if semantic:
            from retrieval import local_document
            result=local_document(tools,q)
            if result is not None:return result
        return backend.run_case(q,backend.TrustedLabSession(tools.employee_id),decide=None,semantic=semantic)

class AnalyticsAgent:
    def overview(self,tools):
        def counts(field):
            sql='SELECT '+field+' AS label,count(*) AS total '+ACCESS_SQL+' GROUP BY label ORDER BY label'
            return {row[0] or '-':row[1] for row in tools.conn.execute(sql,(tools.employee_id,))}
        status=counts('n.status')
        return dict(total=sum(status.values()),status=status,category=counts('n.category'),
                    language=counts('n.language'),month=counts('substr(n.date,1,7)'))

    def count(self,tools,data):
        try:
            start=date.fromisoformat(data['start'])
            end=date.fromisoformat(data['end'])+timedelta(days=1)
            return tools.count_news(start.isoformat(),end.isoformat(),data['status'])
        except (ValueError,KeyError,OverflowError,TypeError):
            abort(400)

class EvidenceAgent:
    def check(self,tools,result):
        if result['status']!='completed':
            return dict(answer=result['answer'],supported=False,items=[])
        if result['route']=='count':
            step=result['trace'][-1]
            verified=tools.count_news(**step['arguments'])
            if verified!=step['result']:
                abort(409)
            return dict(answer=result['answer'],supported=True,items=[],audit=verified)
        audits=[]
        for step in result['trace']:
            if step['tool']=='count_news':
                verified=tools.count_news(**step['arguments'])
                if verified!=step['result']:abort(409)
                audits.append(verified)
        seen={}
        for step in result['trace']:
            data=step['result']
            for row in data.get('results',[])+([data['article']] if data.get('article') else []):
                for ref in row['sources']:
                    seen[ref['record_id']]=row['news_id']
        refs=re.findall(r'\[([^\]]+)\]',result['answer'])
        if not refs and not (audits and len(audits)==len(result['trace'])):
            abort(409)
        items={}
        for ref in refs:
            row=tools.get_article(seen[ref]) if ref in seen else None
            if not row or row['status']!='Published' or ref not in public(row)['sources']:
                abort(409)
            items[row['news_id']]=public(row)
        return dict(answer=result['answer'],supported=True,items=list(items.values()),audits=audits)

class Orchestrator:
    def __init__(self,employee,semantic,pilot=None,unavailable=False):
        self.unavailable=unavailable
        self.pilot=pilot
        self.history_id=secrets.token_hex(12)
        self.employee=employee
        self.semantic=semantic
        self.research=ResearchAgent()
        self.analytics=AnalyticsAgent()
        self.evidence=EvidenceAgent()

    def run(self,action,data):
        with closing(NewsTools(self.employee)) as tools:
            role=tools.conn.execute("SELECT role FROM employees WHERE employee_id=? AND role IN ('Journalist','Editor-in-Chief')",
                                    (self.employee,)).fetchone()
            if not role:
                abort(403)
            if action=='overview':
                return dict(history_id=self.history_id,employee=self.employee,role=role[0],sol=bool(self.pilot and not self.pilot.stopped and self.pilot.remaining>=3),
                            unavailable=self.unavailable or bool(self.pilot and (self.pilot.stopped or self.pilot.remaining<3)),**self.analytics.overview(tools))
            if action=='browse':
                return self.research.browse(tools,data)
            if action=='article':
                row=tools.get_article(data.get('id',''))
                if not row:
                    abort(404)
                return public(row)
            if action=='count':
                return self.analytics.count(tools,data)
            if action=='ask':
                q=data.get('question','').strip()
                if not 1<=len(q)<=500:
                    abort(400)
                if not compute.acquire(False):
                    abort(429)
                try:
                    engine=data.get('engine','sol' if self.pilot else 'local')
                    if engine not in ('sol','local'):abort(400)
                    bounds=backend.count_scope(q)
                    # Use the existing parser only for a single, fully bounded published count.
                    if bounds and bounds.get('status')=='Published' and len(re.findall(r'[?؟]',q))<=1 and not re.search(r'\b(?:and|compare)\b|\sو',q,re.I):
                        counted=tools.count_news(**bounds)
                        result=dict(status='completed',route='count',answer=backend.count_answer(counted,sol_agents.arabic(q)),
                                    trace=[dict(tool='count_news',arguments=bounds,result=counted)])
                        return dict(self.evidence.check(tools,result),engine='local',status='completed',
                                    execution=dict(path='deterministic_sql',model_calls=0,input_tokens=0,output_tokens=0))
                    if engine=='sol':
                        if not self.pilot:
                            abort(403)
                        try:
                            return dict(self.pilot.answer(tools,q,self.semantic,self.evidence.check),engine='sol')
                        except sol_agents.Clarification:
                            return dict(engine='sol',status='clarification',supported=False,items=[],clarify=True,
                                answer='أي تقرير أو فترة زمنية تقصد؟' if sol_agents.arabic(q) else 'Which report or time period do you mean?')
                        except sol_agents.Unsupported:
                            return dict(engine='sol',status='insufficient_evidence',supported=False,items=[],answer='الأدلة غير كافية' if sol_agents.arabic(q) else 'Insufficient evidence')
                        except sol_agents.Refused as error:
                            code=getattr(error,'check',None) or 'request_rejected'
                            status=429 if code=='usage_limit' else 503 if code=='provider_failure' else 409
                            return jsonify(error=code),status
                    if data.get('engine','local')!='local':
                        abort(400)
                    return dict(self.evidence.check(tools,self.research.answer(tools,q,self.semantic)),engine='local')
                finally:
                    compute.release()
            abort(404)

def create(employee,port,semantic=True,pilot=None,unavailable=False):
    app=Flask(__name__,static_folder=str(HERE/'ui'),static_url_path='/ui')
    app.config['MAX_CONTENT_LENGTH']=8192
    orchestrator=Orchestrator(employee,semantic,pilot,unavailable)
    with app.app_context():
        orchestrator.run('overview',{})
    token=secrets.token_urlsafe(32)
    cookie=secrets.token_urlsafe(32)
    name='news_'+str(port)
    guard=threading.Lock()
    started=time.monotonic()
    used=False

    @app.before_request
    def secure():
        if request.host!=f'127.0.0.1:{port}':
            abort(403)
        if request.method=='POST':
            if request.headers.get('Origin')!=f'http://127.0.0.1:{port}' or not request.is_json:
                abort(403)
            if request.path!='/open' and (not secrets.compare_digest(request.cookies.get(name,'').encode(),cookie.encode())
                    or time.monotonic()-started>28800):
                abort(403)

    @app.after_request
    def headers(response):
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
          'Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
          'Referrer-Policy':'no-referrer'})
        return response

    @app.get('/favicon.ico')
    def favicon():
        return app.send_static_file('favicon.svg')

    @app.get('/')
    def index():
        return app.send_static_file('index.html')

    @app.post('/open')
    def login():
        nonlocal used
        with guard:
            if used or time.monotonic()-started>300 or not secrets.compare_digest(str(request.json).encode(),token.encode()):
                abort(403)
            used=True
        response=jsonify(ok=True)
        response.set_cookie(name,cookie,httponly=True,samesite='Strict',max_age=28800)
        return response

    @app.post('/api/<action>')
    def api(action):
        data=request.json
        if (not isinstance(data,dict) or any(type(v) not in (str,int) or (type(v)==int and k!='page')
                                          for k,v in data.items()) or set(data)&{'employee','employee_id','role'}):
            abort(400)
        result=orchestrator.run(action,data)
        if isinstance(result,tuple):return result
        return jsonify(result)
    return app,token

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--employee',type=int,default=24)
    parser.add_argument('--port',type=int,default=8765,metavar='PORT')
    parser.add_argument('--keyword',action='store_true')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--sol',action='store_true',help='Require explicit included-only confirmation')
    parser.add_argument('--included-only-confirmed',action='store_true',help='Confirm paid overages and credit purchases are disabled')
    parser.add_argument('--approved-sha256',help='Reviewed synthetic snapshot SHA-256 for published data egress')
    parser.add_argument('--policy',choices=['specialists','all-sol'],default='specialists')
    args=parser.parse_args()
    if not 1024<=args.port<=65535:
        parser.error('Choose a port from 1024 to 65535.')
    with closing(NewsTools(args.employee)) as tools:
        if not tools.conn.execute("SELECT 1 FROM employees WHERE employee_id=? AND role IN ('Editor-in-Chief','Journalist')",
                                  (args.employee,)).fetchone():
            parser.error('Unknown lab account or role. Access denied.')
    if args.sol and not args.included_only_confirmed:
        parser.error('Check billing settings and confirm included-only access before enabling Sol.')
    unavailable=False
    try:
        pilot=sol_agents.Pilot(True,approved_sha256=args.approved_sha256,policy=args.policy) if args.included_only_confirmed else None
        if pilot and args.policy=='specialists':
            from specialist_check import validated
            if not validated(pilot.routing):raise RuntimeError('Specialist validation required')
    except Exception as exc:
        pilot=None
        unavailable=True
        print('Sol unavailable ('+type(exc).__name__+'). Local requests only.')
    app,token=create(args.employee,args.port,not args.keyword,pilot,unavailable)
    server=make_server('127.0.0.1',args.port,app,threaded=True)
    url=f'http://127.0.0.1:{args.port}/#'+token
    print('News Lab | Local session | Employee',args.employee,'| Ctrl+C to stop',flush=True)
    if args.no_browser or not webbrowser.open(url):
        print('Open once within five minutes:',url,flush=True)
    server.serve_forever()
