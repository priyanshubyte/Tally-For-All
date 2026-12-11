import { FormEvent, useState } from "react";
import { api } from "../lib/api";
import { Alert, Badge, Card, Page, Status, Table, TYPE_NAMES, useAction, useLoad, when } from "../lib/ui";
import { MappingEditor, Preset } from "./mapping";
import { useCompanyChoice } from "./operate";

const SCOPES = ["transactions:write", "transactions:read", "ledgers:read", "reconcile"];

/** Configuration templates only: the engine has no application-specific code. */
const JEWELLERY: Preset[] = [
  ...["gold_sales", "silver_sales", "diamond_sales", "making_charges"].map((k) => ({ kind: "sales_account", source_key: k })),
  ...["CGST1.5", "SGST1.5", "IGST3", "CGST2.5", "SGST2.5"].map((k) => ({ kind: "tax", source_key: k })),
  ...["cash", "bank", "upi"].map((k) => ({ kind: "bank_cash", source_key: k })),
];

const COLUMNS: Record<string, string[]> = {
  ledger: ["external_id", "name", "group", "gstin", "state", "address", "email", "phone"],
  sales_invoice: ["external_id", "date", "voucher_number", "party", "sales_account", "taxable_amount", "tax1", "tax1_amount", "tax2", "tax2_amount", "total", "narration"],
  receipt: ["external_id", "date", "voucher_number", "party", "account", "amount", "reference", "narration"],
  payment: ["external_id", "date", "voucher_number", "party", "account", "amount", "reference", "narration"],
};

function FileImport() {
  const choice = useCompanyChoice();
  const [type, setType] = useState("sales_invoice");
  const [file, setFile] = useState<File>();
  const [fieldMap, setFieldMap] = useState<Record<string, string>>({});
  const [result, setResult] = useState<any>();
  const action = useAction();
  const template = "data:text/csv;charset=utf-8," + encodeURIComponent(COLUMNS[type].join(",") + "\n");

  const send = (e: FormEvent) => {
    e.preventDefault();
    const form = new FormData();
    form.set("company_id", choice.id);
    form.set("type", type);
    form.set("field_map", JSON.stringify(Object.fromEntries(Object.entries(fieldMap).filter(([, v]) => v))));
    form.set("file", file!);
    action.run(async () => setResult(await api("portal/import", "POST", form)));
  };

  return (
    <Card title="Import a CSV or Excel file">
      <form className="stack" onSubmit={send}>
        <div className="row">
          <label>Company{choice.picker || <select disabled><option>None connected</option></select>}</label>
          <label>What is in the file
            <select value={type} onChange={(e) => { setType(e.target.value); setFieldMap({}); }}>
              {Object.entries(TYPE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></label>
          <label>File (.csv or .xlsx, up to 500 rows)
            <input type="file" accept=".csv,.xlsx" required onChange={(e) => setFile(e.target.files?.[0])} /></label>
          <button className="primary" disabled={!choice.id || !file || action.busy}>Import</button>
        </div>
        <a href={template} download={`${type}-template.csv`}>Download the {TYPE_NAMES[type].toLowerCase()} template</a>
        <details>
          <summary>My columns have different names</summary>
          <div className="row">{COLUMNS[type].map((c) =>
            <label key={c}>{c}<input placeholder={c} value={fieldMap[c] ?? ""} onChange={(e) => setFieldMap({ ...fieldMap, [c]: e.target.value })} /></label>)}</div>
        </details>
      </form>
      {action.note}
      {result && <>
        <Alert kind={result.accepted === result.total ? "good" : "warn"}>{result.accepted} of {result.total} rows accepted.</Alert>
        <Table columns={["Row", "Result"]} rows={result.results.map((r: any) => [r.row,
          r.ok ? <><Status value={r.status} />{r.duplicate && " (already imported)"}</> : <Badge kind="bad">{r.error}</Badge>])} />
      </>}
    </Card>
  );
}

export function Marketplace() {
  const choice = useCompanyChoice();
  const [template, setTemplate] = useState(false);
  return (
    <Page title="Integrations">
      <div className="grid">
        <Card title="REST API"><Badge kind="good">Available</Badge><p>Connect any custom application.</p><a href="#/api-keys">Create a key</a></Card>
        <Card title="Spreadsheets"><Badge kind="good">Available</Badge><p>Upload CSV or Excel files below.</p></Card>
        <Card title="Webhooks"><Badge kind="good">Available</Badge><p>Let another system push data to us.</p><a href="#/webhooks">Configure</a></Card>
        <Card title="Jewellery accounting template"><Badge kind="info">Template</Badge>
          <p>Starter mapping names for gold, silver, diamond and making charges. Review every ledger and tax rate with your accountant.</p>
          <button onClick={() => setTemplate(!template)}>{template ? "Hide" : "Use template"}</button></Card>
        <Card title="PesoWise"><Badge kind="off">Planned</Badge><p>Not built yet.</p></Card>
      </div>
      {template && <Card title="Jewellery template mappings">
        {choice.picker}
        {choice.id ? <MappingEditor key={choice.id} companyId={choice.id} presets={JEWELLERY} /> : <p>Connect a Tally company first.</p>}
      </Card>}
      <FileImport />
    </Page>
  );
}

export function ApiKeys() {
  const { data, error, reload } = useLoad<any[]>(() => api("portal/api-keys"));
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState(SCOPES);
  const [key, setKey] = useState("");
  const action = useAction();
  const issue = (call: () => Promise<any>) => action.run(async () => { setKey((await call()).key); await reload(); });
  return (
    <Page title="API credentials" hint="Keys are shown once. Treat them like passwords." error={error}>
      {action.note}
      {key && <Alert kind="warn">Copy this key now; it cannot be shown again.<pre>{key}</pre></Alert>}
      <Card title="New key">
        <form className="stack" onSubmit={(e) => { e.preventDefault(); issue(() => api("portal/api-keys", "POST", { name, scopes })); }}>
          <label>Name<input required value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Billing app" /></label>
          <div className="row">{SCOPES.map((s) => <label className="check" key={s}><input type="checkbox" checked={scopes.includes(s)}
            onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} /><code>{s}</code></label>)}</div>
          <div><button className="primary" disabled={action.busy || !scopes.length}>Create key</button></div>
        </form>
      </Card>
      <Card title="Keys">
        <Table columns={["Name", "Starts with", "Scopes", "Last used", "State", ""]} rows={data?.map((k) => {
          const dead = k.revoked_at || (k.expires_at && new Date(k.expires_at) < new Date());
          return [k.name, <code>{k.prefix}…</code>, k.scopes.join(", "), when(k.last_used_at),
            dead ? <Badge kind="off">Inactive</Badge> : k.expires_at ? <Badge kind="warn">Expires {when(k.expires_at)}</Badge> : <Badge kind="good">Active</Badge>,
            !dead && <div className="row">
              <button onClick={() => issue(() => api(`portal/api-keys/${k.id}/rotate`, "POST"))}>Rotate</button>
              <button className="danger" onClick={() => confirm("Revoke this key now?") &&
                action.run(() => api(`portal/api-keys/${k.id}/revoke`, "POST").then(reload), "Revoked")}>Revoke</button>
            </div>];
        })} />
      </Card>
    </Page>
  );
}

export function Webhooks() {
  const hooks = useLoad<any>(() => api("portal/webhooks"), [], 8000);
  const sources = useLoad<any[]>(() => api("portal/inbound-sources"));
  const choice = useCompanyChoice();
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [type, setType] = useState("sales_invoice");
  const [secret, setSecret] = useState("");
  const action = useAction();
  return (
    <Page title="Webhooks" error={hooks.error || sources.error}>
      {action.note}
      {secret && <Alert kind="warn">Copy this signing secret now; it cannot be shown again.<pre>{secret}</pre></Alert>}
      <Card title="Notify my application">
        <form className="row" onSubmit={(e) => { e.preventDefault(); action.run(async () => {
          setSecret((await api("portal/webhooks", "POST", { url, events: ["transaction.succeeded", "transaction.failed"] })).secret);
          setUrl("");
          await hooks.reload();
        }); }}>
          <label>HTTPS address<input required type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com/tally-events" /></label>
          <button className="primary" disabled={action.busy}>Add</button>
        </form>
        <Table columns={["Address", "Events", ""]} rows={hooks.data?.webhooks.map((w: any) => [w.url, w.events.join(", "),
          <button className="danger" onClick={() => action.run(() => api(`portal/webhooks/${w.id}`, "DELETE").then(hooks.reload))}>Delete</button>])} />
        <h2>Recent deliveries</h2>
        <Table columns={["When", "Event", "State", "Attempts", "Error"]} rows={hooks.data?.deliveries.map((d: any) =>
          [when(d.created_at), d.event, d.status, d.attempts, d.last_error ?? ""])} />
      </Card>
      <Card title="Receive data from another system">
        <form className="row" onSubmit={(e) => { e.preventDefault(); action.run(async () => {
          setSecret((await api("portal/inbound-sources", "POST", { company_id: choice.id, name, type })).secret);
          setName("");
          await sources.reload();
        }); }}>
          <label>Name<input required value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label>Company{choice.picker || <select disabled><option>None connected</option></select>}</label>
          <label>Sends<select value={type} onChange={(e) => setType(e.target.value)}>
            {Object.entries(TYPE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <button className="primary" disabled={!choice.id || action.busy}>Create address</button>
        </form>
        <Table columns={["Name", "Type", "Post to", ""]} rows={sources.data?.map((s) => [s.name, TYPE_NAMES[s.type],
          <code>{location.origin}/api/inbound/{s.id}</code>,
          <button className="danger" onClick={() => action.run(() => api(`portal/inbound-sources/${s.id}`, "DELETE").then(sources.reload))}>Delete</button>])} />
      </Card>
    </Page>
  );
}

export function Docs() {
  const origin = location.origin;
  return (
    <Page title="Developer documentation" actions={<a className="button primary" href="/api/docs" target="_blank" rel="noreferrer">Interactive API reference</a>}>
      <Card title="1. Find your company">
        <pre>{`curl -H "Authorization: Bearer $KEY" ${origin}/api/v1/companies`}</pre>
      </Card>
      <Card title="2. Send a sales invoice">
        <p>Sending the same <code>external_id</code> again returns the first record, so retries are safe.</p>
        <pre>{`curl -X POST ${origin}/api/v1/companies/$COMPANY/sales-invoices \\
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \\
  -d '{"external_id":"INV-1001","date":"2026-04-01","voucher_number":"INV-1001",
       "party":"Acme Traders","lines":[{"account":"sales","amount":"1000.00"}],
       "taxes":[{"tax":"CGST","amount":"90.00"},{"tax":"SGST","amount":"90.00"}],
       "total":"1180.00"}'`}</pre>
      </Card>
      <Card title="3. Record a receipt against it">
        <pre>{`curl -X POST ${origin}/api/v1/companies/$COMPANY/receipts \\
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \\
  -d '{"external_id":"RCPT-1","date":"2026-04-02","party":"Acme Traders","account":"bank",
       "amount":"1180.00","allocations":[{"type":"against","reference":"INV-1001","amount":"1180.00"}]}'`}</pre>
      </Card>
      <Card title="4. Check the result">
        <pre>{`curl -H "Authorization: Bearer $KEY" "${origin}/api/v1/transactions?external_id=INV-1001"`}</pre>
      </Card>
      <Card title="Webhook signatures">
        <p>Header <code>X-UniMisk-Signature</code> is the hex HMAC-SHA256 of <code>timestamp + "." + body</code> using your secret,
          with the timestamp from <code>X-UniMisk-Timestamp</code>. Inbound requests are signed the same way and sent in
          <code> X-Timestamp</code> and <code>X-Signature</code>.</p>
      </Card>
    </Page>
  );
}
