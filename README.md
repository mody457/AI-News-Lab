# News Lab
Bilingual synthetic newsroom demo and local application source.

## Public demo
The public directory contains 63 published synthetic articles, keyword search,
source excerpts, bookmarks, and date statistics. It runs in the browser.
The interface labels this mode Public demo. Run from this folder using Python 3.

    python -m http.server 8080 --directory public

Open http://localhost:8080. Select this folder as the Vercel project root.
vercel.json selects public as static output. Review account billing before publishing.

## Verified local application
local-source preserves application and frozen backend source.
Restore it into the existing authorized AI-News-Lab repository.
Retain its Python environment, embeddings cache, SQLite archive,
Codex SDK environment and authentication outside this public package.

    python -B workspace/output/newsroom/app.py --no-browser

Live mode requires fresh specialist validation and included-only controls.

    Set-Location workspace/output/newsroom
    python -B specialist_check.py --included-only-confirmed
    python -B app.py --sol --included-only-confirmed --policy specialists --no-browser

LangGraph uses Sol for Orchestrator and Terra for Research, Analytics and Evidence.
Python enforces RBAC, tool validation, citations, read-only SQL and data egress.
Simple published date counts use authorized SQL with zero model calls.

## Limits
Local source requires the original approved runtime assets.
This export excludes authentication, employee sessions, private records,
model weights and raw execution logs. Public demo has browser search and excerpts.
Evidence contains executed checks and known limitations.


## Executed verification
See evidence/verification.json for measured scope and blockers.
136 Pytest tests and 24 subtests passed.
Local and static Chromium workflows passed in English and Arabic, including mobile.
DeepEval tool-name correctness and Ragas source-ID precision/recall each scored 1.0
on one previously saved mixed live development trace.
Promptfoo was blocked before execution by Node os.userInfo in the Codex sandbox.
The eight underlying deterministic synthetic security checks passed directly.
Model judges and fresh independent live acceptance remain unexecuted.

Host verification from the existing original repository:

    powershell -NoProfile -File workspace/output/newsroom/final_verify.ps1

Add -Live -IncludedOnlyConfirmed only after verifying subscription and overage controls.
This adds the controlled specialist development smoke. It consumes included turns.
The application source fingerprints changed, so live activation requires fresh validation.

## Runtime setup
The original local environment requires Python 3.13, its existing installed
CPU embeddings and Codex SDK. requirements-local.txt records the tested system package
versions and requirements-eval.txt records metric-worker versions.
Keep the SDK in its existing isolated environment and LangGraph in .qa.
Avoid installing metric dependencies into the application interpreter.
The source export intentionally omits the SQLite database and authentication.
It restores into the original authorized repository and is not a standalone local installation.

## Changes
app.py adds a bounded authorized SQL fast path, session conversation identity,
favicon serving and sanitized response categories.
sol_agents.py keeps expected request validation recoverable and exposes completed SDK
execution metadata. Unclassified and provider failures still stop further SDK work.
ui adds a bilingual session chat, citations, history, sticky composer and demo hook.
Tests and the offline verification script cover the changed paths.
The architecture, authorization SQL, database and frozen backend remain in use.

## Remaining delivery gates
Fresh independent live acceptance requires a working normal-user SDK and included allowance.
Production employee identity still comes from a trusted launcher.
Public demo is ready for static hosting review. GitHub publishing and Vercel deployment
have not been performed. Review the manifest and account settings before publication.
