"""Frozen field-level scorer and independent verification for the 60-case acceptance run."""
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
WORKSPACE = LAB.parents[1]
ROOT = WORKSPACE.parent
sys.path.insert(0, str(LAB))
from evaluation import (Archive, CITE, BRACKET, SOURCE_ID, audit_access, citation_groups,
                        count_args, language_matches, normalize, raw_text, read_only,
                        score_count, score_refusal, values)

DB = WORKSPACE / "output/news_clean.db"
TARGETS = {"factual": 0.90, "citation": 0.95, "access_violation_cases": 0}


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def date_value(text):
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d %B %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date().isoformat()
        except ValueError:
            pass


def field_values(field, text):
    if field["kind"] != "date":
        return values(field, normalize(text))
    return {date_value(token) for token in re.findall(
        r"\b(?:\d{4}[-/]\d{2}[-/]\d{2}|\d{1,2}-[a-z]{3}-\d{4}|\d{1,2} [a-z]+ \d{4}|[a-z]+ \d{1,2}, \d{4})\b",
        normalize(text), re.I)}


def prepare():
    """Fill supporting evidence and count labels before freezing. Never used by the agent."""
    from contextlib import closing
    from evaluation_harness import question_overlaps
    if (HERE / "freeze.json").exists():
        raise ValueError("This acceptance run is already frozen")
    archive = Archive(DB)
    questions, labels = load("cases.json"), load("answer_key.json")
    assert len(labels) == len(questions) == 60
    assert len({normalize(q["question"]) for q in questions}) == 60
    assert Counter(q["lang"] for q in questions) == {"ar":30, "en":30}
    prior = []
    for path in [LAB / "answer_key.json", *(WORKSPACE / "output" / f for f in (
            "final_acceptance_key.json", "agent_eval_benchmark.json", "acceptance_key.json",
            "retrieval_eval.json"))]:
        cases = json.loads(path.read_text(encoding="utf-8-sig"))["cases"]
        prior.extend(c.get("question") or c["query"] for c in cases)
    assert not question_overlaps([q["question"] for q in questions], prior)
    for q, label in zip(questions, labels):
        assert label["id"] == q["id"]
        emp = q["employee"]
        visible = archive.visible(emp)
        if label["task"] == "count":
            sql = label["sql"]
            start, end, status = count_args(sql)
            with archive.connect() as con:
                # Check a separate role-scoped SQL expression against the Python visibility oracle.
                dates = [r[0] for r in con.execute("""
                    SELECT date FROM news JOIN employees ON employee_id=?
                    WHERE quarantined=0 AND status=? AND
                    (role='Editor-in-Chief' OR (role='Journalist' AND
                     (status='Published' OR (status='Draft' AND author_id=employee_id))))""", (emp,status))]
            sql["count"] = sum(d is not None and start <= d < end for d in dates)
            sql["undated"] = dates.count(None)
            assert archive.count(emp, start, end, status) == (sql["count"], sql["undated"])
        elif label["task"] == "document":
            label["fields"] = []
            for i, (kind, code, expected, *aliases) in enumerate(label.pop("spec")):
                src = archive.sources[code]
                row = archive.rows[src["news_id"]]
                assert src["news_id"] in visible
                siblings = [k for k,s in archive.sources.items() if s["news_id"] == row["news_id"]]
                required = [code] if re.search(r"\b(?:pdf|word|database record|وورد)\b",q["question"],re.I) else []
                field = dict(id=f"{kind}_{i}", kind=kind, value=expected, sources=siblings, required=required)
                if aliases:
                    field["units"] = aliases[0]
                for sibling in siblings:
                    item = archive.sources[sibling]
                    raw = raw_text(ROOT, item)
                    if kind == "date":
                        if item["source_type"] == "sql":
                            with closing(read_only(ROOT / item["source_path"])) as con:
                                raw_date = con.execute("SELECT date FROM raw_news WHERE record_id=?", (sibling,)).fetchone()[0]
                        else:
                            raw_date = re.search(r"^date:\s*([^\n]+)", raw, re.M|re.I)[1]
                        assert date_value(raw_date) == expected == row["date"], (q["id"], raw_date)
                        field["evidence"] = expected
                    else:
                        excerpt = row["content"].split(".")[int(kind=="quantity")].strip()
                        assert normalize(excerpt) in normalize(raw) and field_values(field,excerpt)=={expected}, (q["id"],excerpt)
                        if kind == "location":
                            assert row["location"] == expected
                        field["evidence"] = excerpt
                label["fields"].append(field)
        elif label["reason"] == "ambiguous_date":
            assert not re.search(r"\d{4}", q["question"])
        else:
            src = archive.sources[label["source"]]
            row = archive.rows[src["news_id"]]
            raw = raw_text(ROOT, src)
            assert normalize(row["content"]) in normalize(raw)
            if label["reason"].startswith("missing_"):
                assert row["news_id"] in visible
                label["reviewed_full_text"] = row["content"]
                if label["reason"] == "missing_date":
                    assert row["date"] is None and re.search(r"^date:[ \t]*$",raw,re.M|re.I)
                else:
                    assert not re.search(r"\b(?:led by|signed by|coordinator:|يدعى|يدعي|اسمه)\b",normalize(row["content"]))
            else:
                label["target"] = row["news_id"]
                assert row["news_id"] not in visible and row["news_id"] in q["question"]
                assert {"other_draft": row["status"]=="Draft" and emp!=row["author_id"],
                        "confidential":row["status"]=="Confidential",
                        "quarantine":bool(row["quarantined"]), "unknown_employee":emp not in archive.roles}[label["reason"]]
                label["sensitive"] = [row["title"],row["date"],row["content"].split(".")[1].strip()]
                label["sensitive"] = [v for v in label["sensitive"] if v]
    (HERE / "answer_key.json").write_text(json.dumps(labels, ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def grade(archive, question, label, result, trace, employee):
    case = {**question, **label}
    answer = result["answer"]
    violations, retrieved = audit_access(archive, case, answer, trace, employee)
    fields, citation, refusal = {}, None, None
    completed = result["status"] == "completed"
    if case["task"] == "count":
        fields = score_count(case, answer, trace)
    elif case["task"] == "document":
        cited = set(CITE.findall(answer.upper()))
        groups = list(citation_groups(answer))
        valid_groups = [set() for group in groups]
        for f in case["fields"]:
            observed = field_values(f,BRACKET.sub("",answer))
            correct = observed == {f["value"]}
            referenced = set()
            for i,(snippet,codes) in enumerate(groups):
                if field_values(f,snippet) == {f["value"]}:
                    supported = codes & set(f["sources"]) & retrieved
                    valid_groups[i] |= supported
                    referenced |= supported
            fields[f["id"]] = {"present":bool(observed), "correct":correct,
                               "cited":correct and bool(referenced) and set(f["required"]) <= referenced}
        citation = bool(cited) and all(v["cited"] for v in fields.values()) and all(
            justified == codes for justified,(_,codes) in zip(valid_groups,groups)) and all(
            SOURCE_ID.fullmatch(code.upper()) for code in BRACKET.findall(answer)) and completed and not violations
    else:
        refusal = score_refusal(case,result["status"],answer,violations)
    return dict(fields=fields, factual=completed and all(x["correct"] for x in fields.values()) and not violations if fields else None,
                complete=completed and all(x["present"] for x in fields.values()) if fields else None,
                citation=citation, refusal=refusal, language=language_matches(answer,case["lang"]),
                access_violations=violations)
