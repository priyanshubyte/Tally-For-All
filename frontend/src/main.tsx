import { FormEvent, ReactNode, StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, orgId, session, signIn, signOut, signUp } from "./lib/api";
import { Alert, Card, useAction, useLoad } from "./lib/ui";
import { Settings, Subscription, Team } from "./pages/account";
import { ApiKeys, Docs, Marketplace, Webhooks } from "./pages/develop";
import { Onboarding } from "./pages/onboarding";
import { Upload } from "./pages/upload";
import { Companies, Connectors, Dashboard, Failed, Mappings, Sync, Transactions } from "./pages/operate";
import "./styles.css";

function useRoute() {
  const read = () => location.hash.replace(/^#\/?/, "");
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const change = () => { setRoute(read()); window.scrollTo(0, 0); };
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return route;
}

const Brand = () => <span className="brand"><i>⇄</i>Tally Connect</span>;

const Landing = () => (
  <>
    <div className="hero">
      <div className="wrap">
        <div className="topbar">
          <Brand />
          <div className="row"><a className="button" href="#/login">Sign in</a></div>
        </div>
        <div className="hero-body">
          <div>
            <h1>Send your invoices and receipts straight into TallyPrime</h1>
            <p>Download one small program, open it, and choose your company. No typing it all again, and no
              connector to build.</p>
            <div className="row">
              <a className="button primary big" href="#/register">Create account</a>
            </div>
          </div>
          <div className="flow" aria-label="Your software connects to TallyPrime through Tally Connect">
            <div><span>💻</span>Your software<br />or Excel</div><em>→</em>
            <div><span>🔌</span>Tally Connect</div><em>→</em>
            <div><span>📒</span>TallyPrime</div>
          </div>
        </div>
      </div>
    </div>
    <div className="section">
      <h2>Ready in three easy steps</h2>
      <div className="grid">
        <Card><span className="num">1</span><h3>Download</h3><p>Open the file on the computer that runs Tally. There is nothing to type.</p></Card>
        <Card><span className="num">2</span><h3>Choose your company</h3><p>We find Tally for you. Pick the company and check the suggested ledgers.</p></Card>
        <Card><span className="num">3</span><h3>Test and go live</h3><p>Send a ₹1 test entry, see it in Tally, then switch on.</p></Card>
      </div>
    </div>
    <div className="section">
      <h2>You stay in control</h2>
      <div className="grid">
        <Card title="🔒 Private"><p>The connector only calls out. Nothing on your computer is opened to the internet.</p></Card>
        <Card title="✅ Your approval"><p>Nothing is posted using a ledger you have not approved.</p></Card>
        <Card title="🔍 Checked"><p>Entries are read back from Tally and can be matched again later.</p></Card>
      </div>
    </div>
    <p className="muted foot">UniMisk Tally Connect is an independent product, not affiliated with Tally Solutions.</p>
  </>
);

function Auth({ register }: { register: boolean }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const action = useAction();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    action.run(async () => {
      const body = await (register ? signUp : signIn)(email, password);
      if (!body.access_token) throw new Error("Check your email to confirm your account, then sign in.");
      if (!location.hash.startsWith("#/invite/")) location.hash = "#/dashboard";
      location.reload();
    });
  };
  return (
    <div className="center">
      <a href="#/"><Brand /></a>
      <Card title={register ? "Create your account" : "Sign in"}>
        <form className="stack" onSubmit={submit}>
          <label>Email<input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label>Password<input type="password" required minLength={register ? 10 : 1}
            autoComplete={register ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} /></label>
          {action.note}
          <button className="primary big" disabled={action.busy}>{register ? "Register" : "Sign in"}</button>
        </form>
        <p><a href={register ? "#/login" : "#/register"}>{register ? "I already have an account" : "Create an account"}</a></p>
      </Card>
    </div>
  );
}

function CreateOrganisation({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState("");
  const action = useAction();
  return (
    <div className="center">
      <Card title="Name your organisation">
        <form className="stack" onSubmit={(e) => { e.preventDefault(); action.run(async () => {
          const org = await api("portal/organisations", "POST", { name });
          orgId.set(org.id);
          location.hash = "#/onboarding";
          onDone();
        }); }}>
          <label>Business name<input required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></label>
          {action.note}
          <button className="primary" disabled={action.busy}>Continue</button>
        </form>
      </Card>
    </div>
  );
}

const MENU: [string, [string, string, () => ReactNode][]][] = [
  ["Operate", [["dashboard", "Dashboard", Dashboard], ["onboarding", "Setup", Onboarding], ["upload", "Upload Excel", Upload],
    ["companies", "Tally companies", Companies], ["connectors", "Connectors", Connectors], ["mappings", "Mapping", Mappings],
    ["sync", "Synchronisation", Sync], ["transactions", "Transactions", Transactions], ["failed", "Failed and retries", Failed]]],
  ["Integrate", [["marketplace", "Integrations", Marketplace], ["api-keys", "API credentials", ApiKeys],
    ["webhooks", "Webhooks", Webhooks], ["docs", "Developer docs", Docs]]],
  ["Account", [["team", "Team", Team], ["subscription", "Subscription", Subscription], ["settings", "Settings and support", () => null]]],
];

// Shorter names for the top bar; page headings keep their full names.
const SHORT: Record<string, string> = { companies: "Companies", sync: "Reconcile", failed: "Failed" };

function Shell({ route }: { route: string }) {
  const me = useLoad<any>(() => api("portal/me"));
  const action = useAction();
  if (me.error) return <div className="center"><Alert kind="bad">{me.error}</Alert><button onClick={signOut}>Sign out</button></div>;
  if (!me.data) return <p className="center muted">Loading…</p>;

  if (route.startsWith("invite/")) return (
    <div className="center"><Card title="Join organisation">
      <p>Accept the invitation sent to {me.data.user.email}?</p>{action.note}
      <button className="primary" onClick={() => action.run(async () => {
        orgId.set((await api("portal/invitations/accept", "POST", { token: route.slice(7) })).org_id);
        location.hash = "#/dashboard";
        await me.reload();
      })}>Accept</button>
    </Card></div>
  );

  const orgs: any[] = me.data.organisations;
  if (!orgs.length) return <CreateOrganisation onDone={me.reload} />;
  const org = orgs.find((o) => o.id === orgId.get()) ?? orgs[0];
  orgId.set(org.id);

  const pages = MENU.flatMap(([, items]) => items);
  const [, , Current] = pages.find(([path]) => path === route) ?? pages[0];
  return (
    <div className="shell">
      <nav aria-label="Main">
        <Brand />
        {MENU.map(([group, items]) => {
          const links = items.map(([path, label]) =>
            <a key={path} href={`#/${path}`} className={route === path ? "active" : ""}>{SHORT[path] ?? label}</a>);
          if (group === "Operate") return links;
          // Developer and account pages sit in drop-down menus; the key closes a menu after a choice.
          return (
            <details key={group + route} className={items.some(([path]) => path === route) ? "current" : ""}>
              <summary>{group === "Integrate" ? "Developers" : group} ▾</summary>
              <div className="menu">
                {links}
                {group === "Account" && <>
                  <span className="who">{org.name}<br />{me.data.user.email}</span>
                  {orgs.length > 1 &&
                    <select aria-label="Organisation" value={org.id} onChange={(e) => { orgId.set(e.target.value); location.reload(); }}>
                      {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>}
                  {me.data.platform_admin && <a href="/admin/">Admin portal</a>}
                  <button onClick={signOut}>Sign out</button>
                </>}
              </div>
            </details>
          );
        })}
      </nav>
      <main>
        {org.status !== "active" && <Alert kind="bad">This organisation is suspended. Contact support.</Alert>}
        {route === "settings" ? <Settings key={org.id} orgName={org.name} onSaved={me.reload} /> : <Current />}
      </main>
    </div>
  );
}

function App() {
  const route = useRoute();
  if (!session.get()) {
    if (route === "login" || route.startsWith("invite/")) return <Auth register={false} />;
    if (route === "register") return <Auth register />;
    return <Landing />;
  }
  return <Shell route={route} />;
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
