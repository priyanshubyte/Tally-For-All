import { useState } from "react";
import { api } from "../lib/api";
import { Alert, Badge, Card, Page, Status, Table, TYPE_NAMES, useAction, useLoad, when } from "../lib/ui";
import { MappingEditor } from "./mapping";
import { DownloadConnector, PairingCode } from "./onboarding";

export function Dashboard() {
  const { data, error } = useLoad<any>(() => api("portal/overview"), [], 5000);
  const n = (key: string) => data?.transactions[key] ?? 0;
  const waiting = n("pending_approval") + n("needs_mapping");
  return (
    <Page title="Dashboard" error={error}>
      {data && !data.companies.active && <Alert kind="warn">No company is synchronising yet. <a href="#/onboarding">Continue setup</a></Alert>}
      {data && data.connectors.total > 0 && data.connectors.online === 0 &&
        <Alert kind="bad">Your connector is offline. Check that the computer is on and connected to the internet.</Alert>}
      <div className="grid">
        <Card title="Connector">
          <div className="stat">{data?.connectors.online ?? "…"} / {data?.connectors.total ?? "…"}</div>
          <p className="muted">online · Tally reachable on {data?.connectors.tally_up ?? 0}</p>
        </Card>
        <Card title="Posted to Tally"><div className="stat">{n("succeeded")}</div><p className="muted">all time</p></Card>
        <Card title="Waiting for you"><div className="stat">{waiting}</div>
          <p><a href="#/transactions">approvals and mappings</a></p></Card>
        <Card title="Failed"><div className="stat">{n("failed")}</div><p><a href="#/failed">review and retry</a></p></Card>
      </div>
      <Card title="Recent transactions">
        <Table columns={["When", "Type", "Reference", "Amount", "Status"]} rows={data?.recent.map((t: any) =>
          [when(t.created_at), TYPE_NAMES[t.type], t.external_id, t.amount ?? "—", <Status value={t.status} />])} />
      </Card>
    </Page>
  );
}

export function Connectors() {
  const { data, error, reload } = useLoad<any>(() => api("portal/connectors"), [], 5000);
  const action = useAction();
  return (
    <Page title="Connectors" hint="The Windows program that links Tally to this account." error={error}>
      {action.note}
      <Card>
        <Table columns={["Computer", "State", "Tally", "Version", "Last seen", ""]}
          rows={data?.connectors.map((c: any) => [
            c.machine_name,
            c.revoked_at ? <Badge kind="off">Disconnected</Badge> : c.online ? <Badge kind="good">Online</Badge> : <Badge kind="bad">Offline</Badge>,
            !c.online ? "—" : c.tally_reachable ? <Badge kind="good">Reachable</Badge> : <><Badge kind="warn">Not reachable</Badge><div className="muted">{c.tally_message}</div></>,
            <>{c.version}{c.version !== data.latest_version && <div className="muted">update available</div>}</>,
            when(c.last_seen_at),
            !c.revoked_at && <button className="danger" onClick={() => {
              if (confirm(`Disconnect ${c.machine_name}? It will stop synchronising.`))
                action.run(() => api(`portal/connectors/${c.id}/revoke`, "POST").then(reload), "Disconnected");
            }}>Disconnect</button>,
          ])} />
      </Card>
      <div className="grid">
        <Card title="Add a computer"><DownloadConnector /></Card>
        <Card title="Connection code"><PairingCode /></Card>
      </div>
    </Page>
  );
}

export function Companies() {
  const { data, error, reload } = useLoad<any[]>(() => api("portal/companies"), [], 5000);
  const action = useAction();
  const patch = (id: string, body: object) => action.run(() => api(`portal/companies/${id}`, "PATCH", body).then(reload), "Saved");
  return (
    <Page title="Tally companies" error={error} actions={<a className="button primary" href="#/onboarding">Connect a company</a>}>
      {action.note}
      {data?.length === 0 && <Alert>No companies connected yet.</Alert>}
      {data?.map((c) => (
        <Card key={c.id} title={c.name}>
          <p className="muted">{c.machine_name} · {c.online ? (c.tally_reachable ? "online" : "Tally not reachable") : "offline"} ·
            {" "}{c.ledger_count} ledgers, read {when(c.ledgers_synced_at)}</p>
          <div className="stack">
            <label className="check"><input type="checkbox" checked={c.active} onChange={(e) => patch(c.id, { active: e.target.checked })} />
              Synchronisation active</label>
            <label className="check"><input type="checkbox" checked={c.require_approval} onChange={(e) => patch(c.id, { require_approval: e.target.checked })} />
              Require approval before posting</label>
            <div className="row">{Object.entries(TYPE_NAMES).map(([key, name]) =>
              <label className="check" key={key}><input type="checkbox" checked={c.modules.includes(key)} onChange={(e) =>
                patch(c.id, { modules: e.target.checked ? [...c.modules, key] : c.modules.filter((m: string) => m !== key) })} />{name}</label>)}</div>
            <label>If a ledger already exists in Tally
              <select value={c.source_of_truth} onChange={(e) => patch(c.id, { source_of_truth: e.target.value })}>
                <option value="tally">Keep Tally's version (recommended)</option>
                <option value="platform">Let my application update it</option>
              </select></label>
            <div className="row">
              <button onClick={() => action.run(() => api(`portal/companies/${c.id}/refresh-ledgers`, "POST"), "Ledger refresh requested")}>
                Refresh ledgers</button>
              <button className="danger" onClick={() => {
                if (confirm(`Remove ${c.name} from this account? Tally itself is not changed.`))
                  action.run(() => api(`portal/companies/${c.id}`, "DELETE").then(reload), "Removed");
              }}>Remove</button>
            </div>
          </div>
        </Card>
      ))}
    </Page>
  );
}

export function useCompanyChoice() {
  const { data, error } = useLoad<any[]>(() => api("portal/companies"), []);
  const [id, setId] = useState("");
  const selected = id || data?.[0]?.id || "";
  const picker = data && data.length > 0 &&
    <select aria-label="Tally company" value={selected} onChange={(e) => setId(e.target.value)}>
      {data.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
    </select>;
  return { companies: data, id: selected, picker, error };
}

export function Mappings() {
  const choice = useCompanyChoice();
  return (
    <Page title="Data and ledger mapping" hint="Nothing is posted using a mapping you have not approved." actions={choice.picker} error={choice.error}>
      <Card>{choice.id ? <MappingEditor key={choice.id} companyId={choice.id} /> : <p>Connect a Tally company first.</p>}</Card>
    </Page>
  );
}

export function Sync() {
  const choice = useCompanyChoice();
  const today = new Date().toISOString().slice(0, 10);
  const [start, setStart] = useState(today.slice(0, 8) + "01");
  const [end, setEnd] = useState(today);
  const results = useLoad<any[]>(() => api("portal/reconciliations"), [], 5000);
  const action = useAction();
  return (
    <Page title="Synchronisation" hint="Check that what we posted is what Tally holds." actions={choice.picker} error={results.error}>
      {action.note}
      <Card title="Reconcile">
        <div className="row">
          <label>From<input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          <label>To<input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
          <button className="primary" disabled={!choice.id || action.busy} onClick={() =>
            action.run(() => api(`portal/companies/${choice.id}/reconcile`, "POST", { start, end }).then(results.reload),
              "Reconciliation requested")}>Run reconciliation</button>
        </div>
      </Card>
      <Card title="Results">
        <Table columns={["Requested", "Company", "Period", "Matched", "Missing in Tally", "Different", "Only in Tally"]}
          rows={results.data?.map((r) => [when(r.created_at), r.company, `${r.from} – ${r.to}`,
            ...(r.result?.matched !== undefined
              ? [r.result.matched, r.result.missing ? <Badge kind="bad">{r.result.missing}</Badge> : 0,
                 r.result.mismatch ? <Badge kind="warn">{r.result.mismatch}</Badge> : 0, r.result.tally_only]
              : [r.status === "failed" ? <Badge kind="bad">Failed</Badge> : <Badge kind="info">Waiting</Badge>, "", "", ""])])} />
      </Card>
    </Page>
  );
}

function TransactionList({ status }: { status?: string }) {
  const [filter, setFilter] = useState(status ?? "");
  const [open, setOpen] = useState<any>();
  const { data, error, reload } = useLoad<any[]>(() => api(`portal/transactions?limit=100${filter ? `&status=${filter}` : ""}`), [filter], 5000);
  const action = useAction();
  const act = (id: string, name: string) => action.run(() => api(`portal/transactions/${id}/${name}`, "POST").then(reload), "Done");
  return (
    <Page title={status ? "Failed transactions" : "Transaction history"} error={error}
      actions={!status && <select aria-label="Status" value={filter} onChange={(e) => setFilter(e.target.value)}>
        <option value="">All statuses</option>
        {["pending_approval", "needs_mapping", "queued", "processing", "succeeded", "failed", "cancelled"]
          .map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
      </select>}>
      {action.note}
      {open && <Card title={`${TYPE_NAMES[open.type]} ${open.external_id}`}>
        <p><Status value={open.status} /> {open.status_detail}</p>
        <pre>{open.data ? JSON.stringify(open.data, null, 2) : "Details were erased by your data retention setting."}</pre>
        <button onClick={() => setOpen(undefined)}>Close</button>
      </Card>}
      <Card>
        <Table columns={["When", "Type", "Reference", "Amount", "Status", "Actions"]}
          empty={status ? "No failed transactions." : "No transactions yet."}
          rows={data?.map((t) => [
            when(t.created_at), TYPE_NAMES[t.type], t.external_id, t.amount ?? "—",
            <><Status value={t.status} />
              {t.verified && <> <Badge kind="good">Verified</Badge></>}
              {t.reconcile_state && t.reconcile_state !== "matched" && <> <Badge kind="bad">{t.reconcile_state} in Tally</Badge></>}
              {t.status !== "succeeded" && <div className="muted">{t.status_detail}</div>}</>,
            <div className="row">
              <button onClick={() => api(`portal/transactions/${t.id}`).then(setOpen)}>View</button>
              {t.status === "pending_approval" && <button className="primary" onClick={() => act(t.id, "approve")}>Approve</button>}
              {t.status === "failed" && <button onClick={() => act(t.id, "retry")}>Retry</button>}
              {["pending_approval", "needs_mapping", "failed"].includes(t.status) &&
                <button className="danger" onClick={() => act(t.id, "cancel")}>Cancel</button>}
              {t.status === "needs_mapping" && <a href="#/mappings">Fix mapping</a>}
            </div>,
          ])} />
      </Card>
    </Page>
  );
}

export const Transactions = () => <TransactionList key="all" />;
export const Failed = () => <TransactionList key="failed" status="failed" />;
