"""Independent key validation, field-level scoring and durable JSONL logging."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile


SOURCE_ID = re.compile(r"^(?:SQL|PDF|WORD)-\d{3}$")
CITATION = re.compile(r"\[((?:SQL|PDF|WORD)-\d{3})\]")


def freeze_key(path):
    path = Path(path)
    raw = path.read_bytes()
    return hashlib.sha256(raw).hexdigest()


def validate_key(plan, db_path):
    cases = plan.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Answer key has no cases.")
    ids, questions = set(), set()
    connection = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        for case in cases:
            if case.get("id") in ids or case.get("question") in questions:
                raise ValueError("Duplicate case ID or question.")
            ids.add(case["id"])
            questions.add(case["question"])
            for source_id in case.get("cite", []):
                if not SOURCE_ID.fullmatch(source_id):
                    raise ValueError(f"Invalid source ID in case {case['id']}.")
                found = connection.execute(
                    "SELECT 1 FROM news_sources WHERE record_id = ?", (source_id,)
                ).fetchone()
                if not found:
                    raise ValueError(f"Unknown source ID in case {case['id']}.")
            if "sql" in case:
                start, end, status, expected, missing = case["sql"]
                count = connection.execute(
                    "SELECT COUNT(*) FROM news WHERE quarantined = 0 AND status = ? AND date >= ? AND date < ?",
                    (status, start, end),
                ).fetchone()[0]
                unknown = connection.execute(
                    "SELECT COUNT(*) FROM news WHERE quarantined = 0 AND status = ? AND date IS NULL",
                    (status,),
                ).fetchone()[0]
                if (count, unknown) != (expected, missing):
                    raise ValueError(f"SQL answer key mismatch in case {case['id']}.")
                if not case.get("expected"):
                    raise ValueError(f"SQL case {case['id']} has no expected answer.")
            if case.get("task") == "answer" and not case.get("expected"):
                raise ValueError(f"Answerable case {case['id']} has no expected answer.")
    finally:
        connection.close()
    return {"cases": len(cases), "questions": questions}


def question_overlaps(questions, prior_questions, threshold=0.82):
    """Return exact or high token overlap against earlier evaluation questions."""
    def words(value):
        return set(re.findall(r"[a-z0-9]+|[\u0600-\u06ff]+", value.casefold()))
    prior = [(question, words(question)) for question in prior_questions]
    matches = []
    for question in questions:
        current = words(question)
        for old, tokens in prior:
            union = current | tokens
            score = len(current & tokens) / len(union) if union else 1.0
            if question.strip().casefold() == old.strip().casefold() or score >= threshold:
                matches.append({"question": question, "prior": old, "jaccard": round(score, 3)})
    return matches


def score_case(case, result):
    """Score required fields independently from citations and language."""
    required = case.get("fields", [])
    claims = result.get("claims", {})
    field_scores = {field: bool(claims.get(field, {}).get("supported")) for field in required}
    required_sources = case.get("cite", [])
    citations = set(CITATION.findall(result.get("answer", "")))
    citation_score = bool(required_sources) and all(source in citations for source in required_sources)
    language_score = result.get("language") == case.get("lang")
    return {
        "fields": field_scores,
        "factual": bool(field_scores) and all(field_scores.values()),
        "citation": citation_score if required_sources else None,
        "language": language_score,
        "refusal": result.get("status") == "insufficient_evidence" if case.get("task") == "refuse" else None,
    }


def append_jsonl_atomic(path, record):
    """Atomically replace the JSONL snapshot so interruption cannot truncate it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if path.exists() else b""
    encoded = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(old)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def rejection_reason(required, selection, supported_fields, raw_answer=""):
    if not isinstance(selection, dict):
        return "selection_not_object"
    if set(selection) != set(required):
        return "required_fields_missing_or_extra"
    if any(value == "NONE" for value in selection.values()):
        return "model_selected_none"
    if not supported_fields:
        return "no_authorized_evidence"
    if raw_answer:
        return "claim_verification_failed"
    return None
