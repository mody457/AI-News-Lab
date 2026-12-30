"""Verify the pinned Codex SDK from the intended Windows user session.

The default mode never starts an inference turn. The optional probe uses one
synthetic question in an empty, ephemeral workspace after a billing attestation.
"""

import argparse
from contextlib import contextmanager
from decimal import Decimal
from importlib import metadata
import json
import os
import tempfile
from threading import Timer


SDK_VERSION = "0.180.0"
MODEL = "gpt-6.2-sol"
SERVICE = "https://chatgpt.com/backend-api"
DISABLED_FEATURES = (
    "shell_tool", "apps", "hooks", "plugins", "memories", "browser_use",
    "view_image", "multi_agent", "fast_mode", "ultrafast_mode",
)
AUTH_OVERRIDES = (
    "OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "OPENAI_BASE_URL",
    "CODEX_WORKLOAD_IDENTITY_TOKEN", "CODEX_WORKLOAD_IDENTITY_TOKEN_FILE",
)


class Blocked(Exception):
    """A diagnostic safe to print without serializing server responses."""


def require(condition, message):
    if not condition:
        raise Blocked(message)


def as_wire(model):
    return model.model_dump(mode="json", by_alias=True)


def check_quota(result):
    limits = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits")
    require(isinstance(limits, dict), "No Codex allowance snapshot was returned.")
    require(not limits.get("rateLimitReachedType"), "A Codex usage limit is active.")
    windows = [limits[key] for key in ("primary", "secondary") if limits.get(key)]
    require(bool(windows) and all(type(w.get("usedPercent")) in (int, float)
                                  and 0 <= w["usedPercent"] < 100 for w in windows),
            "Included Codex allowance is exhausted or cannot be verified.")
    for window in windows:
        print(f"Codex usage window: {window['usedPercent']}% used.")
    for snapshot in (result.get("rateLimits") or {}, *(result.get("rateLimitsByLimitId") or {}).values()):
        credits = snapshot.get("credits") or {}
        balance = credits.get("balance")
        require(not credits.get("hasCredits") and not credits.get("unlimited")
                and (balance is None or Decimal(str(balance)) <= 0),
                "The service reports available credits or unlimited credit access. Verify billing before probing.")


def check_effective_config(config):
    require(config.get("forced_login_method") == "chatgpt", "ChatGPT-only login policy did not take effect.")
    require(config.get("model_provider") == "openai" and not config.get("openai_base_url"),
            "The provider or API endpoint is not the approved OpenAI configuration.")
    require((config.get("chatgpt_base_url") or "").rstrip("/") == SERVICE,
            "The ChatGPT service endpoint could not be verified.")
    features = config.get("features") or {}
    require(all(features.get(name) is False for name in DISABLED_FEATURES),
            "A probe feature deny rule did not take effect.")
    require(config.get("web_search") == "disabled" and config.get("approval_policy") == "never",
            "Web search or approval policy could not be verified.")
    require(not enabled_mcp_servers(config), "An inherited MCP server is still enabled after session overrides.")


def enabled_mcp_servers(config):
    servers = config.get("mcp_servers")
    if servers is None:
        return ()
    require(isinstance(servers, dict) and all(isinstance(server, dict) for server in servers.values()),
            "The effective MCP configuration has an unexpected shape.")
    return tuple(name for name, server in servers.items() if server.get("enabled") is not False)


def disable_mcp_override(names):
    # Override the table rather than using dotted key paths. Names may contain
    # dots, slashes, or colons. Pass only names, never command or auth settings.
    entries = ", ".join(f"{json.dumps(name, ensure_ascii=False)} = {{ enabled = false }}" for name in names)
    return "mcp_servers={" + entries + "}"


def deny_request(method, _params):
    raise Blocked("The server requested an action that the probe does not allow.")


@contextmanager
def sdk_session(directory, overrides, timeout_seconds=90):
    from openai_codex import CodexConfig
    from openai_codex.client import CodexClient
    from pydantic import RootModel

    config = CodexConfig(cwd=directory, config_overrides=overrides, client_name="news_lab_preflight")
    with CodexClient(config, approval_handler=deny_request) as client:
        timeout = Timer(timeout_seconds, client.close)
        timeout.daemon = True
        timeout.start()
        try:
            client.initialize()
            settings = client.request("config/read", {"includeLayers": False, "cwd": directory},
                                      response_model=RootModel[dict]).root
            yield client, settings["config"]
        finally:
            timeout.cancel()


@contextmanager
def checked_sdk_session(directory, overrides, timeout_seconds=90):
    # Discovery reads effective configuration only. It creates no thread and
    # invokes no MCP methods. Close it before launching with the deny overrides.
    with sdk_session(directory, overrides, timeout_seconds) as (client, config):
        enabled = enabled_mcp_servers(config)
        if not enabled:
            check_effective_config(config)
            yield client
            return
    with sdk_session(directory, (*overrides, disable_mcp_override(enabled)), timeout_seconds) as (client, config):
        check_effective_config(config)
        print(f"MCP servers disabled for this session: {len(enabled)}.")
        yield client


def run(probe):
    require(not any(os.environ.get(name) for name in AUTH_OVERRIDES),
            "An API key, access token, workload identity, or API URL override is present in this shell.")
    for package in ("openai-codex", "openai-codex-cli-bin"):
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            raise Blocked(f"{package} is missing from this interpreter.") from None
        require(version == SDK_VERSION, f"{package} must match the checked release {SDK_VERSION}.")
    print(f"SDK and pinned runtime installed: {SDK_VERSION}.")
    from openai_codex import ApprovalMode, Thread
    from pydantic import RootModel

    overrides = (
        'forced_login_method="chatgpt"', 'model_provider="openai"',
        f'chatgpt_base_url="{SERVICE}/"', 'approval_policy="never"',
        'sandbox_mode="read-only"', 'web_search="disabled"', 'history.persistence="none"',
        "analytics.enabled=false", "project_doc_max_bytes=0",
        *(f"features.{feature}=false" for feature in DISABLED_FEATURES),
    )
    # No injection of user settings, files, archive contents, or arbitrary prompts.
    with tempfile.TemporaryDirectory(prefix="news-lab-sol-check-") as directory:
        with checked_sdk_session(directory, overrides) as client:
            account = as_wire(client.account_read({"refreshToken": False})).get("account") or {}
            require(account.get("type") == "chatgpt", "The SDK did not confirm an existing ChatGPT session.")
            print("SDK authentication: ChatGPT.")
            models = as_wire(client.model_list()).get("data", [])
            require(any(m.get("model") == MODEL or m.get("id") == MODEL for m in models),
                    "Sol was not listed for this SDK runtime and account.")
            print(f"SDK model catalog: {MODEL} present.")
            limits = client.request("account/rateLimits/read", None, response_model=RootModel[dict]).root
            check_quota(limits)
            if not probe:
                print("Metadata preflight passed. Billing settings still require local confirmation. No model turn sent.")
                return
            started = as_wire(client.thread_start(dict(
                cwd=directory, sandbox="read-only", approvalPolicy="never", ephemeral=True,
                model=MODEL, modelProvider="openai", serviceTier="default",
                baseInstructions="Reply to the synthetic text request without using tools.",
            )))
            thread = started.get("thread") or {}
            sandbox = started.get("sandbox") or {}
            require(thread.get("ephemeral") is True and thread.get("modelProvider") == "openai"
                    and started.get("modelProvider") == "openai"
                    and started.get("model") == MODEL
                    and started.get("approvalPolicy") == "never"
                    and started.get("serviceTier") in (None, "default")
                    and sandbox.get("type") == "readOnly" and sandbox.get("networkAccess", False) is False
                    and started.get("instructionSources") == [],
                    "The ephemeral thread's model, sandbox, approvals, or instruction isolation could not be verified.")
            result = Thread(client, thread["id"]).run("Reply with exactly: SOL_PROBE_OK",
                approval_mode=ApprovalMode.deny_all, model=MODEL, effort="low", turn_service_tier="default")
            item_types = {as_wire(item).get("type") for item in result.items}
            require(result.status.value == "completed", "The synthetic probe turn did not complete.")
            require(item_types <= {"agentMessage", "reasoning", "userMessage"},
                    "The synthetic probe recorded a disallowed item type.")
            require((result.final_response or "").strip() == "SOL_PROBE_OK",
                    "The synthetic probe response did not match the expected confirmation.")
            print("SOL_PROBE_OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--included-only-confirmed", action="store_true",
                        help="Confirm the workspace cannot draw on purchased credits or pay-as-you-go.")
    args = parser.parse_args()
    if args.probe and not args.included_only_confirmed:
        parser.error("--probe requires verified account billing controls and --included-only-confirmed")
    try:
        run(args.probe)
    except Blocked as exc:
        parser.exit(1, f"BLOCKED: {exc}\n")
    except Exception as exc:
        parser.exit(1, f"BLOCKED: SDK or app-server check failed ({type(exc).__name__}). No retries were attempted.\n")
