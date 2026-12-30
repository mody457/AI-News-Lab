"""Exercise the public static export using the same Chromium workflow."""
import os,threading,tempfile,sys
from pathlib import Path
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from functools import partial
root=Path(sys.argv[1]).resolve()
folder=Path(sys.argv[2]).resolve()
os.environ['NEWS_TEST_SCREENS']=str(folder)
import browser_test as browser
browser.token='public-demo'
browser.screens.mkdir(exist_ok=True,parents=True)
server=ThreadingHTTPServer(('127.0.0.1',18768),partial(SimpleHTTPRequestHandler,directory=str(root)))
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with tempfile.TemporaryDirectory(dir=browser.HERE,ignore_cleanup_errors=True) as profile:
        browser.check(profile)
    print('Public static browser workflow verified',flush=True)
finally:
    server.shutdown()
    server.server_close()
