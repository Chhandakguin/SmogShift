# SmogShift Approved Constraint Registry (V1.0)

- **Document:** `docs/CONSTRAINTS.md` (V1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Phase 3 (Sections 28–37), Phase 4 (Section 47), Phase 5 (Section 64)
- **Relevant Decision/Constraint Identifiers:** H01–H36 (H27 superseded, H36 proposed), F01–F03, S01–S05, V01, D106

---

## 1. Supersession & Governance Rules
- **H27 (Superseded):** Historical income fairness ID; superseded by `F03` (worst individual income-loss ratio).
- **H25 (Amended by D106):** Candidate financial targets now use **capped individual baseline earnings preservation** $B(x) = \sum_i \min(A_i, P_i)$ rather than uncapped aggregate earnings $\sum_i A_i$.
- **H36 (Proposed):** Explicit implementation identifier for the accepted Climate-Resilient Work Backlog mechanism.
- **Enforcement Rule:** Not every hard policy is a CP-SAT equation; constraints are enforced across Input Validation, Rule Engine, CP-SAT Solver, and Independent Output Validation. No agent may relax a mandatory requirement to make a test pass.

---

## 2. Hard Constraints Registry (`H01–H36`)

| ID | Name | Purpose & Condition | Required Inputs | Activation & Failure Behavior | Validation & Source |
|---|---|---|---|---|---|
| **H01** | Applicable regulatory compliance | Exclude prohibited tasks/zones under active verified orders. | `regulatory_documents`, `regulatory_rules`, `regulatory_activations`, `task_eligibility_decisions` | Always active. Failure: exclude assignment; never override via forecast or LLM. | Input + Solver + Output (Sec 28, 36) |
| **H02** | Conflicting legal orders unresolved → review | Prevent execution when overlapping official orders conflict. | `regulatory_activations`, jurisdiction/effective dates | Active on conflict. Failure: mark `review` and block planning. | Input / Rule Engine (Sec 28, 36) |
| **H03** | Environmental data readiness | Prevent zero-fill of missing/stale concentrations. | `forecast_snapshots`, `environment_readings`, `quality_status` | Always active. Failure: flag/reject or require bounded assumption; no zero-fill. | Input / Output (Sec 28, 36) |
| **H04** | No simultaneous assignments | $\sum_j x_{i,j,t} \leq 1$ per worker per slot. | `workers`, `tasks`, time slots | Always active. Failure: `INFEASIBLE` or validator rejection. | Solver / Output (Sec 28, 36) |
| **H05** | Availability | $x_{i,j,t} \leq A_{i,t}$; worker only assigned when available. | `worker_availability` | Always active. Failure: variable pruned or rejected. | Solver / Output (Sec 28, 36) |
| **H06** | Verified individual qualifications | $x_{i,j,t} \leq K_{i,j}$; unverified skills excluded. | `worker_skills`, `task_skill_requirements` | Always active for skill-sensitive tasks. Failure: exclude assignment. | Input / Solver / Output (Sec 28, 36) |
| **H07** | Authorized duty restrictions | Enforce operational zone/task restrictions (no medical diagnoses). | `worker_duty_restrictions` | Active when verified restriction valid. Failure: exclude assignment. | Input / Solver / Output (Sec 28, 36) |
| **H08** | Exact staffing and duration | Tasks receive exact required worker count $n_j$ and duration $d_j$ when active. | `tasks` (`required_workers`, `duration_minutes`) | Active if task selected ($y_j=1$). Failure: `INFEASIBLE` / reject. | Solver / Output (Sec 29, 36) |
| **H09** | Continuous non-splittable tasks | Non-splittable tasks run in contiguous slots ($b_{j,t}$). | `tasks` (`splittable=false`) | Active for non-splittable tasks. Failure: reject split schedule. | Solver / Output (Sec 29, 36) |
| **H10** | Fixed crew when required | Same workers $a_{i,j}$ remain on task across its duration. | `tasks`, crew policy | Active when fixed crew configured. Failure: reject crew swap. | Solver / Output (Sec 29, 36) |
| **H11** | Team skill coverage | Required team skill counts met among assigned workers. | `task_skill_requirements` | Active if task selected. Failure: reject under-skilled team. | Solver / Output (Sec 29, 36) |
| **H12** | Mandatory time windows | Task slots within `[earliest_start, latest_finish]`. | `tasks` | Always active. Failure: prune/reject out-of-window slots. | Solver / Output (Sec 29, 36) |
| **H13** | Dependencies and lag | Predecessor completion + `minimum_lag_minutes` before successor; no cycles. | `task_dependencies` | Always active. Failure: reject circular graph or unready successor. | Input / Solver / Output (Sec 29, 36) |
| **H14** | Zone/resource capacity | Total occupants in zone $z$ at slot $t$ $\leq \text{capacity}_z$. | `work_zones`, shared resources | Always active. Failure: `INFEASIBLE` / reject overcapacity. | Solver / Output (Sec 29, 36) |
| **H15** | Maximum working time | Total worked minutes $\leq \text{maximum\_work\_minutes}$. | `workers` | Always active. Failure: reject excess hours. | Solver / Output (Sec 36) |
| **H16** | Mandatory rest | Enforce required rest intervals per duty policy. | `workers` (`duty_policy_id`) | Always active. Failure: reject absent break. | Solver / Output (Sec 36) |
| **H17** | Verified consecutive outdoor work limits | Cap consecutive outdoor work slots per verified policy. | `work_zones` (`environment_type`), policy | Active when policy verified. Failure: reject excess consecutive outdoor work. | Solver / Output (Sec 36) |
| **H18** | Travel and location compatibility | Transitions respect verified/assumed travel matrix. | Travel matrix, `work_zones` | Always active. Failure: reject instant/impossible travel. | Solver / Output (Sec 36) |
| **H19** | Exposure includes all in-scope states | $E_i^{(s)} = \sum_{t,z} q_{i,z,t} C_{s,z,t} \Delta t$ (work, rest, waiting, travel). | `q_{i,z,t}`, `scenario_concentrations` | Always active. Failure: reject task-only exposure omission. | Solver / Metrics (Sec 36, 47) |
| **H20** | Verified risk policy and readiness | Enforce verified individual risk limits; never invent safety thresholds. | `policy_version`, readiness checks | Always active. Failure: block unverified policy. | Input / Solver / Review (Sec 36) |
| **H21** | Shared schedule across scenarios | Single $x_{i,j,t}, p_{i,k,t}, q_{i,z,t}$ across all $s \in S$. | `scenario_sets` | Active in Robust CP-SAT. Failure: reject hindsight schedules. | Model / Output (Sec 36, 47) |
| **H22** | Scenario-dependent mandatory eligibility | Enforce scenario-dependent mandatory restrictions consistently. | `scenario_sets`, eligibility | Active when applicable. Failure: reject inconsistent comparator. | Solver / Output (Sec 36) |
| **H23** | Payment integrity | Preserve owed pay; integer paise; no fabricated pay terms. | `worker_pay_terms`, `wage_projections` | Always active. Failure: flag incomplete financial result. | Finance / Solver / Output (Sec 36) |
| **H24** | Approved finite alternative work | Alternative/training tasks must be genuine, finite, and skill/capacity-bound. | `tasks` (`alternative_paid_work`) | Always active. Failure: reject invented unlimited paid work. | Input / Solver / Output (Sec 36) |
| **H25** | Candidate financial targets *(Amended by D106)* | $B(x) = \sum_i \min(A_i, P_i) \geq B_k$ (capped individual baseline preservation). | `worker_pay_terms`, target tuple $(B_k, U_k, T_k)$ | Active per candidate target. Failure: `INFEASIBLE` for target. | Solver / Output (Sec 36, 64) |
| **H26** | Explicit missing-history policy | Unknown history (`null`) never treated as `0`. | `worker_exposure_history` | Always active. Failure: flag/apply cold-start rule. | Input / Metrics (Sec 21, 36) |
| **H27** | *Superseded* | Historical income fairness ID. Use `F03`. | — | Superseded. | Historical (Sec 36) |
| **H28** | Minimum segment and interruption bounds | Splittable tasks respect `min_segment_minutes`. | `tasks` (`splittable`, `min_segment_minutes`) | Active for splittable tasks. Failure: reject undersized segments. | Solver / Output (Sec 36) |
| **H29** | Conditional break obligation | Triggered breaks enforced when work condition met; not forced on absent workers. | `duty_policy_id`, activity states | Active when trigger condition met. Failure: reject omitted break. | Solver / Output (Sec 36) |
| **H30** | Distinct simultaneous roles | Exclusive roles $g_{i,j,r,t}$ filled by distinct workers. | `task_skill_requirements` | Active for multi-role tasks. Failure: reject double-role assignment. | Solver / Output (Sec 36) |
| **H31** | Complete consistent activity transitions | $\sum_k p_{i,k,t} = 1$; no off-duty loopholes for transit/breaks. | Activity states, transition rules | Always active. Failure: reject inconsistent state sequence. | Solver / Output (Sec 36, 47) |
| **H32** | Freshness, edits and revalidation | Stale snapshots or manual edits require revalidation and fresh review. | `optimization_runs`, `plan_approvals` | Active on edit/expiry. Failure: block approval of stale plan. | Lifecycle / Review (Sec 36) |
| **H33** | Cold-start reference exposure protection | Protect unknown-history workers during cumulative fairness refinement. | `worker_exposure_history` | Active when $W_c \subset W$. Failure: reject disproportionate exposure. | Solver / Output (Sec 36, 49) |
| **H34** | No duplicate earnings | Guarantees are floors, not additive bonuses on top of earned pay. | `worker_pay_terms` | Always active. Failure: reject double-counted pay. | Finance / Output (Sec 36) |
| **H35** | Comparable exposure coverage | Compare plans only with comparable exposure coverage and scope. | `plan_scenario_metrics` | Always active. Failure: withhold/flag unsupported comparison. | Metrics / Reporting (Sec 36, 50) |
| **H36** *(proposed)* | Backlog readiness and no duplicate consumption | Advance only ready backlog tasks with verified remaining demand. | `tasks`, execution records | Active when backlog enabled. Failure: reject already-completed/unready tasks. | Input / Solver / Execution (Sec 36) |

---

## 3. Fairness (`F`), Soft (`S`), and Validation (`V`) Registries

| ID | Name | Type | Mathematical / Logical Condition & Source |
|---|---|---|---|
| **F01** | Cumulative exposure fairness | Objective | $\min F$ subject to $F \geq H_i + E_i^{(s)} \ \forall i \in W_c, s$ (preserving $Z, M$ bounds). (Sec 36, 49) |
| **F02** | Worst individual daily exposure | Objective | $\min M$ subject to $M \geq E_i^{(s)} \ \forall i, s$ (preserving $Z$ bound). (Sec 36, 49) |
| **F03** | Worst individual income-loss ratio | Objective | $\min G$ subject to $10{,}000 L_i \leq G P_i \ (P_i > 0)$, preserving $B(x)$ bound. (Sec 36, 49) |
| **S01** | Priority task completion | Objective | Maximize priority-weighted completion $T(x)$ / minimize $\sum_j (N_j - y_j)$. (Sec 36, 49) |
| **S02** | Preferred work times | Soft | Soft preference for worker/task preferred time windows. (Sec 36) |
| **S03** | Schedule stability | Objective | $\min \sum_{i,j,t} |x_{i,j,t} - x_{i,j,t}^{\text{old}}|$ relative to baseline. (Sec 36, 49) |
| **S04** | Overtime minimization | Soft | Disabled by default; soft penalty when enabled. (Sec 36) |
| **S05** | Avoidable interruptions | Soft Objective | Prefer fewer task interruptions/segments at equal higher objectives. (Sec 36) |
| **V01** | Scenario relevance/dominance | Validation | Detect and disclose dominated trajectories in `scenario_sets`. (Sec 36) |


---

## 3. Detailed Mathematical & Logical Definitions (V5.0 Sections 27–37 & Phase 5)

### H08 — Exact Staffing and Duration
- **Condition:** When task $j$ is active ($y_j = 1$), each required slot receives exact worker count $n_j$ and total active duration $d_j$ (in 30-minute slots):
  $$\sum_{i} x_{i,j,t} = n_j \cdot \text{active}_{j,t}, \qquad \sum_{t} \text{active}_{j,t} = d_j \cdot y_j$$
- **Activation & Exceptions:** Active whenever $y_j = 1$. Partial staffing or partial duration is prohibited unless explicitly split into separate approved sub-tasks.
- **Failure / Fallback:** `INFEASIBLE` for the candidate; if $y_j = 0$, task $j$ is deferred to the work backlog (`S01` / `H35`).

### H23 — Payment Integrity
- **Condition:** All monetary values are represented in integer paise. Projected earnings $A_i$, baseline earnings $P_i$, and owed pay must be derived strictly from verified `worker_pay_terms` without fabricating pay terms or assuming unverified allowances.
- **Activation & Exceptions:** Always active. Unknown pay terms prevent unsupported livelihood preservation claims.
- **Failure / Fallback:** Flag incomplete financial result; report conditional analysis or **no recommendation** rather than fabricating pay.

### H25 — Candidate Financial Targets *(Amended by D106)*
- **Superseded Formulation:** Phase 1/4 uncapped aggregate earnings $\sum_i A_i \geq P_k$.
- **Current Condition (D106):** Capped individual baseline earnings preservation floor per candidate target $\theta_k = (B_k, U_k, T_k)$:
  $$B_i = \min(A_i, P_i), \qquad B(x) = \sum_i B_i \geq B_k$$
- **Activation & Exceptions:** Active per adaptive candidate target $\theta_k$. Zero-baseline workers ($P_i = 0$) are excluded from the `F03` loss-ratio denominator while still accounting for owed pay and actual earnings.
- **Failure / Fallback:** `INFEASIBLE` for target $\theta_k$; bisection narrows target bounds.

### H28 — Minimum Segment and Interruption Bounds
- **Condition:** For splittable tasks (`splittable = true`), every contiguous active block must have length $\geq \text{min\_segment\_minutes}$ (converted to 30-min slots). Non-splittable tasks must execute in a single contiguous block ($1$ segment).
- **Activation & Exceptions:** Active for all tasks; splittable tasks are bounded by `min_segment_minutes` and maximum allowed interruptions.
- **Failure / Fallback:** Reject undersized segments or excessive splits; solver marks candidate `INFEASIBLE`.

### H31 — Complete Consistent Activity Transitions
- **Condition:** Every worker $i$ in every slot $t$ occupies exactly one mutually exclusive activity state $k \in \{\text{on\_task}, \text{idle\_paid}, \text{travel}, \text{break}, \text{off\_duty}\}$:
  $$\sum_k p_{i,k,t} = 1$$
  Transitions between states must obey legal shift-contiguity rules (no off-duty loopholes for transit or paid breaks).
- **Activation & Exceptions:** Always active across all workers and slots.
- **Failure / Fallback:** Reject inconsistent state sequences during independent validation.

### H33 — Cold-Start Reference Exposure Protection
- **Condition:** Workers with unknown 7-day exposure history ($i \notin W_c$) are excluded from the cumulative fairness denominator $F \geq H_i + E_i^{(s)}$ so unverified zero-fill does not artificially favor assigning them high-exposure tasks. They remain protected by daily max exposure `F02` ($M \geq E_i^{(s)}$) and hard exposure caps.
- **Activation & Exceptions:** Active whenever $W_c \subset W$ (partial or missing historical exposure).
- **Failure / Fallback:** Disclose cold-start protection in plan metadata; never zero-fill missing history.

### H34 — No Duplicate Earnings
- **Condition:** Minimum-pay guarantees act strictly as floors, never as additive bonuses on top of earned pay:
  $$A_i = \max(\text{earned\_pay}_i, \text{guarantee\_floor}_i)$$
- **Activation & Exceptions:** Always active in wage projection and independent validation.
- **Failure / Fallback:** Reject any candidate or calculation that double-counts guarantees and earned pay.

### S01 — Priority Task Completion
- **Condition:** Maximize priority-weighted task completion $T(x)$ (equivalently minimize weighted uncompleted priority $\sum_j w_j (N_j - y_j)$) subject to higher-priority exposure and livelihood bounds.
- **Activation & Exceptions:** Active in Stage 5/6 operational refinement; critical tasks may also carry hard floors.
- **Failure / Fallback:** Uncompleted tasks are recorded in the 7-day work backlog.

### S05 — Avoidable Interruptions
- **Condition:** Prefer fewer task interruptions/segments for splittable tasks when higher-priority objectives (exposure, fairness, livelihood, priority completion) are equal.
- **Activation & Exceptions:** Active in Stage 6 operational refinement.
- **Failure / Fallback:** Soft tie-breaker; never overrides `H28` minimum segment bounds.
