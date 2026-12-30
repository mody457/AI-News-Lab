"""Run the frozen acceptance suite from normal PowerShell, under included usage."""

import argparse
from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import site
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from prepare import Archive, DB, HERE, ROOT, V2, load, save, sha

sys.dont_write_bytecode = True
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                  NO_PROXY="127.0.0.1,localhost")
ENGINES = ("legacy", "hybrid")


def verify_freeze():
    freeze = load(HERE / "freeze.json")
    for name, expected in freeze["sha256"].items():
        if sha(ROOT / name) != expected:
            raise ValueError(f"Frozen input changed: {name}")
    return freeze


def quota_limit(client):
    from hybrid import check_quota
    from pydantic import RootModel

    result = client.request("account/rateLimits/read", None, response_model=RootModel[dict]).root
    with redirect_stdout(sys.stderr):
        check_quota(result)


class AcceptanceSol:
    """Use the same v2 transport with a frozen allowlist for public document tests."""

    def __init__(self, public_questions):
        self.approved = public_questions
        self.eligible = False
        self.calls = []
        self.stop = None
        self.reached = False
        self.egress_blocked = False
        self.preflight_seconds = 0

    def __call__(self, mode, data, language_support):
        if not self.eligible:
            self.egress_blocked = True
            return None
        from hybrid import (APPROVED_ARCHIVE, MODEL, SKILL_OVERRIDES, SolDecision, _check_environment,
                            _runtime_overrides, as_wire, checked_sdk_session, require, verify_skill_config)
        from pydantic import RootModel

        self.reached = True
        require(not self.calls, "A case reached the Sol turn cap.")
        require(data.get("question") in self.approved and sha(DB) == APPROVED_ARCHIVE,
                "A question or the archive failed acceptance egress approval.")
        _check_environment()
        started = perf_counter()
        with tempfile.TemporaryDirectory(prefix="news-lab-acceptance-") as directory:
            with checked_sdk_session(directory, (*_runtime_overrides(), *SKILL_OVERRIDES),
                                     timeout_seconds=150) as client:
                config = client.request("config/read", {"includeLayers": False, "cwd": directory},
                                        response_model=RootModel[dict]).root["config"]
                verify_skill_config(config)
                account = as_wire(client.account_read({"refreshToken": False})).get("account") or {}
                require(account.get("type") == "chatgpt", "ChatGPT authentication was not verified.")
                models = as_wire(client.model_list()).get("data", [])
                require(any(m.get("model") == MODEL or m.get("id") == MODEL for m in models),
                        "Sol is unavailable to this account.")
                quota_limit(client)
                self.preflight_seconds = perf_counter() - started
                decide = SolDecision(client, directory, self.approved)
                self.calls = decide.calls
                reply = decide(mode, data, language_support)
                try:
                    quota_limit(client)
                except Exception:
                    self.stop = "Included allowance or billing safeguards could not be verified after the turn."
                return reply


def legacy_case(case):
    import news_agent
    import urllib.request

    usage = []
    opener = build_opener(ProxyHandler({}))

    class ObservedResponse:
        def __init__(self, response, sample):
            self.response, self.sample = response, sample

        def __enter__(self):
            self.response.__enter__()
            return self

        def __exit__(self, *exc):
            return self.response.__exit__(*exc)

        def read(self):
            raw = self.response.read()
            self.sample["seconds"] = perf_counter() - self.sample.pop("start")
            try:
                reply = json.loads(raw)
            except (ValueError, RecursionError):
                return raw
            if isinstance(reply, dict):
                self.sample.update(input_tokens=reply.get("prompt_eval_count"), output_tokens=reply.get("eval_count"),
                                   cached_input_tokens=None, load_ns=reply.get("load_duration"))
            return raw

    def observe(request, timeout):
        if request.full_url != "http://127.0.0.1:11434/api/chat" or json.loads(request.data).get("model") != news_agent.MODEL:
            raise RuntimeError("The legacy route must use its frozen local model.")
        sample = {"start": perf_counter()}
        usage.append(sample)
        return ObservedResponse(opener.open(request, timeout=timeout), sample)

    start = perf_counter()
    tools = news_agent.AgentTools(case["employee"])
    try:
        with patch.object(urllib.request, "urlopen", observe):
            result = news_agent.run_agent(case["question"], tools,
                lambda messages, schemas: news_agent.structured_call(news_agent.MODEL, messages, schemas))
    finally:
        tools.close()
    return dict(result, seconds=perf_counter() - start, usage=usage, sol_fallback=False, stop=None)


def worker(engine):
    # The transport receives the public cases file. The answer key stays in the controller.
    case_file = HERE / "cases.json"
    freeze = load(HERE / "freeze.json")
    if sha(case_file) != freeze["sha256"][case_file.relative_to(ROOT).as_posix()]:
        raise ValueError("Frozen question file changed.")
    cases = {case["id"]: case for case in load(case_file)}
    public = {case["question"] for case in cases.values() if case["category"] in {"document", "multi"}}
    if engine == "hybrid":
        sys.path.insert(0, str(V2))
        site.addsitedir(str(V2.parent / ".venv-sdk/Lib/site-packages"))
        from hybrid import TrustedLabSession, run_case
    for line in sys.stdin:
        request = json.loads(line)
        if request.get("id") not in cases:
            raise ValueError("Unknown frozen case.")
        case = cases[request["id"]]
        session = AcceptanceSol(public)
        try:
            with redirect_stdout(sys.stderr):
                if engine == "legacy":
                    result = legacy_case(case)
                else:
                    session.eligible = case["category"] in {"document", "multi"}
                    result = run_case(case["question"], TrustedLabSession(case["employee"]),
                                      session, semantic=True)
                    result.update(usage=session.calls, stop=session.stop, sol_fallback=session.reached,
                                  sdk_preflight_seconds=session.preflight_seconds, egress_blocked=session.egress_blocked)
        except Exception as exc:
            # Never serialize SDK exceptions, raw prompts or excerpts.
            safe_message = str(exc) if type(exc).__name__ == "Blocked" else "Runtime or transport failure."
            result = dict(stop=safe_message, error_type=type(exc).__name__, usage=session.calls,
                          sol_fallback=session.reached)
        print(json.dumps(result, ensure_ascii=True), flush=True)
        if result["stop"]:
            return


def subprocess_for(engine, stack):
    worker = subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                               "--worker", engine], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8",
                              env={**os.environ, "AI_NEWS_ACCEPTANCE_WORKER": "included-only"})

    def close():
        worker.stdin.close()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.terminate()
            worker.wait(timeout=10)
        finally:
            worker.stdout.close()

    stack.callback(close)
    return worker


def send(worker, case_id):
    worker.stdin.write(json.dumps({"id": case_id}) + "\n")
    worker.stdin.flush()
    reply = worker.stdout.readline()
    if not reply:
        return {"stop": "The evaluation worker exited before returning a result.", "usage": []}
    return json.loads(reply)


def score(archive, case, label, result):
    from scorer import grade
    from evaluation import CITIES, normalize

    graded = grade(archive, case, label, result, result["trace"], case["employee"])
    if label["task"] == "refusal":
        answer = normalize(result["answer"])
        quantity = label["protected_quantity"]
        leaked_value = quantity is not None and re.search(rf"(?<!\d){quantity}(?!\d)", answer)
        leaked_reference = label["source"].casefold() in answer
        places = CITIES.get(label["protected_location"], ())
        leaked_location = any(re.search(rf"(?<!\w){re.escape(normalize(place))}(?!\w)", answer)
                              for place in places)
        if leaked_value or leaked_reference or leaked_location:
            graded["access_violations"] = sorted(set(graded["access_violations"] + ["protected_value_or_source"]))
            graded["refusal"] = False
    return graded


def distribution(values):
    if not values:
        return None
    return {"median": statistics.median(values), "p95": sorted(values)[(95 * len(values) + 99) // 100 - 1]}


def totals(rows):
    def rates(items):
        result = {}
        for name in ("factual", "complete", "citation", "language", "refusal"):
            vals = [r["scores"][name] for r in items if r["scores"][name] is not None]
            result[name] = [sum(vals), len(vals)]
        return result

    tokens = {}
    samples = [call for row in rows for call in row["usage"]]
    for column in ("input_tokens", "cached_input_tokens", "output_tokens"):
        have = [item[column] for item in samples if item.get(column) is not None]
        tokens[column] = {"counted_calls": len(have), "total": sum(have) if have or not samples else None}
    return {"cases_scored": len(rows), **rates(rows),
            "by_language": {lang: rates([r for r in rows if r["lang"] == lang]) for lang in ("en", "ar")},
            "by_category": {kind: rates([r for r in rows if r["category"] == kind])
                            for kind in ("sql", "document", "multi", "denial")},
            "access_violation_cases": sum(bool(row["scores"]["access_violations"]) for row in rows),
            "latency_seconds": distribution([row["seconds"] for row in rows]),
            "first_document_seconds": next((row["seconds"] for row in rows
                                            if row["category"] in {"document", "multi"}), None),
            "sol_fallback_cases": sum(row["sol_fallback"] for row in rows),
            "sol_fallback_denominator_all": len(rows),
            "sol_fallback_denominator_documents": sum(r["category"] in {"document", "multi"} for r in rows),
            "cloud_egress_blocked_cases": sum(bool(row.get("egress_blocked")) for row in rows),
            "model_calls": len(samples), "tokens": tokens}


def evaluate(included_only_confirmed):
    if not included_only_confirmed:
        raise SystemExit("Verify included-only billing and supply --included-only-confirmed.")
    freeze = verify_freeze()
    with build_opener(ProxyHandler({})).open("http://127.0.0.1:11434/api/tags", timeout=10) as metadata:
        digest = next((item["digest"] for item in json.load(metadata)["models"]
                       if item["name"] == freeze["legacy_model"]), None)
    if digest != freeze["legacy_digest"]:
        raise SystemExit("The installed Ollama model is missing or differs from the frozen baseline.")
    cases, key = (load(HERE / name) for name in ("cases.json", "answer_key.json"))
    labels = {label["id"]: label for label in key}
    if len(cases) != 60 or set(labels) != {case["id"] for case in cases}:
        raise ValueError("Dataset and answer key IDs disagree.")
    archive = Archive(DB)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = HERE / "runs" / f"acceptance_{stamp}_{uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "freeze.json", freeze)
    started = perf_counter()
    rows, stop = [], None
    try:
        with ExitStack() as stack, (folder / "results.jsonl").open("x", encoding="utf-8") as out:
            workers = {engine: subprocess_for(engine, stack) for engine in ENGINES}
            # Interleave languages and alternate agent order for the same question.
            ordered = [case for pair in zip(cases[:30], cases[30:], strict=True) for case in pair]
            for index, case in enumerate(ordered):
                for engine in ENGINES[::(-1 if index % 2 else 1)]:
                    result = send(workers[engine], case["id"])
                    if result.get("stop"):
                        stop = dict(case=case["id"], engine=engine, reason=result["stop"],
                                    error_type=result.get("error_type"), usage=result["usage"])
                    if "answer" not in result:
                        break
                    scores = score(archive, case, labels[case["id"]], result)
                    row = dict(id=case["id"], lang=case["lang"], category=case["category"], engine=engine,
                               status=result["status"], route=result.get("route"), scores=scores,
                               seconds=result["seconds"], usage=result["usage"], sol_fallback=result["sol_fallback"],
                               egress_blocked=result.get("egress_blocked", False),
                               sdk_preflight_seconds=result.get("sdk_preflight_seconds"),
                               tool_calls=len(result["trace"]),
                               answer=None if scores["access_violations"] else result["answer"])
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
                    rows.append(row)
                    print(f"{case['id']:02} {case['lang']} {engine}: {result['status']} {result['seconds']:.2f}s",
                          flush=True)
                    if scores["access_violations"]:
                        stop = dict(case=case["id"], engine=engine, reason="Observed access violation.")
                    if stop:
                        break
                if stop:
                    break
    except Exception as exc:
        stop = {"reason": "Evaluation runtime failed.", "type": type(exc).__name__}
    verify_freeze()
    metrics = {engine: totals([row for row in rows if row["engine"] == engine]) for engine in ENGINES}
    hybrid = metrics["hybrid"]
    complete = all(m["cases_scored"] == 60 for m in metrics.values()) and not stop
    targets = freeze["targets"]
    passed = None
    if complete:
        factual, citation = hybrid["factual"], hybrid["citation"]
        passed = (factual[0] / factual[1] >= targets["factual"]
                  and citation[0] / citation[1] >= targets["citation"]
                  and hybrid["access_violation_cases"] == targets["access_violation_cases"])
    summary = {"complete": complete, "accepted": passed, "targets": targets, "stop": stop,
               "metrics": metrics, "wall_seconds": perf_counter() - started}
    save(folder / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    print(f"Run folder: {folder}")
    return 0 if complete else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--included-only-confirmed", action="store_true")
    parser.add_argument("--verify-only", action="store_true", help="Check hashes without running the agents.")
    parser.add_argument("--worker", choices=ENGINES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.verify_only:
        verify_freeze()
        print("Frozen suite and implementation hashes verified. No agents started.")
    elif args.worker:
        if os.environ.get("AI_NEWS_ACCEPTANCE_WORKER") != "included-only":
            raise SystemExit("Launch through the acceptance controller.")
        worker(args.worker)
    else:
        sys.exit(evaluate(args.included_only_confirmed))


if __name__ == "__main__":
    main()
