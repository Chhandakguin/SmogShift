import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Candidate, type CopilotResponse, type Health, type JobResponse, type PlanResponse, type SnapshotResponse, type ValidationResponse, type WageResponse } from "./api";
import { LegalPage, Logo, ProfilePage, PublicHome, RequestAccessPage, SignInPage } from "./pages";

const Icon = ({ d }: { d: string }) => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
);
const SCREENS = [
  { id: "command", label: "Command Center", icon: "M3 12h4l2-7 4 14 2-7h6" },
  { id: "air", label: "Air Intelligence", icon: "M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2M9.6 4.6A2 2 0 1 1 11 8H2m10.6 11.4A2 2 0 1 0 14 16H2" },
  { id: "import", label: "Workforce Data Import", icon: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3" },
  { id: "shift", label: "ShiftOpt", icon: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2" },
  { id: "wage", label: "WageShield", icon: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" },
  { id: "backlog", label: "Task Backlog", icon: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01" },
  { id: "regula", label: "RegulaGuard", icon: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M9 15l2 2 4-4" },
  { id: "whatif", label: "What-If Studio", icon: "M9 3H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h5M15 3h5a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-5M12 8v8M8 12h8" },
  { id: "copilot", label: "AI Copilot", icon: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z" },
  { id: "audit", label: "Audit Reports", icon: "M3 3v18h18M7 15l4-6 4 3 5-8" },
] as const;
type ScreenId = (typeof SCREENS)[number]["id"];
const NAV_GROUPS: { label: string; ids: ScreenId[] }[] = [
  { label: "Plan", ids: ["command", "air", "import", "shift"] },
  { label: "Protect", ids: ["wage", "backlog", "regula"] },
  { label: "Explore", ids: ["whatif", "copilot", "audit"] },
];
const screenById = (id: ScreenId) => SCREENS.find((s) => s.id === id)!;
const SLUGS: Record<ScreenId, string> = { command: "command-center", air: "air-intelligence", import: "workforce-data-import", shift: "shiftopt", wage: "wageshield", backlog: "task-backlog", regula: "regulaguard", whatif: "what-if-studio", copilot: "ai-copilot", audit: "audit-reports" };
const screenFromPath = (path: string): ScreenId => {
  const seg = path.replace(/^\/workspace\/?/, "").split("/")[0];
  return (Object.entries(SLUGS).find(([, v]) => v === seg)?.[0] as ScreenId) ?? "command";
};
const isProtectedPath = (p: string) => p.startsWith("/workspace") || p === "/profile";

function exposureBars(c?: Candidate) {
  if (!c?.exposure_scaled) return null;
  const totals: Record<string, number> = {};
  Object.values(c.exposure_scaled).forEach((per) => Object.entries(per).forEach(([k, v]) => { totals[k] = (totals[k] ?? 0) + v; }));
  const entries = Object.entries(totals);
  if (!entries.length) return null;
  const max = Math.max(...entries.map(([, v]) => v), 1);
  return (
    <div className="bars" role="img" aria-label="Exposure by scenario chart">
      {entries.map(([k, v], i) => (
        <div className="barcol" key={k}>
          <div className="bar marigold" style={{ height: `${Math.max(6, (v / max) * 110)}px` }} title={`${k}: ${v}`} />
          <span className="barlabel">{k}<br />{v.toLocaleString()}</span>
        </div>
      ))}
    </div>
  );
}

export function App() {
  const [route, setRoute] = useState(() => (typeof window !== "undefined" ? window.location.pathname : "/"));
  const navigate = useCallback((path: string, replace = false) => {
    if (replace) window.history.replaceState(null, "", path); else window.history.pushState(null, "", path);
    setRoute(path.split("?")[0]);
  }, []);
  useEffect(() => {
    const onPop = () => setRoute(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const screen = screenFromPath(route);
  const setScreen = (id: ScreenId) => navigate(`/workspace/${SLUGS[id]}`);
  const [navOpen, setNavOpen] = useState(false);
  const [token, setToken] = useState(() => { try { return localStorage.getItem("smogshift_token") ?? ""; } catch { return ""; } });
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [snapshot, setSnapshot] = useState<SnapshotResponse | null>(null);
  const [snapshotJson, setSnapshotJson] = useState("");
  const [job, setJob] = useState<JobResponse | null>(null);
  const [plans, setPlans] = useState<PlanResponse[]>([]);
  const [selected, setSelected] = useState<PlanResponse | null>(null);
  const [validation, setValidation] = useState<ValidationResponse | null>(null);
  const [wages, setWages] = useState<WageResponse | null>(null);
  const [approveReason, setApproveReason] = useState("");
  const [approveResult, setApproveResult] = useState<unknown>(null);
  const [interventionJson, setInterventionJson] = useState("");
  const [interventionResult, setInterventionResult] = useState<unknown>(null);
  const [importResult, setImportResult] = useState<unknown>(null);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [regEvidence, setRegEvidence] = useState<unknown>(null);
  const [regResult, setRegResult] = useState<unknown>(null);
  const [siteId, setSiteId] = useState("");
  const [docId, setDocId] = useState("");
  const pollRef = useRef<number | null>(null);
  const signOut = () => { setToken(""); try { localStorage.removeItem("smogshift_token"); } catch { /* ignore */ } navigate("/sign-in"); };
  const [copilotMsg, setCopilotMsg] = useState("");
  const [copilotResult, setCopilotResult] = useState<CopilotResponse | null>(null);

  const checkHealth = useCallback(async () => {
    try { setHealth(await api.health()); setHealthError(""); }
    catch (e) { setHealth(null); setHealthError(e instanceof Error ? e.message : String(e)); }
  }, []);
  useEffect(() => { void checkHealth(); }, [checkHealth]);

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label); setError("");
    try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(""); }
  };

  const pollJob = useCallback(async (jobId: string) => {
    const j = await api.getJob(token, jobId); setJob(j);
    if (["completed", "failed", "cancelled", "error"].includes(j.status.toLowerCase())) {
      if (pollRef.current) window.clearInterval(pollRef.current);
      try { const p = await api.getPlans(token, jobId); setPlans(p.plans); if (p.plans[0]) setSelected(p.plans[0]); } catch { /* plans may be unavailable on failure */ }
    }
  }, [token]);

  useEffect(() => {
    if (!job || !["queued", "running", "pending"].includes(job.status.toLowerCase())) return;
    pollRef.current = window.setInterval(() => { void pollJob(job.job_id).catch((e) => setError(e instanceof Error ? e.message : String(e))); }, 2000);
    return () => { if (pollRef.current) window.clearInterval(pollRef.current); };
  }, [job?.job_id, job?.status, pollJob]);

  const saveToken = (v: string) => { setToken(v); localStorage.setItem("smogshift_token", v); };
  const needsAuth = !token;
  const stale = !!snapshot && !!healthError;
  const reviewRequired = JSON.stringify(regEvidence ?? "").toLowerCase().includes("review");

  const createSnapshot = () => run("snapshot", async () => {
    const body = JSON.parse(snapshotJson) as unknown;
    setSnapshot(await api.createSnapshot(token, body));
  });
  const createRun = () => run("run", async () => {
    if (!snapshot) throw new Error("Create a snapshot first.");
    const j = await api.createRun(token, snapshot.snapshot_id); setJob(j); setPlans([]); setSelected(null);
  });
  const doValidate = (plan: PlanResponse) => run("validate", async () => { setSelected(plan); setValidation(await api.validatePlan(token, plan.plan_id)); });
  const doWages = (plan: PlanResponse) => run("wages", async () => { setSelected(plan); setWages(await api.wages(token, plan.plan_id)); });
  const doApprove = () => run("approve", async () => {
    if (!selected) throw new Error("Select a plan first.");
    setApproveResult(await api.approvePlan(token, selected.plan_id, { expected_request_hash: snapshot?.request_hash ?? "", reason: approveReason }));
  });

  const workflowCard = (
    <section className="card" aria-label="Planning workflow">
      <h2>Authenticated planning workflow</h2>
      {needsAuth && <div className="banner warn">Review-required: enter a bearer token to enable authenticated endpoints. Unauthenticated calls will be rejected by the API.</div>}
      {stale && <div className="banner warn">Stale state: backend health check is failing — snapshot/job data below may be out of date. <button onClick={() => void checkHealth()}>Retry health</button></div>}
      <label htmlFor="token">Bearer token</label>
      <input id="token" type="password" value={token} onChange={(e) => saveToken(e.target.value)} placeholder="Paste API bearer token" autoComplete="off" />
      <label htmlFor="snapjson">Snapshot request JSON (inputs + policy + scenario_set_id)</label>
      <textarea id="snapjson" value={snapshotJson} onChange={(e) => setSnapshotJson(e.target.value)} placeholder='{"inputs": {...}, "policy": {...}, "scenario_set_id": "..."}' />
      <div className="row" style={{ marginTop: 12 }}>
        <button className="primary" disabled={needsAuth || !!busy || !snapshotJson.trim()} onClick={() => void createSnapshot()}>Create snapshot</button>
        <button className="primary" disabled={needsAuth || !!busy || !snapshot} onClick={() => void createRun()}>Run optimization</button>
        <button disabled={needsAuth || !job || ["completed", "failed", "cancelled"].includes(job?.status.toLowerCase() ?? "")} onClick={() => { const j = job; if (j) void run("cancel", async () => setJob(await api.cancelJob(token, j.job_id))); }}>Cancel job</button>
      </div>
      {busy && <div className="banner info" role="status">Working: {busy}…</div>}
      {snapshot && <p className="muted">Snapshot <strong>{snapshot.snapshot_id}</strong> · validation: {snapshot.validation_status ?? "unknown"} · simulation_only: {String(snapshot.simulation_only ?? "unknown")}</p>}
      {job && <p className="muted">Job <strong>{job.job_id}</strong> · status: <span className="badge">{job.status}</span>{job.error_code ? ` · error: ${job.error_code}` : ""}</p>}
      {job && ["queued", "running", "pending"].includes(job.status.toLowerCase()) && <div className="banner info" role="status">Polling job status every 2s…</div>}
      {plans.length === 0 && job?.status.toLowerCase() === "completed" && <div className="banner warn">Job completed but no plans were returned.</div>}
      {plans.length > 0 && (
        <div className="tablewrap"><table><thead><tr><th>Plan</th><th>Validation</th><th>Pareto</th><th>Approval eligible</th><th>Actions</th></tr></thead>
          <tbody>{plans.map((p) => (
            <tr key={p.plan_id}><td>{p.plan_id}</td><td>{p.validation_status ?? "—"}</td><td>{p.pareto_status ?? "—"}</td><td>{String(p.approval_eligible ?? "—")}</td>
              <td><button onClick={() => doValidate(p)}>Validate</button> <button onClick={() => doWages(p)}>WageShield</button> <button onClick={() => setSelected(p)}>Select</button></td></tr>
          ))}</tbody></table></div>
      )}
      {selected && (
        <div>
          <h3>Selected plan {selected.plan_id}</h3>
          {exposureBars(selected.candidate)}
          {selected.candidate?.metrics && <p className="muted">Metrics: {Object.entries(selected.candidate.metrics).map(([k, v]) => `${k}=${v}`).join(" · ")}</p>}
          {validation && validation.plan_id === selected.plan_id && (
            <div className={`banner ${validation.valid ? "ok" : "error"}`}>Validation: {validation.valid ? "VALID" : "INVALID"}{validation.violations.length ? ` — ${validation.violations.join("; ")}` : ""}</div>
          )}
          {wages && wages.plan_id === selected.plan_id && (
            <p className="muted">WageShield — BPR: {wages.bpr_pct ?? "—"}% · WPR: {wages.wpr_pct ?? "—"}% · projected_only: {String(wages.projected_only ?? "—")} · projections: {wages.projections?.length ?? 0}</p>
          )}
          <label htmlFor="approveReason">Approval reason (simulation gate enforced by API)</label>
          <input id="approveReason" value={approveReason} onChange={(e) => setApproveReason(e.target.value)} />
          <button className="primary" disabled={needsAuth || !!busy || !approveReason.trim()} onClick={() => void doApprove()}>Approve plan</button>
          {approveResult != null && <pre className="json">{JSON.stringify(approveResult, null, 2)}</pre>}
        </div>
      )}
    </section>
  );

  const screens: Record<ScreenId, React.ReactNode> = {
    command: (<>
      <h2 className="hero">Command Center</h2><p className="lede">Delhi NCR construction workforce intelligence — simulation only. Operational release gates remain enforced by the API.</p>
      <div className="grid">
        <div className="card"><h3>Backend health</h3><div className="metric">{health ? health.status : "—"}</div><p className="muted">{healthError || "Connected to API"}</p></div>
        <div className="card"><h3>Snapshot</h3><div className="metric">{snapshot ? "Ready" : "None"}</div><p className="muted">{snapshot?.snapshot_id ?? "Create a snapshot to begin"}</p></div>
        <div className="card"><h3>Optimization job</h3><div className="metric">{job ? job.status : "—"}</div><p className="muted">{job?.job_id ?? "No job yet"}</p></div>
        <div className="card"><h3>Candidate plans</h3><div className="metric">{plans.length}</div><p className="muted">Validated plans returned by the worker</p></div>
      </div>{workflowCard}</>),
    air: (<>
      <h2 className="hero">Air Intelligence</h2><p className="lede">Scenario exposure is shown from actual candidate results returned by the solver — no values are fabricated here.</p>
      <section className="card"><h2>Scenario exposure</h2>
        {selected ? exposureBars(selected.candidate) ?? <div className="banner info">Selected plan has no exposure data.</div>
          : <div className="banner info">Empty: run the planning workflow and select a plan to see scenario exposure.</div>}
      </section>{workflowCard}</>),
    import: (<>
      <h2 className="hero">Workforce Data Import</h2><p className="lede">Validate a workforce file against the API before confirmation.</p>
      <section className="card"><h2>Validate import</h2>
        <label htmlFor="impfile">CSV file</label>
        <input id="impfile" type="file" accept=".csv,text/csv" onChange={(e) => setImportFile(e.target.files?.[0] ?? null)} />
        <button className="primary" disabled={needsAuth || !!busy || !importFile} onClick={() => void run("import", async () => {
          const buf = new Uint8Array(await importFile!.arrayBuffer());
          let bin = ""; buf.forEach((b) => { bin += String.fromCharCode(b); });
          setImportResult(await api.validateImport(token, { filename: importFile!.name, content_base64: btoa(bin), kind: "workers", confirmed: false }));
        })}>Validate file</button>
        {importResult != null && <pre className="json">{JSON.stringify(importResult, null, 2)}</pre>}
      </section></>),
    shift: (<><h2 className="hero">ShiftOpt</h2><p className="lede">Create a snapshot, run the optimization job in the worker, then compare and validate candidate plans.</p>{workflowCard}</>),
    wage: (<><h2 className="hero">WageShield</h2><p className="lede">Baseline earnings preservation (D106) from the API — select a plan and load WageShield projections.</p>
      {wages ? <section className="card"><h2>Plan {wages.plan_id}</h2><div className="grid">
        <div><div className="metric">{wages.bpr_pct ?? "—"}%</div><p className="muted">BPR</p></div>
        <div><div className="metric">{wages.wpr_pct ?? "—"}%</div><p className="muted">WPR</p></div></div>
        <p className="muted">Projected only: {String(wages.projected_only ?? "—")} · projection rows: {wages.projections?.length ?? 0}</p></section>
        : <div className="banner info">Empty: load WageShield for a selected plan in ShiftOpt.</div>}{workflowCard}</>),
    backlog: (<><h2 className="hero">Task Backlog</h2><p className="lede">Backlog and intervention evidence are evaluated through the authenticated API.</p>
      <section className="card"><h2>Evaluate intervention</h2>
        <label htmlFor="intjson">Intervention request JSON</label>
        <textarea id="intjson" value={interventionJson} onChange={(e) => setInterventionJson(e.target.value)} placeholder='{"snapshot_id": "...", "confirmed": true, "kind": "...", "target": {...}, "evidence_mode": "..."}' />
        <button className="primary" disabled={needsAuth || !!busy || !interventionJson.trim()} onClick={() => void run("intervention", async () => setInterventionResult(await api.evaluateIntervention(token, JSON.parse(interventionJson))))}>Evaluate</button>
        {interventionResult != null && <pre className="json">{JSON.stringify(interventionResult, null, 2)}</pre>}
      </section>{workflowCard}</>),
    regula: (<><h2 className="hero">RegulaGuard</h2><p className="lede">Regulatory evidence and reviews. Refresh never auto-verifies — human review remains required.</p>
      <section className="card"><h2>Regulatory evidence</h2>
        {reviewRequired && <div className="banner warn">Review-required: evidence indicates items awaiting human review.</div>}
        <div className="row">
          <div><label htmlFor="site">Site ID</label><input id="site" value={siteId} onChange={(e) => setSiteId(e.target.value)} /></div>
          <div><label htmlFor="doc">Document ID</label><input id="doc" value={docId} onChange={(e) => setDocId(e.target.value)} /></div>
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <button disabled={needsAuth || !!busy} onClick={() => void run("evidence", async () => setRegEvidence(await api.regulatoryEvidence(token)))}>Load evidence</button>
          <button disabled={needsAuth || !!busy || !siteId || !docId} onClick={() => void run("refresh", async () => setRegResult(await api.refreshRegulations(token, { site_id: siteId, document_id: docId })))}>Refresh</button>
        </div>
        {regEvidence != null && <pre className="json">{JSON.stringify(regEvidence, null, 2)}</pre>}
        {regResult != null && <pre className="json">{JSON.stringify(regResult, null, 2)}</pre>}
      </section></>),
    whatif: (<><h2 className="hero">What-If Studio</h2><p className="lede">Counterfactual interventions are evaluated by the API against a real snapshot — results appear only after evaluation.</p>
      <section className="card"><h2>Intervention evaluation</h2>
        <label htmlFor="whatifjson">Intervention request JSON</label>
        <textarea id="whatifjson" value={interventionJson} onChange={(e) => setInterventionJson(e.target.value)} />
        <button className="primary" disabled={needsAuth || !!busy || !interventionJson.trim()} onClick={() => void run("whatif", async () => setInterventionResult(await api.evaluateIntervention(token, JSON.parse(interventionJson))))}>Evaluate what-if</button>
        {interventionResult != null && <pre className="json">{JSON.stringify(interventionResult, null, 2)}</pre>}
      </section>{workflowCard}</>),
    copilot: (<><h2 className="hero">AI Copilot</h2>
      <p className="lede">Ask about the selected plan. Answers are grounded in authenticated API tools; simulation only.</p>
      <section className="card"><h2>Copilot</h2>
        <textarea rows={4} value={copilotMsg} onChange={(e) => setCopilotMsg(e.target.value)} placeholder="e.g. Summarise exposure and wage impact for the selected plan" />
        <button disabled={!token || !copilotMsg.trim() || busy === "copilot"} onClick={() => run("copilot", async () => setCopilotResult(await api.copilot(token, { message: copilotMsg, context_plan_id: selected?.plan_id })))}>Ask Copilot</button>
        {!token && <span className="muted"> Sign in with a workspace token first.</span>}
        {copilotResult && <div className="copilotResult"><p><strong>{copilotResult.mode}</strong> · {copilotResult.status} · simulation_only={String(copilotResult.simulation_only)}</p><p>{copilotResult.explanation}</p></div>}
      </section></>),
    audit: (<><h2 className="hero">Audit Reports</h2><p className="lede">Actual session state from this browser — snapshot, job, plans, validation, and WageShield results.</p>
      <section className="card"><h2>Session evidence</h2>
        {snapshot || job || plans.length ? <pre className="json">{JSON.stringify({ snapshot, job, plans: plans.map((p) => p.plan_id), validation, wages }, null, 2)}</pre>
          : <div className="banner info">Empty: no snapshot, job, or plan activity in this session yet.</div>}
        <button disabled={!snapshot && !job} onClick={() => {
          const blob = new Blob([JSON.stringify({ snapshot, job, plans, validation, wages }, null, 2)], { type: "application/json" });
          const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "smogshift-audit.json"; a.click(); URL.revokeObjectURL(a.href);
        }}>Download audit JSON</button>
      </section></>),
  };

  const go = navigate;
  const handleToken = (t: string) => { setToken(t); try { localStorage.setItem("smogshift_token", t); } catch { /* storage unavailable */ } const next = new URLSearchParams(window.location.search).get("next"); navigate(next && isProtectedPath(next) ? next : "/workspace/command-center"); };
  if (isProtectedPath(route) && !token) {
    return <SignInPage go={go} onToken={handleToken} />;
  }
  if (route === "/" || route === "") return <PublicHome go={go} />;
  if (route === "/sign-in") return <SignInPage go={go} onToken={handleToken} />;
  if (route === "/request-access") return <RequestAccessPage go={go} />;
  if (route.startsWith("/legal")) {
    const section = route.includes("terms") ? "terms" : route.includes("cookies") ? "cookies" : "privacy";
    return <LegalPage go={go} section={section} />;
  }
  return (
    <div className="layout">
      <nav className={`rail ${navOpen ? "open" : ""}`} aria-label="Primary">
        <Logo light /><p className="sub">Pan-India · Simulation</p>
        {NAV_GROUPS.map((g) => (
          <div key={g.label} className="navGroup"><p className="navGroupLabel">{g.label}</p>
            {g.ids.map((id) => {
              const s = screenById(id); return (
                <a key={s.id} href={`/workspace/${SLUGS[s.id]}`} className={`navbtn ${screen === s.id && route !== "/profile" ? "active" : ""}`} onClick={(e) => { e.preventDefault(); setScreen(s.id); setNavOpen(false); }}>
                  <Icon d={s.icon} />{s.label}
                </a>);
            })}
          </div>
        ))}
        <div className="navGroup"><p className="navGroupLabel">Account</p>
          <button className="navbtn" onClick={() => navigate("/profile")}>Profile</button>
          <button className="navbtn" onClick={() => navigate("/")}>Home</button>
        </div>
      </nav>
      <div className="main">
        <header className="topbar">
          <button className="menuBtn" onClick={() => setNavOpen(!navOpen)} aria-label="Toggle navigation">☰ Menu</button>
          <span className="badge sim">Simulation only</span>
          <span className={`badge ${health ? "ok" : "err"}`}>{health ? `API ${health.status}` : "API unreachable"}</span>
          {snapshot && <span className="badge">Snapshot {snapshot.snapshot_id}</span>}
          {job && <span className="badge">Job {job.status}</span>}
        </header>
        {error && <div className="banner error" role="alert">Error: {error}</div>}
        {screens[screen]}
      </div>
    </div>
  );
}
