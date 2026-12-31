"""Verify the publication manifest and run the documented launchers over loopback."""
from pathlib import Path
import hashlib,http.client,json,os,re,sqlite3,subprocess,sys,time
from contextlib import closing,contextmanager
root=Path(__file__).resolve().parent

@contextmanager
def server(command,port):
    p=subprocess.Popen(command,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf8')
    try:
        for i in range(120):
            if p.poll() is not None:raise RuntimeError(p.stdout.read())
            try:
                with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=.5)) as c:
                    c.request('GET','/');response=c.getresponse();assert response.status==200;response.read()
                break
            except OSError:time.sleep(.1)
        else:raise RuntimeError('Server startup timeout')
        yield p
    finally:
        p.terminate();p.wait(timeout=10);p.stdout.close()

def check():
    manifest=json.loads((root/'manifest.json').read_text())
    for path,digest in manifest.items():
        if hashlib.sha256((root/path).read_bytes()).hexdigest()!=digest:raise ValueError('Changed '+path)
    records=json.loads((root/'public/archive.json').read_text(encoding='utf8'))
    with closing(sqlite3.connect((root/'local-source/workspace/output/news_clean.db').as_uri()+'?mode=ro',uri=True)) as db:
        assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
        db.row_factory=sqlite3.Row
        rows=list(db.execute('select * from news order by news_id'))
        assert len(rows)==len(records)==63
        for r,item in zip(rows,sorted(records,key=lambda x:x['news_id']),strict=True):
            assert r['status']=='Published' and not r['quarantined'] and r['author_id'] is None
            assert all(r[k]==v for k,v in item.items() if k!='sources')
            assert sorted(item['sources'])==[s[0] for s in db.execute('select record_id from news_sources where news_id=? order by record_id',(r['news_id'],))]
    with server([sys.executable,'-I','-S','-B','newsroom.py','--no-browser'],8765) as p:
        token=None
        for _ in range(4):
            match=re.search(r'/#([A-Za-z0-9_-]+)',p.stdout.readline())
            if match:token=match[1];break
        assert token
        origin='http://127.0.0.1:8765'
        client=http.client.HTTPConnection('127.0.0.1',8765,timeout=10)
        headers={'Origin':origin,'Content-Type':'application/json'}
        def post(path,data):
            client.request('POST',path,json.dumps(data),headers)
            response=client.getresponse()
            if response.getheader('Set-Cookie'):headers['Cookie']=response.getheader('Set-Cookie').split(';')[0]
            body=response.read()
            return response.status,json.loads(body) if response.status==200 else None
        assert post('/api/overview',{})[0]==403
        assert post('/open',token)[0]==200
        assert post('/api/overview',{})[1]['total']==63
        for question in ('How many published articles in November 2026?','كم عدد الأخبار المنشورة في نوفمبر ٢٠٢٦؟'):
            assert post('/api/ask',dict(question=question))[1]['audit']['count']==22
        assert '139 invoices [SQL-038]' in post('/api/ask',dict(question='How many invoices were in the automated invoice processing pilot?'))[1]['answer']
        assert post('/api/browse',dict(status='Confidential'))[1]['total']==0
        assert post('/api/overview',dict(employee_id=42))[0]==400
        client.close()
    with server([sys.executable,'-I','-S','-m','http.server','8080','--bind','127.0.0.1','--directory','public'],8080):
        with closing(http.client.HTTPConnection('127.0.0.1',8080)) as c:
            c.request('GET','/archive.json');assert json.load(c.getresponse())==records
    print('Publication manifest, seed, authenticated bilingual application and public HTTP demo verified.')
if __name__=='__main__':check()
