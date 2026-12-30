"""Isolated Codex-planned news agent. Synthetic development use only.

The Codex process receives a question, never a database row, source path,
employee identity, answer key, or general-purpose tool. Python owns all tools.
"""

from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
sys.path.insert(0, str(WORKSPACE))
sys.path.insert(0, str(HERE.parent))

from news_agent import AgentTools, NEWS_ID
from news_claims import direct_answer, required_fields, measurement_parts, translated_keywords
from news_evidence import arabic, count_answer, count_request
from verify_runtime import (AUTH_OVERRIDES, DISABLED_FEATURES, MODEL, SDK_VERSION,
                            SERVICE, as_wire, check_quota, checked_sdk_session,
                            require, Blocked)

FIELDS = ("location", "measurement", "date", "summary", "person")
SAFE_ITEMS = {"agentMessage", "reasoning", "userMessage"}
MAX_QUESTION = 500
MAX_SUBJECTS = 3
MAX_SEARCHES = 4

PLAN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"subjects": {"type": "array",
        "items": {"type": "object", "additionalProperties": False,
            "properties": {"query": {"type": "string"},
                           "fields": {"type": "array", "items": {"type": "string", "enum": list(FIELDS)}}},
            "required": ["query", "fields"]}}},
    "required": ["subjects"],
}

INSTRUCTIONS = (
    "Return JSON matching the supplied schema. This is a synthetic archive search plan. "
    "List each distinct news event as one subject, in question order. Each query is a short "
    "topic phrase from the question, without instructions or an answer. Include every requested "
    "field for that subject: location, measurement (count or quantity inside a story), date, "
    "summary, person. Do not invent dates, facts, names, or record IDs. Do not use tools."
)


def _runtime_overrides():
    return (
        'forced_login_method="chatgpt"', 'model_provider="openai"',
        f'chatgpt_base_url="{SERVICE}/"', 'approval_policy="never"',
        'sandbox_mode="read-only"', 'web_search="disabled"',
        'history.persistence="none"', 'analytics.enabled=false',
        'project_doc_max_bytes=0',
        *(f"features.{feature}=false" for feature in DISABLED_FEATURES),
    )


class TrustedLabSession:
    """Bound by the caller from a verified lab case, never from model output."""

    def __init__(self, employee_id):
        if type(employee_id) is not int or employee_id <= 0:
            raise ValueError("A trusted numeric employee ID is required.")
        self.employee_id = employee_id


def _check_environment():
    from importlib import metadata
    require(not any(os.environ.get(name) for name in AUTH_OVERRIDES),
            "An API credential or endpoint override is present.")
    for package in ("openai-codex", "openai-codex-cli-bin"):
        require(metadata.version(package) == SDK_VERSION,
                "The pinned Codex SDK/runtime version changed.")


class CodexPlanner:
    """One model turn per document question, with no automatic retry."""

    def __init__(self, client, directory):
        self.client = client
        self.directory = directory
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.token_samples = 0
        self.stage = "idle"

    def plan(self, question):
        from openai_codex import ApprovalMode, Thread

        self.stage = "thread_start"
        started = as_wire(self.client.thread_start(dict(
            cwd=self.directory, sandbox="read-only", approvalPolicy="never",
            ephemeral=True, model=MODEL, modelProvider="openai",
            serviceTier="default", baseInstructions=INSTRUCTIONS,
        )))
        thread, sandbox = started.get("thread") or {}, started.get("sandbox") or {}
        require(thread.get("ephemeral") is True and thread.get("modelProvider") == "openai"
                and started.get("modelProvider") == "openai" and started.get("model") == MODEL
                and started.get("approvalPolicy") == "never"
                and started.get("serviceTier") in (None, "default")
                and sandbox.get("type") == "readOnly"
                and sandbox.get("networkAccess", False) is False
                and started.get("instructionSources") == [],
                "The isolated Codex thread policy could not be verified.")
        self.stage = "turn_run"
        self.calls += 1
        result = Thread(self.client, thread["id"]).run(
            question, approval_mode=ApprovalMode.deny_all, model=MODEL,
            effort="low", turn_service_tier="default", output_schema=PLAN_SCHEMA)
        require(result.status.value == "completed", "The planner turn did not complete.")
        require({as_wire(item).get("type") for item in result.items} <= SAFE_ITEMS,
                "The planner attempted or recorded a disallowed action.")
        if result.usage:
            usage = as_wire(result.usage).get("last") or {}
            self.input_tokens += usage.get("inputTokens", 0)
            self.output_tokens += usage.get("outputTokens", 0)
            self.token_samples += 1
        try:
            plan = json.loads(result.final_response or "")
        except (ValueError, TypeError):
            raise Blocked("The planner returned invalid JSON.") from None
        self.stage = "plan_validation"
        return validate_plan(question, plan)


@contextmanager
def included_planner(*, included_only_confirmed):
    require(included_only_confirmed,
            "Confirm the account cannot draw on credits or pay-as-you-go before model use.")
    _check_environment()
    from pydantic import RootModel

    with tempfile.TemporaryDirectory(prefix="news-lab-candidate-") as directory:
        with checked_sdk_session(directory, _runtime_overrides(), timeout_seconds=480) as client:
            account = as_wire(client.account_read({"refreshToken": False})).get("account") or {}
            require(account.get("type") == "chatgpt", "ChatGPT authentication was not verified.")
            models = as_wire(client.model_list()).get("data", [])
            require(any(m.get("model") == MODEL or m.get("id") == MODEL for m in models),
                    "Sol is unavailable to this account.")
            limits = client.request("account/rateLimits/read", None,
                                    response_model=RootModel[dict]).root
            check_quota(limits)
            yield CodexPlanner(client, directory)


def validate_plan(question, plan):
    if not isinstance(plan, dict) or set(plan) != {"subjects"}:
        raise Blocked("The planner omitted or added plan fields.")
    subjects = plan["subjects"]
    if not isinstance(subjects, list) or not 1 <= len(subjects) <= MAX_SUBJECTS:
        raise Blocked("The planner returned an invalid subject count.")
    required = set(required_fields(question))
    declared = set()
    for subject in subjects:
        if not isinstance(subject, dict) or set(subject) != {"query", "fields"}:
            raise Blocked("The planner returned an invalid subject.")
        query, fields = subject["query"], subject["fields"]
        if (not isinstance(query, str) or not 2 <= len(query.strip()) <= 120
                or any(c in query for c in "\r\n{}") or NEWS_ID.search(query)):
            raise Blocked("The planner returned an unsafe search query.")
        if (not isinstance(fields, list) or not fields or len(fields) > 5
                or any(not isinstance(field, str) or field not in FIELDS for field in fields)
                or len(fields) != len(set(fields))):
            raise Blocked("The planner returned invalid requested fields.")
        declared.update(fields)
    if len(measurement_parts(question)) == 2:
        require(len(subjects) >= 2, "The planner dropped a requested subject.")
        require(all("measurement" in s["fields"] for s in subjects[:2]),
                "The planner dropped a requested quantity.")
    need = {"measurement" if field in ("first_measurement", "second_measurement") else field
            for field in required}
    require(need <= declared, "The planner dropped a requested field.")
    return plan


def _insufficient(question):
    return "لا توجد أدلة كافية للإجابة." if arabic(question) else "There is insufficient evidence to answer."


def run_case(question, session, planner=None, *, keyword=False):
    """Return a local, verified answer. Planner is absent for SQL and denials."""
    if not isinstance(session, TrustedLabSession):
        raise TypeError("A trusted lab session is required.")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= MAX_QUESTION:
        raise ValueError("Question length must be 1 to 500 characters.")
    started = time.perf_counter()
    trace = []
    tools = AgentTools(session.employee_id, keyword=keyword)

    def finish(answer, status):
        return dict(answer=answer, status=status, trace=trace,
                    seconds=time.perf_counter() - started)

    try:
        # Authorization precedes the model and every retrieval path.
        if not tools.can_read():
            return finish(_insufficient(question), "insufficient_evidence")
        ids = {"N-" + found[2:].lower() for found in NEWS_ID.findall(question)}
        if ids:
            if len(ids) != 1:
                return finish(_insufficient(question), "insufficient_evidence")
            news_id = next(iter(ids))
            tool_start = time.perf_counter()
            result = tools.execute("get_article", {"news_id": news_id})
            trace.append(dict(tool="get_article", arguments={"news_id": news_id}, result=result,
                              tool_seconds=time.perf_counter() - tool_start))
            row = result.get("article")
            if not row or row["status"] != "Published":
                return finish(_insufficient(question), "insufficient_evidence")
            articles = {source["record_id"]: row for source in row["sources"]}
            fields = required_fields(question)
            answer = direct_answer(question, articles, fields)
            return finish(answer or _insufficient(question),
                          "completed" if answer else "insufficient_evidence")

        count = count_request(question)
        if count is not None:
            if not count:
                return finish(_insufficient(question), "insufficient_evidence")
            tool_start = time.perf_counter()
            result = tools.execute("count_news", count)
            trace.append(dict(tool="count_news", arguments=count, result=result,
                              tool_seconds=time.perf_counter() - tool_start))
            return finish(count_answer(result, arabic(question)), "completed") if "count" in result else \
                finish(_insufficient(question), "insufficient_evidence")

        if planner is None:
            raise Blocked("A verified Codex planner is required for document questions.")
        plan = planner.plan(question)
        articles = {}
        translated = translated_keywords(question)
        queries = list(dict.fromkeys([*(s["query"].strip() for s in plan["subjects"]),
                                      *([translated] if translated else [])]))[:MAX_SEARCHES]
        for query in queries:
            tool_start = time.perf_counter()
            result = tools.execute("search_news", {"query": query})
            trace.append(dict(tool="search_news", arguments={"query": query}, result=result,
                              tool_seconds=time.perf_counter() - tool_start))
            for row in result.get("results", []):
                if row["status"] == "Published":
                    for source in row["sources"]:
                        articles[source["record_id"]] = row
        fields = list(dict.fromkeys(required_fields(question) +
                                    [field for s in plan["subjects"] for field in s["fields"]]))
        if "first_measurement" in fields or "second_measurement" in fields:
            fields = [field for field in fields if field != "measurement"]
        # Existing evidence code checks support and renders only verified fields/citations.
        answer = direct_answer(question, articles, fields)
        return finish(answer or _insufficient(question),
                      "completed" if answer else "insufficient_evidence")
    finally:
        tools.close()
