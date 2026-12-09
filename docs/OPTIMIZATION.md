# SmogShift Mathematical Optimization Specification (V1.0)

- **Document:** `docs/OPTIMIZATION.md` (V1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Phase 1 (Sections 6–9), Phase 2 (Sections 19–21), Phase 4 (Sections 47–52), Phase 5 (Sections 64, 67)
- **Relevant Decision/Constraint Identifiers:** D106, H01–H36 (H27 superseded, H36 proposed), F01–F03, S01–S05, V01

---

## 1. Index Sets & Decision Variables

### Index Sets
- $W$: Workers ($i \in W$); $W_c \subseteq W$: workers with comparable 7-day exposure history.
- $J$: Tasks ($j \in J$).
- $T$: Discrete time slots ($t \in T$), baseline 30-minute slots.
- $S$: Environmental uncertainty scenarios ($s \in S$).
- $Z$: Work zones ($z \in Z$).

### Sparse Assignment Eligibility
Assignment variables are generated **only** for eligible triples $(i,j,t)$:
$$B_{i,j,t} = R_{j,t} Q_{j,t} A_{i,t} K_{i,j} D_{i,j,t}$$
$$\mathcal{A} = \{(i,j,t) : B_{i,j,t} = 1\}, \qquad x_{i,j,t} \leq B_{i,j,t}$$
Absent variables imply zero. Preprocessing must not exclude legitimate assignments based on unproven assumptions.

### Decision Variables
| Variable | Meaning |
|---|---|
| $x_{i,j,t}$ | Binary worker-task-slot assignment |
| $u_{j,t}, y_j$ | Active task slot, completed task |
| $b_{j,t}, v_{j,t}$ | Continuous start, segment start |
| $a_{i,j}, g_{i,j,r,t}$ | Fixed crew, exclusive role |
| $p_{i,k,t}, q_{i,z,t}$ | Activity state $k$, zone occupancy $z$ |
| $A_i, B_i, L_i$ | Projected earnings, capped preserved baseline earnings, potential income loss |
| $Z, M, F, G$ | Robust aggregate exposure, daily individual exposure, cumulative fairness, income-loss ratio |

*(Note: Availability coefficient $A_{i,t}$ is distinct from financial earnings $A_i$; use descriptive names in source code.)*

---

## 2. Occupational Activity & Location States

Each on-duty slot has exactly one consistent activity state $k$ and one supported zone $z$:
$$\sum_k p_{i,k,t} = 1$$
- **In-scope states:** Work (including approved alternative work), rest, waiting, and supported travel (respecting fixed verified/assumed transition matrices).
- **Off-duty intervals:** Outside occupational exposure scope (not zero personal exposure); cannot be used to bypass attendance, transit, or break obligations.

---

## 3. Exposure Proxy Formulations & Integer Scaling

### Exposure Proxy (Amended by D46)
Occupational exposure for worker $i$ in scenario $s$ is computed across all in-scope on-duty states and zones:
$$E_i^{(s)} = \sum_{t,z} q_{i,z,t} C_{s,z,t} \Delta t$$
where $C_{s,z,t}$ is PM2.5 concentration (µg/m³) and $\Delta t$ is slot duration in hours.

### Integer Scaling Rules
CP-SAT requires integer coefficients. Given concentration $C$ (µg/m³) and duration in minutes:
- Scale concentration by integer factor (e.g., scale $10$: $85.7 \to 857$).
- Multiply by slot duration in minutes (e.g., $30$).
- Example: $E_{\text{integer}} = 857 \times 30 = 25,710 \implies E = \frac{25,710}{10 \times 60} = 42.85\text{ µg}\cdot\text{h/m}^3$.
- All monetary values are stored in integer **paise** (e.g., ₹600 = `60000` paise).
- Validate all integer bounds against CP-SAT limits before model construction.

---

## 4. Deterministic vs. Robust CP-SAT Models

- **Deterministic CP-SAT:** Optimizes against the base forecast scenario only, subject to all mandatory constraints.
- **Robust CP-SAT (Mandatory for Round 1):** Optimizes a **single shared schedule** ($x_{i,j,t}, p_{i,k,t}, q_{i,z,t}$) across all scenarios $s \in S$ simultaneously (no scenario-specific clairvoyant/hindsight schedules).
- **Constraint & Objective Separation:**
  - **Hard Constraints (Mandatory Feasibility Gates):** All active `H01–H36` (`H27` superseded; `H36` proposed refinement) are enforced identically across Greedy, Deterministic, and Robust models.
  - **Fairness Objectives:** `F02` (daily individual max exposure), `F01` (cumulative 7-day exposure), and `F03` (worst individual income-loss ratio, superseding `H27`).
  - **Soft / Operational Objectives:** `S01–S05` (priority task completion, preferred times, schedule stability, authorized overtime, avoidable interruptions).
  - **Validation & Reporting Requirements:** `V01` (scenario relevance, exact duplicates, and pointwise dominance) is enforced at validation/reporting, not as a solver feasibility gate.

---

## 5. Adaptive Candidate Target Generation & Objective Hierarchy

### Superseded vs. Currently Effective Livelihood Formulation
- **Superseded:** Phase 1 / Phase 4 aggregate earnings $P(x) = \sum_i A_i$ as primary livelihood target (could hide individual losses behind another worker's bonus).
- **Currently Effective (D106 Amendment):** Capped individual baseline earnings preservation:
  $$B_i = \min(A_i, P_i), \qquad L_i = \max(0, P_i - A_i), \qquad B(x) = \sum_i B_i$$
  $$BPR = 100 \frac{B(x)}{\sum_i P_i}, \qquad WPR = 100 \frac{\sum_i A_i}{\sum_i P_i}$$
  where $P_i \geq 0$ is expected baseline earnings and $A_i \geq 0$ is projected earnings. For known nonnegative earnings, $\sum_i L_i = \sum_i P_i - B(x)$. `WPR` (Workforce Pay Ratio) may exceed 100%; `BPR` (Baseline Preservation Ratio) cannot.
- **Owed-Pay & Unknown-Pay Semantics:** Actual earned pay, extra earnings, guarantees, and separately verified allowances remain reported, and `H23`/`H34` remain enforced. Unknown pay terms prevent unsupported preservation claims. A positive baseline denominator is required; zero-baseline workers ($P_i = 0$) are excluded from the loss-ratio objective `F03` while still accounting for owed pay and actual earnings.

### Adaptive Target Tuples
Generate attainable anchor tuples (feasible operational, livelihood-maximizing, exposure-minimizing) and explore intermediate targets via bounded bisection. Each candidate target $\theta_k = (B_k, U_k, T_k)$ imposes:
$$B(x) \geq B_k, \quad U(x) \geq U_k, \quad T(x) \geq T_k, \quad x \in \mathcal{F}$$
where $U(x)$ is legitimate paid-work coverage and $T(x)$ is priority-weighted task completion.

### Lexicographic Objective Hierarchy (Per Target)
1. **Mandatory Gates:** Enforce all hard constraints, verified risk limits, and target floors $(B_k, U_k, T_k)$.
2. **Robust Aggregate Exposure:** Minimize worst-case total exposure:
   $$Z \geq \sum_i E_i^{(s)} \quad \forall s \in S, \qquad \min Z$$
3. **Daily Individual Fairness:** Preserve $Z$ bound and minimize worst daily individual exposure:
   $$M \geq E_i^{(s)} \quad \forall i, s, \qquad \min M$$
4. **Cumulative 7-Day Fairness:** Preserve $Z, M$ bounds and minimize worst 7-day + today exposure for comparable-history workers $W_c$ (with H33 cold-start protection for unknown history):
   $$H_i = \sum_{d=1}^{7} E_{i,d}, \qquad F \geq H_i + E_i^{(s)} \quad \forall i \in W_c, s, \qquad \min F$$
5. **Livelihood & Income-Loss Fairness:** Maximize capped baseline earnings $B(x)$ without worsening exposure bounds; freeze achieved $B(x)$, then minimize worst individual income-loss ratio in integer basis points:
   $$10{,}000 L_i \leq G P_i \quad (P_i > 0), \qquad \min G$$
6. **Operational Refinement:** Refine remaining permissible task coverage, schedule stability, and incremental employer cost:
   $$\min \sum_{i,j,t} |x_{i,j,t} - x_{i,j,t}^{\text{old}}|, \qquad \min \sum_j (N_j - y_j)$$

---

## 6. Pareto Filtering, Recommendation Policy & Solver Statuses

- **Sampled Approximate Pareto Frontier:** Filter independently validated, comparable candidates across all declared objectives (not just 2D projections). Return ~3 distinct plans (low exposure, balanced, high livelihood/coverage) or fewer if duplicates/infeasible.
- **Recommendation & No-Recommendation Policy:** Reject arbitrary weighted health-money scores and automatic knee-point selection (a frontier knee point alone is not safety clearance). Apply verified external policy floors (capped earnings, genuine work, critical task coverage), prefer lower worst-case exposure, and exclude prohibited plans (without override). Where evidence is insufficient (e.g., unknown pay terms, unverified regulatory status, or no valid candidate), report conditional analysis or **no recommendation**.
- **Wave 1 implementation decisions:** A versioned SolverPolicy supplies explicit discovery floors and missing/disabled/authorized applicability. Bounded jointly feasible anchor and intermediate tuple checks preserve livelihood and exposure anchors. Cost-preference weights and automatic recommendations require separate approval.
- **Solver Status Interpretation:**
  - `OPTIMAL`: Feasible and proven optimal for encoded model; freeze proven bound.
  - `FEASIBLE`: Valid incumbent; preserve with no-worsening constraint and disclose no global lexicographic proof.
  - `INFEASIBLE`: No solution satisfies encoded model (relative to encoded constraints, not a physical/medical verdict).
  - `UNKNOWN`: No established result under search limits; preserve previous validated candidate if available.
  - `MODEL_INVALID`: Invalid model; do not use output; surface defect.

### Mathematical Limitations & Rejected Alternatives
- **Rejected:** Arbitrary scalarized health-money weights; automatic knee-point selection; scenario-specific clairvoyant schedules; full vehicle routing; unverified zero-fill for missing concentrations/history.
- **Limitations:** Sampled frontier is not a proven complete global frontier; time-indexed binary model scales with workers × tasks × slots (mitigated by sparse eligibility).
