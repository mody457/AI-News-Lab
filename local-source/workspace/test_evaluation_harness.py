"""Focused tests for key checks, scoring and durable evaluator output."""
import json
import tempfile
import unittest
from pathlib import Path

from evaluation_harness import append_jsonl_atomic, question_overlaps, score_case, validate_key


class EvaluationHarnessTests(unittest.TestCase):
    def test_per_field_scoring_catches_incomplete_answers(self):
        case = {"lang":"en", "task":"answer", "fields":["location","measurement"],
                "cite":["SQL-028"]}
        complete = {"language":"en", "answer":"Al Ain, 190 measurements [SQL-028]",
                    "claims":{"location":{"supported":True},"measurement":{"supported":True}}}
        incomplete = {"language":"en", "answer":"Al Ain [SQL-028]",
                      "claims":{"location":{"supported":True}}}
        self.assertTrue(score_case(case, complete)["factual"])
        result = score_case(case, incomplete)
        self.assertFalse(result["factual"])
        self.assertFalse(result["fields"]["measurement"])

    def test_question_overlap_detects_paraphrase_with_high_token_overlap(self):
        found = question_overlaps(
            ["How many households joined the Ras Al Khaimah spending survey?"],
            ["How many households joined the spending survey in Ras Al Khaimah?"])
        self.assertEqual(len(found), 1)

    def test_key_validation_checks_source_ids_and_sql_answer(self):
        plan = {"cases":[{"id":1,"question":"Count?", "task":"answer","expected":"2",
                          "sql":["2026-11-01","2026-12-01","Published",22,2]}]}
        db = Path(__file__).parent / "output" / "news_clean.db"
        result = validate_key(plan, db)
        self.assertEqual(result["cases"], 1)
        plan["cases"][0]["cite"] = ["SQL-999"]
        with self.assertRaises(ValueError):
            validate_key(plan, db)

    def test_atomic_jsonl_write_keeps_old_record(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            append_jsonl_atomic(path, {"id":1,"reply":"first"})
            append_jsonl_atomic(path, {"id":2,"reply":"second"})
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([row["id"] for row in rows], [1, 2])
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
