# SmogShift System & Operational Flows

- **Document:** `docs/FLOWS.md` (Version 1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** [docs/SmogShift_Cumulative_Design_Record_V5.0.md](SmogShift_Cumulative_Design_Record_V5.0.md)
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 43–47, 49–53, 64
- **Relevant Decision / Constraint IDs:** D48, D74, D106; H01–H36, V01

---

## 1. Workforce & Task Import

CSV/XLSX files are uploaded, optionally mapped via deterministic aliases + fuzzy matching + LLM suggestions, and strictly validated by Pydantic after human confirmation.

```mermaid
flowchart LR
  A[CSV/XLSX Upload] --> B[Alias & Fuzzy Mapping]
  B --> C{Optional LLM Suggestion}
  C --> D[Human Confirmation]
  D --> E[Pydantic Schema Validation]
  E --> F[Persist Validated Records]
```

## 2. Data Normalization & Immutable Snapshot Creation

Consistent records are read in bulk, combined with environmental forecasts, regulatory evaluations, backlog readiness, and scenarios, then canonicalized and SHA-256 hashed.

```mermaid
flowchart TD
  A[Load Committed Records] --> B[Normalize & Validate Inputs]
  B --> C[Prepare Forecast & Scenarios]
  B --> D[Evaluate RegulaGuard & Backlog]
  C --> E[Canonicalize & Hash SHA-256]
  D --> E
  E --> F[Immutable Planning Snapshot]
```

## 3. Environmental Forecast & Scenario Generation

Open-Meteo/CAMS hourly PM2.5 forecasts are resampled to 30-minute slots and perturbed into Base, Shift, Spike, and Persistent scenarios with dominance reporting (V01).

```mermaid
flowchart LR
  A[Open-Meteo / CAMS Hourly] --> B[Resample to 30-min Slots]
  B --> C[Shape Perturbations: Shift, Spike, Persistent]
  C --> D[Dominance Check V01 & Provenance]
```

## 4. Regulatory Ingestion, Review & Deterministic Enforcement

Scheduled or manual retrieval checks official sources, extracts candidate rules via Gemini, requires human verification, and enforces deterministic per-slot task eligibility.

```mermaid
flowchart TD
  A[Trusted Source Registry] --> B[HTTPX Retrieval]
  B --> C[Hash & Doc ID Check]
  C -->|Changed| D[Flag Affected Plans Stale]
  C --> E[BeautifulSoup / PyMuPDF Extraction]
  E --> F[Gemini Candidate Rules + Citations]
  F --> G[Authorized Human Verification]
  G --> H[Versioned Approved Registry]
  H --> I[Deterministic Per-Slot Eligibility]
```

## 5. Scheduling & Multi-Stage Optimization (ShiftOpt)

ShiftOpt discovers attainable anchor targets $(B_k, U_k, T_k)$ and solves independent sparse CP-SAT models lexicographically across exposure, fairness, capped earnings $B(x)$, and operations.

```mermaid
flowchart TD
  A[Immutable Snapshot] --> B[Common Mandatory Model]
  B --> C[Attainable Anchor Targets]
  C --> D[Independent Target Models]
  D --> E[Lexicographic Solve: Z -> M -> F -> B/G -> Ops]
  E --> F[Sampled Pareto Filtering]
```

## 6. Independent Candidate Validation

Every candidate schedule is reconstructed independently of CP-SAT routines to verify all active constraints (H01–H36), exposure, and wages.

```mermaid
flowchart LR
  A[Exported Schedule + Snapshot] --> B[Reconstruct Occupancy & Transitions]
  B --> C[Check H01-H36, F01-F03, S01-S05]
  C --> D[Recompute Exposure & Wages]
  D --> E{Zero Violations?}
  E -->|Yes| F[Validated Candidate]
  E -->|No| G[Reject Candidate]
```

## 7. WageShield & Work Backlog Accounting

Rolling 7-day ready tasks are advanced without duplication; WageShield computes capped baseline earnings $B_i = \min(A_i, P_i)$, owed guarantees, and employer cost deltas.

```mermaid
flowchart LR
  A[7-Day Ready Backlog] --> B[1-Day Solve: No Duplicate Work]
  B --> C[CP-SAT Payment Model]
  C --> D[Independent Financial Evaluator]
  D --> E[B_i, L_i, Owed Pay, Delta Cost]
```

## 8. Intervention Evaluation (Counterfactual Work Redesign)

Bottlenecks trigger catalog suggestions or user-defined interventions; human confirmation creates a copied snapshot for hypothetical re-optimization.

```mermaid
flowchart TD
  A[Validated Plan] --> B[Bottleneck Diagnostics]
  B --> C[Human Confirms Intervention]
  C --> D[Copy Snapshot + Parent/Intervention IDs]
  D --> E[Re-run ShiftOpt & Validate]
  E --> F[Compare Exposure, Wages, Cost]
```

## 9. Monitoring & Re-optimization

The singleton scheduler checks environmental (~30 min) and regulatory (~15 min) freshness; material changes freeze completed work and re-optimize only future slots.

```mermaid
flowchart TD
  A[Scheduled / Manual Check] --> B{Material Change?}
  B -->|No| C[Keep Current Plan]
  B -->|Yes| D[Mark Affected Plans Stale]
  D --> E[Freeze Completed Activity]
  E --> F[Re-optimize Future Slots]
  F --> G[Independent Validation & Supervisor Review]
```

## 10. Plan Review & Approval

Approvers review validated Pareto alternatives; operational approval atomically verifies freshness and mode gates before committing.

```mermaid
flowchart LR
  A[Supervisor/Approver Reviews Pareto Plans] --> B{Operational Mode & Fresh?}
  B -->|Yes| C[Atomic Version Check & Approve]
  B -->|No / Stale| D[Reject Approval & Mark Stale]
```

## 11. Grounded GenAI Tool Calls

The single Gemini copilot translates user queries into allowlisted, organization-scoped server-side tool calls and returns grounded explanations.

```mermaid
flowchart LR
  A[User Prompt] --> B[Gemini Copilot]
  B --> C[Allowlisted Server Tool Call]
  C --> D[RBAC & Org Scope Check]
  D --> E[Validated Metrics / Exclusions]
  E --> F[Grounded Response to User]
```
