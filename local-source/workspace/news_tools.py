"""AI News Lab 03: the agent's retrieval tools.
Run news_store.py first. No LLM or API key is needed for the baseline.
Optional semantic mode: python -m pip install sentence-transformers
"""
from pathlib import Path
from collections import Counter
from datetime import date
import argparse
import json
import math
import re
import sqlite3

DB = Path(__file__).resolve().parent / "output" / "news_clean.db"
MODEL_NAME = "intfloat/multilingual-e5-small"

# This predicate is used by ALL tools, before results are returned or embedded.
# employee_id comes from trusted authentication in a real application.
ACCESS_SQL = """
    FROM news AS n
    JOIN employees AS e ON e.employee_id = ?
    WHERE n.quarantined = 0
      AND e.role IN ('Journalist', 'Editor-in-Chief')
      AND (
        n.status = 'Published'
        OR (n.status = 'Draft' AND n.author_id = e.employee_id)
        OR (e.role = 'Editor-in-Chief' AND n.status IN ('Draft', 'Confidential'))
      )
"""

STOP_WORDS = set("""
the a an of in on at to for is are and with about from what which how me show
في من عن على إلى الى و ما هل كيف هذا هذه اريد أريد ابحث اخبار أخبار حول
""".split())


def tokenize(text):
    """Unicode word tokens: simple keyword baseline, not Arabic stemming."""
    words = re.findall(r"[^\W_]+", (text or "").casefold(), flags=re.UNICODE)
    return [word for word in words if word not in STOP_WORDS]


def lexical_scores(query, documents):
    """TF-IDF cosine similarity, without extra dependencies."""
    terms = Counter(tokenize(query))
    tokens = [Counter(tokenize(text)) for text in documents]
    df = Counter()
    for doc in tokens:
        df.update(doc.keys())

    def weight(term, count):
        return (1 + math.log(count)) * (1 + math.log((len(tokens) + 1) / (df[term] + 1)))

    q = {t: weight(t, n) for t, n in terms.items()}
    qnorm = math.sqrt(sum(v * v for v in q.values()))
    scores = []
    for doc in tokens:
        vector = {t: weight(t, n) for t, n in doc.items()}
        norm = math.sqrt(sum(v * v for v in vector.values()))
        dot = sum(q[t] * vector.get(t, 0.0) for t in q)
        scores.append(dot / (qnorm * norm) if qnorm and norm else 0.0)
    return scores


class NewsTools:
    """Capabilities an agent may call, restricted to one employee's session."""

    def __init__(self, employee_id, semantic=False):
        self.employee_id = int(employee_id)
        self.semantic = semantic
        self.model = None
        self.conn = sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row

    def close(self):
        self.conn.close()

    def _authorized_rows(self):
        return self.conn.execute(
            "SELECT n.* " + ACCESS_SQL + " ORDER BY n.news_id",
            (self.employee_id,)
        ).fetchall()

    def _format(self, row, score=None):
        # The caller passes only a row returned by an authorized query.
        sources = self.conn.execute(
            "SELECT record_id, source_type, source_path FROM news_sources "
            "WHERE news_id = ? ORDER BY record_id",
            (row["news_id"],)
        ).fetchall()
        result = {k: row[k] for k in ("news_id", "title", "content",
                                      "date", "category", "language", "status")}
        result["sources"] = [dict(source) for source in sources]
        if score is not None:
            result["similarity"] = round(float(score), 4)
        return result

    # TOOL 1: precise counts using parameters, never arbitrary model-written SQL.
    def count_news(self, start_date, end_date, status="Published"):
        """Count visible news in [start_date, end_date), using stored news date."""
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
        if start >= end or status not in ("Published", "Draft", "Confidential"):
            raise ValueError("Valid date range and status required.")
        count = self.conn.execute(
            "SELECT COUNT(*) " + ACCESS_SQL
            + " AND n.status = ? AND n.date >= ? AND n.date < ?",
            (self.employee_id, status, start.isoformat(), end.isoformat())
        ).fetchone()[0]
        missing_dates = self.conn.execute(
            "SELECT COUNT(*) " + ACCESS_SQL
            + " AND n.status = ? AND n.date IS NULL",
            (self.employee_id, status)
        ).fetchone()[0]
        return {"count": count, "start_date": str(start),
                "end_date_exclusive": str(end), "status": status,
                "visible_records_with_unknown_date": missing_dates,
                "date_field": "stored news date, not an independent publication timestamp"}

    # TOOL 2: search only authorized records, with source references.
    def search_news(self, query, limit=5):
        if not isinstance(query, str) or not query.strip():
            raise ValueError("A non-empty query is required.")
        limit = max(1, min(int(limit), 10))
        rows = self._authorized_rows()
        if not rows:
            return {"method": "semantic" if self.semantic else "keyword", "results": []}

        documents = [row["title"] + "\n" + row["content"] for row in rows]
        if self.semantic:
            if self.model is None:
                try:
                    from sentence_transformers import SentenceTransformer
                except ImportError as exc:
                    raise RuntimeError("Install sentence-transformers to use semantic search.") from exc
                # Local inference; first load downloads the public model.
                self.model = SentenceTransformer(MODEL_NAME, device="cpu")
            corpus = self.model.encode(
                ["passage: " + doc for doc in documents], normalize_embeddings=True
            )
            vector = self.model.encode(["query: " + query], normalize_embeddings=True)[0]
            scores = corpus @ vector
            # Experimental retrieval cutoff; evaluate before production use.
            cutoff = 0.80
        else:
            scores = lexical_scores(query, documents)
            cutoff = 0.0

        matches = sorted(zip(rows, scores), key=lambda item: (-float(item[1]), item[0]["news_id"]))
        results = [self._format(row, score) for row, score in matches[:limit]
                   if float(score) > cutoff]
        return {"method": "semantic" if self.semantic else "keyword",
                "results": results,
                "note": "Similarity is a ranking signal, not factual confidence."}

    # TOOL 3: retrieve one specific article, still subject to authorization.
    def get_article(self, news_id):
        row = self.conn.execute(
            "SELECT n.* " + ACCESS_SQL + " AND n.news_id = ?",
            (self.employee_id, news_id)
        ).fetchone()
        # Give the same response if an article is absent OR inaccessible.
        return self._format(row) if row else None


def run_tests():
    """Test the lexical and SQL tools against our synthetic database."""
    staff = NewsTools(24)
    editor = NewsTools(42)
    unknown = NewsTools(999999)
    try:
        assert len(staff._authorized_rows()) == 66
        assert len(editor._authorized_rows()) == 89
        assert unknown.search_news("news")["results"] == []
        first = staff.search_news("museum visitor feedback", limit=3)["results"]
        assert first and "museum visitor feedback" in first[0]["title"].lower()
        assert first[0]["sources"]
        secret = next(r for r in editor._authorized_rows() if r["status"] == "Confidential")
        assert editor.get_article(secret["news_id"]) is not None
        assert staff.get_article(secret["news_id"]) is None
        assert unknown.get_article(secret["news_id"]) is None
        assert all(r["status"] != "Confidential"
                   for r in staff.search_news(secret["title"])["results"])
        expected = sum(r["status"] == "Published" and r["date"] is not None
                       and "2026-11-01" <= r["date"] < "2026-12-01"
                       for r in staff._authorized_rows())
        assert staff.count_news("2026-11-01", "2026-12-01")["count"] == expected
        assert staff.search_news("zzzzzzzzzzzzzz")["results"] == []
        return True
    finally:
        staff.close()
        editor.close()
        unknown.close()


def main():
    parser = argparse.ArgumentParser(description="AI News retrieval tools")
    parser.add_argument("--employee", type=int, default=24, help="Simulation only")
    parser.add_argument("--query", default="museum visitor feedback")
    parser.add_argument("--semantic", action="store_true")
    args = parser.parse_args()

    if not DB.is_file():
        raise SystemExit("Run news_store.py first.")
    run_tests()
    print("SQL and keyword retrieval tests: PASSED")
    print("Unauthorized article lookup: DENIED")
    tools = NewsTools(args.employee, semantic=args.semantic)
    try:
        print("\n=== SQL TOOL: NOVEMBER 2026 ===")
        print(json.dumps(tools.count_news("2026-11-01", "2026-12-01"), ensure_ascii=False, indent=2))
        print("\n=== SEARCH TOOL ===")
        result = tools.search_news(args.query, limit=3)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        tools.close()


if __name__ == "__main__":
    main()
