import { ReactNode, useCallback, useEffect, useState } from "react";

/** Load data, optionally refreshing every `every` milliseconds. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = [], every = 0) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const reload = useCallback(() => load().then((d) => { setData(d); setError(""); })
    .catch((e) => setError(e.message)), deps); // eslint-disable-line
  useEffect(() => {
    setData(undefined);
    reload();
    if (!every) return;
    const timer = setInterval(reload, every);
    return () => clearInterval(timer);
  }, [reload, every]);
  return { data, error, reload };
}

/** Run a button action, showing its error or success message. */
export function useAction() {
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const [busy, setBusy] = useState(false);
  const run = async (action: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    setMessage(undefined);
    try {
      await action();
      if (done) setMessage({ ok: true, text: done });
      return true;
    } catch (e: any) {
      setMessage({ ok: false, text: e.message });
      return false;
    } finally {
      setBusy(false);
    }
  };
  const note = message && <Alert kind={message.ok ? "good" : "bad"}>{message.text}</Alert>;
  return { run, busy, note };
}

export const Alert = ({ kind = "info", children }: { kind?: "good" | "bad" | "warn" | "info"; children: ReactNode }) =>
  <div className={`alert ${kind}`} role={kind === "bad" ? "alert" : "status"}>{children}</div>;

export function Page({ title, hint, actions, error, children }: {
  title: string; hint?: string; actions?: ReactNode; error?: string; children?: ReactNode;
}) {
  return (
    <>
      <header className="page">
        <div><h1>{title}</h1>{hint && <p className="muted">{hint}</p>}</div>
        <div className="row">{actions}</div>
      </header>
      {error && <Alert kind="bad">{error}</Alert>}
      {children}
    </>
  );
}

export const Card = ({ title, children }: { title?: string; children: ReactNode }) =>
  <section className="card">{title && <h2>{title}</h2>}{children}</section>;

export function Table({ columns, rows, empty = "Nothing here yet." }: {
  columns: string[]; rows?: ReactNode[][]; empty?: string;
}) {
  if (!rows) return <p className="muted">Loading…</p>;
  if (!rows.length) return <p className="muted">{empty}</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

const STATUS: Record<string, [string, string]> = {
  succeeded: ["good", "Posted to Tally"], queued: ["info", "Waiting"], processing: ["info", "Posting"],
  pending_approval: ["warn", "Needs approval"], needs_mapping: ["warn", "Needs mapping"],
  failed: ["bad", "Failed"], cancelled: ["off", "Cancelled"],
};

export const Badge = ({ kind, children }: { kind: string; children: ReactNode }) =>
  <span className={`badge ${kind}`}>{children}</span>;
export const Status = ({ value }: { value: string }) =>
  <Badge kind={STATUS[value]?.[0] ?? "off"}>{STATUS[value]?.[1] ?? value}</Badge>;
export const when = (v?: string | null) => (v ? new Date(v).toLocaleString() : "—");
export const TYPE_NAMES: Record<string, string> = {
  ledger: "Ledger", sales_invoice: "Sales invoice", receipt: "Receipt", payment: "Payment",
};
