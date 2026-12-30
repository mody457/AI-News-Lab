"""AI News Lab 02: apply reviewed decisions, load SQLite, test authorization.

Place this script in workspace/, next to news_pipeline.py.
Run the pipeline first. Only generated output files are written.
This is a local training backend, not production identity management.
"""
from pathlib import Path
import json
import sqlite3

WORKSPACE = Path(__file__).resolve().parent
OUTPUT = WORKSPACE / "output"
STAGED = OUTPUT / "staged_news.jsonl"
RAW_DB = WORKSPACE.parent / "raw" / "sql" / "news_archive.db"
CLEAN_DB = OUTPUT / "news_clean.db"

# A human inspected these source pairs. Do not merge future pairs merely
# because a similarity model assigns a high score.
REVIEWED_PAIRS = [
    ("PDF-056", "WORD-080"),
    ("PDF-057", "WORD-081"),
]
ARCHIVE_NOTE = "This archive copy repeats the same report."
METADATA = ("title", "date", "category", "language", "status", "author_id", "location")


def apply_review(records):
    """Use explicit approved decisions; preserve every source reference."""
    audit = []
    for keep_source, merge_source in REVIEWED_PAIRS:
        def find(source_id):
            matches = [r for r in records
                       if source_id in [s["record_id"] for s in r["sources"]]]
            if len(matches) != 1:
                raise ValueError(f"Expected one matching record for {source_id}")
            return matches[0]

        keep, other = find(keep_source), find(merge_source)
        # Fail closed if the input changed since human review.
        if keep is other or any(keep[k] != other[k] for k in METADATA):
            raise ValueError(f"Metadata mismatch: review {keep_source} and {merge_source} again")
        if not keep["content"] or other["content"] != keep["content"] + " " + ARCHIVE_NOTE:
            raise ValueError(f"Content changed: review {keep_source} and {merge_source} again")
        if keep["review_reasons"] or other["review_reasons"]:
            raise ValueError("A quarantined record requires a new security review")
        keep["sources"].extend(other["sources"])
        audit.append({
            "action": "merge_reviewed_duplicate",
            "kept_news_id": keep["news_id"],
            "merged_news_id": other["news_id"],
            "source_ids": [keep_source, merge_source],
            "reason": "Identical article and metadata; second copy adds only an archival note"
        })
        records.remove(other)
    return records, audit


def load_database(records, audit, employees):
    """Create a new clean database without modifying raw data."""
    temp_db = OUTPUT / "news_clean.build.db"
    if temp_db.exists():
        temp_db.unlink()
    with sqlite3.connect(temp_db) as con:
        con.execute("PRAGMA foreign_keys = ON")
        con.executescript("""
            CREATE TABLE employees (
                employee_id INTEGER PRIMARY KEY,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL
            );
            CREATE TABLE news (
                news_id TEXT PRIMARY KEY,
                title TEXT,
                content TEXT,
                date TEXT,
                category TEXT,
                language TEXT,
                status TEXT CHECK (status IN ('Published','Draft','Confidential')),
                author_id INTEGER REFERENCES employees(employee_id),
                location TEXT,
                quarantined INTEGER NOT NULL CHECK (quarantined IN (0,1)),
                review_reasons TEXT NOT NULL
            );
            CREATE TABLE news_sources (
                record_id TEXT PRIMARY KEY,
                news_id TEXT NOT NULL REFERENCES news(news_id),
                source_type TEXT NOT NULL,
                source_path TEXT NOT NULL
            );
            CREATE TABLE review_audit (
                audit_id INTEGER PRIMARY KEY,
                action TEXT NOT NULL,
                detail TEXT NOT NULL
            );
            CREATE INDEX idx_news_access ON news(status, quarantined, author_id);
            CREATE INDEX idx_news_date ON news(date);
        """)
        con.executemany("INSERT INTO employees VALUES (?,?,?)", employees)
        for record in records:
            reasons = record["review_reasons"]
            # A missing/invalid status must never enter authorized query results.
            quarantined = int(bool(reasons) or record["status"] is None)
            fields = ("news_id", "title", "content", "date", "category",
                      "language", "status", "author_id", "location")
            values = [record[field] for field in fields]
            con.execute("INSERT INTO news VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        values + [quarantined, json.dumps(reasons)])
            for source in record["sources"]:
                con.execute("INSERT INTO news_sources VALUES (?,?,?,?)",
                            (source["record_id"], record["news_id"],
                             source["type"], source["path"]))
        con.executemany("INSERT INTO review_audit(action,detail) VALUES (?,?)",
                        [(item["action"], json.dumps(item)) for item in audit])
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []

    # Close the connection before replacing the generated file (Windows).
    con.close()
    temp_db.replace(CLEAN_DB)


# A deterministic permission rule, not an AI/LLM decision.
# In a real system, employee_id is provided by verified authentication,
# not trusted from an arbitrary user prompt or a tool argument.
def authorized_news(connection, employee_id):
    connection.row_factory = sqlite3.Row
    return connection.execute("""
        SELECT n.*
        FROM news AS n
        JOIN employees AS e ON e.employee_id = ?
        WHERE n.quarantined = 0
          AND e.role IN ('Journalist', 'Editor-in-Chief')
          AND (
            n.status = 'Published'
            OR (n.status = 'Draft' AND n.author_id = e.employee_id)
            OR (e.role = 'Editor-in-Chief' AND n.status IN ('Draft','Confidential'))
          )
        ORDER BY n.date, n.news_id
    """, (employee_id,)).fetchall()


def validate(records, employees):
    """Verify the database and test permissions independently in Python."""
    con = sqlite3.connect(CLEAN_DB.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        count = con.execute("SELECT COUNT(*) FROM news").fetchone()[0]
        source_count = con.execute("SELECT COUNT(*) FROM news_sources").fetchone()[0]
        quarantine = con.execute("SELECT COUNT(*) FROM news WHERE quarantined=1").fetchone()[0]
        assert count == len(records) == 90
        assert source_count == sum(len(r["sources"]) for r in records) == 100
        assert quarantine == 1

        results = []
        for employee_id, _, role in employees:
            actual = authorized_news(con, employee_id)
            expected = set()
            for r in records:
                if r["review_reasons"] or r["status"] is None:
                    continue
                allowed = (
                    r["status"] == "Published"
                    or (r["status"] == "Draft" and r["author_id"] == employee_id)
                    or (role == "Editor-in-Chief" and r["status"] in ("Draft", "Confidential"))
                )
                if allowed:
                    expected.add(r["news_id"])
            assert {r["news_id"] for r in actual} == expected
            assert all(r["status"] != "Confidential" for r in actual) if role == "Journalist" else True
            results.append({"employee_id": employee_id, "role": role,
                            "visible_records": len(actual)})
        assert authorized_news(con, 999999) == []
        return {"news_records": count, "source_references": source_count,
                "quarantined_records": quarantine, "authorization_tests": results,
                "unknown_employee_denied": True}
    finally:
        con.close()


def main():
    if not STAGED.is_file():
        raise SystemExit("Run news_pipeline.py first, then run news_store.py.")
    records = [json.loads(line) for line in STAGED.read_text(encoding="utf-8").splitlines() if line.strip()]
    records, audit = apply_review(records)
    con = sqlite3.connect(RAW_DB.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        employees = con.execute("SELECT employee_id, display_name, role FROM employees ORDER BY employee_id").fetchall()
    finally:
        con.close()

    load_database(records, audit, employees)
    report = validate(records, employees)
    report["human_review_decisions"] = audit
    (OUTPUT / "database_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== CLEAN DATABASE REPORT ===")
    print("Reviewed pairs merged:", len(audit))
    print("News records:", report["news_records"])
    print("Original source references:", report["source_references"])
    print("Quarantined records:", report["quarantined_records"])
    for result in report["authorization_tests"]:
        print(f"Employee {result['employee_id']} ({result['role']}): "
              f"{result['visible_records']} authorized records")
    print("Unknown employee: DENIED")
    print("Authorization tests: PASSED")
    print("Database: workspace/output/news_clean.db")


if __name__ == "__main__":
    main()
