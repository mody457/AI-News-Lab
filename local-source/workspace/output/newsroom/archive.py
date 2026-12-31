"""Trusted local import and release verification. Never write the training archive."""
import argparse, hashlib, json, os, re, sqlite3, sys
from contextlib import closing
from pathlib import Path
from uuid import uuid4

HERE=Path(__file__).resolve().parent
OUT=HERE.parent
ROOT=OUT.parent.parent
BASE=OUT/'news_clean.db'
DATA=HERE/'data'
sys.path[:0]=[str(OUT.parent),str(OUT/'codex_sdk_migration_audit_01/release_04')]
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')

def verify():
    lock=json.loads((HERE/'publication.lock.json').read_text())
    for name,digest in lock.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            raise RuntimeError('Baseline changed: '+name)
    return len(lock)

def current(folder=DATA):
    pointer=folder/'CURRENT'
    if not pointer.exists():
        return BASE
    name=pointer.read_text().strip()
    if not re.fullmatch(r'[a-f0-9]{32}\.db',name) or not (folder/name).is_file():
        raise ValueError('Invalid archive pointer')
    return folder/name

def records(path):
    from news_pipeline import parse_document, PdfReader, Document
    ext=path.suffix.lower()
    if ext=='.jsonl':
        with path.open('rb') as stream:
            while line:=stream.readline(131073):
                if len(line)>131072:
                    raise ValueError('Oversized input line')
                if line.strip():
                    yield json.loads(line)
    elif ext=='.db':
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            for row in db.execute('SELECT * FROM raw_news ORDER BY record_id'):
                yield dict(row)
    elif ext in ('.pdf','.docx'):
        if path.stat().st_size>16_000_000:
            raise ValueError('Document too large')
        if ext=='.pdf':
            lines='\n'.join(p.extract_text() or '' for p in PdfReader(path).pages).splitlines()
        else:
            lines=[p.text for p in Document(path).paragraphs]
        yield parse_document(lines)
    else:
        raise ValueError('Use JSONL, archive DB, labelled PDF or DOCX')

def ingest(paths,folder=DATA):
    """Stream into an isolated SQLite snapshot. Publish only a fully verified batch."""
    from news_pipeline import normalize, fingerprint, FIELDS
    verify()
    folder.mkdir(exist_ok=True,parents=True)
    lock=folder/'import.lock'
    with lock.open('x'):
        pass
    name=uuid4().hex+'.db'
    target=folder/name
    added=links=skipped=0
    try:
        with closing(sqlite3.connect(current(folder).resolve().as_uri()+'?mode=ro',uri=True)) as src, \
                closing(sqlite3.connect(target)) as db:
            src.backup(db)
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('CREATE INDEX IF NOT EXISTS source_news ON news_sources(news_id)')
            db.execute('CREATE INDEX IF NOT EXISTS title_lookup ON news(title)')
            db.execute('CREATE INDEX IF NOT EXISTS archive_page ON news(date DESC,news_id)')
            db.row_factory=sqlite3.Row
            reviewed={}
            for entry in db.execute("SELECT detail FROM review_audit WHERE action='merge_reviewed_duplicate'"):
                detail=json.loads(entry[0])
                reviewed[detail['source_ids'][1]]=(detail['kept_news_id'],detail['merged_news_id'])
            for path in paths:
                for raw in records(path):
                    rid=raw['record_id']
                    if not re.fullmatch(r'(?:PDF|WORD|SQL)-[0-9]{3,12}',rid):
                        raise ValueError('Invalid record ID')
                    raw['source']={'record_id':rid,'type':rid.split('-')[0].lower(),'path':path.name}
                    row=normalize(raw)
                    key='N-'+fingerprint(row)[:16]
                    prior=db.execute('SELECT news_id FROM news_sources WHERE record_id=?',(rid,)).fetchone()
                    if prior:
                        # Existing quarantined and human-merged sources must stay untouched.
                        if prior[0]!=key and reviewed.get(rid)!=(prior[0],key):
                            raise ValueError('Changed source ID requires review')
                        skipped+=1
                        continue
                    if (row['review_reasons'] or not row['language'] or len(row['content'])>60000
                            or len(row['title'])>500 or (raw.get('date') and not row['date'])
                            or (row['status']=='Draft' and row['author_id'] is None)
                            or (raw.get('author_id') is not None and str(row['author_id'])!=str(raw['author_id']).strip())):
                        raise ValueError('Invalid metadata or text; batch rejected')
                    if db.execute('SELECT 1 FROM news WHERE title=? AND news_id<>?',(row['title'],key)).fetchone():
                        raise ValueError('Conflicting title requires review')
                    existing=db.execute('SELECT * FROM news WHERE news_id=?',(key,)).fetchone()
                    if existing:
                        if existing['quarantined'] or any(row[k]!=existing[k] for k in FIELDS):
                            raise ValueError('Conflict requires review')
                    else:
                        db.execute('INSERT INTO news VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                                   [key,*[row[k] for k in FIELDS],0,'[]'])
                        added+=1
                    db.execute('INSERT INTO news_sources VALUES (?,?,?,?)',
                               (rid,key,raw['source']['type'],path.name))
                    links+=1
                    if links%500==0:
                        db.commit()
            db.commit()
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Archive verification failed')
        if links:
            tmp=folder/(name+'.pointer')
            tmp.write_text(name)
            tmp.replace(folder/'CURRENT')
        return dict(added=added,linked=links,skipped=skipped)
    finally:
        if current(folder)!=target:
            target.unlink(missing_ok=True)
        lock.unlink()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths',type=Path,nargs='+')
    print(ingest(parser.parse_args().paths))
