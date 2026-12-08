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
