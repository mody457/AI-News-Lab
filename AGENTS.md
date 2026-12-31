# AGENTS.md

## Project scope

AI-News-Lab is a bilingual synthetic newsroom portfolio project. Preserve the distinction between the static public demo, the portable offline app and the optional live agent runtime.

## Architecture

- LangGraph coordinates Orchestrator (gpt-6.2-sol), Research (gpt-6.1-terra), Analytics (gpt-6-luna) and Evidence (gpt-6.1-terra).
- Require exact authenticated model IDs. Use specialist_check.py --catalog-only for a metadata check. Never silently replace Luna or reuse approvals for a different routing.
- See local-source/workspace/output/newsroom/agent_graph.py and sol_agents.py for implementation.
- Research uses the existing adaptive hybrid multilingual retrieval in the optional runtime. The offline export uses keyword retrieval.
- Keep published-date counts on the validated deterministic SQL path when applicable.
- Keep authorization before retrieval, read-only parameterized SQL, citation checks and bounded retries. Do not weaken refusal or egress controls.

## Safe changes

- Never publish credentials, account sessions, raw execution traces, private archive records, personal data, model caches or environment files.
- The public seed contains 63 published synthetic articles only. Keep public/ static, with no live model credentials or privileged API access.
- Preserve frozen backend, publication.lock.json, historical evidence and independent acceptance inputs. Do not change expected answers to make tests pass.
- Update SHA-256 entries in manifest.json for intentionally changed or newly tracked files; do not alter unrelated entries. The manifest excludes itself.
- Do not install new models, enable paid overages, or invoke live models without explicit confirmation of included-only allowance and existing authorization.
- Keep public claims accurate: distinguish local, synthetic, historical, independent and live results.

## Verification

Follow the repository's skills/verfiy/SKILL.md before delivery. For publication changes run:

    python -I -S -B verify_publication.py

For runtime changes also run relevant regression tests and bilingual end-to-end checks in the intended environment. Inspect actual output. Fix confirmed defects and rerun affected checks. Report VERIFIED, PARTIALLY VERIFIED or NOT VERIFIED with concrete evidence; never claim an unexecuted or mocked live check passed. If live checks are blocked, preserve the blocker and the smallest safe next step.

See README.md for controlled live verification commands and current limitations.
