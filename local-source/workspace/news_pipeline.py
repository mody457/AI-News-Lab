"""AI News Lab 01: extract, normalize, deduplicate and audit synthetic news.

Run from any working directory after placing this file inside workspace/.
This is an offline learning pipeline: it does not modify raw sources or call an LLM.
"""
from pathlib import Path
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
import hashlib
import json
import sqlite3
import unicodedata

from docx import Document
from pypdf import PdfReader

# Paths are relative to the script, not the terminal's current directory.
WORKSPACE = Path(__file__).resolve().parent
RAW = WORKSPACE.parent / "raw"
OUTPUT = WORKSPACE / "output"
FIELDS = ("title", "content", "date", "category", "language",
          "status", "author_id", "location")
META_FIELDS = ("record_id", "date", "category", "language",
               "status", "author_id", "location")

# 1. EXTRACT: collect all three source types.
def read_sql(path):
    # mode=ro prevents accidental database changes.
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(
            "SELECT * FROM raw_news ORDER BY record_id"
        )]


def parse_document(lines):
    """Read the labelled fields in our training PDF/Word format."""
    lines = [line.strip() for line in lines if line.strip()]
    if not lines or lines[0] != "SYNTHETIC NEWS ARCHIVE - TRAINING ONLY":
        raise ValueError("Unexpected document format")
    row, title = {}, []
    body_start = None
    for index, line in enumerate(lines[1:], start=1):
        if line == "Content":
            body_start = index + 1
            break
        key, separator, value = line.partition(":")
        if separator and key in META_FIELDS:
            row[key] = value.strip() or None
        elif "record_id" not in row:
            title.append(line)
        else:
            raise ValueError(f"Unrecognized metadata line: {line}")
    if body_start is None or not row.get("record_id"):
        raise ValueError("Missing Content section or record ID")
    row["title"] = " ".join(title)
    row["content"] = " ".join(lines[body_start:])
    return row


def extract():
    rows, errors, counts = [], [], Counter()

    def add(row, source_type, path):
        row["source"] = {
            "record_id": row["record_id"], "type": source_type,
            "path": path.relative_to(RAW.parent).as_posix()
        }
        rows.append(row)
        counts[source_type] += 1

    db = RAW / "sql" / "news_archive.db"
    for row in read_sql(db):
        add(row, "sql", db)

    for folder, extension, source_type in (
        ("pdf", "*.pdf", "pdf"), ("word", "*.docx", "word")
    ):
        for path in sorted((RAW / folder).glob(extension)):
            try:
                if source_type == "pdf":
                    text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
                    lines = text.splitlines()
                else:
                    lines = [paragraph.text for paragraph in Document(path).paragraphs]
                add(parse_document(lines), source_type, path)
            except Exception as exc:
                errors.append({"path": path.relative_to(RAW.parent).as_posix(),
                               "error": str(exc)})
    return rows, counts, errors

# 2. TRANSFORM: standardize formats without inventing missing facts.
def clean_text(value):
    if value is None:
        return None
    value = unicodedata.normalize("NFC", str(value))
    return " ".join(value.split()) or None


def normalize_date(value):
    if not value:
        return None
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            pass
    return None


STATUS_MAP = {
    "published": "Published", "منشور": "Published",
    "draft": "Draft", "مسودة": "Draft",
    "confidential": "Confidential", "سري": "Confidential"
}
LANGUAGE_MAP = {"en": "en", "english": "en", "ar": "ar", "arabic": "ar"}


def normalize(row):
    record = {field: clean_text(row.get(field)) for field in FIELDS}
    record["date"] = normalize_date(record["date"])
    record["language"] = LANGUAGE_MAP.get((record["language"] or "").casefold())
    record["status"] = STATUS_MAP.get((record["status"] or "").casefold())
    try:
        record["author_id"] = int(record["author_id"])
    except (ValueError, TypeError):
        record["author_id"] = None
    record["sources"] = [row["source"]]
    record["review_reasons"] = []
    if record["status"] is None:
        record["review_reasons"].append("unknown_status")
    if not record["title"] or not record["content"]:
        record["review_reasons"].append("missing_text")
    return record

# 3. DEDUPLICATE: merge exact normalized records, retain all source references.
# Include metadata in the fingerprint so differing permissions are never silently merged.
def fingerprint(record):
    values = [record[field] for field in FIELDS]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()


def deduplicate(records):
    unique = {}
    for record in records:
        key = fingerprint(record)
        if key in unique:
            unique[key]["sources"].extend(record["sources"])
        else:
            record["news_id"] = "N-" + key[:16]
            unique[key] = record
    return list(unique.values())

# 4. DATA QUALITY: flag possible duplicates and conflicting classifications for review.
# Candidate blocking by equal normalized title makes this simple for our small archive.
# It is NOT a general semantic deduplication or spelling correction model.
def review_candidates(records):
    by_title = {}
    candidates = []
    for record in records:
        if record["title"]:
            by_title.setdefault(record["title"].casefold(), []).append(record)
    for group in by_title.values():
        for index, first in enumerate(group):
            for second in group[index + 1:]:
                score = SequenceMatcher(None, first["content"] or "",
                                        second["content"] or "", autojunk=False).ratio()
                if score < 0.85:
                    continue
                conflict = any(first[k] != second[k] for k in ("status", "author_id"))
                reason = "permission_conflict" if conflict else "possible_duplicate"
                if conflict:
                    for item in (first, second):
                        if reason not in item["review_reasons"]:
                            item["review_reasons"].append(reason)
                candidates.append({
                    "first": first["news_id"], "second": second["news_id"],
                    "similarity": round(score, 3), "review": reason,
                    "source_ids": [[s["record_id"] for s in item["sources"]]
                                   for item in (first, second)]
                })
    return candidates

# 5. LOAD: write a new staging dataset and a quality report, never edit raw/.
def main():
    if not RAW.is_dir():
        raise SystemExit("Place news_pipeline.py in AI-News-Lab/workspace/ and run it again.")
    rows, counts, errors = extract()
    normalized = [normalize(row) for row in rows]
    records = deduplicate(normalized)
    candidates = review_candidates(records)
    missing = Counter(field for record in records for field in FIELDS
                      if record[field] is None)
    quarantine = [r["news_id"] for r in records if r["review_reasons"]]
    report = {
        "source_counts": {key: counts[key] for key in ("sql", "pdf", "word")},
        "raw_records": len(rows),
        "records_after_exact_dedup": len(records),
        "exact_duplicates_merged": len(rows) - len(records),
        "possible_duplicate_pairs": len(candidates),
        "missing_fields": dict(sorted(missing.items())),
        "quarantined_record_ids": quarantine,
        "status_counts": dict(Counter(r["status"] or "Unknown" for r in records)),
        "extraction_errors": errors,
        "review_candidates": candidates,
        "notes": [
            "Staging data only. Not a public index or authorization service.",
            "Near duplicates and missing facts require review; no guessing or destructive deletion.",
            "Quarantined IDs must not be served by a future agent until reviewed.",
            "This parser supports this training archive's document format, not arbitrary PDFs or OCR."
        ]
    }
    OUTPUT.mkdir(exist_ok=True)
    with (OUTPUT / "staged_news.jsonl").open("w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
    (OUTPUT / "quality_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== DATA PIPELINE REPORT ===")
    for name, count in report["source_counts"].items():
        print(f"{name.upper():5}: {count}")
    print("Raw records:", len(rows))
    print("Exact duplicates merged:", report["exact_duplicates_merged"])
    print("Records after exact dedup:", len(records))
    print("Possible duplicate pairs:", len(candidates))
    print("Missing fields:", sum(missing.values()))
    print("Quarantined records:", len(quarantine))
    print("Extraction errors:", len(errors))
    print("Results: workspace/output/")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
