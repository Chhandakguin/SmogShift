# SmogShift Governance & Agent Instructions

## 1. Authoritative Specification
1. **V5.0 is the authoritative technical specification**: [docs/SmogShift_Cumulative_Design_Record_V5.0.md](docs/SmogShift_Cumulative_Design_Record_V5.0.md) is the single source of truth for all architecture, mathematics, data schemas, APIs, and constraints.
2. **Latest approved amendments supersede earlier conflicting requirements**: Sections 58–74 (Phase 5) and decision D106 (capped individual baseline earnings preservation) supersede any conflicting earlier proposals.
3. **No independent architectural, mathematical, database, API or scope changes**: Do not alter the specification's design, models, schemas, endpoints, or scope without explicit human approval.
4. **Read relevant specification sections rather than repeatedly loading the full document**: Locate and read only the sections relevant to the current task.
5. **Stop and request approval when requirements conflict or a material decision is unresolved**: Never guess or silently resolve ambiguities.

## 2. Execution & Approval Gates
6. **Human approval before implementation and phase advancement**: Do not begin implementation or advance to the next phase without explicit human sign-off.
7. **Maximum three repair cycles per persistent failure**: If a failure persists after three repair attempts, stop and report the blocker.
8. **Maximum three concurrent implementation agents plus one independent verifier**: Do not exceed this concurrency limit during parallel execution.
9. **No nested GSD and swarm orchestration**: Do not nest GSD workflows inside swarm orchestration or vice versa.
10. **Exclusive file ownership during parallel execution**: Each parallel agent must own a disjoint set of files.
11. **Codex execution only with explicit human authorization**: Do not invoke Codex without explicit human approval.

## 3. Environment, Dependencies & Git
12. **No unauthorized dependency installations**: Do not install packages or dependencies without explicit approval.
13. **No unauthorized Git commits, merges, pushes or deployments**: Do not commit, branch, merge, push, or deploy unless explicitly authorized.
14. **Atomic local commits may be pre-authorized within approved execution waves**: Only perform atomic local commits when pre-authorized for an approved wave.
15. **Use `npm.cmd` and `codex.cmd` when required under Windows PowerShell**: Avoid PowerShell execution policy or shim issues by using `.cmd` extensions where required.
16. **Preserve all existing security boundaries**: Never bypass sandboxes, access controls, or credential boundaries.

## 4. Testing, Quality & Reporting
17. **Targeted tests first; full suites at approved integration checkpoints**: Run focused tests during development and full suites only at approved checkpoints.
18. **Never weaken valid tests or fabricate results**: Report only directly observed test outcomes.
19. **Avoid unnecessary files, dependencies, abstractions and duplicate documentation**: Keep the repository minimal and clean.
20. **Mandatory reporting of changed files, decisions, actual test outcomes and blockers**: Every completion report must include these items accurately.
21. **Review rationale and Git diffs**: Review the rationale before proposing changes, and review every Git diff before task or wave acceptance.
22. **One cohesive objective per task**: Keep each task focused on one cohesive, traceable objective; consequential changes require a rollback plan.
23. **Comment mathematical intent and units**: Comments must explain non-obvious logic, mathematical intent, units, and constraint IDs.
24. **Context, provenance, and derived specs**: Preserve context through GSD state and handoff summaries after initialization; record specification version, hash, relevant Git references, decision provenance, and model identity where available. Use focused engineering documents based on task ownership, resolve ambiguities against V5.0, and never allow derived specifications to silently override V5.0.

## 5. Testing Efficiency & Execution Budgets
25. **Test changes, not unchanged components by default**: Run targeted tests for changed code and affected dependencies. Reuse valid evidence when inputs and environment are unchanged. Reserve full regression suites for approved phase completion and integration checkpoints. Mandatory safety, mathematical, financial, regulatory and release checks remain required.
26. **Bound every verification process**: Default wall-clock budgets are 30 seconds for individual unit tests and Compose configuration validation, 60 seconds for health/CP-SAT smoke tests, OpenAPI generation and TypeScript checking, 120 seconds for module test suites and frontend builds, and 300 seconds for initial full integration suites. These are execution timeouts, not product performance targets. Set separate explicit budgets for dependency installation, container builds and research benchmarks; seek approval for justified extensions rather than silently retrying.
27. **Isolate hangs and failures**: Run unrelated verification commands separately with enforceable process timeouts. On timeout, terminate only the associated process tree safely, capture diagnostics, and isolate the failing check. Do not rerun the full suite or reinstall unchanged dependencies. Respect the three-repair-cycle limit; stop and report a persistent blocker.
28. **Avoid redundant setup and builds**: Reinstall dependencies only when lockfiles, runtime, environment or reproducibility checks require it. Regenerate OpenAPI types when API contracts change. Rebuild images only when relevant inputs change or a clean-build acceptance check requires it. Use existing caches where appropriate.
29. **Preserve test semantics and evidence**: Never replace an integration test with a unit test and claim equivalent coverage. If an environment-specific check cannot run, record the limitation and preserve an explicit equivalent acceptance gate in a suitable environment. Report actual commands, durations, pass/fail/timeout/skip outcomes, reused evidence and remaining verification gaps. Do not weaken assertions or omit mandatory tests for speed.
30. **Phase-end independent source review**: At each phase completion, prepare a minimal independent-review ZIP outside the repository containing source, affected tests, relevant specifications, and execution evidence.
31. **Requirement-to-evidence traceability**: Map mandatory requirements to specification references, implementation locations, acceptance tests, and observed results. File/function existence is not proof of completion.
32. **Mandatory negative and boundary verification**: Critical requirements must have valid, invalid, and boundary assertions against the intended invariant.
33. **End-to-end acceptance integrity**: Verify actual persistence and production-facing consumption paths. Helpers, arbitrary dictionaries, caller-supplied success flags, and placeholders cannot substitute for integration.
34. **Evidence-based independent wave verification**: A read-only verifier must inspect source, challenge implementation with counterexamples, and classify requirements `PASS`, `FAIL`, or `NOT VERIFIED`.
35. **Never fabricate production metadata, source provenance, verification status, legal activation, or financial obligations**: Unknown required values must block operations. Synthetic data remains simulation-only.
36. **Reference accepted implementations and map critical invariants to specific executable assertions**: Aggregate test counts are not requirement evidence.
