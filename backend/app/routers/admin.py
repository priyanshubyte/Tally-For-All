"""UniMisk super admin API. Every call is audited by the platform_admin dependency.

Deliberately exposes operational metadata only: never transaction payloads or ledger names."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import db
from ..config import CONNECTOR_LATEST_VERSION, ONLINE_SECONDS
from ..core import User, _valkey, audit, platform_admin

router = APIRouter(prefix="/api/admin", tags=["super admin"], dependencies=[Depends(platform_admin)])


def query(sql: str, params=()):
    with db.tx(system=True) as conn:
        return db.many(conn, sql, params)


@router.get("/overview")
def overview():
    totals = query(f"""SELECT
        (SELECT count(*) FROM organisations) AS organisations,
        (SELECT count(*) FROM tally_companies WHERE active) AS active_companies,
        (SELECT count(*) FROM connectors WHERE revoked_at IS NULL) AS connectors,
        (SELECT count(*) FROM connectors WHERE revoked_at IS NULL
            AND last_seen_at > now() - interval '{ONLINE_SECONDS} seconds') AS connectors_online,
        (SELECT count(*) FROM transactions WHERE status = 'succeeded') AS succeeded,
        (SELECT count(*) FROM transactions WHERE status = 'failed') AS failed,
        (SELECT count(*) FROM connector_jobs WHERE status IN ('queued','leased')) AS backlog,
        (SELECT count(*) FROM webhook_deliveries WHERE status = 'failed') AS failed_webhooks,
        (SELECT count(*) FROM support_tickets WHERE status = 'open') AS open_tickets""")[0]
    alerts = []
    offline = query(f"""SELECT o.name, c.machine_name, c.last_seen_at FROM connectors c
        JOIN organisations o ON o.id = c.org_id WHERE c.revoked_at IS NULL
        AND (c.last_seen_at IS NULL OR c.last_seen_at < now() - interval '15 minutes') LIMIT 50""")
    alerts += [{"level": "warning", "text": f"{r['name']}: connector on {r['machine_name']} is offline"}
               for r in offline]
    if totals["failed"]:
        alerts.append({"level": "error", "text": f"{totals['failed']} failed transactions across customers"})
    try:
        _valkey.ping()
        queue_ok = True
    except Exception:
        queue_ok = False
        alerts.append({"level": "error", "text": "Valkey is unreachable"})
    return {"totals": totals, "alerts": alerts, "health": {"database": True, "valkey": queue_ok}}


@router.get("/organisations")
def organisations():
    return query("""SELECT o.id, o.name, o.status, o.plan_code, o.created_at,
        (SELECT email FROM memberships m WHERE m.org_id = o.id AND role = 'owner' LIMIT 1) AS owner,
        (SELECT count(*) FROM tally_companies c WHERE c.org_id = o.id) AS companies,
        (SELECT count(*) FROM transactions t WHERE t.org_id = o.id) AS transactions,
        (SELECT coalesce(sum(calls),0) FROM api_usage u WHERE u.org_id = o.id
            AND u.day > current_date - 30) AS api_calls_30d
        FROM organisations o ORDER BY o.created_at DESC LIMIT 500""")


class OrgUpdate(BaseModel):
    status: Literal["active", "suspended"] | None = None
    plan_code: Literal["trial", "standard", "business"] | None = None


@router.patch("/organisations/{org_id}")
def update_org(org_id: str, body: OrgUpdate, user: User = Depends(platform_admin)):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "Nothing to change")
    columns = ", ".join(f"{k} = %s" for k in changes)
    with db.tx(system=True) as conn:
        if not db.one(conn, f"UPDATE organisations SET {columns} WHERE id::text = %s RETURNING id",
                      (*changes.values(), org_id)):
            raise HTTPException(404, "Not found")
        audit(conn, org_id, "platform_admin", user.id, "admin.organisation_changed", org_id, **changes)
    return {"ok": True}


@router.get("/connectors")
def connectors():
    rows = query(f"""SELECT c.id, o.name AS organisation, c.machine_name, c.version, c.last_seen_at,
        c.tally_reachable, c.queue_depth, c.revoked_at,
        (c.revoked_at IS NULL AND c.last_seen_at > now() - interval '{ONLINE_SECONDS} seconds') AS online
        FROM connectors c JOIN organisations o ON o.id = c.org_id ORDER BY c.created_at DESC LIMIT 500""")
    return {"latest_version": CONNECTOR_LATEST_VERSION, "connectors": rows}


@router.get("/failures")
def failures():
    return query("""SELECT t.id, o.name AS organisation, t.type, t.error_code, t.attempts, t.updated_at
        FROM transactions t JOIN organisations o ON o.id = t.org_id WHERE t.status = 'failed'
        ORDER BY t.updated_at DESC LIMIT 200""")


@router.get("/usage")
def usage():
    return query("SELECT day, sum(calls) AS calls FROM api_usage WHERE day > current_date - 30 "
                 "GROUP BY day ORDER BY day DESC")


@router.get("/plans")
def plans():
    return query("SELECT * FROM plans ORDER BY max_txn_per_month")


@router.get("/audit")
def audit_log(limit: int = 200):
    return query("""SELECT a.at, o.name AS organisation, a.actor_type, a.actor_id, a.action, a.target
        FROM audit_logs a LEFT JOIN organisations o ON o.id = a.org_id ORDER BY a.id DESC LIMIT %s""",
                 (max(1, min(limit, 500)),))


@router.get("/support")
def support():
    return query("""SELECT s.id, o.name AS organisation, s.subject, s.message, s.reply, s.status, s.created_at
        FROM support_tickets s JOIN organisations o ON o.id = s.org_id ORDER BY s.created_at DESC LIMIT 200""")


class ReplyIn(BaseModel):
    reply: str = Field(min_length=1, max_length=5000)
    status: Literal["answered", "closed"] = "answered"


@router.post("/support/{ticket_id}")
def reply(ticket_id: str, body: ReplyIn, user: User = Depends(platform_admin)):
    with db.tx(system=True) as conn:
        row = db.one(conn, "UPDATE support_tickets SET reply = %s, status = %s WHERE id::text = %s RETURNING org_id",
                     (body.reply, body.status, ticket_id))
        if not row:
            raise HTTPException(404, "Not found")
        audit(conn, row["org_id"], "platform_admin", user.id, "admin.ticket_replied", ticket_id)
    return {"ok": True}
