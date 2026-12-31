"""Run Chromium's local renderer against a real loopback instance, using a temporary profile."""
import json, os, base64, time, subprocess, tempfile, threading
from pathlib import Path
from http.client import HTTPConnection
import websocket
from app import create, make_server, HERE, news_tools
from archive import BASE
screens=Path(os.environ.get('NEWS_TEST_SCREENS',HERE/'screens'))
if HERE not in screens.resolve().parents:raise ValueError('Invalid screenshot directory')

def check(profile):
    exe=next((Path(os.environ['LOCALAPPDATA'])/'ms-playwright').rglob('*headless*shell.exe'))
    portfile=Path(profile)/'DevToolsActivePort'
    cmd=[str(exe),'--js-flags=--jitless','--single-process','--in-process-gpu','--disable-gpu','--disable-background-networking',
         '--disable-extensions','--no-first-run','--user-data-dir='+profile,'--remote-debugging-port=0',
         'data:text/html,<!doctype html><html><body></body></html>']
    proc=subprocess.Popen(cmd,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(120):
            if portfile.exists():break
            time.sleep(.15)
        c=HTTPConnection('127.0.0.1',int(portfile.read_text().splitlines()[0]))
        c.request('GET','/json')
        page=next(p for p in json.load(c.getresponse()) if p['type']=='page')
        c.close()
        ws=websocket.create_connection(page['webSocketDebuggerUrl'],suppress_origin=True,timeout=15)
        workflow(ws)
        ws.send(json.dumps(dict(id=999999,method='Browser.close')))
        ws.close()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:proc.terminate()
        proc.wait(timeout=10)

def workflow(ws):
    serial=0
    def send(i,m,**params):
        ws.send(json.dumps(dict(id=i,method=m,params=params)))
    def call(m,**params):
        nonlocal serial
        serial+=1
        send(serial,m,**params)
        while True:
            res=json.loads(ws.recv())
            if res.get('method')=='Runtime.exceptionThrown':
                raise RuntimeError(res['params']['exceptionDetails']['exception']['description'])
            if res.get('id')==serial:
                if 'error' in res:raise RuntimeError(res['error'])
                return res['result']
    def js(script):
        res=call('Runtime.evaluate',expression=script,returnByValue=True)
        if 'exceptionDetails' in res:raise RuntimeError(res['result']['description'])
        return res['result'].get('value')
    def wait(script):
        for _ in range(100):
            if js('!!('+script+')'):return
            time.sleep(.1)
        raise RuntimeError(script+' '+str(js('document.body.innerText.slice(0,180)')))
    def click(sel):
        el='document.querySelector('+json.dumps(sel)+')'
        wait(el)
        js(el+'.click()')
        time.sleep(.12)
    def size(w,h):
        call('Emulation.setDeviceMetricsOverride',width=w,height=h,deviceScaleFactor=1,mobile=False)
    def snap(name):
        time.sleep(.25)
        assert js('document.documentElement.scrollWidth<=document.documentElement.clientWidth')
        data=call('Page.captureScreenshot',format='png')['data']
        (screens/(name+'.png')).write_bytes(base64.b64decode(data))
        print(name,flush=True)
    call('Runtime.enable')
    size(1440,960)
    call('Page.navigate',url='http://127.0.0.1:18768/#'+token)
    wait("document.querySelector('#ask textarea')")
    assert js("document.querySelectorAll('.feed').length===0")
    snap('research')
    click('[data-tip="0"]')
    click('#ask button')
    wait("document.querySelector('.cite')")
    assert '139 invoices' in js("document.querySelector('.result').innerText")
    snap('answer')
    js("document.querySelector('textarea').value='How many published articles in November 2026?'")
    click('#ask button')
    wait("document.querySelectorAll('.result').length===2")
    js('window.__beforeReload=true;location.reload()')
    wait("!window.__beforeReload && document.querySelectorAll('.result').length===2")
    assert js("document.querySelectorAll('.message.user').length===2")
    click('.cite')
    wait("document.querySelector('dialog[open]')")
    snap('source')
    click('dialog .mark')
    click('#close')
    click('[data-view=saved]')
    wait("document.querySelectorAll('article').length===1")
    click('[data-view=archive]')
    wait("document.querySelectorAll('article').length===12")
    js("document.querySelector('[name=query]').value='invoice'")
    click('#filter button')
    wait("document.querySelectorAll('article').length===1")
    click('[data-view=analytics]')
    js("document.querySelector('[name=start]').value='2026-11-01';document.querySelector('[name=end]').value='2026-11-30'")
    click('#count button')
    wait("document.querySelector('#counted h2')?.innerText.includes('22')")
    snap('analytics')
    click('[data-view=ask]')
    click('#reset')
    click('#lang')
    wait("document.documentElement.dir==='rtl'")
    snap('arabic')
    click('[data-tip="0"]')
    click('#ask button')
    wait("document.querySelector('.result')?.innerText.includes('الشارقة')")
    snap('arabic-answer')
    click('#reset')
    click('#lang')
    size(390,844)
    snap('mobile')
    click('#menu')
    click('[data-view=archive]')
    wait("document.querySelectorAll('article').length===12")
    snap('mobile-archive')
    click('#lang')
    wait("document.documentElement.dir==='rtl'")
    assert js('document.documentElement.scrollWidth<=document.documentElement.clientWidth')
    click('[data-page="1"]')
    wait("document.querySelector('.pager').innerText.includes('2 / 6')")
    print('Browser workflow passed')

if __name__=='__main__':
    news_tools.DB=BASE
    app,token=create(24,18768,False)
    server=make_server('127.0.0.1',18768,app,threaded=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    screens.mkdir(exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=HERE,ignore_cleanup_errors=True) as profile:
            check(profile)
    finally:
        server.shutdown()
        server.server_close()




