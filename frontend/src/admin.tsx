import { FormEvent, StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, session, signIn, signOut } from "./lib/api";
import { Alert, Badge, Card, Page, Table, useAction, useLoad, when } from "./lib/ui";
import "./styles.css";

function Overview() {
  const { data, error } = useLoad<any>(() => api("admin/overview"), [], 10000);
  const usage = useLoad<any[]>(() => api("admin/usage"));
  return (
    <Page title="System health" error={error}>
      {data?.alerts.map((a: any, i: number) => <Alert key={i} kind={a.level === "error" ? "bad" : "warn"}>{a.text}</Alert>)}
      <div className="grid">
        {data && Object.entries(data.totals).map(([k, v]) =>
          <Card key={k} title={k.replace(/_/g, " ")}><div className="stat">{String(v)}</div></Card>)}
      </div>
      <Card title="API calls per day">
        <Table columns={["Day", "Calls"]} rows={usage.data?.map((u) => [u.day, u.calls])} />
      </Card>
    </Page>
  );
}

function Organisations() {
  const { data, error, reload } = useLoad<any[]>(() => api("admin/organisations"));
  const plans = useLoad<any[]>(() => api("admin/plans"));
  const action = useAction();
  const change = (id: string, body: object) => action.run(() => api(`admin/organisations/${id}`, "PATCH", body).then(reload), "Saved");
  return (
    <Page title="Customers and organisations" error={error}>
      {action.note}
      <Card>
        <Table columns={["Organisation", "Owner", "Plan", "Companies", "Transactions", "API (30d)", "State"]}
          rows={data?.map((o) => [o.name, o.owner,
            <select aria-label={`Plan of ${o.name}`} value={o.plan_code} onChange={(e) => change(o.id, { plan_code: e.target.value })}>
              {plans.data?.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</select>,
            o.companies, o.transactions, o.api_calls_30d,
            <button className={o.status === "active" ? "" : "danger"} onClick={() =>
              confirm(`${o.status === "active" ? "Suspend" : "Reactivate"} ${o.name}?`) &&
              change(o.id, { status: o.status === "active" ? "suspended" : "active" })}>
              {o.status === "active" ? "Active" : "Suspended"}</button>])} />
      </Card>
      <Card title="Plan limits">
        <Table columns={["Plan", "Companies", "Transactions / month", "Members"]}
          rows={plans.data?.map((p) => [p.name, p.max_companies, p.max_txn_per_month, p.max_members])} />
      </Card>
    </Page>
  );
}

function Connectors() {
  const { data, error } = useLoad<any>(() => api("admin/connectors"), [], 10000);
  return (
    <Page title="Connectors" hint={data && `Latest version ${data.latest_version}`} error={error}>
      <Card>
        <Table columns={["Organisation", "Computer", "State", "Tally", "Version", "Last seen"]}
          rows={data?.connectors.map((c: any) => [c.organisation, c.machine_name,
            c.revoked_at ? <Badge kind="off">Revoked</Badge> : c.online ? <Badge kind="good">Online</Badge> : <Badge kind="bad">Inactive</Badge>,
            c.online && c.tally_reachable ? "Reachable" : "—", c.version, when(c.last_seen_at)])} />
      </Card>
    </Page>
  );
}

function Failures() {
  const { data, error } = useLoad<any[]>(() => api("admin/failures"), [], 10000);
  return (
    <Page title="Failed transactions" hint="Customer financial data is not shown here." error={error}>
      <Card><Table columns={["When", "Organisation", "Type", "Error", "Attempts"]}
        rows={data?.map((f) => [when(f.updated_at), f.organisation, f.type, f.error_code, f.attempts])} /></Card>
    </Page>
  );
}

function Support() {
  const { data, error, reload } = useLoad<any[]>(() => api("admin/support"));
  const [reply, setReply] = useState<Record<string, string>>({});
  const action = useAction();
  return (
    <Page title="Customer support" error={error}>
      {action.note}
      {data?.length === 0 && <Alert>No support requests.</Alert>}
      {data?.map((t) => <Card key={t.id} title={`${t.organisation}: ${t.subject}`}>
        <p>{t.message}</p><p className="muted">{when(t.created_at)} · {t.status}</p>
        {t.reply && <Alert kind="good">{t.reply}</Alert>}
        <div className="row">
          <textarea aria-label="Reply" rows={2} value={reply[t.id] ?? ""} onChange={(e) => setReply({ ...reply, [t.id]: e.target.value })} />
          <button disabled={!reply[t.id]} onClick={() => action.run(() =>
            api(`admin/support/${t.id}`, "POST", { reply: reply[t.id] }).then(reload), "Reply saved")}>Reply</button>
        </div>
      </Card>)}
    </Page>
  );
}

function Audit() {
  const { data, error } = useLoad<any[]>(() => api("admin/audit"));
  return (
    <Page title="Audit log" hint="Append-only. Your own admin access is recorded here too." error={error}>
      <Card><Table columns={["When", "Organisation", "Actor", "Action", "Target"]}
        rows={data?.map((a) => [when(a.at), a.organisation ?? "—", a.actor_type, a.action, a.target])} /></Card>
    </Page>
  );
}

const PAGES = { Health: Overview, Customers: Organisations, Connectors, Failures, Support, Audit };

function Admin() {
  const [page, setPage] = useState<keyof typeof PAGES>("Health");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const action = useAction();
  const me = useLoad<any>(() => (session.get() ? api("portal/me") : Promise.resolve(null)));

  if (!session.get()) return (
    <div className="center"><Card title="UniMisk administration">
      <form className="stack" onSubmit={(e: FormEvent) => { e.preventDefault();
        action.run(async () => { await signIn(email, password); location.reload(); }); }}>
        <label>Email<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>Password<input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {action.note}<button className="primary">Sign in</button>
      </form>
    </Card></div>
  );
  if (me.data && !me.data.platform_admin) return (
    <div className="center"><Alert kind="bad">This account has no administrator access.</Alert><button onClick={signOut}>Sign out</button></div>
  );
  if (!me.data) return <p className="center muted">{me.error || "Loading…"}</p>;

  const Current = PAGES[page];
  return (
    <div className="shell">
      <nav aria-label="Admin">
        <strong style={{ padding: "0 10px" }}>UniMisk Admin</strong>
        {(Object.keys(PAGES) as (keyof typeof PAGES)[]).map((name) =>
          <a key={name} href="#" className={name === page ? "active" : ""}
            onClick={(e) => { e.preventDefault(); setPage(name); }}>{name}</a>)}
        <a href="/">Customer site</a>
        <button onClick={signOut}>Sign out</button>
      </nav>
      <main><Current /></main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><Admin /></StrictMode>);
