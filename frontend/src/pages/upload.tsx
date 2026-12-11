import { useState } from "react";
import { api } from "../lib/api";
import { Alert, Badge, Card, Page, Status, Table, useAction } from "../lib/ui";
import { useCompanyChoice } from "./operate";

interface Field { key: string; label: string; need?: boolean; guess: string[]; fixed?: [string, string][] }

const date: Field = { key: "date", label: "Date", need: true, guess: ["date", "invoice date", "bill date", "voucher date"] };
const party = (label: string): Field => ({ key: "party", label, need: true,
  guess: ["party", "party name", "customer", "customer name", "supplier", "vendor", "name"] });
const number: Field = { key: "voucher_number", label: "Bill / receipt number",
  guess: ["voucher_number", "invoice no", "invoice number", "bill no", "bill number", "receipt no", "voucher no", "external_id", "no"] };
const money: Field[] = [
  { key: "amount", label: "Amount", need: true, guess: ["amount", "paid", "received", "total"] },
  { key: "account", label: "Cash or bank?", need: true, guess: ["account", "mode", "payment mode"],
    fixed: [["=cash", "Cash for every row"], ["=bank", "Bank for every row"]] },
  { key: "reference", label: "Against bill number", guess: ["reference", "against", "invoice ref"] },
];

const KINDS: Record<string, { title: string; icon: string; fields: Field[] }> = {
  sales_invoice: { title: "Sales bills", icon: "🧾", fields: [date, party("Customer"), number,
    { key: "total", label: "Bill total", need: true, guess: ["total", "grand total", "invoice value", "net amount", "amount"] },
    { key: "taxable_amount", label: "Amount before tax", guess: ["taxable_amount", "taxable value", "taxable amount", "basic amount"] },
    { key: "tax1_amount", label: "CGST amount", guess: ["cgst", "cgst amount"] },
    { key: "tax2_amount", label: "SGST amount", guess: ["sgst", "sgst amount"] },
    { key: "tax3_amount", label: "IGST amount", guess: ["igst", "igst amount"] },
    { key: "sales_account", label: "Sales type", need: true, guess: ["sales_account", "sales type"],
      fixed: [["=sales", "Normal sales for every row"]] },
    { key: "narration", label: "Note", guess: ["narration", "note", "remarks"] }] },
  receipt: { title: "Money received", icon: "💰", fields: [date, party("Received from"), number, ...money] },
  payment: { title: "Money paid", icon: "💸", fields: [date, party("Paid to"), number, ...money] },
  ledger: { title: "Customers and suppliers", icon: "👥", fields: [
    { key: "name", label: "Name", need: true, guess: ["name", "party name", "customer", "supplier"] },
    { key: "group", label: "Customer or supplier?", need: true, guess: ["group"],
      fixed: [["=Sundry Debtors", "All are customers"], ["=Sundry Creditors", "All are suppliers"]] },
    { key: "gstin", label: "GSTIN", guess: ["gstin", "gst no", "gst number"] },
    { key: "phone", label: "Phone", guess: ["phone", "mobile"] },
    { key: "email", label: "Email", guess: ["email"] }] },
};

const clean = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

/** Choices are remembered per kind and per set of column headings. */
function startingMap(kind: string, columns: string[]): Record<string, string> {
  const saved = localStorage.getItem(`utx.columns.${kind}.${columns.join("|")}`);
  if (saved) return JSON.parse(saved);
  return Object.fromEntries(KINDS[kind].fields.map((f) => {
    const found = f.guess.map((g) => columns.find((c) => clean(c) === clean(g))).find(Boolean);
    return [f.key, found ?? f.fixed?.[0][0] ?? ""];
  }));
}

export function Upload() {
  const choice = useCompanyChoice();
  const [kind, setKind] = useState("sales_invoice");
  const [file, setFile] = useState<File>();
  const [columns, setColumns] = useState<string[]>([]);
  const [map, setMap] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<any>();
  const [sent, setSent] = useState<any>();
  const [approved, setApproved] = useState(0);
  const action = useAction();
  const fields = KINDS[kind].fields;

  const reset = () => { setFile(undefined); setColumns([]); setPreview(undefined); setSent(undefined); setApproved(0); };
  const form = (picked: File, extra: Record<string, string>) => {
    const body = new FormData();
    body.set("file", picked);
    Object.entries(extra).forEach(([k, v]) => body.set(k, v));
    return body;
  };

  const open = (picked?: File) => {
    reset();
    if (!picked) return;
    setFile(picked);
    action.run(async () => {
      const found = await api("portal/import/columns", "POST", form(picked, {}));
      setColumns(found.columns);
      setMap(startingMap(kind, found.columns));
    });
  };

  const send = (dryRun: boolean) => action.run(async () => {
    const used: Record<string, string> = Object.fromEntries(Object.entries(map).filter(([, v]) => v));
    // The tax heading is fixed; a row only gets that tax when its amount is filled in.
    if (kind === "sales_invoice") Object.assign(used, { tax1: "=CGST", tax2: "=SGST", tax3: "=IGST" });
    localStorage.setItem(`utx.columns.${kind}.${columns.join("|")}`, JSON.stringify(map));
    const result = await api("portal/import", "POST", form(file!, {
      company_id: choice.id, type: kind, field_map: JSON.stringify(used), dry_run: String(dryRun) }));
    if (dryRun) setPreview(result); else { setSent(result); setPreview(undefined); }
  });

  const waiting = (sent?.results ?? []).filter((r: any) => r.status === "pending_approval");
  const unmatched = (sent?.results ?? []).filter((r: any) => r.status === "needs_mapping").length;
  const approveAll = () => action.run(async () => {
    for (const [i, row] of waiting.entries()) {
      await api(`portal/transactions/${row.id}/approve`, "POST");
      setApproved(i + 1);
    }
  });
  const missing = fields.filter((f) => f.need && !map[f.key] && !(f.key === "total" && map.taxable_amount));

  return (
    <Page title="Upload Excel" hint="Use your own file. Nothing has to be renamed." actions={choice.picker} error={choice.error}>
      {!choice.id && <Alert kind="warn">Connect a Tally company first under <a href="#/onboarding">Setup</a>.</Alert>}
      {action.note}

      <Card title="1. What is in your file?">
        <div className="tiles">{Object.entries(KINDS).map(([key, k]) =>
          <button key={key} type="button" className={key === kind ? "tile on" : "tile"}
            onClick={() => { setKind(key); reset(); }}><span>{k.icon}</span>{k.title}</button>)}</div>
        <label>Choose your Excel (.xlsx) or CSV file, up to 500 rows
          <input key={kind} type="file" accept=".csv,.xlsx" disabled={!choice.id} onChange={(e) => open(e.target.files?.[0])} /></label>
      </Card>

      {columns.length > 0 && !sent && <Card title="2. Which column is which?">
        <p className="muted">We have guessed what we could. Check each one.</p>
        <div className="matches">{fields.map((f) =>
          <label key={f.key}>{f.label}{f.need ? " *" : ""}
            <select aria-label={f.label} value={map[f.key] ?? ""}
              onChange={(e) => { setMap({ ...map, [f.key]: e.target.value }); setPreview(undefined); }}>
              <option value="">Not in my file</option>
              {f.fixed?.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
              {columns.map((c) => <option key={c} value={c}>Column: {c}</option>)}
            </select></label>)}</div>
        <button className="primary big" disabled={action.busy || missing.length > 0} onClick={() => send(true)}>Preview</button>
        {missing.length > 0 && <p className="muted">Still needed: {missing.map((f) => f.label).join(", ")}</p>}
      </Card>}

      {preview && <Card title="3. Check and send">
        <Alert kind={preview.accepted === preview.total ? "good" : "warn"}>
          {preview.accepted} of {preview.total} rows are ready.</Alert>
        <Table columns={["Row", "Date", "Name", "Amount", "Result"]} rows={preview.results.slice(0, 100).map((r: any) =>
          [r.row, r.data?.date ?? "", r.data?.party ?? r.data?.name ?? "", r.data?.total ?? r.data?.amount ?? "",
            r.ok ? <Badge kind="good">Ready</Badge> : <Badge kind="bad">{r.error}</Badge>])} />
        <button className="primary big" disabled={action.busy || !preview.accepted} onClick={() => send(false)}>
          Send {preview.accepted} to Tally</button>
      </Card>}

      {sent && <Card title="Sent">
        <Alert kind={sent.accepted === sent.total ? "good" : "warn"}>{sent.accepted} of {sent.total} rows accepted.</Alert>
        {unmatched > 0 && <Alert kind="warn">{unmatched} need a ledger chosen first.{" "}
          <a href="#/mappings">Match the names</a></Alert>}
        {waiting.length > 0 && (approved === waiting.length
          ? <Alert kind="good">Approved. Follow them under <a href="#/transactions">Transactions</a>.</Alert>
          : <button className="primary big" disabled={action.busy} onClick={approveAll}>
              {action.busy ? `Approving ${approved} of ${waiting.length}…` : `Approve all ${waiting.length} and post to Tally`}</button>)}
        <Table columns={["Row", "Result"]} rows={sent.results.map((r: any) => [r.row,
          r.ok ? <><Status value={r.status} />{r.duplicate && " (already sent before)"}</> : <Badge kind="bad">{r.error}</Badge>])} />
        <div><button onClick={reset}>Upload another file</button></div>
      </Card>}
    </Page>
  );
}
