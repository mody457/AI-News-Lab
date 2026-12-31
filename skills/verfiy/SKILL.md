---
name: verfiy
description: Verify a deliverable before handoff when the user requests direct execution, acceptance checks, and an evidence-based status.
---

Inspect the actual implementation and identify its normal entry points and acceptance criteria.
Exercise the deliverable through a real entry point. Run relevant regression tests and end-to-end workflows.
Check authorization, data exposure, and the security and acceptance requirements that apply to the task.
Reproduce failures, repair confirmed defects within scope, and rerun the affected tests.
Preserve historical evaluation results. Store fresh evidence separately and label live, simulated, and replayed execution.
Never fabricate verification evidence. Record the observed outcome, test scope, and any blockers.
Respect zero additional spending. Use a paid-capable runtime only after verifying included-only controls and availability.
Report VERIFIED when all required checks succeed, PARTIALLY VERIFIED when only some succeed, or NOT VERIFIED when evidence is insufficient. Cite concrete results and pending checks.
