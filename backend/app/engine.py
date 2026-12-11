"""Integration engine: idempotent submission, mapping resolution, dispatch, results, reconciliation.

All functions take a connection already scoped to the tenant (see db.tx)."""
import hashlib
import json
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from pydantic import ValidationError

from . import db, models
from .core import audit

DEFAULT_VOUCHER_TYPES = {"sales_invoice": "Sales", "receipt": "Receipt", "payment": "Payment"}
MAX_ATTEMPTS = 20


def marker(txn_id) -> str:
    """Reference written into the Tally narration; used to detect duplicates and verify read-back."""
    return f"UTX:{txn_id}"


def validate(txn_type: str, data: dict):
    try:
        return models.TYPES[txn_type].model_validate(data)
    except ValidationError as e:
        errors = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'request'}: {x['msg']}" for x in e.errors())
        raise HTTPException(422, errors)


def required_mappings(txn_type: str, p: dict) -> list[tuple[str, str]]:
    if txn_type == "ledger":
        return []
    needed = [("party", p["party"])]
    if txn_type == "sales_invoice":
        needed += [("sales_account", x["account"]) for x in p["lines"]]
        needed += [("tax", x["tax"]) for x in p["taxes"]]
    else:
        needed.append(("bank_cash", p["account"]))
    return list(dict.fromkeys(needed))


def resolve(conn, company_id, txn_type: str, payload: dict):
    """Return (resolved {(kind, key): ledger}, missing [(kind, key)]). Only approved mappings count."""
    rows = db.many(conn, "SELECT kind, source_key, target FROM mappings "
                         "WHERE company_id = %s AND approved_at IS NOT NULL AND target IS NOT NULL", (company_id,))
    approved = {(r["kind"], r["source_key"]): r["target"] for r in rows}
    needed = required_mappings(txn_type, payload)
    return approved, [m for m in needed if m not in approved]


def suggest(conn, org_id, company_id, keys: list[tuple[str, str]]):
    """Record unmapped keys, pre-filled with an exact case-insensitive ledger match. Never approves."""
    for kind, key in keys:
        match = db.one(conn, "SELECT name FROM tally_ledgers WHERE company_id = %s AND lower(name) = lower(%s)",
                       (company_id, key))
        conn.execute("INSERT INTO mappings (org_id, company_id, kind, source_key, target) VALUES (%s,%s,%s,%s,%s) "
                     "ON CONFLICT (company_id, kind, source_key) DO UPDATE "
                     "SET target = COALESCE(mappings.target, EXCLUDED.target)",
                     (org_id, company_id, kind, key, match["name"] if match else None))


def build_job(conn, company, txn) -> tuple[str, dict]:
    """Turn a stored transaction into the structured instruction the connector executes."""
    p = txn["payload"]
    base = {"marker": marker(txn["id"]), "company": company["name"]}
    if txn["type"] == "ledger":
        fields = {k: p.get(k) for k in ("name", "group", "gstin", "state", "address", "email", "phone")}
        # An existing Tally ledger is only altered when the customer made the platform the source of truth.
        return "post_ledger", {**base, **fields, "allow_update": company["source_of_truth"] == "platform"}

    approved, missing = resolve(conn, company["id"], txn["type"], p)
    if missing:
        raise HTTPException(409, "Mappings are no longer complete")
    party = approved[("party", p["party"])]
    amount = Decimal(str(txn["amount"]))
    vtype = approved.get(("voucher_type", txn["type"]), DEFAULT_VOUCHER_TYPES[txn["type"]])

    def entry(ledger, value, debit, is_party=False, bills=None):
        return {"ledger": ledger, "amount": f"{Decimal(str(value)):.2f}", "debit": debit,
                "is_party": is_party, "bills": bills or []}

    if txn["type"] == "sales_invoice":
        bill = p.get("bill_reference") or p.get("voucher_number") or p["external_id"]
        entries = [entry(party, amount, True, True,
                         [{"name": bill, "type": "New Ref", "amount": f"{amount:.2f}"}])]
        entries += [entry(approved[("sales_account", x["account"])], x["amount"], False) for x in p["lines"]]
        entries += [entry(approved[("tax", x["tax"])], x["amount"], False) for x in p["taxes"]]
    else:
        kinds = {"against": "Agst Ref", "advance": "Advance", "on_account": "On Account"}
        bills = [{"name": a.get("reference") or "", "type": kinds[a["type"]],
                  "amount": f"{Decimal(str(a['amount'])):.2f}"} for a in p["allocations"]]
        bank = approved[("bank_cash", p["account"])]
        receipt = txn["type"] == "receipt"
        # Receipt: bank debited, party credited. Payment: party debited, bank credited.
        entries = [entry(party, amount, not receipt, True, bills), entry(bank, amount, receipt)]
        if receipt:
            entries.reverse()
    return "post_voucher", {**base, "voucher_type": vtype, "date": p["date"],
                            "number": p.get("voucher_number") or "", "narration": p.get("narration") or "",
                            "party": party, "entries": entries}


def enqueue(conn, txn_id):
    txn = db.one(conn, "SELECT * FROM transactions WHERE id = %s FOR UPDATE", (txn_id,))
    company = db.one(conn, "SELECT * FROM tally_companies WHERE id = %s", (txn["company_id"],))
    kind, data = build_job(conn, company, txn)
    conn.execute("INSERT INTO connector_jobs (org_id, connector_id, company_id, transaction_id, kind, data) "
                 "VALUES (%s,%s,%s,%s,%s,%s)",
                 (txn["org_id"], company["connector_id"], company["id"], txn_id, kind, json.dumps(data)))
    set_status(conn, txn_id, "queued", "Waiting for the connector")


def set_status(conn, txn_id, status: str, detail: str | None = None, error_code: str | None = None):
    conn.execute("UPDATE transactions SET status = %s, status_detail = %s, error_code = %s, updated_at = now() "
                 "WHERE id = %s", (status, detail, error_code, txn_id))


def check_limits(conn, org_id):
    row = db.one(conn, "SELECT p.max_txn_per_month AS cap, (SELECT count(*) FROM transactions t "
                       "WHERE t.org_id = o.id AND t.created_at >= date_trunc('month', now())) AS used "
                       "FROM organisations o JOIN plans p ON p.code = o.plan_code WHERE o.id = %s", (org_id,))
    if row["used"] >= row["cap"]:
        raise HTTPException(402, "Monthly transaction limit of your plan has been reached")


def active_company(conn, company_id, require_active: bool = True):
    company = db.one(conn, "SELECT * FROM tally_companies WHERE id::text = %s", (str(company_id),))
    if not company:
        raise HTTPException(404, "Tally company not found")
    if require_active and not company["active"]:
        raise HTTPException(409, "Synchronisation is not activated for this company")
    return company


def submit(conn, org_id, company_id, txn_type: str, data: dict, *, source: str, actor: tuple,
           force_approval: bool = False) -> tuple[dict, bool]:
    """Idempotently record a transaction. Returns (transaction, created)."""
    model = validate(txn_type, data)
    # A test transaction is how a company is checked before it is activated.
    company = active_company(conn, company_id, require_active=source not in ("test", "web"))
    if txn_type not in company["modules"]:
        raise HTTPException(409, f"The '{txn_type}' module is not enabled for this company")
    payload = model.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps(model.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
    # Serialise submissions of the same external id.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                 (f"{company['id']}:{txn_type}:{model.external_id}",))
    existing = db.one(conn, "SELECT * FROM transactions WHERE company_id = %s AND type = %s AND external_id = %s",
                      (company["id"], txn_type, model.external_id))
    if existing:
        if existing["payload_hash"] != digest:
            raise HTTPException(409, f"external_id '{model.external_id}' was already used with different data")
        return existing, False
    check_limits(conn, org_id)

    amount = getattr(model, "total", None) or getattr(model, "amount", None)
    _, missing = resolve(conn, company["id"], txn_type, payload)
    status = "needs_mapping" if missing else "pending_approval"
    detail = ("Map: " + ", ".join(f"{k} '{v}'" for k, v in missing)) if missing else "Waiting for approval"
    txn = db.one(conn,
                 "INSERT INTO transactions (org_id, company_id, type, external_id, payload, payload_hash, "
                 "txn_date, amount, status, status_detail, source) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                 "RETURNING *",
                 (org_id, company["id"], txn_type, model.external_id, json.dumps(payload), digest,
                  getattr(model, "date", None), amount, status, detail, source))
    audit(conn, org_id, *actor, "transaction.created", txn["id"], type=txn_type)
    if missing:
        suggest(conn, org_id, company["id"], missing)
    elif not company["require_approval"] and not force_approval:
        enqueue(conn, txn["id"])
    return db.one(conn, "SELECT * FROM transactions WHERE id = %s", (txn["id"],)), True


def revisit_unmapped(conn, company_id):
    """After a mapping is approved, move transactions that are now complete forward."""
    company = db.one(conn, "SELECT * FROM tally_companies WHERE id = %s", (company_id,))
    for txn in db.many(conn, "SELECT * FROM transactions WHERE company_id = %s AND status = 'needs_mapping' "
                             "AND payload IS NOT NULL ORDER BY created_at", (company_id,)):
        _, missing = resolve(conn, company_id, txn["type"], txn["payload"])
        if missing:
            continue
        set_status(conn, txn["id"], "pending_approval", "Waiting for approval")
        if not company["require_approval"] and txn["source"] != "test":
            enqueue(conn, txn["id"])


def approve(conn, org_id, txn_id, actor: tuple):
    txn = db.one(conn, "SELECT * FROM transactions WHERE id::text = %s FOR UPDATE", (str(txn_id),))
    if not txn:
        raise HTTPException(404, "Transaction not found")
    if txn["status"] != "pending_approval":
        raise HTTPException(409, f"Only transactions waiting for approval can be approved (now {txn['status']})")
    enqueue(conn, txn["id"])
    audit(conn, org_id, *actor, "transaction.approved", txn["id"])


def retry(conn, org_id, txn_id, actor: tuple):
    txn = db.one(conn, "SELECT * FROM transactions WHERE id::text = %s FOR UPDATE", (str(txn_id),))
    if not txn:
        raise HTTPException(404, "Transaction not found")
    if txn["status"] != "failed" or txn["payload"] is None:
        raise HTTPException(409, "Only failed transactions with stored data can be retried")
    # Safe to repost: the connector first looks for the marker in Tally.
    enqueue(conn, txn["id"])
    audit(conn, org_id, *actor, "transaction.retried", txn["id"])


def cancel(conn, org_id, txn_id, actor: tuple):
    txn = db.one(conn, "SELECT * FROM transactions WHERE id::text = %s FOR UPDATE", (str(txn_id),))
    if not txn:
        raise HTTPException(404, "Transaction not found")
    if txn["status"] not in ("needs_mapping", "pending_approval", "failed"):
        raise HTTPException(409, "This transaction can no longer be cancelled here")
    set_status(conn, txn["id"], "cancelled", "Cancelled before posting")
    audit(conn, org_id, *actor, "transaction.cancelled", txn["id"])


# --- Connector job lifecycle ----------------------------------------------------
def lease_jobs(conn, connector_id, limit: int = 5):
    jobs = db.many(conn,
                   "UPDATE connector_jobs SET status = 'leased', attempts = attempts + 1, "
                   "lease_until = now() + interval '5 minutes' WHERE id IN ("
                   "  SELECT id FROM connector_jobs WHERE connector_id = %s AND available_at <= now() "
                   "  AND (status = 'queued' OR (status = 'leased' AND lease_until < now())) "
                   "  ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED) "
                   "RETURNING id, kind, data, transaction_id, created_at", (connector_id, limit))
    for j in jobs:
        if j["transaction_id"]:
            set_status(conn, j["transaction_id"], "processing", "Being posted to Tally")
    jobs.sort(key=lambda j: j["created_at"])
    return [{"id": str(j["id"]), "kind": j["kind"], "data": j["data"]} for j in jobs]


def complete_job(conn, connector, job_id, ok: bool, retryable: bool, message: str | None,
                 error_code: str | None, voucher_id: str | None, verified: bool, data: dict | None):
    job = db.one(conn, "SELECT * FROM connector_jobs WHERE id::text = %s AND connector_id = %s FOR UPDATE",
                 (job_id, connector.id))
    if not job:
        raise HTTPException(404, "Job not found")
    if job["status"] in ("done", "failed"):
        return  # a repeated report after a lost response
    txn_id = job["transaction_id"]
    if not ok and retryable and job["attempts"] < MAX_ATTEMPTS:
        delay = min(900, 10 * 2 ** min(job["attempts"], 7))
        conn.execute("UPDATE connector_jobs SET status = 'queued', lease_until = NULL, "
                     "available_at = now() + make_interval(secs => %s) WHERE id = %s", (delay, job["id"]))
        if txn_id:
            set_status(conn, txn_id, "queued", f"{message or 'Temporary problem'} (will retry)", error_code)
        return
    conn.execute("UPDATE connector_jobs SET status = %s, lease_until = NULL, result = %s WHERE id = %s",
                 ("done" if ok else "failed", json.dumps({"message": message, "error_code": error_code}), job["id"]))
    if ok and job["kind"] == "list_ledgers":
        store_ledgers(conn, connector.org_id, job["company_id"], (data or {}).get("ledgers", []))
    if job["kind"] == "reconcile" and ok:
        reconcile(conn, job, (data or {}).get("vouchers", []))
    if not txn_id:
        return
    txn = db.one(conn, "SELECT * FROM transactions WHERE id = %s FOR UPDATE", (txn_id,))
    if ok:
        set_status(conn, txn_id, "succeeded", message)
        conn.execute("UPDATE transactions SET tally_voucher_id = %s, verified = %s, attempts = %s WHERE id = %s",
                     (voucher_id, verified, job["attempts"], txn_id))
        if txn["type"] == "ledger" and txn["payload"]:
            # Creating a ledger through the integration is an explicit identity mapping for that party.
            name = txn["payload"]["name"]
            conn.execute("INSERT INTO tally_ledgers VALUES (%s,%s,%s,%s) ON CONFLICT (company_id, name) DO NOTHING",
                         (connector.org_id, job["company_id"], name, txn["payload"]["group"]))
            # Only customers and suppliers become party mappings when added from the website.
            if txn["source"] != "web" or txn["payload"]["group"].startswith("Sundry"):
                conn.execute("INSERT INTO mappings (org_id, company_id, kind, source_key, target, approved_at) "
                         "VALUES (%s,%s,'party',%s,%s,now()) ON CONFLICT (company_id, kind, source_key) DO NOTHING",
                         (connector.org_id, job["company_id"], name, name))
            revisit_unmapped(conn, job["company_id"])
    else:
        set_status(conn, txn_id, "failed", message or "Tally rejected the transaction", error_code)
        conn.execute("UPDATE transactions SET attempts = %s WHERE id = %s", (job["attempts"], txn_id))
    audit(conn, connector.org_id, "connector", connector.id,
          "transaction.succeeded" if ok else "transaction.failed", txn_id, error_code=error_code)
    emit(conn, connector.org_id, "transaction.succeeded" if ok else "transaction.failed",
         {"id": str(txn_id), "external_id": txn["external_id"], "type": txn["type"],
          "company_id": str(txn["company_id"]), "verified": verified, "error_code": error_code})


def store_ledgers(conn, org_id, company_id, ledgers: list):
    conn.execute("DELETE FROM tally_ledgers WHERE company_id = %s", (company_id,))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO tally_ledgers VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        [(org_id, company_id, str(x["name"])[:200], str(x.get("parent", ""))[:200])
                         for x in ledgers[:20000]])
    conn.execute("UPDATE tally_companies SET ledgers_synced_at = now() WHERE id = %s", (company_id,))
    for m in db.many(conn, "SELECT kind, source_key FROM mappings WHERE company_id = %s AND target IS NULL "
                           "AND kind <> 'voucher_type'", (company_id,)):
        suggest(conn, org_id, company_id, [(m["kind"], m["source_key"])])


def request_reconcile(conn, org_id, company_id, start: date, end: date, actor: tuple):
    company = active_company(conn, company_id)
    if end < start or (end - start).days > 366:
        raise HTTPException(422, "Choose a date range of at most one year")
    data = {"company": company["name"], "from": start.isoformat(), "to": end.isoformat()}
    job = db.one(conn, "INSERT INTO connector_jobs (org_id, connector_id, company_id, kind, data) "
                       "VALUES (%s,%s,%s,'reconcile',%s) RETURNING id",
                 (org_id, company["connector_id"], company["id"], json.dumps(data)))
    audit(conn, org_id, *actor, "reconciliation.requested", company["id"], start=start, end=end)
    return str(job["id"])


def reconcile(conn, job, vouchers: list):
    """Compare succeeded vouchers with what Tally reports for the date range."""
    found: dict[str, list] = {}
    for v in vouchers:
        if v.get("marker"):
            found.setdefault(v["marker"], []).append(v)
    summary = {"matched": 0, "missing": 0, "mismatch": 0, "duplicates": 0,
               "tally_only": sum(1 for v in vouchers if not v.get("marker"))}
    rows = db.many(conn, "SELECT id, amount FROM transactions WHERE company_id = %s AND status = 'succeeded' "
                         "AND type <> 'ledger' AND txn_date BETWEEN %s AND %s",
                   (job["company_id"], job["data"]["from"], job["data"]["to"]))
    for row in rows:
        hits = found.get(marker(row["id"]), [])
        if not hits:
            state = "missing"
        elif len(hits) > 1:
            state = "mismatch"
            summary["duplicates"] += 1
        else:
            state = "matched" if Decimal(str(hits[0].get("amount", "0"))) == row["amount"] else "mismatch"
        summary[state] += 1
        conn.execute("UPDATE transactions SET reconcile_state = %s, updated_at = now() WHERE id = %s",
                     (state, row["id"]))
    conn.execute("UPDATE connector_jobs SET result = %s WHERE id = %s", (json.dumps(summary), job["id"]))


def emit(conn, org_id, event: str, body: dict):
    conn.execute("INSERT INTO webhook_deliveries (org_id, webhook_id, event, body) "
                 "SELECT org_id, id, %s, %s FROM webhooks WHERE org_id = %s AND active AND %s = ANY(events)",
                 (event, json.dumps(body), org_id, event))


def public_txn(t: dict) -> dict:
    keys = ("id", "company_id", "type", "external_id", "txn_date", "amount", "status", "status_detail",
            "error_code", "attempts", "tally_voucher_id", "verified", "reconcile_state", "source",
            "created_at", "updated_at")
    return {k: t[k] for k in keys}
