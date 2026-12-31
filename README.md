# AI-News-Lab
Run the full bilingual local application from the repository root with Python 3.13.
The offline launcher uses the bundled Python dependencies and keyword retrieval.
On Python 3.13 it requires no package installation, model, internet access, credentials or original project.
Open the one-time loopback link printed by the launcher. Stop with Ctrl+C.

    python -I -S -B newsroom.py --no-browser

The publication seed is a fresh SQLite database built from the 63 published synthetic
articles in public/archive.json. The database contains two synthetic launcher identities,
no draft or confidential articles, and no historical employee assignments.
The original frozen database fingerprint is retained for provenance.
publication.lock.json pins the publication seed and the frozen backend source.

## Public Vercel demo
Use this repository root as the Vercel project root. vercel.json selects public as
the static output. The demo offers bilingual browser search, excerpts, sources and
date counts. Run it locally with the Python standard library.

    python -I -S -m http.server 8080 --bind 127.0.0.1 --directory public

Open http://127.0.0.1:8080. The full local application adds employee sessions,
SQL authorization, evidence verification and optional Codex agent execution.

## Verification and live access
Exercise both launchers and verify the seed and manifest from the repository root.

    python -I -S -B verify_publication.py

With the application Python environment, check the frozen acceptance inputs.

    python -B local-source/workspace/output/newsroom/publication_acceptance.py

This checks the frozen inputs. It makes no live claim. Prepare a fresh mixed specialist fixture offline with the optional application dependencies, including pypdf and python-docx.

    python -B local-source/workspace/output/newsroom/specialist_check.py --prepare-only

The skill installer is install-verfiy.ps1. It checks for an existing installation, preserves a different version and verifies the copied bytes. Full specialist validation
and the subsequent six fresh bilingual acceptance cases require an authorized
normal-user environment with paid overages disabled and an available included allowance.
Use the original application Python environment or separately provision the packages
in requirements-local.txt, LangGraph 1.3.6, and openai-codex and openai-codex-cli-bin
0.180.0. Use the existing local multilingual-e5-small cache and ChatGPT login.
Keep credentials, local environments, model weights and generated runs outside Git.
No command installs a model or buys credits.

    python -B local-source/workspace/output/newsroom/specialist_check.py --included-only-confirmed
    python -B local-source/workspace/output/newsroom/publication_acceptance.py --live --included-only-confirmed

Run the first live command successfully before the second. These are conditional
host commands. The SDK verifies the catalog, thread sandbox, account and allowance.
Execution stops when a required control or model is unavailable. Both write
to unique ignored run folders. The acceptance key stays outside model inputs.

## Contents
architecture.md and architecture.mmd describe the application. evidence contains
historical verification scope and screenshots. offline-libs contains pure Python
Flask 3.1.0, Werkzeug 3.1.3, Jinja2 3.1.6, MarkupSafe 3.0.2, itsdangerous 2.2.0,
blinker 1.9.0, Click 8.5.0 and colorama 0.4.6 with their distribution licenses.
The optional online runtime has separate dependencies. Historical development scripts
in local-source may require original lab test fixtures. The publication checks use the
public seed. Production SSO and internet-facing employee authentication are outside
the local pilot. No remote repository or deployment is created by these commands.
