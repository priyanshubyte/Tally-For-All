import { useEffect, useState } from "react";
import { api, orgId } from "../lib/api";
import { Alert, Badge, Card, Page, Table, useAction, useLoad, when } from "../lib/ui";

const ROLES = ["admin", "accountant", "developer", "viewer"];

export function Team() {
  const { data, error, reload } = useLoad<any>(() => api("portal/team"));
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("accountant");
  const [link, setLink] = useState("");
  const action = useAction();
  return (
    <Page title="Team and permissions" error={error}
      hint="Accountants approve and map. Developers manage keys and webhooks. Viewers only look.">
      {action.note}
      <Card title="Invite someone">
        <form className="row" onSubmit={(e) => { e.preventDefault(); action.run(async () => {
          const { token } = await api("portal/team/invitations", "POST", { email, role });
          setLink(`${location.origin}/#/invite/${token}`);
          setEmail("");
          await reload();
        }); }}>
          <label>Email<input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label>Role<select value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
          <button className="primary" disabled={action.busy}>Create invitation</button>
        </form>
        {link && <Alert kind="warn">Send this link to them yourself (email sending is not set up). It lasts 7 days.<pre>{link}</pre></Alert>}
      </Card>
      <Card title="Members">
        <Table columns={["Email", "Role", "Joined", ""]} rows={data?.members.map((m: any) => [
          m.email,
          m.role === "owner" ? <Badge kind="info">owner</Badge> :
            <select aria-label={`Role of ${m.email}`} value={m.role} onChange={(e) =>
              action.run(() => api(`portal/team/${m.user_id}`, "PATCH", { role: e.target.value }).then(reload), "Role changed")}>
              {ROLES.map((r) => <option key={r}>{r}</option>)}</select>,
          when(m.created_at),
          m.role !== "owner" && <button className="danger" onClick={() => confirm(`Remove ${m.email}?`) &&
            action.run(() => api(`portal/team/${m.user_id}`, "DELETE").then(reload), "Removed")}>Remove</button>,
        ])} />
        {data?.invitations.length > 0 && <p className="muted">Pending: {data.invitations.map((i: any) => i.email).join(", ")}</p>}
      </Card>
    </Page>
  );
}

export function Subscription() {
  const { data, error } = useLoad<any>(() => api("portal/subscription"));
  return (
    <Page title="Subscription" error={error}>
      <Alert>Online payment is not built. UniMisk changes plans for you; raise a support request.</Alert>
      <div className="grid">
        <Card title="Transactions this month"><div className="stat">{data?.usage.transactions ?? "…"}</div></Card>
        <Card title="Companies"><div className="stat">{data?.usage.companies ?? "…"}</div></Card>
        <Card title="Team members"><div className="stat">{data?.usage.members ?? "…"}</div></Card>
        <Card title="API calls (30 days)"><div className="stat">{data?.usage.api_calls ?? "…"}</div></Card>
      </div>
      <Card title="Plans">
        <Table columns={["Plan", "Companies", "Transactions / month", "Members"]} rows={data?.plans.map((p: any) => [
          <>{p.name} {p.code === data.plan && <Badge kind="good">Current</Badge>}</>, p.max_companies, p.max_txn_per_month, p.max_members])} />
      </Card>
    </Page>
  );
}

export function Settings({ orgName, onSaved }: { orgName: string; onSaved: () => void }) {
  const sub = useLoad<any>(() => api("portal/subscription"));
  const tickets = useLoad<any[]>(() => api("portal/support"));
  const [name, setName] = useState(orgName);
  const [days, setDays] = useState(90);
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const action = useAction();
  useEffect(() => { if (sub.data) setDays(sub.data.retention_days); }, [sub.data]);
  return (
    <Page title="Settings and support">
      {action.note}
      <Card title="Organisation">
        <form className="row" onSubmit={(e) => { e.preventDefault();
          action.run(() => api("portal/settings", "PATCH", { name, retention_days: days }).then(onSaved), "Saved"); }}>
          <label>Name<input required value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label>Erase transaction details after (days)
            <input type="number" min={7} max={3650} value={days} onChange={(e) => setDays(Number(e.target.value))} /></label>
          <button className="primary" disabled={action.busy}>Save</button>
        </form>
        <p className="muted">Organisation ID: <code>{orgId.get()}</code></p>
      </Card>
      <Card title="Ask for help">
        <form className="stack" onSubmit={(e) => { e.preventDefault(); action.run(async () => {
          await api("portal/support", "POST", { subject, message });
          setSubject(""); setMessage("");
          await tickets.reload();
        }, "Sent"); }}>
          <label>Subject<input required minLength={3} value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
          <label>What happened<textarea required minLength={3} rows={4} value={message} onChange={(e) => setMessage(e.target.value)} /></label>
          <div><button disabled={action.busy}>Send</button></div>
        </form>
        <Table columns={["When", "Subject", "State", "Reply"]} rows={tickets.data?.map((t) => [when(t.created_at), t.subject, t.status, t.reply ?? ""])} />
      </Card>
    </Page>
  );
}
