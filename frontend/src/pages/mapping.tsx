import { useState } from "react";
import { api } from "../lib/api";
import { Badge, Status, Table, useAction, useLoad } from "../lib/ui";

export const KINDS: Record<string, string> = {
  party: "Customer / supplier", sales_account: "Sales account", tax: "Tax", bank_cash: "Bank / cash",
  voucher_type: "Voucher type",
};

export interface Preset { kind: string; source_key: string }

export const STANDARD_KEYS: Preset[] = [
  { kind: "sales_account", source_key: "sales" },
  { kind: "tax", source_key: "CGST" },
  { kind: "tax", source_key: "SGST" },
  { kind: "tax", source_key: "IGST" },
  { kind: "bank_cash", source_key: "cash" },
  { kind: "bank_cash", source_key: "bank" },
];

/** A suggestion only fills the dropdown. Nothing is used until the user approves it. */
function suggest(row: Preset, ledgers: { name: string; parent: string }[]): string {
  const key = row.source_key.toLowerCase();
  const exact = ledgers.find((l) => l.name.toLowerCase() === key);
  if (exact) return exact.name;
  const inGroup = (group: string) => ledgers.find((l) => l.parent === group)?.name;
  if (row.kind === "sales_account") return inGroup("Sales Accounts") ?? "";
  if (row.kind === "tax") return ledgers.find((l) => l.name.toLowerCase().includes(key))?.name ?? "";
  if (row.kind === "bank_cash") return inGroup(key.includes("cash") ? "Cash-in-Hand" : "Bank Accounts") ?? "";
  return "";
}

const GROUPS = [["Sundry Debtors", "Customer"], ["Sundry Creditors", "Supplier"], ["Sales Accounts", "Sales"],
  ["Purchase Accounts", "Purchase"], ["Duties & Taxes", "Tax"], ["Bank Accounts", "Bank"], ["Cash-in-Hand", "Cash"]];

function NewLedger({ companyId }: { companyId: string }) {
  const [name, setName] = useState("");
  const [group, setGroup] = useState("Sundry Debtors");
  const [txnId, setTxnId] = useState("");
  const txn = useLoad<any>(() => (txnId ? api(`portal/transactions/${txnId}`) : Promise.resolve(null)), [txnId], 3000);
  const action = useAction();
  return (
    <form className="stack" onSubmit={(e) => {
      e.preventDefault();
      action.run(async () => {
        setTxnId((await api(`portal/companies/${companyId}/ledgers`, "POST", { name, group })).id);
        setName("");
      });
    }}>
      <b>Missing a ledger? Create it in Tally from here</b>
      {action.note}
      <div className="row">
        <label>Ledger name<input required value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label>What is it?
          <select value={group} onChange={(e) => setGroup(e.target.value)}>
            {GROUPS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <button disabled={action.busy}>Create in Tally</button>
      </div>
      {txn.data && <p className="muted">{txn.data.payload?.name}: <Status value={txn.data.status} /> {txn.data.status_detail}</p>}
    </form>
  );
}

export function MappingEditor({ companyId, presets = [], onSaved }: {
  companyId: string; presets?: Preset[]; onSaved?: () => void;
}) {
  const ledgers = useLoad<any[]>(() => api(`portal/companies/${companyId}/ledgers`), [companyId], 5000);
  const saved = useLoad<any[]>(() => api(`portal/companies/${companyId}/mappings`), [companyId]);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [added, setAdded] = useState<Preset[]>([]);
  const [draft, setDraft] = useState<Preset>({ kind: "sales_account", source_key: "" });
  const action = useAction();

  const known = new Set((saved.data ?? []).map((m) => `${m.kind}|${m.source_key}`));
  const extra = [...presets, ...added].filter((p, i, all) => !known.has(`${p.kind}|${p.source_key}`)
    && all.findIndex((q) => q.kind === p.kind && q.source_key === p.source_key) === i);
  const rows: any[] = [...(saved.data ?? []), ...extra];
  const value = (r: any) => choice[`${r.kind}|${r.source_key}`] ?? r.target ?? suggest(r, ledgers.data ?? []);
  const waiting = rows.filter((r) => !r.approved_at && value(r));

  const approve = (list: any[]) => action.run(async () => {
    await api(`portal/companies/${companyId}/mappings`, "PUT",
      list.map((r) => ({ kind: r.kind, source_key: r.source_key, target: value(r) })));
    setChoice({});
    await saved.reload();
    onSaved?.();
  }, "Mappings approved");

  return (
    <div className="stack">
      {action.note}
      {ledgers.data?.length === 0 && <p className="muted">Reading ledgers from Tally…</p>}
      {!!ledgers.data?.length && <p className="muted">{ledgers.data.length} ledgers from Tally. New ones appear here
        within a few seconds.</p>}
      <Table columns={["Your application sends", "Type", "Tally ledger", "Status", ""]}
        empty="No mappings yet. Add one below, or send a transaction and its missing names will appear here."
        rows={saved.data && rows.map((r) => {
          const id = `${r.kind}|${r.source_key}`;
          const changed = choice[id] !== undefined && choice[id] !== r.target;
          return [
            <code>{r.source_key}</code>,
            KINDS[r.kind],
            r.kind === "voucher_type"
              ? <input value={value(r)} onChange={(e) => setChoice({ ...choice, [id]: e.target.value })} />
              : <select aria-label={`Ledger for ${r.source_key}`} value={value(r)}
                  onChange={(e) => setChoice({ ...choice, [id]: e.target.value })}>
                  <option value="">Choose a ledger…</option>
                  {(ledgers.data ?? []).map((l) => <option key={l.name} value={l.name}>{l.name} ({l.parent})</option>)}
                </select>,
            r.approved_at && !changed ? <Badge kind="good">Approved</Badge> : <Badge kind="warn">Not approved</Badge>,
            <button disabled={action.busy || !value(r) || (r.approved_at && !changed)} onClick={() => approve([r])}>
              Approve</button>,
          ];
        })} />
      <div className="row">
        <button className="primary" disabled={action.busy || !waiting.length} onClick={() => approve(waiting)}>
          Approve all {waiting.length} shown selections</button>
      </div>
      <form className="row" onSubmit={(e) => {
        e.preventDefault();
        setAdded([...added, { ...draft, source_key: draft.source_key.trim() }]);
        setDraft({ ...draft, source_key: "" });
      }}>
        <label>Add a name your application uses
          <input required value={draft.source_key} onChange={(e) => setDraft({ ...draft, source_key: e.target.value })} />
        </label>
        <label>Type
          <select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })}>
            {Object.entries(KINDS).filter(([k]) => k !== "voucher_type").map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <button>Add row</button>
      </form>
      <hr />
      <NewLedger companyId={companyId} />
    </div>
  );
}
