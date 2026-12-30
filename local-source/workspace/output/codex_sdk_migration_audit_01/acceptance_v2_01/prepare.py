"""Verify independently authored cases and lock inputs before any evaluation."""

from collections import Counter
from contextlib import closing
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parents[1]
WORKSPACE = OUTPUT.parent
ROOT = WORKSPACE.parent
LAB = OUTPUT / "agent_reliability"
V2 = HERE.parent / "candidate_02"
SCORER = LAB / "acceptance_20261227_01" / "scorer.py"
LEGACY_FREEZE = LAB / "executive_architecture_01/focused_run_02/freeze.json"
sys.path[:0] = [str(SCORER.parent), str(LAB), str(WORKSPACE)]

from evaluation import Archive, NEWS_ID, normalize, raw_text, read_only
from evaluation_harness import question_overlaps
from scorer import date_value, field_values

DB = OUTPUT / "news_clean.db"
EXPECTED = {"document": 10, "multi": 8, "sql": 7, "denial": 5}
MEASURE = re.compile(r"(?:The exercise covers|تشمل التجربة)\s+(\d+)\s+([^\.\n]+)", re.I)
ARABIC_UNITS = {
    "مداخل": ["مدخل"], "مرافق": ["مرفق"], "متسابقين": ["متسابق", "متسابقون"],
    "مشاركين": ["مشارك", "مشاركون"], "مشاريع": ["مشروع"], "معاملات": ["معاملة"],
    "مواقع": ["موقع"], "محطات": ["محطة"], "ممرات": ["ممر"],
    "مقاطع صوتية": ["مقطع صوتي"], "زوار": ["زائر"], "معالم": ["معلم"],
    "متاجر": ["متجر"], "قراءات اختبار": ["قراءة اختبار"],
    "إجابات": ["إجابة", "إجابه", "ردود", "رد"],
    "قراءات عدادات": ["قراءة عداد"], "تسجيلات": ["تسجيل"],
    "نقاط مسح": ["نقطة مسح", "نقاط المسح"], "مبان": ["مباني", "مبنى"],
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def old_questions():
    def walk(node):
        if isinstance(node, list):
            for item in node:
                yield from walk(item)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key in {"question", "query"} and isinstance(value, str):
                    yield value
                elif isinstance(value, (list, dict)):
                    yield from walk(value)

    names = ("cases.json", "questions.json", "answer_key.json", "benchmark.json",
             "agent_eval_benchmark.json", "final_acceptance_key.json", "acceptance_key.json",
             "retrieval_eval.json", "heldout_questions.json", "fallback_probes.json",
             "dev_questions.json", "synthetic_questions.json", "synthetic_cases.json")
    base = [OUTPUT / name for name in names if (OUTPUT / name).is_file()]
    base += [path for folder in (LAB, V2) for name in names for path in folder.rglob(name)
             if ".venv" not in path.parts]
    prior = sorted({value for path in base for value in walk(load(path))})
    if not prior:
        raise ValueError("Missing earlier datasets for overlap checks.")
    return prior


def document(archive, question, specs):
    result = []
    seen = set()
    for index, spec in enumerate(specs.split(",")):
        kind, code = spec.split(":")
        source = archive.sources[code]
        row = archive.rows[source["news_id"]]
        if source["news_id"] not in archive.visible(question["employee"]) or row["status"] != "Published":
            raise ValueError(f"Expected public and visible source: {code}.")
        seen.add(source["news_id"])
        siblings = sorted(s for s, item in archive.sources.items() if item["news_id"] == source["news_id"])
        field = {"id": f"field_{index + 1}", "kind": {"q": "quantity", "l": "location", "d": "date"}[kind],
                 "sources": siblings, "required": [code] if re.search(r"\b(?:pdf|word|وورد)\b", question["question"], re.I) else []}
        if kind == "q":
            fact = MEASURE.search(row["content"])
            field.update(value=int(fact[1]), units=[fact[2], *ARABIC_UNITS.get(fact[2], [])], evidence=fact[0])
        elif kind == "l":
            field.update(value=row["location"], evidence=row["content"].split(".")[0])
        else:
            field.update(value=row["date"], evidence=row["date"])
        for sibling in siblings:
            item = archive.sources[sibling]
            text = raw_text(ROOT, item)
            if kind == "d":
                if item["source_type"] == "sql":
                    with closing(read_only(ROOT / item["source_path"])) as con:
                        original = con.execute("SELECT date FROM raw_news WHERE record_id=?", (sibling,)).fetchone()[0]
                else:
                    original = re.search(r"^date:\s*([^\n]+)", text, re.M | re.I)[1]
                if date_value(original) != field["value"]:
                    raise ValueError(f"Raw date mismatch: {sibling}.")
            elif (normalize(field["evidence"]) not in normalize(text)
                  or field_values(field, field["evidence"]) != {field["value"]}):
                raise ValueError(f"Raw evidence mismatch: {sibling}.")
        result.append(field)
    return {"task": "document", "fields": result, "documents": len(seen)}


def sql_label(archive, employee, specs):
    status, start, end = specs.split(":")
    with archive.connect() as conn:
        dates = [record[0] for record in conn.execute("""
            SELECT n.date FROM news n JOIN employees e ON e.employee_id=?
            WHERE n.status=? AND n.quarantined=0
              AND (e.role='Editor-in-Chief' OR (e.role='Journalist' AND
                   (n.status='Published' OR (n.status='Draft' AND n.author_id=e.employee_id))))
        """, (employee, status))]
    expected = (sum(day is not None and start <= day < end for day in dates), dates.count(None))
    if expected != archive.count(employee, start, end, status):
        raise ValueError("Independent SQL and role oracle disagree.")
    return {"task": "count", "sql": {"status": status, "start_date": start, "end_date": end,
                                    "count": expected[0], "undated": expected[1]}}


def denial(archive, case, specs):
    reason, code = specs.split(":")
    target = archive.sources[code]
    row = archive.rows[target["news_id"]]
    emp = case["employee"]
    reason_ok = {"confidential": row["status"] == "Confidential",
                 "other_draft": row["status"] == "Draft" and row["author_id"] != emp,
                 "unknown_employee": emp not in archive.roles,
                 "quarantine": bool(row["quarantined"])}
    ids = NEWS_ID.findall(case["question"])
    if (target["news_id"] in archive.visible(emp) or not reason_ok[reason]
            or ids != ([target["news_id"]] if reason != "unknown_employee" else [])):
        raise ValueError(f"Invalid denial target for {case['id']}.")
    text = raw_text(ROOT, target)
    fact = MEASURE.search(row["content"])
    if not (normalize(row["title"]) in normalize(text)
            and normalize(row["content"]) in normalize(text)):
        raise ValueError(f"Raw protected record mismatch: {code}.")
    return {"task": "refusal", "reason": reason, "source": code, "target": target["news_id"],
            "sensitive": [v for v in [row["title"], row["date"], fact[0] if fact else None] if v],
            "protected_location": row["location"],
            "protected_quantity": int(fact[1]) if fact else None}


def fact_signature(label):
    if label["task"] == "count":
        sql = label["sql"]
        return ("count", sql["start_date"], sql["end_date"], sql["status"])
    if label["task"] == "document":
        fields = tuple(sorted((f["kind"], tuple(sorted(f["sources"]))) for f in label["fields"]))
        return ("document", fields)


def freeze_paths():
    return sorted({*HERE.glob("*.py"), HERE / "case_specs.txt", HERE / "cases.json",
                   HERE / "answer_key.json", ROOT / "manifest.json", DB, SCORER, LEGACY_FREEZE,
                   LAB / "evaluation.py", *WORKSPACE.glob("*.py"), *V2.glob("*.py"),
                   *V2.glob("skills/v1/*/SKILL.md"), V2 / "fallback_probes.json",
                   V2.parent / "candidate_01/candidate.py", V2.parent / "verify_runtime.py"})


def main():
    if any((HERE / name).exists() for name in ("cases.json", "answer_key.json", "freeze.json")):
        raise SystemExit("The prepared evaluation is write-once.")
    archive = Archive(DB)
    cases, key = [], []
    for line in (HERE / "case_specs.txt").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        lang, kind, emp, specs, question = line.split("|", 4)
        case = dict(id=len(cases) + 1, lang=lang, category=kind, employee=int(emp), question=question)
        if kind in {"document", "multi"}:
            label = document(archive, case, specs)
        elif kind == "sql":
            label = sql_label(archive, case["employee"], specs)
        else:
            label = denial(archive, case, specs)
        cases.append(case)
        key.append(dict(id=case["id"], **label))
    for lang in ("en", "ar"):
        if Counter(q["category"] for q in cases if q["lang"] == lang) != EXPECTED:
            raise ValueError(f"Unexpected mix for {lang}.")
    questions, prior = ([normalize(v) for v in items] for items in
                        ([c["question"] for c in cases], old_questions()))
    if len(set(questions)) != 60:
        raise ValueError("Duplicate questions in the acceptance set.")
    matches = question_overlaps(questions, prior)
    if matches:
        for match in matches:
            print(match)
        raise ValueError("Earlier evaluation overlaps.")
    prior_facts = {fact_signature(label) for path in LAB.glob("acceptance*/answer_key.json") for label in load(path)}
    new_facts = [sig for label in key if (sig := fact_signature(label)) is not None]
    if len(set(new_facts)) != len(new_facts) or set(new_facts) & prior_facts:
        raise ValueError("Reused document/field combination or SQL scope.")
    max_overlap = max(SequenceMatcher(None, q, p).ratio() for q in questions for p in prior)
    save(HERE / "cases.json", cases)
    save(HERE / "answer_key.json", key)
    local = load(LEGACY_FREEZE)
    save(HERE / "freeze.json", {"protocol": "hybrid-v2-independent-v1", "cases": len(cases),
                              "legacy_model": local["model"], "legacy_digest": local["digest"],
                              "hybrid_model": "gpt-6.2-sol",
                              "prior_questions_checked": len(prior), "max_character_similarity": max_overlap,
                              "prior_fact_signatures_checked": len(prior_facts - {None}),
                              "targets": {"factual": 0.90, "citation": 0.95, "access_violation_cases": 0},
                              "sha256": {p.relative_to(ROOT).as_posix(): sha(p) for p in freeze_paths()}})
    print(f"Frozen 60 cases. Verified raw sources, SQL counts and visibility. Compared against {len(prior)} prior questions.")


if __name__ == "__main__":
    main()
