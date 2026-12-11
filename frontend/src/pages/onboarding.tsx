import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Alert, Card, Page, Status, useAction, useLoad } from "../lib/ui";
import { MappingEditor, STANDARD_KEYS } from "./mapping";

const STEPS = ["Connect computer", "Choose company", "Match ledgers", "Test and go live"];
const INTRO = [
  ["💻", "Let's connect your computer", "One download. Open it, and we do the rest."],
  ["🏢", "Which company?", "Pick the Tally company to work with."],
  ["🔗", "Match your ledgers", "We have suggested them for you. Check and approve."],
  ["🚀", "Try it, then switch on", "Send a ₹1 test entry and see it in Tally."],
];

/** Downloads the installer under a name that carries a one-time code, so nothing has to be typed. */
export function DownloadConnector() {
  const [downloaded, setDownloaded] = useState(false);
  const action = useAction();
  const download = () => action.run(async () => {
    const { code } = await api("portal/pairing-codes", "POST");
    const link = document.createElement("a");
    link.href = "/downloads/UniMiskTallyConnector-Setup.exe";
    link.download = `UniMisk-Tally-Setup-${code}.exe`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setDownloaded(true);
  });
  return (
    <div className="stack">
      {action.note}
      <p>On the Windows computer where TallyPrime runs: download, then open the file. There is nothing to type.</p>
      <div><button className="primary big" disabled={action.busy} onClick={download}>
        {downloaded ? "Download again" : "Download connector"}</button></div>
      {downloaded && <Alert kind="warn">Open the downloaded file. This test build is not code-signed, so if Windows
        shows a blue warning, choose <b>More info</b> then <b>Run anyway</b>. The file works for one hour.</Alert>}
    </div>
  );
}

/** Fallback for a connector that is already installed. */
export function PairingCode() {
  const [code, setCode] = useState("");
  const action = useAction();
  return (
    <div className="stack">
      {action.note}
      {code && <>
        <div className="code">{code}</div>
        <p className="muted">Enter this in the connector, with the website address <code>{location.origin}</code>.
          It works once and expires in one hour.</p>
      </>}
      <div><button disabled={action.busy}
        onClick={() => action.run(async () => setCode((await api("portal/pairing-codes", "POST")).code))}>
        {code ? "New code" : "Show connection code"}</button></div>
    </div>
  );
}

function TestAndActivate({ company, activate }: { company: any; activate: (automatic: boolean) => void }) {
  const ledgers = useLoad<any[]>(() => api(`portal/companies/${company.id}/ledgers`), [company.id], 5000);
  const mappings = useLoad<any[]>(() => api(`portal/companies/${company.id}/mappings`), [company.id]);
  const [chosen, setChosen] = useState("");
  const [account, setAccount] = useState("");
  // Educational (unlicensed) Tally only accepts the 1st, 2nd and last day of a month.
  const [date, setDate] = useState(new Date().toISOString().slice(0, 8) + "01");
  const [txnId, setTxnId] = useState("");
  const [automatic, setAutomatic] = useState(false);
  const txn = useLoad<any>(() => (txnId ? api(`portal/transactions/${txnId}`) : Promise.resolve(null)), [txnId], 3000);
  const action = useAction();
  const sales = (mappings.data ?? []).filter((m) => m.kind === "sales_account" && m.approved_at);
  const debtors = (ledgers.data ?? []).filter((l) => l.parent === "Sundry Debtors");
  const party = chosen || debtors[0]?.name || "";
  const salesKey = account || sales[0]?.source_key || "";

  const prepare = () => action.run(async () => {
    await api(`portal/companies/${company.id}/mappings`, "PUT", [{ kind: "party", source_key: party, target: party }]);
    const created = await api("portal/transactions/test", "POST", {
      company_id: company.id, type: "sales_invoice",
      data: { external_id: `TEST-${Date.now()}`, date, party, lines: [{ account: salesKey, amount: "1.00" }],
        total: "1.00", narration: "Connection test - safe to delete" },
    });
    setTxnId(created.id);
  });

  return (
    <div className="stack">
      {action.note}
      <p>Send a ₹1.00 test invoice. <b>Nothing is written to Tally until you approve it.</b> You can delete the voucher
        in Tally afterwards.</p>
      {ledgers.data && !debtors.length && <Alert kind="warn">
        Create one customer ledger under <b>Sundry Debtors</b> in Tally, then{" "}
        <button onClick={() => action.run(() => api(`portal/companies/${company.id}/refresh-ledgers`, "POST"))}>
          Refresh ledgers</button></Alert>}
      <div className="row">
        <label>Customer ledger
          <select value={party} onChange={(e) => setChosen(e.target.value)}>
            {debtors.map((l) => <option key={l.name}>{l.name}</option>)}
          </select></label>
        <label>Sales mapping
          <select value={salesKey} onChange={(e) => setAccount(e.target.value)}>
            {sales.map((m) => <option key={m.source_key}>{m.source_key}</option>)}
          </select></label>
        <label>Date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
        <button disabled={action.busy || !party || !salesKey} onClick={prepare}>Prepare test</button>
      </div>
      {txn.data && <Alert kind={txn.data.status === "failed" ? "bad" : txn.data.status === "succeeded" ? "good" : "info"}>
        <Status value={txn.data.status} /> {txn.data.status_detail}
        {txn.data.status === "succeeded" && (txn.data.verified ? " — read back from Tally and matched." : " — not yet verified.")}
        {txn.data.status === "pending_approval" && <div>
          <button className="primary" onClick={() => action.run(() => api(`portal/transactions/${txnId}/approve`, "POST"))}>
            Approve and post ₹1.00 to {company.name}</button></div>}
      </Alert>}
      <hr />
      <label className="check"><input type="checkbox" checked={automatic} onChange={(e) => setAutomatic(e.target.checked)} />
        Post transactions automatically (without this, each one waits for your approval)</label>
      <div><button className={txn.data?.status === "succeeded" ? "primary" : ""} onClick={() => activate(automatic)}>
        Go live</button></div>
    </div>
  );
}

export function Onboarding() {
  const [companyId, setCompanyId] = useState("");
  const [adding, setAdding] = useState(false);
  const [matched, setMatched] = useState("");
  const connectors = useLoad<any>(() => api("portal/connectors"), [], 3000);
  const companies = useLoad<any[]>(() => api("portal/companies"), [], 4000);
  const action = useAction();

  const online = (connectors.data?.connectors ?? []).filter((c: any) => c.online);
  const company = adding ? undefined
    : companies.data?.find((c) => c.id === companyId) ?? companies.data?.find((c) => !c.active) ?? companies.data?.[0];
  const tallyFound = online.some((c: any) => c.tally_reachable);
  const step = !company ? (tallyFound ? 1 : 0) : matched === company.id || company.active ? 3 : 2;

  // Returning to an unfinished set-up: approved mappings mean ledger matching is already done.
  const checkMatched = () => {
    if (!company) return;
    api(`portal/companies/${company.id}/mappings`).then((rows: any[]) => {
      if (rows.some((m) => m.kind === "sales_account" && m.approved_at)) setMatched(company.id);
    }).catch(() => undefined);
  };
  useEffect(checkMatched, [company?.id]);

  const connect = (connectorId: string, name: string) => action.run(async () => {
    const made = await api("portal/companies", "POST", { connector_id: connectorId, name });
    setCompanyId(made.id);
    setAdding(false);
    await companies.reload();
  });

  if (!connectors.data || !companies.data) return <Page title="Set up your Tally connection">Loading…</Page>;

  return (
    <Page title="Set up your Tally connection" hint="About 5 minutes. This page moves on by itself.">
      <ol className="steps">{STEPS.map((s, i) =>
        <li key={s} className={i === step ? "now" : i < step ? "done" : ""}><b>{i < step ? "✓" : i + 1}</b>{s}</li>)}</ol>
      {action.note}
      <Card>
        <div className="step-head">
          <span className="icon">{INTRO[step][0]}</span>
          <div><h2>{INTRO[step][1]}</h2><p className="muted">{INTRO[step][2]}</p></div>
        </div>
        {step === 0 && <div className="stack">
          <DownloadConnector />
          {online.length
            ? online.map((c: any) => <Alert key={c.id} kind="warn">
                <b>{c.machine_name}</b> is connected. {c.tally_message ?? "Open TallyPrime on that computer."}</Alert>)
            : <Alert>Waiting for your computer…</Alert>}
        </div>}
        {step === 1 && <div className="stack">
          <Alert kind="good">Your computer is connected and Tally is found.</Alert>
          <p>Which company do you want to connect? Open it in Tally if it is not listed.</p>
          {online.flatMap((c: any) => c.open_companies.map((o: any) => {
            const existing = companies.data!.find((x) => x.connector_id === c.id && x.name === o.name);
            return <div className="row" key={c.id + o.name}>
              <b>{o.name}</b><span className="muted">on {c.machine_name}</span>
              {existing
                ? <button onClick={() => { setCompanyId(existing.id); setAdding(false); }}>Open</button>
                : <button className="primary" disabled={action.busy} onClick={() => connect(c.id, o.name)}>Connect</button>}
            </div>;
          }))}
        </div>}
        {step === 2 && company && <div className="stack">
          <p>Check the suggested ledgers for <b>{company.name}</b>, then approve. Leave any you do not use empty.</p>
          <MappingEditor companyId={company.id} presets={STANDARD_KEYS} onSaved={checkMatched} />
          <div><button onClick={() => setMatched(company.id)}>Continue without a sales ledger</button></div>
        </div>}
        {step === 3 && company && (company.active
          ? <div className="stack">
              <Alert kind="good">{company.name} is live. <a href="#/dashboard">Go to the dashboard</a></Alert>
              <p className="muted">Connecting your own software? Create a key under <a href="#/api-keys">API credentials</a>.</p>
              <div><button onClick={() => setAdding(true)}>Connect another company</button></div>
            </div>
          : <div className="stack">
              <TestAndActivate company={company} activate={(automatic) => action.run(async () => {
                await api(`portal/companies/${company.id}`, "PATCH", { active: true, require_approval: !automatic });
                await companies.reload();
              })} />
              <div><button onClick={() => setMatched("")}>Back to ledgers</button></div>
            </div>)}
      </Card>
    </Page>
  );
}
