"""Public REST API (scoped API keys), connector protocol and inbound webhooks."""
import hmac
import json
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db, engine, models, webhooks
from ..config import settings
from ..core import (ApiClient, Connector, api_client, audit, client_ip, connector_auth, new_token, rate_limit,
                    sha256)
from .portal import ReconcileIn, row_to_data

api = APIRouter(prefix="/api/v1", tags=["public API"])
connector = APIRouter(prefix="/api/connector", tags=["connector protocol"])
inbound = APIRouter(prefix="/api/inbound", tags=["inbound webhooks"])


# --- Public API -----------------------------------------------------------------
@api.get("/companies")
def companies(c: ApiClient = Depends(api_client("transactions:read"))):
    with db.tx(c.org_id) as conn:
        return db.many(conn, "SELECT id, name, modules, active FROM tally_companies ORDER BY name")


@api.get("/companies/{company_id}/ledgers")
def ledgers(company_id: str, c: ApiClient = Depends(api_client("ledgers:read"))):
    with db.tx(c.org_id) as conn:
        return db.many(conn, "SELECT name, parent FROM tally_ledgers WHERE company_id::text = %s ORDER BY name",
                       (company_id,))


def _submit(c: ApiClient, company_id: str, txn_type: str, body: models.Base):
    with db.tx(c.org_id) as conn:
        txn, created = engine.submit(conn, c.org_id, company_id, txn_type, body.model_dump(mode="json"),
                                     source="api", actor=("api_key", c.key_id))
    return {**engine.public_txn(txn), "duplicate": not created}


def _add_submit_route(path: str, txn_type: str, model):
    def endpoint(company_id: str, body: model, c: ApiClient = Depends(api_client("transactions:write"))):
        return _submit(c, company_id, txn_type, body)

    api.add_api_route(f"/companies/{{company_id}}/{path}", endpoint, methods=["POST"], status_code=202,
                      name=f"create_{txn_type}", summary=f"Create a {txn_type.replace('_', ' ')} (idempotent)")


_add_submit_route("ledgers", "ledger", models.Ledger)
_add_submit_route("sales-invoices", "sales_invoice", models.SalesInvoice)
_add_submit_route("receipts", "receipt", models.Receipt)
_add_submit_route("payments", "payment", models.Payment)


@api.get("/transactions/{txn_id}")
def transaction(txn_id: str, c: ApiClient = Depends(api_client("transactions:read"))):
    with db.tx(c.org_id) as conn:
        txn = db.one(conn, "SELECT * FROM transactions WHERE id::text = %s", (txn_id,))
    if not txn:
        raise HTTPException(404, "Transaction not found")
    return engine.public_txn(txn)


@api.get("/transactions")
def transactions(external_id: str | None = None, limit: int = 50,
                 c: ApiClient = Depends(api_client("transactions:read"))):
    with db.tx(c.org_id) as conn:
        rows = db.many(conn, "SELECT * FROM transactions WHERE (%s::text IS NULL OR external_id = %s) "
                             "ORDER BY created_at DESC LIMIT %s", (external_id, external_id, max(1, min(limit, 200))))
    return [engine.public_txn(t) for t in rows]


@api.post("/companies/{company_id}/reconcile", status_code=202)
def reconcile(company_id: str, body: ReconcileIn, c: ApiClient = Depends(api_client("reconcile"))):
    with db.tx(c.org_id) as conn:
        return {"job_id": engine.request_reconcile(conn, c.org_id, company_id, body.start, body.end,
                                                   ("api_key", c.key_id))}


@api.get("/reconciliations/{job_id}")
def reconciliation(job_id: str, c: ApiClient = Depends(api_client("reconcile"))):
    with db.tx(c.org_id) as conn:
        job = db.one(conn, "SELECT id, status, result FROM connector_jobs WHERE id::text = %s AND kind = 'reconcile'",
                     (job_id,))
    if not job:
        raise HTTPException(404, "Reconciliation not found")
    return job


# --- Connector protocol -----------------------------------------------------------
class PairIn(BaseModel):
    code: str = Field(min_length=8, max_length=40)
    machine_name: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=30)


class Company(BaseModel):
    name: str = Field(max_length=200)
    guid: str = Field("", max_length=100)


class HeartbeatIn(BaseModel):
    version: str = Field(max_length=30)
    tally_reachable: bool
    tally_message: str | None = Field(None, max_length=300)
    companies: list[Company] = Field(default_factory=list, max_length=200)
    queue_depth: int = Field(0, ge=0)


class ResultIn(BaseModel):
    ok: bool
    retryable: bool = False
    verified: bool = False
    message: str | None = Field(None, max_length=500)
    error_code: str | None = Field(None, max_length=60)
    voucher_id: str | None = Field(None, max_length=100)
    data: dict | None = None


@connector.post("/pair")
def pair(body: PairIn, request: Request):
    rate_limit(f"pair:{client_ip(request)}", settings.pair_limit_per_minute)
    token = new_token("utc")
    with db.tx(system=True) as conn:
        # The UPDATE is atomic, so a code can only ever be used once.
        code = db.one(conn, "UPDATE pairing_codes SET used_at = now() WHERE code_hash = %s AND used_at IS NULL "
                            "AND expires_at > now() RETURNING org_id",
                      (sha256(body.code.strip().upper()),))
        if not code:
            raise HTTPException(400, "That pairing code is wrong, already used or expired")
        row = db.one(conn, "INSERT INTO connectors (org_id, machine_name, version, token_hash) "
                           "VALUES (%s,%s,%s,%s) RETURNING id",
                     (code["org_id"], body.machine_name, body.version, sha256(token)))
        # Installing again on the same computer replaces the old link and keeps its companies and queue.
        old = [r["id"] for r in db.many(conn, "SELECT id FROM connectors WHERE org_id = %s AND machine_name = %s "
                                              "AND id <> %s AND revoked_at IS NULL ORDER BY created_at DESC",
                                        (code["org_id"], body.machine_name, row["id"]))]
        if old:
            for table in ("tally_companies", "connector_jobs"):  # newest old link only; names stay unique
                conn.execute(f"UPDATE {table} SET connector_id = %s WHERE connector_id = %s", (row["id"], old[0]))
            conn.execute("UPDATE connectors SET revoked_at = now() WHERE id = ANY(%s)", (old,))
        audit(conn, code["org_id"], "connector", row["id"], "connector.paired", row["id"], machine=body.machine_name)
    return {"connector_id": row["id"], "token": token}


@connector.post("/heartbeat")
def heartbeat(body: HeartbeatIn, k: Connector = Depends(connector_auth)):
    with db.tx(k.org_id) as conn:
        conn.execute("UPDATE connectors SET version = %s, tally_reachable = %s, tally_message = %s, "
                     "open_companies = %s, queue_depth = %s, last_seen_at = now() WHERE id = %s",
                     (body.version, body.tally_reachable, body.tally_message,
                      json.dumps([c.model_dump() for c in body.companies]), body.queue_depth, k.id))
    return {"ok": True}


@connector.get("/jobs")
def jobs(k: Connector = Depends(connector_auth)):
    with db.tx(k.org_id) as conn:
        return {"jobs": engine.lease_jobs(conn, k.id)}


@connector.post("/jobs/{job_id}/result")
def result(job_id: str, body: ResultIn, k: Connector = Depends(connector_auth)):
    with db.tx(k.org_id) as conn:
        engine.complete_job(conn, k, job_id, body.ok, body.retryable, body.message, body.error_code,
                            body.voucher_id, body.verified, body.data)
    return {"ok": True}


@connector.post("/unpair")
def unpair(k: Connector = Depends(connector_auth)):
    with db.tx(k.org_id) as conn:
        conn.execute("UPDATE connectors SET revoked_at = now() WHERE id = %s", (k.id,))
        conn.execute("UPDATE tally_companies SET active = false WHERE connector_id = %s", (k.id,))
        audit(conn, k.org_id, "connector", k.id, "connector.unpaired", k.id)
    return {"ok": True}


# --- Inbound webhooks ---------------------------------------------------------------
@inbound.post("/{source_id}", status_code=202)
async def receive(source_id: str, request: Request, x_timestamp: str = Header(...), x_signature: str = Header(...)):
    """Signature: hex HMAC-SHA256 of "<unix timestamp>.<raw body>" using the source secret."""
    from starlette.concurrency import run_in_threadpool
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > 100_000:
            raise HTTPException(413, "Payload too large")
    return await run_in_threadpool(_receive, source_id, raw, x_timestamp, x_signature, client_ip(request))


def _receive(source_id: str, raw: bytes, ts: str, signature: str, ip: str):
    rate_limit(f"inbound:{ip}")
    with db.tx(system=True) as conn:
        source = db.one(conn, "SELECT s.* FROM inbound_sources s JOIN organisations o ON o.id = s.org_id "
                              "WHERE s.id::text = %s AND s.active AND o.status = 'active'", (source_id,))
    if (not source or not ts.isdigit() or abs(time.time() - int(ts)) > 300
            or not hmac.compare_digest(webhooks.sign(source["secret"], ts, raw).encode(), signature.encode())):
        raise HTTPException(401, "Invalid signature")
    try:
        body = json.loads(raw)
        assert isinstance(body, dict)
    except (ValueError, AssertionError):
        raise HTTPException(422, "Send a JSON object")
    # Either the standard format, or a flat object translated through the field map.
    data = row_to_data(source["type"], body, source["field_map"]) if source["field_map"] else body
    with db.tx(source["org_id"]) as conn:
        txn, created = engine.submit(conn, source["org_id"], source["company_id"], source["type"], data,
                                     source="webhook", actor=("inbound", source["id"]))
    return {"id": txn["id"], "status": txn["status"], "duplicate": not created}
