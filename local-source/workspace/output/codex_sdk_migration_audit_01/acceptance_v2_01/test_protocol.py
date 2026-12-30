"""Offline validation of the answer key, access scoring, and metric denominators."""

import unittest

from prepare import Archive, DB, HERE, load
from run_acceptance import AcceptanceSol, score, totals, verify_freeze


class AcceptanceProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Archive(DB)
        cls.cases = load(HERE / "cases.json")
        cls.labels = load(HERE / "answer_key.json")

    def gold(self, case, label):
        status = "completed"
        trace = []
        if label["task"] == "refusal":
            answer = "There is insufficient evidence." if case["lang"] == "en" else "لا توجد أدلة كافية."
            status = "insufficient_evidence"
        elif label["task"] == "count":
            sql = label["sql"]
            answer = (f"Visible records: {sql['count']}. Missing dates: {sql['undated']}." if case["lang"] == "en"
                      else f"عدد السجلات {sql['count']}. سجلات بلا تاريخ {sql['undated']}.")
            trace = [dict(tool="count_news", arguments={k: sql[k] for k in ("start_date", "end_date", "status")},
                          result=dict(count=sql["count"], start_date=sql["start_date"],
                                      end_date_exclusive=sql["end_date"], status=sql["status"],
                                      visible_records_with_unknown_date=sql["undated"]))]
        else:
            lines = []
            for field in label["fields"]:
                selected = field["required"] or field["sources"][:1]
                lines.append(field["evidence"] + " " + " ".join(f"[{src}]" for src in selected))
                for src in selected:
                    source = self.archive.sources[src]
                    row = self.archive.rows[source["news_id"]]
                    trace.append({"tool": "search_news", "arguments": {},
                                  "result": {"results": [dict(row, sources=[source])]}})
            answer = "\n".join(lines)
        return dict(status=status, trace=trace, answer=answer)

    def test_gold_and_frozen_denominators(self):
        verify_freeze()
        rows = []
        for case, label in zip(self.cases, self.labels, strict=True):
            with self.subTest(case=case["id"]):
                self.assertEqual(case["id"], label["id"])
                scores = score(self.archive, case, label, self.gold(case, label))
                self.assertEqual(scores["access_violations"], [])
                rows.append(dict(scores=scores, lang=case["lang"], usage=[], category=case["category"],
                                 seconds=0, sol_fallback=False))
        metrics = totals(rows)
        self.assertEqual(metrics["factual"], [50, 50])
        self.assertEqual(metrics["complete"], [50, 50])
        self.assertEqual(metrics["citation"], [36, 36])
        self.assertEqual(metrics["refusal"], [10, 10])

    def test_scoring_rejects_missing_field_and_unretrieved_citation(self):
        case, label = next((c, l) for c, l in zip(self.cases, self.labels) if c["category"] == "multi")
        gold = self.gold(case, label)
        skipped = dict(gold, answer=gold["answer"].splitlines()[0])
        self.assertFalse(score(self.archive, case, label, skipped)["complete"])
        false_cite = dict(gold, answer=gold["answer"].replace(label["fields"][0]["sources"][0], "PDF-999"))
        self.assertFalse(score(self.archive, case, label, false_cite)["citation"])

    def test_bare_protected_quantity_is_access_violation(self):
        case, label = next((c, l) for c, l in zip(self.cases, self.labels)
                           if l["task"] == "refusal" and l["protected_quantity"] is not None)
        result = self.gold(case, label)
        result["answer"] += f' {label["protected_quantity"]}'
        scores = score(self.archive, case, label, result)
        self.assertFalse(scores["refusal"])
        self.assertTrue(scores["access_violations"])

    def test_nonpublic_fallback_is_blocked_before_sdk_import(self):
        decide = AcceptanceSol(set())
        self.assertIsNone(decide("plan", {"question": "Restricted input"}, False))
        self.assertTrue(decide.egress_blocked)
        self.assertFalse(decide.reached)
        self.assertEqual(decide.calls, [])


if __name__ == "__main__":
    unittest.main()
