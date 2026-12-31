"""Export allowlisted sources and approved published synthetic data only."""
from pathlib import Path
import json,secrets,shutil,sqlite3,hashlib,subprocess
from archive import HERE,ROOT,BASE,verify
def export():
    verify()
    folder=HERE.parent/('delivery_'+secrets.token_hex(6))
    public=folder/'public'
    (public/'ui').mkdir(parents=True)
    for p in (HERE/'ui').iterdir():
        if p.suffix in ('.js','.css','.svg'):shutil.copyfile(p,public/'ui'/p.name)
    html=(HERE/'ui/index.html').read_text(encoding='utf8').replace('<script defer src="/ui/app.js">','<script defer src="/demo.js"></script>\n<script defer src="/ui/app.js">')
    (public/'index.html').write_text(html,encoding='utf8')
    with sqlite3.connect(BASE.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=[]
        for row in db.execute("SELECT news_id,title,content,date,category,language,status FROM news WHERE status='Published' AND quarantined=0 ORDER BY news_id"):
            data=dict(row)
            data['sources']=[r[0] for r in db.execute('SELECT record_id FROM news_sources WHERE news_id=? ORDER BY record_id',(row['news_id'],))]
            rows.append(data)
    assert len(rows)==63 and all(r['status']=='Published' for r in rows)
    (public/'archive.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')
    shutil.copyfile(HERE/'public_demo.js',public/'demo.js')
    sources=json.loads((HERE/'release_04.lock.json').read_text())
    for name in sources:
        path=ROOT/name
        if path.suffix=='.db':continue
        if path.suffix not in ('.py','.md','.txt'):raise ValueError('Unexpected source')
        dest=folder/'local-source'/name
        dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,dest)
    for p in [*HERE.glob('*.py'),HERE/'release_04.lock.json',HERE/'workflow.mmd',HERE/'requirements-eval.txt']:
        dest=folder/'local-source/workspace/output/newsroom'/p.name
        dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dest)
    shutil.copytree(HERE/'ui',folder/'local-source/workspace/output/newsroom/ui')
    (folder/'vercel.json').write_text(json.dumps(dict(version=2,framework=None,buildCommand=None,outputDirectory='public')))
    (folder/'.gitignore').write_text('*.db\n*.db-*\n.env*\n*.log\n__pycache__/\n.venv*/\n.qa/\nnode_modules/\nruns/\n.codex/\nauth.json\n')
    (folder/'README.md').write_text("""# News Lab
Bilingual synthetic newsroom demo and local application source.

## Public demo
The public directory contains 63 published synthetic articles, keyword search,
source excerpts, bookmarks, and date statistics. It runs in the browser.
The interface labels this mode Public demo. Run from this folder using Python 3.

    python -m http.server 8080 --directory public

Open http://localhost:8080. Select this folder as the Vercel project root.
vercel.json selects public as static output. Review account billing before publishing.

## Verified local application
local-source preserves application and frozen backend source.
Restore it into the existing authorized AI-News-Lab repository.
Retain its Python environment, embeddings cache, SQLite archive,
Codex SDK environment and authentication outside this public package.

    python -B workspace/output/newsroom/app.py --no-browser

Live mode requires fresh specialist validation and included-only controls.

    Set-Location workspace/output/newsroom
    python -B specialist_check.py --included-only-confirmed
    python -B app.py --sol --included-only-confirmed --policy specialists --no-browser

LangGraph requires Sol for Orchestrator, Terra for Research and Evidence, and GPT-6-Luna for Analytics.
Python enforces RBAC, tool validation, citations, read-only SQL and data egress.
Simple published date counts use authorized SQL with zero model calls.

## Limits
Local source requires the original approved runtime assets.
This export excludes authentication, employee sessions, private records,
model weights and raw execution logs. Public demo has browser search and excerpts.
Evidence contains executed checks and known limitations.
""",encoding='utf8')
    (folder/'manifest.json').write_text(json.dumps({str(p.relative_to(folder)):hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob('*') if p.is_file()},indent=2))
    subprocess.run(['git','init','--quiet',str(folder)],check=True)
    print(folder,flush=True)
    return folder
if __name__=='__main__':export()
