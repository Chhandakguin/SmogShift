import { useEffect, useState } from "react";
import { api, type Identity } from "./api";

export type Go = (path: string) => void;

export function Logo({ light = false }: { light?: boolean }) {
  return (
    <span className="logoWrap">
      <span className="logoMark" aria-hidden="true">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2M9.6 4.6A2 2 0 1 1 11 8H2m10.6 11.4A2 2 0 1 0 14 16H2" /></svg>
      </span>
      <span className={`logoText ${light ? "light" : ""}`}>SmogShift</span>
    </span>
  );
}

function NavLink({ go, to, children, className }: { go: Go; to: string; children: React.ReactNode; className?: string }) {
  return <a href={to} className={className} onClick={(e) => { e.preventDefault(); go(to); }}>{children}</a>;
}

export function ContourArt() {
  return (
    <svg className="contourSvg" viewBox="0 0 1440 760" fill="none" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <path d="M-80 620C220 510 460 660 760 470C1060 280 1240 390 1540 200" stroke="#DDE3E8" strokeWidth="1.1" />
      <path d="M-80 510C240 400 480 550 780 360C1080 170 1260 280 1540 90" stroke="#DDE3E8" strokeWidth="0.9" />
      <path d="M-80 390C260 280 500 430 800 240C1100 50 1280 160 1540 -30" stroke="#EAAA00" strokeWidth="1.1" strokeDasharray="6 8" />
      <circle cx="720" cy="380" r="260" stroke="#DDE3E8" strokeWidth="0.7" strokeDasharray="4 7" strokeOpacity="0.6" />
      <circle cx="720" cy="380" r="180" stroke="#EAAA00" strokeWidth="0.8" strokeOpacity="0.45" />
    </svg>
  );
}

export function LegalFooter({ go }: { go: Go }) {
  return (
    <footer className="legalFooter">
      <div className="legalFooterInner">
        <div className="legalFooterBrand"><Logo light /><span>Climate-Resilient Workforce Intelligence</span></div>
        <nav aria-label="Footer legal and support links" className="legalFooterNav">
          <NavLink go={go} to="/legal/privacy">Privacy Policy</NavLink>
          <NavLink go={go} to="/legal/terms">Terms and Conditions</NavLink>
          <NavLink go={go} to="/legal/cookies">Cookie Policy</NavLink>
        </nav>
      </div>
      <p className="legalFooterNote">Simulation only. Demonstration data is synthetic; validated plans require human approval before operational use.</p>
    </footer>
  );
}

export function PublicHome({ go }: { go: Go }) {
  return (
    <div className="publicPage">
      <header className="pubHeader">
        <NavLink go={go} to="/"><Logo /></NavLink>
        <nav aria-label="Primary site navigation" className="pubNav">
          <a href="#product">Product</a><a href="#how-it-works">How it works</a><a href="#about">About</a>
        </nav>
        <div className="pubActions">
          <NavLink go={go} to="/sign-in" className="btnGhost">Sign in</NavLink>
          <NavLink go={go} to="/request-access" className="btnPrimaryLink">Get started</NavLink>
        </div>
      </header>
      <main>
        <section className="stitchHero" id="top">
          <ContourArt />
          <div className="stitchHeroInner">
            <h1 className="stitchHeroTitle">Work with the air. <span className="italicGold">Not against it.</span></h1>
            <p className="stitchHeroSub">Plan smarter. Breathe better.</p>
            <p className="stitchHeroBody">Climate-resilient workforce scheduling that aligns outdoor operations with cleaner air windows—protecting health, productivity, and daily wages.</p>
            <div className="stitchHeroCtas">
              <NavLink go={go} to="/request-access" className="btnPrimaryLink large">Get started →</NavLink>
              <a href="#how-it-works" className="btnOutlineLight large">How it works</a>
            </div>
          </div>
        </section>
        <section id="product" className="stitchSection">
          <p className="eyebrowDark">Product</p>
          <h2 className="sectionTitle">Three focused instruments for outdoor operations.</h2>
          <div className="cardGrid">
            <article className="card"><span className="chip ok">Verified Rules</span><h3>RegulaGuard</h3><p>Clarity in changing conditions. Task eligibility stays grounded in verified directives—never automated guesswork.</p><p className="muted">Eligible · Prohibited · Review Required</p></article>
            <article className="card"><span className="chip">08:00–17:00</span><h3>ShiftOpt</h3><p>Find the better shift. Balance ambient PM2.5 exposure against productive hours across 18 half-hour slots.</p><p className="muted">Solver-validated candidate plans</p></article>
            <article className="card"><span className="chip warn">Earnings Protected</span><h3>WageShield</h3><p>Baseline earnings preservation checked on every validated plan, so cleaner-air scheduling does not cut daily wages.</p><p className="muted">BPR · WPR · projected only</p></article>
          </div>
        </section>
        <section id="how-it-works" className="stitchDarkSection">
          <p className="eyebrow">Workflow</p>
          <h2 className="sectionTitleLight">How SmogShift works</h2>
          <div className="cardGrid">
            <div className="darkCard"><h3>1 · Import & snapshot</h3><p>Validate workforce data and freeze a planning snapshot.</p></div>
            <div className="darkCard"><h3>2 · Optimize & validate</h3><p>CP-SAT proposes candidates; an independent validator checks every constraint.</p></div>
            <div className="darkCard"><h3>3 · Protect & approve</h3><p>WageShield and RegulaGuard review the plan; a human approves before any use.</p></div>
          </div>
        </section>
        <section id="about" className="stitchSection">
          <h2 className="sectionTitle">Shift work into cleaner hours with accountability.</h2>
          <p className="lede">SmogShift is pan-India and multi-industry. Delhi NCR construction data in this repository is a synthetic demonstration fixture only — not the platform’s target market or exclusive geography.</p>
          <div className="row"><NavLink go={go} to="/sign-in" className="btnPrimaryLink">Sign in to the workspace</NavLink><NavLink go={go} to="/request-access" className="btnGhost">Request access</NavLink></div>
        </section>
      </main>
      <LegalFooter go={go} />
    </div>
  );
}

export function SignInPage({ go, onToken }: { go: Go; onToken: (t: string) => void }) {
  const [token, setToken] = useState("");
  const [id, setId] = useState<Identity | null>(null);
  const [err, setErr] = useState("");
  const [mode, setMode] = useState<"credential" | "password">("credential");
  const verify = async () => { setErr(""); try { setId(await api.identity(token)); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } };
  return (
    <div className="authLayout">
      <aside className="authAside">
        <ContourArt />
        <div className="authAsideTop"><NavLink go={go} to="/"><Logo light /></NavLink><NavLink go={go} to="/" className="authHomeLink">Home</NavLink></div>
        <div className="authAsideMid">
          <h1 className="authAsideTitle">Precision scheduling for changing air.</h1>
          <p>Sign in to access your organization’s shift planning, air intelligence, and compliance workspace.</p>
        </div>
        <div className="authAsideFoot"><span>SmogShift</span><span>Workforce Intelligence</span></div>
      </aside>
      <main className="authMain">
        <div className="authMainTop"><NavLink go={go} to="/request-access" className="linkBtn">Request access →</NavLink></div>
        <section className="authCard">
          <h2 className="authTitle">Sign in</h2>
          <p className="muted">Enter your workspace credential or organizational account.</p>
          <div className="modeSwitch" role="tablist" aria-label="Sign in method">
            <button type="button" className={mode === "credential" ? "modeActive" : ""} onClick={() => setMode("credential")}>Access Credential</button>
            <button type="button" className={mode === "password" ? "modeActive" : ""} onClick={() => setMode("password")}>Email & Password</button>
          </div>
          {mode === "credential" ? (
            <form onSubmit={(e) => { e.preventDefault(); void verify(); }}>
              <label htmlFor="access-cred">Access Credential</label>
              <input id="access-cred" type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Enter your access credential" autoComplete="off" />
              <button type="submit" className="primary authSubmit" disabled={!token}>Verify</button>
              {id && <div className="authSuccess"><p>Signed in as <strong>{id.actor_id}</strong> · {id.organization_id}</p><p>Roles: {(id.roles ?? []).join(", ")}</p><button type="button" className="primary authSubmit" onClick={() => onToken(token)}>Enter workspace</button></div>}
              {err && <div className="banner error" role="alert">{err}</div>}
            </form>
          ) : (
            <div>
              <div className="banner warn" role="note">Email sign-in is not yet enabled for this workspace. Use your access credential or contact your administrator.</div>
              <label htmlFor="login-email">Organizational Email</label>
              <input id="login-email" type="email" placeholder="name@organization.com" disabled />
              <label htmlFor="login-password">Password</label>
              <input id="login-password" type="password" placeholder="Enter password" disabled />
              <button type="button" disabled className="authSubmit">Sign in unavailable</button>
            </div>
          )}
          <div className="authCardFoot"><span>Need an account?</span><NavLink go={go} to="/request-access" className="linkBtn">Request access</NavLink></div>
        </section>
        <footer className="authFooter"><span>SmogShift</span><span><NavLink go={go} to="/legal/privacy">Privacy</NavLink> · <NavLink go={go} to="/legal/terms">Terms</NavLink> · <NavLink go={go} to="/legal/cookies">Cookies</NavLink></span></footer>
      </main>
    </div>
  );
}

export function RequestAccessPage({ go }: { go: Go }) {
  const [sent, setSent] = useState(false);
  return (
    <div className="publicPage"><header className="pubHeader"><NavLink go={go} to="/"><Logo /></NavLink><NavLink go={go} to="/sign-in" className="btnGhost">Sign in</NavLink></header>
      <main className="narrowCenter">
        <NavLink go={go} to="/" className="linkBtn">← Home</NavLink>
        <h1 className="editorialHero dark">Request access</h1>
        <p className="lede">Tell us about your organization. We provision workspace tokens per organization — no self-serve accounts are created here.</p>
        <section className="card"><label>Organization<input /></label><label>Work email<input type="email" /></label>
          <label>Primary region<input placeholder="State / region" /></label><label>Industry<input placeholder="e.g. Construction, Logistics, Manufacturing" /></label>
          <button className="primary" onClick={() => setSent(true)}>Submit request</button>
          {sent && <p className="muted">Request noted in this browser only. Contact your administrator for token provisioning.</p>}
        </section>
      </main><LegalFooter go={go} /></div>
  );
}

export function ProfilePage({ token, go, onSignOut }: { token: string; go: Go; onSignOut?: () => void }) {
  const [id, setId] = useState<Identity | null>(null);
  const [err, setErr] = useState("");
  const [tab, setTab] = useState<"personal" | "org" | "security" | "privacy">("personal");
  useEffect(() => { if (!token) return; api.identity(token).then(setId).catch((e) => setErr(e instanceof Error ? e.message : String(e))); }, [token]);
  const initials = id ? id.actor_id.replace(/[^A-Za-z]/g, "").slice(0, 2).toUpperCase() || "SS" : "SS";
  const tabs = [["personal", "Personal Details"], ["org", "Organization"], ["security", "Security"], ["privacy", "Privacy"]] as const;
  return (
    <div className="profileWrap">
      {!token && <div className="banner warn">No token in this browser. <NavLink go={go} to="/sign-in" className="linkBtn">Sign in</NavLink></div>}
      {err && <div className="banner error" role="alert">{err}</div>}
      {id && <>
        <section className="profileHeader">
          <div className="profileIdentity"><div className="avatar" aria-hidden="true">{initials}</div>
            <div><h2 className="profileName">{id.actor_id}</h2><p className="muted">{id.organization_id} · {(id.roles ?? []).join(", ")}</p></div></div>
          <div className="profileOrg"><span className="muted block">Organization</span><strong>{id.organization_id}</strong></div>
        </section>
        <section className="card profileCard">
          <div className="profileTabs" role="tablist" aria-label="Profile sections">
            {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={`profTab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>{label}</button>)}
          </div>
          {tab === "personal" && <div>
            <div className="panelHead"><div><h3>Personal Details</h3><p className="muted">Managed through your organization directory.</p></div><span className="chip">Directory Managed</span></div>
            <div className="formGrid">
              <div><label htmlFor="p-actor">Actor ID</label><input id="p-actor" value={id.actor_id} readOnly /></div>
              <div><label htmlFor="p-org">Organization</label><input id="p-org" value={id.organization_id} readOnly /></div>
              <div><label htmlFor="p-roles">Roles</label><input id="p-roles" value={(id.roles ?? []).join(", ")} readOnly /></div>
            </div>
          </div>}
          {tab === "org" && <div>
            <div className="panelHead"><h3>Organization & Worksites</h3><span className="chip">Directory Managed</span></div>
            <div className="orgBox">
              <div className="orgRow"><div><span className="muted block">Organization</span><strong>{id.organization_id}</strong></div>
                <div><span className="muted block">Assigned Role</span><strong>{(id.roles ?? []).join(", ")}</strong></div></div>
              <p className="muted">Worksite assignments are managed by your organization administrator and are not returned by the identity endpoint; none are shown here rather than fabricating assignments.</p>
            </div>
          </div>}
          {tab === "security" && <div>
            <div className="panelHead"><h3>Account Security</h3><span className="chip">Access Credential Session</span></div>
            <p className="muted">You are signed in with an organization-issued access credential. Contact your administrator to rotate credentials or update sign-in permissions.</p>
            {onSignOut && <button className="primary" onClick={onSignOut}>Sign out</button>}
          </div>}
          {tab === "privacy" && <div>
            <div className="panelHead"><h3>Privacy Preferences</h3><span className="chip ok">Editable</span></div>
            <label className="prefRow"><span><strong>Essential Session State</strong><br /><span className="muted">Required for workspace navigation. Always active.</span></span><input type="checkbox" checked disabled /></label>
            <p className="muted">This app stores only your workspace token in browser local storage. <NavLink go={go} to="/legal/cookies" className="linkBtn">Review Cookie Policy & Privacy Controls →</NavLink></p>
          </div>}
        </section>
      </>}
    </div>
  );
}

export function LegalPage({ go, section = "privacy" }: { go: Go; section?: "privacy" | "terms" | "cookies" }) {
  const titles = { privacy: "Privacy Policy", terms: "Terms and Conditions", cookies: "Cookie Policy" } as const;
  return (
    <div className="publicPage"><header className="pubHeader"><NavLink go={go} to="/"><Logo /></NavLink><NavLink go={go} to="/sign-in" className="btnGhost">Sign in</NavLink></header>
      <main className="narrowCenter legal">
        <NavLink go={go} to="/" className="linkBtn">← Home</NavLink>
        <h1 className="editorialHero dark">{titles[section]}</h1>
        <nav className="legalTabs" aria-label="Legal documents">
          <NavLink go={go} to="/legal/privacy" className={section === "privacy" ? "active" : ""}>Privacy</NavLink>
          <NavLink go={go} to="/legal/terms" className={section === "terms" ? "active" : ""}>Terms</NavLink>
          <NavLink go={go} to="/legal/cookies" className={section === "cookies" ? "active" : ""}>Cookies</NavLink>
        </nav>
        <section className="card">
          {section === "privacy" && <><h2>Privacy</h2><p>SmogShift processes workspace data for authenticated organization members. Demonstration data is synthetic and simulation-only. Regulatory coverage is shown only where verified evidence exists.</p></>}
          {section === "terms" && <><h2>Terms</h2><p>Validated plans require human approval before any operational use. Nothing is auto-approved. Regulatory enforcement is jurisdiction-specific.</p></>}
          {section === "cookies" && <><h2>Cookies</h2><p>This app stores only your workspace token in browser local storage. No advertising cookies are used.</p></>}
        </section>
      </main><LegalFooter go={go} /></div>
  );
}
