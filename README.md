# AI-News-Lab | News Lab

**A bilingual, evidence-grounded newsroom research assistant.**

News Lab helps journalists find facts in an archive, trace answers back to their sources, and calculate publication statistics without guessing. It demonstrates a multi-agent AI architecture with permission-aware retrieval, structured SQL tools and evidence validation.

[Try the demo](https://ai-news-lab.vercel.app/) · [Product screenshots](#product-preview) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Run locally](#run-locally)

> **[Open the public demo →](https://ai-news-lab.vercel.app/)** — no account or API key required. The hosted edition provides browser-based search, source excerpts and date statistics on synthetic published records. It does not run the live AI agents. The screenshots below show the working local application.

## Product preview

**English research chat — answers with clickable source citations**

![English research chat with a verified answer and supporting source](evidence/answer.png)

**Arabic research chat — native right-to-left interface**

![Arabic research chat with a cited answer](evidence/arabic-answer.png)

<details>
<summary>Mobile interface</summary>

<img src="evidence/mobile.png" alt="Responsive mobile research chat" width="330" />

</details>

## What it does

- Ask archive questions in Arabic or English; open supporting sources.
- Browse synthetic news originating from SQL, PDF and Word records.
- Calculate date-based publication counts through authorized, read-only SQL.
- Maintain a session chat with history, a persistent composer and bookmarks.
- Reject unsupported claims and enforce role-based access before local retrieval.
- Route eligible live questions through four specialist agents using LangGraph and Codex SDK.

## Architecture

```mermaid
flowchart TD
    U["Bilingual chat"] --> G["Python authorization and request validation"]
    G --> D{"Simple published date count?"}
    D -->|Yes| S["Authorized read-only SQLite"]
    D -->|Other eligible live question| O["Orchestrator · Sol"]
    O --> R["Research · Terra"]
    O --> A["Analytics · Luna"]
    R --> H["Adaptive hybrid RAG"]
    A --> S
    H --> E["Evidence · Terra"]
    S -->|Live analytics| E
    S -->|SQL fast path| V["Python evidence validation"]
    E --> V
    V --> F["Cited answer or safe refusal"]
```

The diagram summarizes the **optional live** LangGraph path and deterministic SQL fast path. Local-only mode uses local tools; the static public demo does not execute this agent graph.

| Agent | Configured model | Responsibility |
| --- | --- | --- |
| Orchestrator | `gpt-6.2-sol` | Plan the request and delegate to the appropriate specialists |
| Research | `gpt-6.1-terra` | Retrieve relevant authorized evidence |
| Analytics | `gpt-6-luna` | Use validated SQL tools for archive statistics |
| Evidence | `gpt-6.1-terra` | Check supporting evidence and citations; abstain when unsupported |

Each live SDK thread must acknowledge explicit isolation with an empty tool list and no attached environments. Python retains the archive tools. Missing isolation acknowledgement blocks the turn, and unexpected SDK items still fail validation.

**Luna is required for live specialist analytics.** The authenticated SDK must list the exact model IDs above with text input and low reasoning effort. A missing or incompatible model blocks the specialist workflow. The runtime rejects model substitutions. A simple published-date count still runs locally with zero model calls.

**Stack:** Python, Flask, SQLite, LangGraph, Codex SDK, multilingual-e5-small embeddings, adaptive keyword + semantic retrieval, JavaScript, HTML/CSS, Pytest, Chromium, Ragas, DeepEval and Promptfoo.

The original local RAG uses multilingual embeddings and adaptive context filtering. The portable offline package deliberately uses keyword retrieval and needs no model download. Role checks, SQL validation and final evidence checks are enforced in Python, not delegated solely to a model.

[Architecture notes](architecture.md) · [Agent graph implementation](local-source/workspace/output/newsroom/agent_graph.py) · [Agent runtime](local-source/workspace/output/newsroom/sol_agents.py) · [Retrieval implementation](local-source/workspace/output/newsroom/retrieval.py) · [Contributor agent instructions](AGENTS.md)

## Evaluation

These are previously recorded results; scope matters.

| Check | Recorded result | Scope |
| --- | --- | --- |
| Pytest | 136 passed + 24 subtests | Historical local application regression |
| Chromium | Passed | Local and public static bilingual workflows, including mobile |
| Security | 8/8 passed | Direct deterministic synthetic checks |
| SQL fast path | 1.3–3.9 ms; zero model calls | Three paraphrases of one date-count question |
| DeepEval tool correctness | 1.0 | One saved live development trace |
| Ragas source-ID precision and recall | 1.0 / 1.0 | Same single saved live development trace |

**Release status: partially verified.** The historical trace predates Luna routing. In the previous Windows host run, Promptfoo passed eight synthetic security checks and SDK preflight succeeded. The mixed request failed before independent acceptance. The new routing needs fresh live validation and all six independent cases. Model-based judges remain unexecuted.

[Verification evidence](evidence/verification.json) · [Clean-clone checks](evidence/publication-check.json) · [Performance evidence](evidence/performance.json) · [Framework metrics](evidence/frameworks.json)

## Editions

| | Public browser demo | Portable offline app | Optional live agent runtime |
| --- | --- | --- | --- |
| Arabic / English | Yes | Yes | Yes |
| Search & sources | Browser keyword search | Local tools and citations | Adaptive hybrid RAG and citations |
| Date statistics | Browser counts | Authorized SQL | Authorized SQL |
| AI model calls | None | None | Conditional SDK access |
| Employee sessions | No real employee authentication | Synthetic launcher identities | Trusted launcher, restricted scope |

The public release contains **63 published synthetic articles** and two synthetic launcher identities in the local seed. It contains no draft or confidential archive records or historical employee assignments. Production SSO and internet-facing employee authentication are outside the local pilot.

## Run locally

Clone the repository, then run from its root using Python 3.13:

```bash
git clone https://github.com/mody457/AI-News-Lab.git
cd AI-News-Lab
python -I -S -B newsroom.py --no-browser
```

The offline launcher uses bundled pure-Python dependencies and keyword retrieval; no package installation, credentials, internet access, model or original project are required. Open the one-time loopback link printed by the launcher. Stop with Ctrl+C.

To preview the static public edition:

```bash
python -I -S -m http.server 8080 --bind 127.0.0.1 --directory public
```

Open http://127.0.0.1:8080 **on the machine running this command**. This is a local preview, not a public website. For Vercel, use the repository root and the existing `vercel.json`, which selects `public` as the static output. Verify billing and the actual public URL before publishing it.

## Developer verification and optional live access

<details>
<summary>Reproduce publication checks and controlled live validation</summary>

Verify the manifest, seed and both local launchers:

```bash
python -I -S -B verify_publication.py
```

With the application Python environment, check the frozen acceptance inputs (no live claim):

```bash
python -B local-source/workspace/output/newsroom/publication_acceptance.py
python -B local-source/workspace/output/newsroom/specialist_check.py --prepare-only
```

The second command requires optional application dependencies, including pypdf and python-docx. The skill installer, `install-verfiy.ps1`, preserves a differing existing installation and verifies the copied bytes.

Full specialist validation and the subsequent six fresh bilingual acceptance cases require an authorized normal-user environment with paid overages disabled and available included allowance. Use the original application environment or separately provision the packages in `requirements-local.txt`, LangGraph 1.3.6, and openai-codex and openai-codex-cli-bin 0.180.0. Use the existing local multilingual-e5-small cache and ChatGPT login. Keep credentials, environments, model weights and generated runs outside Git.

Check model availability from the authenticated SDK environment first. This command lists compatibility for the three configured IDs without starting a model turn or saving an approval.

```bash
python -B local-source/workspace/output/newsroom/specialist_check.py --catalog-only
```

Live validation still requires an authenticated run. During a request, the SDK can recover once from a reported overload or early stream disconnect when it signals that it will retry. Recovery stays on the same SDK turn and model. A second failure, a model substitution, or a billing or authorization error stops the request. If a specialist check fails, inspect the latest local run for `blocked.json`, `live_failure.json` or `failed_conditions.json`. Keep those diagnostics private. Approvals from the previous Terra analytics configuration cannot activate Luna.

For an Analytics failure at the SDK item check, isolate Luna with one SDK turn after confirming included-only billing:

```bash
python -B local-source/workspace/output/newsroom/specialist_check.py --probe-analytics --included-only-confirmed
```

The probe uses a fixed published-date question. It reports the SDK model, stage, and any rejected item type without saving item contents. This is a component check. Live specialist approval still requires the mixed workflow.

Only after confirming those controls:

```bash
python -B local-source/workspace/output/newsroom/specialist_check.py --included-only-confirmed
python -B local-source/workspace/output/newsroom/publication_acceptance.py --live --included-only-confirmed
```

Run the first live command successfully before the second. The SDK checks catalog, thread sandbox, account and allowance. Execution stops if a required control or model is unavailable. Both commands write unique ignored run folders; acceptance keys stay outside model inputs. No command installs a model or buys credits.

</details>

## Repository guide

| Path | Purpose |
| --- | --- |
| `public/` | Static bilingual demo and published synthetic dataset |
| `local-source/` | Application and frozen backend source |
| `offline-libs/` | Bundled Python dependencies and distribution licenses |
| `evidence/` | Recorded screenshots, metrics and verification scope |
| `architecture.md` / `architecture.mmd` | Architecture documentation |
| `AGENTS.md` / `skills/verfiy/` | Coding-agent guidance and verification workflow |
| `newsroom.py` / `verify_publication.py` | Offline launcher and publication checks |

The original database fingerprint is retained for provenance, and `publication.lock.json` pins the publication seed and frozen backend source. Historical development scripts may require original lab fixtures. Bundled libraries: Flask 3.1.0, Werkzeug 3.1.3, Jinja2 3.1.6, MarkupSafe 3.0.2, itsdangerous 2.2.0, blinker 1.9.0, Click 8.5.0 and colorama 0.4.6.

Built as an Agentic AI engineering portfolio project by [Mohammed Anwer Abdillahi](https://github.com/mody457).
