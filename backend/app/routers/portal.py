"""Dashboard API (Supabase Auth user + X-Org-Id header)."""
import csv
import io
import json
import secrets
from decimal import Decimal, InvalidOperation
from datetime import datetime, date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from .. import db, engine, models, webhooks
from ..config import CONNECTOR_LATEST_VERSION, ONLINE_SECONDS
from ..core import Member, User, audit, current_user, new_token, rate_limit, require, sha256

router = APIRouter(prefix="/api/portal", tags=["dashboard"])

SCOPES = {"transactions:write", "transactions:read", "ledgers:read", "reconcile"}
EVENTS = {"transaction.succeeded", "transaction.failed"}
ONLINE_SQL = f"(revoked_at IS NULL AND last_seen_at > now() - interval '{ONLINE_SECONDS} seconds')"


def _actor(m: Member):
    return ("user", m.user.id)


def _found(row):
    if not row:
        raise HTTPException(404, "Not found")
    return row


# --- Account and organisation ------------------------------------------------
class OrgIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)


@router.get("/me")
def me(user: User = Depends(current_user)):
    with db.tx(system=True) as conn:
        orgs = db.many(conn, "SELECT o.id, o.name, o.status, o.plan_code, m.role FROM memberships m "
                             "JOIN organisations o ON o.id = m.org_id WHERE m.user_id::text = %s ORDER BY o.created_at",
                       (user.id,))
        admin = db.one(conn, "SELECT 1 FROM platform_admins WHERE user_id::text = %s", (user.id,))
    return {"user": {"id": user.id, "email": user.email}, "organisations": orgs, "platform_admin": bool(admin)}


@router.post("/organisations", status_code=201)
def create_org(body: OrgIn, user: User = Depends(current_user)):
    with db.tx(system=True) as conn:
        count = db.one(conn, "SELECT count(*) AS n FROM memberships WHERE user_id::text = %s AND role = 'owner'",
                       (user.id,))["n"]
        if count >= 5:
            raise HTTPException(409, "Organisation limit reached for this account")
        org = db.one(conn, "INSERT INTO organisations (name) VALUES (%s) RETURNING id, name, plan_code", (body.name,))
        conn.execute("INSERT INTO memberships (org_id, user_id, email, role) VALUES (%s,%s,%s,'owner')",
                     (org["id"], user.id, user.email))
        audit(conn, org["id"], "user", user.id, "organisation.created", org["id"])
    return org


@router.get("/overview")
def overview(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        counts = db.many(conn, "SELECT status, count(*) AS n FROM transactions GROUP BY status")
        connectors = db.one(conn, f"SELECT count(*) FILTER (WHERE revoked_at IS NULL) AS total, "
                                  f"count(*) FILTER (WHERE {ONLINE_SQL}) AS online, "
                                  f"count(*) FILTER (WHERE {ONLINE_SQL} AND tally_reachable) AS tally_up FROM connectors")
        companies = db.one(conn, "SELECT count(*) AS total, count(*) FILTER (WHERE active) AS active "
                                 "FROM tally_companies")
        keys = db.one(conn, "SELECT count(*) AS n FROM api_keys WHERE revoked_at IS NULL")["n"]
        recent = db.many(conn, "SELECT * FROM transactions ORDER BY created_at DESC LIMIT 8")
    return {"transactions": {r["status"]: r["n"] for r in counts}, "connectors": connectors,
            "companies": companies, "api_keys": keys, "recent": [engine.public_txn(t) for t in recent]}


# --- Connectors and companies ------------------------------------------------
@router.post("/pairing-codes", status_code=201)
def pairing_code(m: Member = Depends(require("manage"))):
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    code = "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))
    with db.tx(m.org_id) as conn:
        conn.execute("INSERT INTO pairing_codes (code_hash, org_id, created_by, expires_at) "
                     "VALUES (%s,%s,%s, now() + interval '60 minutes')", (sha256(code), m.org_id, m.user.id))
        audit(conn, m.org_id, *_actor(m), "connector.pairing_code_created")
    return {"code": code, "expires_in_seconds": 3600}


@router.get("/connectors")
def connectors(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        rows = db.many(conn, f"SELECT id, machine_name, version, revoked_at, last_seen_at, tally_reachable, "
                             f"tally_message, queue_depth, open_companies, created_at, {ONLINE_SQL} AS online "
                             f"FROM connectors ORDER BY created_at DESC")
    return {"latest_version": CONNECTOR_LATEST_VERSION, "connectors": rows}


@router.post("/connectors/{connector_id}/revoke")
def revoke_connector(connector_id: str, m: Member = Depends(require("manage"))):
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, "UPDATE connectors SET revoked_at = now() WHERE id::text = %s AND revoked_at IS NULL "
                            "RETURNING id", (connector_id,)))
        conn.execute("UPDATE tally_companies SET active = false WHERE connector_id::text = %s", (connector_id,))
        audit(conn, m.org_id, *_actor(m), "connector.revoked", connector_id)
    return {"ok": True}


class CompanyIn(BaseModel):
    connector_id: str
    name: str = Field(min_length=1, max_length=200)


class CompanySettings(BaseModel):
    modules: list[models.TxnType] | None = None
    source_of_truth: Literal["tally", "platform"] | None = None
    require_approval: bool | None = None
    active: bool | None = None


@router.get("/companies")
def companies(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, f"SELECT c.id, c.name, c.connector_id, c.modules, c.source_of_truth, c.require_approval, "
                             f"c.active, c.ledgers_synced_at, k.machine_name, "
                             f"(k.revoked_at IS NULL AND k.last_seen_at > now() - interval '{ONLINE_SECONDS} seconds') "
                             f"AS online, k.tally_reachable, "
                             f"(SELECT count(*) FROM tally_ledgers l WHERE l.company_id = c.id) AS ledger_count "
                             f"FROM tally_companies c JOIN connectors k ON k.id = c.connector_id ORDER BY c.name")


def _queue_ledger_sync(conn, org_id, company):
    conn.execute("INSERT INTO connector_jobs (org_id, connector_id, company_id, kind, data) "
                 "VALUES (%s,%s,%s,'list_ledgers',%s)",
                 (org_id, company["connector_id"], company["id"], json.dumps({"company": company["name"]})))


@router.post("/companies", status_code=201)
def add_company(body: CompanyIn, m: Member = Depends(require("manage"))):
    with db.tx(m.org_id) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (m.org_id,))
        connector = _found(db.one(conn, "SELECT id, open_companies FROM connectors WHERE id::text = %s "
                                        "AND revoked_at IS NULL", (body.connector_id,)))
        if body.name not in [c.get("name") for c in connector["open_companies"]]:
            raise HTTPException(409, "That company is not currently open in Tally on this computer")
        cap = db.one(conn, "SELECT p.max_companies AS cap, (SELECT count(*) FROM tally_companies) AS used "
                           "FROM organisations o JOIN plans p ON p.code = o.plan_code WHERE o.id = %s", (m.org_id,))
        if cap["used"] >= cap["cap"]:
            raise HTTPException(402, "Your plan's company limit has been reached")
        company = db.one(conn, "INSERT INTO tally_companies (org_id, connector_id, name) VALUES (%s,%s,%s) "
                               "ON CONFLICT (connector_id, name) DO NOTHING RETURNING *",
                         (m.org_id, connector["id"], body.name))
        if not company:
            raise HTTPException(409, "This company is already connected")
        _queue_ledger_sync(conn, m.org_id, company)
        audit(conn, m.org_id, *_actor(m), "company.connected", company["id"], name=body.name)
    return {"id": company["id"], "name": company["name"]}


@router.patch("/companies/{company_id}")
def update_company(company_id: str, body: CompanySettings, m: Member = Depends(require("manage"))):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "Nothing to change")
    columns = ", ".join(f"{k} = %s" for k in changes)  # keys come from the pydantic model only
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, f"UPDATE tally_companies SET {columns} WHERE id::text = %s RETURNING id",
                      (*changes.values(), company_id)))
        audit(conn, m.org_id, *_actor(m), "company.settings_changed", company_id, **changes)
    return {"ok": True}


@router.delete("/companies/{company_id}")
def remove_company(company_id: str, m: Member = Depends(require("manage"))):
    with db.tx(m.org_id) as conn:
        pending = db.one(conn, "SELECT count(*) AS n FROM transactions WHERE company_id::text = %s", (company_id,))["n"]
        if pending:
            raise HTTPException(409, "This company has transaction history. Turn synchronisation off instead.")
        _found(db.one(conn, "DELETE FROM tally_companies WHERE id::text = %s RETURNING id", (company_id,)))
        audit(conn, m.org_id, *_actor(m), "company.removed", company_id)
    return {"ok": True}


@router.post("/companies/{company_id}/refresh-ledgers")
def refresh_ledgers(company_id: str, m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        company = _found(db.one(conn, "SELECT * FROM tally_companies WHERE id::text = %s", (company_id,)))
        _queue_ledger_sync(conn, m.org_id, company)
    return {"ok": True}


LEDGER_REFRESH_SECONDS = 8


def _keep_ledgers_fresh(conn, org_id, company_id):
    """Tally cannot push changes, so ledgers are read again while someone is looking at them."""
    company = db.one(conn, "SELECT c.* FROM tally_companies c JOIN connectors k ON k.id = c.connector_id "
                           f"WHERE c.id::text = %s AND k.revoked_at IS NULL AND k.last_seen_at > now() - "
                           f"interval '{ONLINE_SECONDS} seconds' AND k.tally_reachable AND "
                           "k.open_companies @> jsonb_build_array(jsonb_build_object('name', c.name)) "
                           "AND (c.ledgers_synced_at IS NULL OR c.ledgers_synced_at < now() - "
                           "make_interval(secs => %s))", (company_id, LEDGER_REFRESH_SECONDS))
    if not company:
        return
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 2))", (str(company["id"]),))
    waiting = db.many(conn, "UPDATE connector_jobs SET available_at = LEAST(available_at, now()) "
                            "WHERE company_id = %s AND kind = 'list_ledgers' AND status IN ('queued','leased') "
                            "RETURNING id", (company["id"],))
    if waiting:
        return
    conn.execute("DELETE FROM connector_jobs WHERE company_id = %s AND kind = 'list_ledgers' "
                 "AND status IN ('done','failed')", (company["id"],))
    _queue_ledger_sync(conn, org_id, company)


class NewLedger(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    group: Literal["Sundry Debtors", "Sundry Creditors", "Sales Accounts", "Purchase Accounts",
                   "Duties & Taxes", "Bank Accounts", "Cash-in-Hand"]


@router.post("/companies/{company_id}/ledgers", status_code=201)
def create_ledger(company_id: str, body: NewLedger, m: Member = Depends(require("accounting"))):
    """Pressing the button on the website is the approval."""
    with db.tx(m.org_id) as conn:
        data = {"external_id": f"web-{secrets.token_hex(8)}", "name": body.name.strip(), "group": body.group}
        txn, _ = engine.submit(conn, m.org_id, company_id, "ledger", data, source="web", actor=_actor(m),
                               force_approval=True)
        engine.approve(conn, m.org_id, txn["id"], _actor(m))
    return {"id": str(txn["id"])}


@router.get("/companies/{company_id}/ledgers")
def ledgers(company_id: str, m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        _keep_ledgers_fresh(conn, m.org_id, company_id)
        return db.many(conn, "SELECT name, parent FROM tally_ledgers WHERE company_id::text = %s ORDER BY name",
                       (company_id,))


# --- Mappings ----------------------------------------------------------------
class MappingIn(BaseModel):
    kind: Literal["party", "sales_account", "tax", "bank_cash", "voucher_type"]
    source_key: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1, max_length=200)


@router.get("/companies/{company_id}/mappings")
def mappings(company_id: str, m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, "SELECT id, kind, source_key, target, approved_at FROM mappings "
                             "WHERE company_id::text = %s ORDER BY (approved_at IS NOT NULL), kind, source_key",
                       (company_id,))


@router.put("/companies/{company_id}/mappings")
def approve_mappings(company_id: str, body: list[MappingIn], m: Member = Depends(require("accounting"))):
    """Saving a mapping is the customer's explicit approval of it."""
    if not 0 < len(body) <= 500:
        raise HTTPException(422, "Send between 1 and 500 mappings")
    with db.tx(m.org_id) as conn:
        company = _found(db.one(conn, "SELECT id FROM tally_companies WHERE id::text = %s", (company_id,)))
        for item in body:
            if item.kind == "voucher_type":
                if item.source_key not in engine.DEFAULT_VOUCHER_TYPES:
                    raise HTTPException(422, "Unknown voucher type key")
            elif not db.one(conn, "SELECT 1 FROM tally_ledgers WHERE company_id = %s AND name = %s",
                            (company["id"], item.target)):
                raise HTTPException(422, f"'{item.target}' is not a ledger in this Tally company")
            conn.execute("INSERT INTO mappings (org_id, company_id, kind, source_key, target, approved_by, approved_at) "
                         "VALUES (%s,%s,%s,%s,%s,%s,now()) ON CONFLICT (company_id, kind, source_key) DO UPDATE "
                         "SET target = EXCLUDED.target, approved_by = EXCLUDED.approved_by, approved_at = now()",
                         (m.org_id, company["id"], item.kind, item.source_key, item.target, m.user.id))
            audit(conn, m.org_id, *_actor(m), "mapping.approved", company["id"], kind=item.kind,
                  source=item.source_key, ledger=item.target)
        engine.revisit_unmapped(conn, company["id"])
    return {"ok": True}


# --- Transactions -------------------------------------------------------------
class SubmitIn(BaseModel):
    company_id: str
    type: models.TxnType
    data: dict


@router.get("/transactions")
def transactions(status: str | None = None, company_id: str | None = None, limit: int = 50, offset: int = 0,
                 m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        rows = db.many(conn, "SELECT * FROM transactions WHERE (%s::text IS NULL OR status = %s) "
                             "AND (%s::text IS NULL OR company_id::text = %s) ORDER BY created_at DESC "
                             "LIMIT %s OFFSET %s",
                       (status, status, company_id, company_id, max(1, min(limit, 200)), max(0, offset)))
    return [engine.public_txn(t) for t in rows]


@router.get("/transactions/{txn_id}")
def transaction(txn_id: str, m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        t = _found(db.one(conn, "SELECT * FROM transactions WHERE id::text = %s", (txn_id,)))
    return {**engine.public_txn(t), "data": t["payload"]}


@router.post("/transactions/test", status_code=201)
def test_transaction(body: SubmitIn, m: Member = Depends(require("accounting"))):
    """A sample transaction that is never posted until someone approves it."""
    with db.tx(m.org_id) as conn:
        txn, _ = engine.submit(conn, m.org_id, body.company_id, body.type, body.data,
                               source="test", actor=_actor(m), force_approval=True)
    return engine.public_txn(txn)


@router.post("/transactions/{txn_id}/{action}")
def transaction_action(txn_id: str, action: Literal["approve", "retry", "cancel"],
                       m: Member = Depends(require("accounting"))):
    with db.tx(m.org_id) as conn:
        getattr(engine, action)(conn, m.org_id, txn_id, _actor(m))
    return {"ok": True}


# --- No-code import (CSV / Excel) ----------------------------------------------
MAX_UPLOAD = 2 * 1024 * 1024
MAX_ROWS = 500


def read_table(filename: str, raw: bytes) -> list[dict]:
    if filename.lower().endswith(".xlsx"):
        import zipfile

        from openpyxl import load_workbook
        try:
            # Refuse archives that expand far beyond what 500 rows could need.
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if sum(i.file_size for i in z.infolist()) > 25 * MAX_UPLOAD:
                    raise HTTPException(413, "Spreadsheet is too large")
            sheet = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active
            rows = sheet.iter_rows(values_only=True)
            header = [str(h or "").strip() for h in next(rows, [])]
            out = []
            for row in rows:
                if any(v not in (None, "") for v in row):
                    out.append({h: _cell(v) for h, v in zip(header, row) if h})
                if len(out) > MAX_ROWS:
                    break
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422, "Could not read this Excel file")
        return out
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV files must be saved as UTF-8")
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        out.append({(k or "").strip(): (v or "").strip() for k, v in row.items() if k})
        if len(out) > MAX_ROWS:
            break
    return out


def _cell(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "date") and callable(value.date):
        return value.date().isoformat()
    if isinstance(value, float):
        return f"{value:.2f}" if value != int(value) else str(int(value))
    return str(value).strip()


DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d-%b-%y", "%d/%m/%y")
AMOUNTS = ("total", "taxable_amount", "amount", "tax1_amount", "tax2_amount", "tax3_amount")


def _tidy(name: str, value: str) -> str:
    """Accept the way people usually type dates (day first) and amounts."""
    if name == "date":
        for pattern in DATE_FORMATS:
            try:
                return datetime.strptime(value, pattern).date().isoformat()
            except ValueError:
                pass
    if name in AMOUNTS:
        return value.replace(",", "").replace("\u20b9", "").strip()
    return value


def row_to_data(txn_type: str, row: dict, field_map: dict) -> dict:
    """Build a transaction from a flat row. field_map is {our field: their column, or "=same for every row"}."""
    def get(name):
        column = field_map.get(name, name)
        value = column[1:] if column.startswith("=") else row.get(column)
        if value in (None, ""):
            return None
        return _tidy(name, value) if isinstance(value, str) else value

    # Without an id column, the bill number or else the row's own content identifies it, so a second upload
    # of the same file is recognised.
    data = {"external_id": get("external_id") or get("voucher_number")
            or "row-" + sha256(json.dumps(row, sort_keys=True, default=str))[:24]}
    if txn_type == "ledger":
        for f in ("name", "group", "gstin", "state", "address", "email", "phone"):
            if get(f) is not None:
                data[f] = get(f)
        return data
    for f in ("date", "party", "voucher_number", "narration"):
        if get(f) is not None:
            data[f] = get(f)
    if txn_type == "sales_invoice":
        taxes = [{"tax": name, "amount": amount} for i in (1, 2, 3)
                 if (name := get(f"tax{i}")) is not None
                 and (amount := get(f"tax{i}_amount")) not in (None, "0", "0.00")]
        total, taxable = get("total"), get("taxable_amount")
        try:  # either figure can be worked out from the other and the taxes
            tax_sum = sum(Decimal(str(t["amount"])) for t in taxes)
            if taxable is None and total is not None:
                taxable = str(Decimal(str(total)) - tax_sum)
            if total is None and taxable is not None:
                total = str(Decimal(str(taxable)) + tax_sum)
        except InvalidOperation:
            pass
        data["total"] = total
        data["lines"] = [{"account": get("sales_account"), "amount": taxable}]
        data["taxes"] = taxes
    else:
        data["account"] = get("account")
        data["amount"] = get("amount")
        if get("reference") is not None:
            data["allocations"] = [{"type": "against", "reference": get("reference"), "amount": get("amount")}]
    return data


def _read_upload(file: UploadFile) -> list[dict]:
    raw = file.file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Files up to 2 MB are supported")
    rows = read_table(file.filename or "", raw)
    if len(rows) > MAX_ROWS:
        raise HTTPException(413, f"Import at most {MAX_ROWS} rows at a time")
    return rows


@router.post("/import/columns")
def import_columns(file: UploadFile = File(...), m: Member = Depends(require("accounting"))):
    rate_limit(f"columns:{m.org_id}", 30)
    rows = _read_upload(file)
    if not rows:
        raise HTTPException(422, "The file has headings but no rows, or is empty")
    return {"columns": [c for c in rows[0] if c], "total": len(rows)}


@router.post("/import")
def import_file(dry_run: bool = Form(False), company_id: str = Form(...), type: models.TxnType = Form(...), field_map: str = Form("{}"),
                file: UploadFile = File(...), m: Member = Depends(require("accounting"))):
    rate_limit(f"{'preview' if dry_run else 'import'}:{m.org_id}", 30 if dry_run else 10)
    try:
        mapping = json.loads(field_map)
        assert isinstance(mapping, dict) and all(isinstance(v, str) for v in mapping.values())
    except (ValueError, AssertionError):
        raise HTTPException(422, "Column mapping is not valid")
    rows = _read_upload(file)
    results = []
    seen: dict[str, int] = {}
    for number, row in enumerate(rows, start=2):
        try:
            data = row_to_data(type, row, mapping)
            # Two identical rows in one file are two entries, not a duplicate.
            if data["external_id"].startswith("row-"):
                seen[data["external_id"]] = seen.get(data["external_id"], 0) + 1
                if seen[data["external_id"]] > 1:
                    data["external_id"] += f"-{seen[data['external_id']]}"
            if dry_run:
                checked = engine.validate(type, data).model_dump(mode="json")
                results.append({"row": number, "ok": True, "data": checked})
                continue
            with db.tx(m.org_id) as conn:  # one transaction per row, so good rows are kept
                txn, created = engine.submit(conn, m.org_id, company_id, type, data,
                                             source="import", actor=_actor(m))
            results.append({"row": number, "ok": True, "id": str(txn["id"]), "status": txn["status"],
                            "duplicate": not created})
        except HTTPException as e:
            results.append({"row": number, "ok": False, "error": e.detail})
    return {"total": len(rows), "accepted": sum(r["ok"] for r in results), "results": results}


# --- Reconciliation -------------------------------------------------------------
class ReconcileIn(BaseModel):
    start: date
    end: date


@router.post("/companies/{company_id}/reconcile", status_code=202)
def reconcile(company_id: str, body: ReconcileIn, m: Member = Depends(require("accounting"))):
    with db.tx(m.org_id) as conn:
        job_id = engine.request_reconcile(conn, m.org_id, company_id, body.start, body.end, _actor(m))
    return {"job_id": job_id}


@router.get("/reconciliations")
def reconciliations(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, "SELECT j.id, j.status, j.data->>'from' AS \"from\", j.data->>'to' AS \"to\", "
                             "j.data->>'company' AS company, j.result, j.created_at FROM connector_jobs j "
                             "WHERE j.kind = 'reconcile' ORDER BY j.created_at DESC LIMIT 20")


# --- API keys -------------------------------------------------------------------
class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1)
    expires_days: int | None = Field(None, ge=1, le=730)


@router.get("/api-keys")
def api_keys(m: Member = Depends(require("develop"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, "SELECT id, name, prefix, scopes, created_at, expires_at, revoked_at, last_used_at "
                             "FROM api_keys ORDER BY created_at DESC")


def _issue_key(conn, org_id, name, scopes, expires_days):
    token = new_token("utk")
    row = db.one(conn, "INSERT INTO api_keys (org_id, name, prefix, key_hash, scopes, expires_at) "
                       "VALUES (%s,%s,%s,%s,%s, CASE WHEN %s::int IS NULL THEN NULL "
                       "ELSE now() + make_interval(days => %s::int) END) RETURNING id",
                 (org_id, name, token[:10], sha256(token), scopes, expires_days, expires_days))
    return row["id"], token


@router.post("/api-keys", status_code=201)
def create_key(body: KeyIn, m: Member = Depends(require("develop"))):
    if not set(body.scopes) <= SCOPES:
        raise HTTPException(422, f"Scopes must be among {sorted(SCOPES)}")
    with db.tx(m.org_id) as conn:
        key_id, token = _issue_key(conn, m.org_id, body.name, body.scopes, body.expires_days)
        audit(conn, m.org_id, *_actor(m), "api_key.created", key_id, scopes=body.scopes)
    return {"id": key_id, "key": token}


@router.post("/api-keys/{key_id}/rotate")
def rotate_key(key_id: str, m: Member = Depends(require("develop"))):
    """Issue a replacement; the old key keeps working for 24 hours."""
    with db.tx(m.org_id) as conn:
        old = _found(db.one(conn, "SELECT * FROM api_keys WHERE id::text = %s AND revoked_at IS NULL FOR UPDATE",
                            (key_id,)))
        new_id, token = _issue_key(conn, m.org_id, old["name"], old["scopes"], None)
        conn.execute("UPDATE api_keys SET expires_at = LEAST(coalesce(expires_at, 'infinity'), "
                     "now() + interval '24 hours') WHERE id = %s", (old["id"],))
        audit(conn, m.org_id, *_actor(m), "api_key.rotated", key_id, replacement=new_id)
    return {"id": new_id, "key": token}


@router.post("/api-keys/{key_id}/revoke")
def revoke_key(key_id: str, m: Member = Depends(require("develop"))):
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, "UPDATE api_keys SET revoked_at = now() WHERE id::text = %s AND revoked_at IS NULL "
                            "RETURNING id", (key_id,)))
        audit(conn, m.org_id, *_actor(m), "api_key.revoked", key_id)
    return {"ok": True}


# --- Webhooks (outbound) and inbound sources -------------------------------------
class WebhookIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    events: list[str] = Field(min_length=1)


@router.get("/webhooks")
def list_webhooks(m: Member = Depends(require("develop"))):
    with db.tx(m.org_id) as conn:
        return {"webhooks": db.many(conn, "SELECT id, url, events, active, created_at FROM webhooks ORDER BY created_at"),
                "deliveries": db.many(conn, "SELECT id, event, status, attempts, last_error, created_at "
                                            "FROM webhook_deliveries ORDER BY created_at DESC LIMIT 20")}


@router.post("/webhooks", status_code=201)
def create_webhook(body: WebhookIn, m: Member = Depends(require("develop"))):
    if not set(body.events) <= EVENTS:
        raise HTTPException(422, f"Events must be among {sorted(EVENTS)}")
    try:
        webhooks.resolve_public(body.url)
    except ValueError as e:
        raise HTTPException(422, str(e))
    secret = new_token("whsec")
    with db.tx(m.org_id) as conn:
        row = db.one(conn, "INSERT INTO webhooks (org_id, url, secret, events) VALUES (%s,%s,%s,%s) RETURNING id",
                     (m.org_id, body.url, secret, body.events))
        audit(conn, m.org_id, *_actor(m), "webhook.created", row["id"], url=body.url)
    return {"id": row["id"], "secret": secret}


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: str, m: Member = Depends(require("develop"))):
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, "DELETE FROM webhooks WHERE id::text = %s RETURNING id", (webhook_id,)))
        audit(conn, m.org_id, *_actor(m), "webhook.deleted", webhook_id)
    return {"ok": True}


class SourceIn(BaseModel):
    company_id: str
    name: str = Field(min_length=1, max_length=80)
    type: models.TxnType
    field_map: dict[str, str] = {}


@router.get("/inbound-sources")
def inbound_sources(m: Member = Depends(require("develop"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, "SELECT id, company_id, name, type, field_map, active FROM inbound_sources ORDER BY name")


@router.post("/inbound-sources", status_code=201)
def create_source(body: SourceIn, m: Member = Depends(require("manage"))):
    secret = new_token("insec")
    with db.tx(m.org_id) as conn:
        company = _found(db.one(conn, "SELECT id FROM tally_companies WHERE id::text = %s", (body.company_id,)))
        row = db.one(conn, "INSERT INTO inbound_sources (org_id, company_id, name, type, field_map, secret) "
                           "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                     (m.org_id, company["id"], body.name, body.type, json.dumps(body.field_map), secret))
        audit(conn, m.org_id, *_actor(m), "inbound_source.created", row["id"])
    return {"id": row["id"], "secret": secret, "path": f"/api/inbound/{row['id']}"}


@router.delete("/inbound-sources/{source_id}")
def delete_source(source_id: str, m: Member = Depends(require("manage"))):
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, "DELETE FROM inbound_sources WHERE id::text = %s RETURNING id", (source_id,)))
        audit(conn, m.org_id, *_actor(m), "inbound_source.deleted", source_id)
    return {"ok": True}


# --- Team ------------------------------------------------------------------------
class InviteIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    role: Literal["admin", "accountant", "developer", "viewer"]


class AcceptIn(BaseModel):
    token: str


class RoleIn(BaseModel):
    role: Literal["admin", "accountant", "developer", "viewer"]


@router.get("/team")
def team(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        return {"members": db.many(conn, "SELECT user_id, email, role, created_at FROM memberships ORDER BY created_at"),
                "invitations": db.many(conn, "SELECT id, email, role, expires_at FROM invitations "
                                             "WHERE accepted_at IS NULL AND expires_at > now()")}


@router.post("/team/invitations", status_code=201)
def invite(body: InviteIn, m: Member = Depends(require("team"))):
    token = new_token("inv")
    with db.tx(m.org_id) as conn:
        cap = db.one(conn, "SELECT p.max_members AS cap, (SELECT count(*) FROM memberships) AS used "
                           "FROM organisations o JOIN plans p ON p.code = o.plan_code WHERE o.id = %s", (m.org_id,))
        if cap["used"] >= cap["cap"]:
            raise HTTPException(402, "Your plan's team size limit has been reached")
        conn.execute("INSERT INTO invitations (org_id, email, role, token_hash, expires_at) "
                     "VALUES (%s,%s,%s,%s, now() + interval '7 days')",
                     (m.org_id, body.email.lower(), body.role, sha256(token)))
        audit(conn, m.org_id, *_actor(m), "team.invited", body.email.lower(), role=body.role)
    return {"token": token}


@router.post("/invitations/accept")
def accept(body: AcceptIn, user: User = Depends(current_user)):
    with db.tx(system=True) as conn:
        inv = db.one(conn, "SELECT * FROM invitations WHERE token_hash = %s AND accepted_at IS NULL "
                           "AND expires_at > now() FOR UPDATE", (sha256(body.token),))
        if not inv or inv["email"] != user.email:
            raise HTTPException(404, "This invitation is not valid for your account")
        conn.execute("INSERT INTO memberships (org_id, user_id, email, role) VALUES (%s,%s,%s,%s) "
                     "ON CONFLICT DO NOTHING", (inv["org_id"], user.id, user.email, inv["role"]))
        conn.execute("UPDATE invitations SET accepted_at = now() WHERE id = %s", (inv["id"],))
        audit(conn, inv["org_id"], "user", user.id, "team.joined", user.id)
    return {"org_id": inv["org_id"]}


@router.patch("/team/{user_id}")
def change_role(user_id: str, body: RoleIn, m: Member = Depends(require("team"))):
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, "UPDATE memberships SET role = %s WHERE user_id::text = %s AND role <> 'owner' "
                            "RETURNING user_id", (body.role, user_id)))
        audit(conn, m.org_id, *_actor(m), "team.role_changed", user_id, role=body.role)
    return {"ok": True}


@router.delete("/team/{user_id}")
def remove_member(user_id: str, m: Member = Depends(require("team"))):
    with db.tx(m.org_id) as conn:
        _found(db.one(conn, "DELETE FROM memberships WHERE user_id::text = %s AND role <> 'owner' RETURNING user_id",
                      (user_id,)))
        audit(conn, m.org_id, *_actor(m), "team.removed", user_id)
    return {"ok": True}


# --- Subscription, settings, support, audit ---------------------------------------
@router.get("/subscription")
def subscription(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        org = _found(db.one(conn, "SELECT plan_code, retention_days FROM organisations WHERE id = %s", (m.org_id,)))
        usage = db.one(conn, "SELECT (SELECT count(*) FROM transactions WHERE created_at >= date_trunc('month', now())) "
                             "AS transactions, (SELECT count(*) FROM tally_companies) AS companies, "
                             "(SELECT count(*) FROM memberships) AS members, "
                             "(SELECT coalesce(sum(calls),0) FROM api_usage WHERE day >= %s) AS api_calls",
                       (date.today() - timedelta(days=30),))
        plans = db.many(conn, "SELECT * FROM plans ORDER BY max_txn_per_month")
    return {"plan": org["plan_code"], "retention_days": org["retention_days"], "usage": usage, "plans": plans}


class SettingsIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    retention_days: int = Field(ge=7, le=3650)


@router.patch("/settings")
def settings_update(body: SettingsIn, m: Member = Depends(require("manage"))):
    with db.tx(m.org_id) as conn:
        conn.execute("UPDATE organisations SET name = %s, retention_days = %s WHERE id = %s",
                     (body.name, body.retention_days, m.org_id))
        audit(conn, m.org_id, *_actor(m), "organisation.settings_changed", m.org_id, **body.model_dump())
    return {"ok": True}


class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=150)
    message: str = Field(min_length=3, max_length=5000)


@router.get("/support")
def tickets(m: Member = Depends(require("read"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, "SELECT id, subject, message, reply, status, created_at FROM support_tickets "
                             "ORDER BY created_at DESC LIMIT 50")


@router.post("/support", status_code=201)
def open_ticket(body: TicketIn, m: Member = Depends(require("read"))):
    rate_limit(f"support:{m.org_id}", 5)
    with db.tx(m.org_id) as conn:
        return db.one(conn, "INSERT INTO support_tickets (org_id, created_by, subject, message) "
                            "VALUES (%s,%s,%s,%s) RETURNING id", (m.org_id, m.user.id, body.subject, body.message))


@router.get("/audit")
def audit_log(m: Member = Depends(require("team"))):
    with db.tx(m.org_id) as conn:
        return db.many(conn, "SELECT at, actor_type, actor_id, action, target, detail FROM audit_logs "
                             "ORDER BY id DESC LIMIT 200")


@router.get("/connector-download")
def connector_download(m: Member = Depends(require("manage"))):
    """Tells the UI whether a built installer is being served."""
    return Response(content=json.dumps({"url": "/downloads/UniMiskTallyConnector-Setup.exe",
                                        "version": CONNECTOR_LATEST_VERSION}), media_type="application/json")
