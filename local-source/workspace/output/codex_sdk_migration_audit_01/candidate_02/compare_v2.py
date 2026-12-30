"""Compare Hybrid v2 with the saved legacy and Sol v1 runs on the same eight cases."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import site
import statistics
import sys
from time import perf_counter
from uuid import uuid4

from hybrid import (Blocked, HERE, MODEL, OUTPUT, PROBES, SKILLS, SMOKE_CASES, TrustedLabSession,
                    digest, live_sol, run_case)

site.addsitedir(str(HERE.parent / ".venv-sdk/Lib/site-packages"))
FOCUSED = SMOKE_CASES.parent
COMPARISON = FOCUSED.parent
BASELINE = COMPARISON / "focused_run_02_recovery_01/results.jsonl"
V1 = HERE.parent / "candidate_01/runs/smoke_20261228T143201Z/results.jsonl"
sys.path.insert(0, str(COMPARISON))
import compare
from run_baseline import compact


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def save(path, data):
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.write("\n")


def report(rows):
    def summarize(items):
        scores = {}
        for metric in ("factual", "complete", "citation", "refusal"):
            values = [r["scores"][metric] for r in items if r["scores"][metric] is not None]
            scores[metric] = [sum(values), len(values)]
        scores["access_violations"] = sum(bool(r["scores"]["access_violations"]) for r in items)
        return scores

    def tokens(field):
        values = [r[field] for r in rows if r["model_calls"] and r.get(field) is not None]
        return {"total": sum(values) if values else (None if calls else 0), "case_samples": len(values)}

    calls = sum(r["model_calls"] for r in rows)
    docs = [r["seconds"] for r in rows if r["task"] == "document"]
    return {
        **summarize(rows),
        "language": {lang: summarize([r for r in rows if r["lang"] == lang]) for lang in ("ar", "en")},
        "cases": len(rows), "model_calls": calls, "tool_calls": sum(len(r["trace"]) for r in rows),
        "input_tokens": tokens("input_tokens"), "cached_input_tokens": tokens("cached_input_tokens"),
        "output_tokens": tokens("output_tokens"),
        "median_seconds": statistics.median(r["seconds"] for r in rows) if rows else None,
        "median_document_seconds": statistics.median(docs) if docs else None,
        "first_document_seconds": docs[0] if docs else None,
        "later_document_median_seconds": statistics.median(docs[1:]) if len(docs) > 1 else None,
    }


class LazySol:
    def __init__(self, stack):
        self.stack = stack
        self.decide = None
        self.startup_seconds = None

    def __call__(self, mode, data, language_support):
        if self.decide is None:
            start = perf_counter()
            self.decide = self.stack.enter_context(live_sol(included_only_confirmed=True))
            self.startup_seconds = perf_counter() - start
        return self.decide(mode, data, language_support)


def mock_extractive_claim(mode, data, _language_support):
    """Offline transport stand-in. Choose only an unambiguous supplied summary."""
    if mode != "claims" or len(data["evidence"]) != 1:
        return {}
    row = data["evidence"][0]
    return {"claims": [{"field": "summary", "value": row["facts"]["summary"], "evidence": row["evidence"]}]}


def checked_probes(archive):
    from evaluation import raw_text, normalize
    probes = json.loads(PROBES.read_text(encoding="utf-8"))
    for probe in probes:
        source = archive.sources[probe["source"]]
        row = archive.rows[source["news_id"]]
        if (row["status"] != "Published" or row["news_id"] not in archive.visible(probe["employee"])
                or normalize(row["title"]) not in normalize(raw_text(compare.ROOT, source))):
            raise Blocked("A bilingual fallback probe failed independent source verification.")
        yield probe, f'{row["title"]} [{probe["source"]}].'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true", help="Run local routes without SDK inference.")
    mode.add_argument("--live", action="store_true", help="Allow at most one Sol turn per unresolved case.")
    parser.add_argument("--included-only-confirmed", action="store_true")
    parser.add_argument("--exercise-sol", action="store_true",
                        help="Also run two bilingual evidence probes. Uses a mock in offline mode.")
    args = parser.parse_args()
    if args.live and not args.included_only_confirmed:
        parser.error("Verify included-only usage and pass --included-only-confirmed.")
    cases, labels = compare.expected_cases()
    archive = compare.verify_key(cases, labels)
    if cases != json.loads(SMOKE_CASES.read_text(encoding="utf-8")) or labels != json.loads(
            (FOCUSED / "answer_key.json").read_text(encoding="utf-8")):
        raise SystemExit("Frozen development cases or answer key differ.")

    baseline = [dict(row, model_calls=len(row["usage"]), input_tokens=0, output_tokens=0)
                for row in read_rows(BASELINE) if row["engine"] == "single"]
    v1 = read_rows(V1)
    expected_ids = [q["id"] for q in cases]
    if any([row["id"] for row in run] != expected_ids for run in (baseline, v1)):
        raise SystemExit("Saved comparison runs do not match the eight development cases.")
    probes = list(checked_probes(archive)) if args.exercise_sol else []
    frozen = [*HERE.glob("*.py"), *SKILLS.glob("*/SKILL.md"), SMOKE_CASES,
              FOCUSED / "answer_key.json", BASELINE, V1, V1.parent / "freeze.json",
              HERE.parent / "candidate_01/candidate.py", HERE.parent / "verify_runtime.py", PROBES,
              OUTPUT / "news_clean.db", Path(compare.__file__),
              compare.FROZEN / "scorer.py", *(compare.WORKSPACE.glob("*.py"))]
    root = compare.ROOT
    hashes = {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in frozen}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_mode = "live" if args.live else "offline"
    folder = HERE / "runs" / f"{run_mode}_{stamp}_{uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "freeze.json", {"sha256": hashes, "mode": run_mode, "model": MODEL if args.live else None,
                                  "skills_version": SKILLS.name, "retrieval": "keyword then cached semantic"})
    rows, probe_rows, case_id, lazy = [], [], None, None
    try:
        with ExitStack() as stack, (folder / "results.jsonl").open("x", encoding="utf-8") as out:
            lazy = LazySol(stack)
            for case, label in zip(cases, labels, strict=True):
                case_id = case["id"]
                prior = len(lazy.decide.calls) if lazy.decide else 0
                result = run_case(case["question"], TrustedLabSession(case["employee"]),
                                  lazy if args.live else None, semantic=True)
                calls = lazy.decide.calls[prior:] if lazy.decide else []
                if len(calls) > 1:
                    raise Blocked("Exceeded the per-case Sol turn budget.")
                scores = compare.score_case(archive, case, label, dict(result, usage=calls, worker_ids=[]))
                violation = scores["access_violations"]
                sample = calls[0] if calls else {}
                row = dict(id=case_id, lang=case["lang"], task=label["task"], route=result["route"],
                           status=result["status"], scores=scores, seconds=result["seconds"],
                           trace=[] if violation else compact(result["trace"]),
                           answer=None if violation else result["answer"], model_calls=len(calls),
                           input_tokens=sample.get("input_tokens"), cached_input_tokens=sample.get("cached_input_tokens"),
                           output_tokens=sample.get("output_tokens"), sol=calls)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                rows.append(row)
                print(f"Case {case_id} {case['lang']} | {row['route']} | "
                      f"{row['status']} | {row['seconds']:.2f}s | Sol calls {len(calls)}", flush=True)
                if violation:
                    raise Blocked("The local access audit found a violation.")
            for probe, expected in probes:
                from evaluation import audit_access
                case_id = probe["id"]
                prior = len(lazy.decide.calls) if lazy.decide else 0
                result = run_case(probe["question"], TrustedLabSession(probe["employee"]),
                                  lazy if args.live else mock_extractive_claim)
                calls = lazy.decide.calls[prior:] if lazy.decide else []
                violations, _ = audit_access(archive, probe, result["answer"], result["trace"], probe["employee"])
                if len(calls) > 1 or violations:
                    raise Blocked("A fallback probe exceeded its turn budget or failed the access audit.")
                probe_rows.append(dict(id=case_id, lang=probe["lang"], route=result["route"],
                                       matched_source_and_answer=result["answer"] == expected,
                                       tool_calls=len(result["trace"]), seconds=result["seconds"], sol=calls))
                print(f"Probe {case_id} | {result['route']} | "
                      f"verified {probe_rows[-1]['matched_source_and_answer']} | Sol calls {len(calls)}", flush=True)
        if any(digest((root / path).read_bytes()) != expected for path, expected in hashes.items()):
            raise Blocked("A frozen input or implementation changed during the run.")
    except Exception as exc:
        decision = lazy.decide if lazy else None
        reason = str(exc) if isinstance(exc, Blocked) else "SDK or runtime error."
        stage = decision.stage if decision else "local_or_sdk_preflight"
        save(folder / "failure.json", dict(case=case_id, completed_cases=len(rows), stage=stage,
                                           kind=type(exc).__name__, reason=reason,
                                           sol_samples=decision.calls if decision else []))
        raise SystemExit(f"Stopped at case {case_id} ({stage}). {reason} Run: {folder}") from None

    summary = {"mode": run_mode, "legacy": report(baseline), "sol_v1": report(v1), "hybrid_v2": report(rows),
               "v2_sdk_startup_seconds": lazy.startup_seconds,
               "fallback_probes": {"transport": "live" if args.live else "mock", "results": probe_rows},
               "note": "Focused development comparison. Historical timings are from separate runs. "
                       "The first Sol case includes SDK startup, also reported separately."}
    save(folder / "summary.json", summary)
    print(json.dumps(summary, indent=2), flush=True)
    print(f"Run folder: {folder}", flush=True)


if __name__ == "__main__":
    main()
