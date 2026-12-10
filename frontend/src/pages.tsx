import { useEffect, useState } from "react";
import { api, type Identity } from "./api";
export type PageId = "home" | "signin" | "access" | "profile" | "legal" | "workspace";
type Go = (p: PageId) => void;
export function PublicHome({ go }: { go: Go }) {
  return (<main className="public">
    <header className="pubTop"><strong>SmogShift</strong><nav><button className="linkBtn" onClick={() => go("signin")}>Sign in</button><button className="linkBtn" onClick={() => go("access")}>Request access</button><button className="linkBtn" onClick={() => go("legal")}>Legal</button></nav></header>
    <section className="heroCard fadeUp"><p className="eyebrow">Pan-India · Multi-industry</p>
      <h1 className="editorialHero">Safer schedules for India’s workforce.</h1>
      <p className="lede">Plan shifts around air quality, protect earnings, and keep work moving — across industries and states, with jurisdiction-specific rules applied where they apply.</p>
      <button className="primary" onClick={() => go("signin")}>Open workspace</button> <button onClick={() => go("access")}>Request access</button>
    </section>
    <section className="cardGrid">
      <div className="card fadeUp"><h2>Air intelligence</h2><p>Scenario-aware exposure planning for worksites nationwide.</p></div>
      <div className="card fadeUp"><h2>WageShield</h2><p>Earnings preservation checked on every validated plan.</p></div>
      <div className="card fadeUp"><h2>RegulaGuard</h2><p>Jurisdiction-specific regulatory evidence and human review.</p></div>
    </section>
    <p className="muted">Demonstration data is synthetic. Delhi NCR construction is one demo fixture, not the platform’s scope.</p>
  </main>);
}
export function SignInPage({ go, onToken }: { go: Go; onToken: (t: string) => void }) {
  const [token, setToken] = useState("");
  const [id, setId] = useState<Identity | null>(null);
  const [err, setErr] = useState("");
  const verify = async () => { setErr(""); try { setId(await api.identity(token)); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } };
  return (<main className="public narrow"><button className="linkBtn" onClick={() => go("home")}>← Home</button>
    <h1 className="editorialHero">Sign in</h1><p className="lede">Use your organization-issued workspace token.</p>
    <section className="card"><label>Workspace token<input type="password" value={token} onChange={(e) => setToken(e.target.value)} /></label>
      <button className="primary" disabled={!token} onClick={verify}>Verify</button>
      {id && <div><p>Signed in as <strong>{id.actor_id}</strong> · {id.organization_id}</p><p>Roles: {(id.roles ?? []).join(", ")}</p><button className="primary" onClick={() => onToken(token)}>Enter workspace</button></div>}
      {err && <div className="banner error" role="alert">{err}</div>}
    </section></main>);
}
export function RequestAccessPage({ go }: { go: Go }) {
  const [sent, setSent] = useState(false);
  return (<main className="public narrow"><button className="linkBtn" onClick={() => go("home")}>← Home</button>
    <h1 className="editorialHero">Request access</h1><p className="lede">Tell us about your organization. We provision workspace tokens per organization — no self-serve accounts are created here.</p>
    <section className="card"><label>Organization<input /></label><label>Work email<input type="email" /></label>
      <label>Primary region<input placeholder="State / region" /></label><label>Industry<input placeholder="e.g. Construction, Logistics, Manufacturing" /></label>
      <button className="primary" onClick={() => setSent(true)}>Submit request</button>
      {sent && <p className="muted">Request noted in this browser only. Contact your administrator for token provisioning.</p>}
    </section></main>);
}
export function ProfilePage({ token, go }: { token: string; go: Go }) {
  const [id, setId] = useState<Identity | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { if (!token) return; api.identity(token).then(setId).catch((e) => setErr(e instanceof Error ? e.message : String(e))); }, [token]);
  return (<main className="public narrow"><button className="linkBtn" onClick={() => go("workspace")}>← Workspace</button>
    <h1 className="editorialHero">Profile</h1>
    {!token && <div className="banner warn">No token in this browser. <button className="linkBtn" onClick={() => go("signin")}>Sign in</button></div>}
    {err && <div className="banner error" role="alert">{err}</div>}
    {id && <section className="card"><dl className="profileGrid"><dt>Actor</dt><dd>{id.actor_id}</dd><dt>Organization</dt><dd>{id.organization_id}</dd><dt>Roles</dt><dd>{(id.roles ?? []).join(", ")}</dd></dl></section>}
  </main>);
}
export function LegalPage({ go }: { go: Go }) {
  return (<main className="public narrow legal"><button className="linkBtn" onClick={() => go("home")}>← Home</button>
    <h1 className="editorialHero">Legal</h1>
    <section className="card"><h2>Privacy</h2><p>SmogShift processes workspace data for authenticated organization members. Demonstration data is synthetic and simulation-only.</p>
    <h2>Terms</h2><p>Validated plans require human approval before any operational use. Regulatory enforcement is jurisdiction-specific; coverage is shown only where verified evidence exists.</p>
    <h2>Cookies</h2><p>This app stores only your workspace token in browser local storage.</p></section>
  </main>);
}
