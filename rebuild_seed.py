"""Rebuild the public seed in a new directory and verify its logical contents."""
import argparse,json,sys
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'local-source/workspace'))
import news_store

def rebuild(destination):
    destination.mkdir(parents=True,exist_ok=False)
    news_store.CLEAN_DB=destination/'news_clean.db'
    news_store.OUTPUT=destination
    rows=json.loads((root/'public/archive.json').read_text(encoding='utf8'))
    if len(rows)!=63 or any(r['status']!='Published' for r in rows):
        raise ValueError('Unexpected publication seed')
    records=[dict(r,location=None,author_id=None,review_reasons=[],
             sources=[dict(record_id=s,type=s.split('-')[0].lower(),path='public/archive.json') for s in r['sources']])
             for r in rows]
    news_store.load_database(records,[],[(24,'Demo journalist','Journalist'),(42,'Demo editor','Editor-in-Chief')])
    import sqlite3
    from contextlib import closing
    original=root/'local-source/workspace/output/news_clean.db'
    with closing(sqlite3.connect(original.as_uri()+'?mode=ro',uri=True)) as expected,closing(sqlite3.connect(news_store.CLEAN_DB)) as actual:
        if list(expected.iterdump())!=list(actual.iterdump()):raise ValueError('Seed reconstruction differs')
    print('Rebuilt seed matches the published schema and contents.')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('new_directory',type=Path)
    rebuild(parser.parse_args().new_directory.resolve())
