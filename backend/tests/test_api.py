"""SIMULATED backend tests: real PostgreSQL and Valkey; the connector is played by the test itself."""
import hashlib
import hmac
import io
import json
import os
import time
import uuid

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db, tasks, webhooks
from app.main import app

client = TestClient(app)


def user(email=None):
    uid = str(uuid.uuid4())
    token = jwt.encode({"sub": uid, "email": email or f"{uid}@test.local", "aud": "authenticated",
                        "exp": int(time.time()) + 3600}, os.environ["JWT_SECRET"], algorithm="HS256")
    return {"id": uid, "auth": {"Authorization": f"Bearer {token}"}}


class Tenant:
    """An organisation with a paired connector and one company whose ledgers are loaded."""

    def __init__(self, activate=True, require_approval=False):
        self.user = user()
        org = self.ok(client.post("/api/portal/organisations", json={"name": "Org"}, headers=self.user["auth"]))
        self.org = org["id"]
        self.h = {**self.user["auth"], "X-Org-Id": self.org}
        self.code = self.ok(self.post("/api/portal/pairing-codes"))["code"]
        paired = self.ok(client.post("/api/connector/pair",
                                     json={"code": self.code, "machine_name": "PC", "version": "0.1.0"}))
        self.connector_id = paired["connector_id"]
        self.k = {"Authorization": f"Bearer {paired['token']}"}
        self.ok(client.post("/api/connector/heartbeat", headers=self.k, json={
            "version": "0.1.0", "tally_reachable": True, "companies": [{"name": "Test Co"}]}))
        self.company = self.ok(self.post("/api/portal/companies",
                                         {"connector_id": self.connector_id, "name": "Test Co"}))["id"]
        job = self.jobs()[0]
        assert job["kind"] == "list_ledgers"
        self.result(job["id"], data={"ledgers": [
            {"name": n, "parent": p} for n, p in [("Acme", "Sundry Debtors"), ("Sales", "Sales Accounts"),
                                                  ("CGST", "Duties & Taxes"), ("HDFC", "Bank Accounts")]]})
        self.ok(client.patch(f"/api/portal/companies/{self.company}", headers=self.h,
                             json={"active": activate, "require_approval": require_approval}))

    @staticmethod
    def ok(response):
        assert response.status_code < 300, (response.status_code, response.text)
        return response.json()

    def post(self, path, body=None):
        return client.post(path, headers=self.h, json=body)

    def get(self, path):
        return self.ok(client.get(path, headers=self.h))

    def jobs(self):
        return self.ok(client.get("/api/connector/jobs", headers=self.k))["jobs"]

    def result(self, job_id, ok=True, **extra):
        return self.ok(client.post(f"/api/connector/jobs/{job_id}/result", headers=self.k,
                                   json={"ok": ok, **extra}))

    def key(self, scopes=("transactions:write", "transactions:read", "ledgers:read", "reconcile")):
        made = self.ok(self.post("/api/portal/api-keys", {"name": "k", "scopes": list(scopes)}))
        return made["id"], {"Authorization": f"Bearer {made['key']}"}

    def map_all(self):
        self.ok(client.put(f"/api/portal/companies/{self.company}/mappings", headers=self.h, json=[
            {"kind": "party", "source_key": "Acme", "target": "Acme"},
            {"kind": "sales_account", "source_key": "sales", "target": "Sales"},
            {"kind": "tax", "source_key": "CGST", "target": "CGST"},
            {"kind": "bank_cash", "source_key": "bank", "target": "HDFC"}]))


def invoice(ext="INV-1", **over):
    return {"external_id": ext, "date": "2026-04-01", "party": "Acme",
            "lines": [{"account": "sales", "amount": "1000.00"}], "taxes": [{"tax": "CGST", "amount": "90.00"}],
            "total": "1090.00", **over}


def submit(t, headers, body, path="sales-invoices"):
    return client.post(f"/api/v1/companies/{t.company}/{path}", headers=headers, json=body)


def test_health_and_authentication_required():
    assert client.get("/api/health").status_code == 200
    for path in ("/api/portal/me", "/api/v1/companies", "/api/connector/jobs", "/api/admin/overview"):
        assert client.get(path).status_code == 401, path
    forged = jwt.encode({"sub": "x", "aud": "authenticated", "exp": time.time() + 60}, "y" * 40, algorithm="HS256")
    assert client.get("/api/portal/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_tenants_cannot_reach_each_other():
    a, b = Tenant(), Tenant()
    _, a_key = a.key()
    _, b_key = b.key()
    a.map_all()
    txn = a.ok(submit(a, a_key, invoice()))
    assert client.get(f"/api/v1/transactions/{txn['id']}", headers=b_key).status_code == 404
    assert submit(a, b_key, invoice("X")).status_code == 404
    assert client.get(f"/api/v1/companies/{a.company}/ledgers", headers=b_key).json() == []
    # A user cannot claim another organisation through the header.
    assert client.get("/api/portal/overview", headers={**b.user["auth"], "X-Org-Id": a.org}).status_code == 404
    assert b.get("/api/portal/transactions") == []
    # B's connector sees none of A's work and cannot report on it.
    job = a.jobs()[0]
    assert b.jobs() == []
    assert client.post(f"/api/connector/jobs/{job['id']}/result", headers=b.k, json={"ok": True}).status_code == 404


def test_row_level_security_and_immutable_audit():
    Tenant()
    with db.tx() as conn:  # no tenant selected
        for table in ("transactions", "connectors", "api_keys", "organisations", "audit_logs"):
            assert db.one(conn, f"SELECT count(*) AS n FROM {table}")["n"] == 0, table
    for statement in ("DELETE FROM audit_logs", "UPDATE audit_logs SET action = 'x'"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.tx(system=True) as conn:
            conn.execute(statement)
        # Even the database owner is stopped by the trigger.
        with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"]) as owner, pytest.raises(psycopg.errors.RaiseException):
            owner.execute(statement.replace("audit_logs", "tally.audit_logs"))


def test_pairing_code_is_single_use_and_connector_can_be_revoked():
    t = Tenant()
    again = client.post("/api/connector/pair", json={"code": t.code, "machine_name": "evil", "version": "1"})
    assert again.status_code == 400
    t.ok(t.post(f"/api/portal/connectors/{t.connector_id}/revoke"))
    assert client.get("/api/connector/jobs", headers=t.k).status_code == 401
    assert t.get("/api/portal/companies")[0]["active"] is False


def test_unmapped_names_are_held_until_a_person_approves():
    t = Tenant()
    _, key = t.key()
    txn = t.ok(submit(t, key, invoice()))
    assert txn["status"] == "needs_mapping"
    assert t.jobs() == []
    suggestions = t.get(f"/api/portal/companies/{t.company}/mappings")
    assert {m["source_key"] for m in suggestions} == {"Acme", "sales", "CGST"}
    assert all(m["approved_at"] is None for m in suggestions)
    bad = client.put(f"/api/portal/companies/{t.company}/mappings", headers=t.h,
                     json=[{"kind": "party", "source_key": "Acme", "target": "No such ledger"}])
    assert bad.status_code == 422
    t.map_all()
    job = t.jobs()[0]
    entries = job["data"]["entries"]
    assert [(e["ledger"], e["amount"], e["debit"]) for e in entries] == [
        ("Acme", "1090.00", True), ("Sales", "1000.00", False), ("CGST", "90.00", False)]
    assert entries[0]["bills"] == [{"name": "INV-1", "type": "New Ref", "amount": "1090.00"}]


def test_idempotency_and_result_handling():
    t = Tenant()
    t.map_all()
    _, key = t.key()
    first = t.ok(submit(t, key, invoice()))
    again = t.ok(submit(t, key, invoice()))
    assert again["id"] == first["id"] and again["duplicate"]
    changed = invoice(total="2090.00", lines=[{"account": "sales", "amount": "2000.00"}])
    assert submit(t, key, changed).status_code == 409
    assert submit(t, key, invoice("BAD", total="1.00")).status_code == 422
    assert submit(t, key, invoice("CTRL", party="A\u0001B")).status_code == 422

    jobs = t.jobs()
    assert len(jobs) == 1 and t.jobs() == []  # leased jobs are not handed out twice
    t.result(jobs[0]["id"], ok=False, retryable=True, message="Tally closed", error_code="tally_unreachable")
    assert t.get(f"/api/portal/transactions/{first['id']}")["status"] == "queued"
    assert t.jobs() == []  # backing off
    with db.tx(system=True) as conn:
        conn.execute("UPDATE connector_jobs SET available_at = now() WHERE id = %s", (jobs[0]["id"],))
    job = t.jobs()[0]
    t.result(job["id"], ok=False, message="Ledger missing", error_code="ledger_missing")
    assert t.get(f"/api/portal/transactions/{first['id']}")["status"] == "failed"
    t.ok(t.post(f"/api/portal/transactions/{first['id']}/retry"))
    t.result(t.jobs()[0]["id"], verified=True, voucher_id="5")
    done = t.get(f"/api/portal/transactions/{first['id']}")
    assert done["status"] == "succeeded" and done["verified"]


def test_receipt_allocations_and_payment_direction():
    t = Tenant()
    t.map_all()
    _, key = t.key()
    receipt = {"external_id": "R1", "date": "2026-04-02", "party": "Acme", "account": "bank", "amount": "100.00",
               "allocations": [{"reference": "INV-1", "amount": "60.00"}, {"reference": "INV-2", "amount": "30.00"},
                               {"type": "on_account", "amount": "10.00"}]}
    t.ok(submit(t, key, receipt, "receipts"))
    entries = t.jobs()[0]["data"]["entries"]
    assert [(e["ledger"], e["debit"]) for e in entries] == [("HDFC", True), ("Acme", False)]
    assert [b["type"] for b in entries[1]["bills"]] == ["Agst Ref", "Agst Ref", "On Account"]
    t.ok(submit(t, key, {**receipt, "external_id": "P1", "allocations": []}, "payments"))
    entries = t.jobs()[0]["data"]["entries"]
    assert [(e["ledger"], e["debit"]) for e in entries] == [("Acme", True), ("HDFC", False)]
    short = {**receipt, "external_id": "R2", "allocations": [{"reference": "INV-1", "amount": "1.00"}]}
    assert submit(t, key, short, "receipts").status_code == 422


def test_approval_activation_and_test_transaction():
    t = Tenant(activate=False, require_approval=True)
    t.map_all()
    _, key = t.key()
    assert submit(t, key, invoice()).status_code == 409  # not activated
    test = t.ok(t.post("/api/portal/transactions/test",
                       {"company_id": t.company, "type": "sales_invoice", "data": invoice("TEST-1")}))
    assert test["status"] == "pending_approval" and t.jobs() == []
    t.ok(t.post(f"/api/portal/transactions/{test['id']}/approve"))
    assert t.jobs()[0]["kind"] == "post_voucher"


def test_reconciliation():
    t = Tenant()
    t.map_all()
    _, key = t.key()
    ids = []
    for n in range(3):
        ids.append(t.ok(submit(t, key, invoice(f"I{n}")))["id"])
    for job in t.jobs():
        t.result(job["id"], verified=True)
    job_id = t.ok(client.post(f"/api/v1/companies/{t.company}/reconcile", headers=key,
                              json={"start": "2026-04-01", "end": "2026-04-30"}))["job_id"]
    t.jobs()
    t.result(job_id, data={"vouchers": [{"marker": f"UTX:{ids[0]}", "amount": "1090.00"},
                                        {"marker": f"UTX:{ids[1]}", "amount": "1.00"}, {"marker": None}]})
    result = t.ok(client.get(f"/api/v1/reconciliations/{job_id}", headers=key))["result"]
    assert result == {"matched": 1, "missing": 1, "mismatch": 1, "duplicates": 0, "tally_only": 1}


def test_api_key_scopes_rotation_and_revocation():
    t = Tenant()
    key_id, read_only = t.key(("transactions:read",))
    assert submit(t, read_only, invoice()).status_code == 403
    new = t.ok(t.post(f"/api/portal/api-keys/{key_id}/rotate"))
    assert client.get("/api/v1/transactions", headers=read_only).status_code == 200  # 24 hour overlap
    t.ok(t.post(f"/api/portal/api-keys/{key_id}/revoke"))
    assert client.get("/api/v1/transactions", headers=read_only).status_code == 401
    assert client.get("/api/v1/transactions", headers={"Authorization": f"Bearer {new['key']}"}).status_code == 200


def test_roles_and_invitations():
    t = Tenant()
    guest = user("guest@test.local")
    invite = t.ok(t.post("/api/portal/team/invitations", {"email": "guest@test.local", "role": "viewer"}))
    stranger = user("other@test.local")
    assert client.post("/api/portal/invitations/accept", headers=stranger["auth"],
                       json={"token": invite["token"]}).status_code == 404
    t.ok(client.post("/api/portal/invitations/accept", headers=guest["auth"], json={"token": invite["token"]}))
    h = {**guest["auth"], "X-Org-Id": t.org}
    assert client.get("/api/portal/overview", headers=h).status_code == 200
    for method, path, body in [("post", "/api/portal/pairing-codes", None),
                               ("post", "/api/portal/api-keys", {"name": "x", "scopes": ["reconcile"]}),
                               ("get", "/api/portal/audit", None)]:
        response = client.request(method.upper(), path, headers=h, json=body)
        assert response.status_code == 403, path


def test_plan_limits():
    t = Tenant()
    t.ok(client.post("/api/connector/heartbeat", headers=t.k, json={
        "version": "0.1.0", "tally_reachable": True, "companies": [{"name": "Test Co"}, {"name": "Second"}]}))
    assert t.post("/api/portal/companies", {"connector_id": t.connector_id, "name": "Second"}).status_code == 402


def test_import_csv_and_excel():
    t = Tenant()
    t.map_all()
    header = "Ref,date,party,sales_account,taxable_amount,tax1,tax1_amount,total"
    rows = "A1,2026-04-01,Acme,sales,100,CGST,9,109\nA2,2026-04-01,Acme,sales,100,CGST,9,999\n"
    response = client.post("/api/portal/import", headers=t.h,
                           data={"company_id": t.company, "type": "sales_invoice",
                                 "field_map": json.dumps({"external_id": "Ref"})},
                           files={"file": ("a.csv", f"{header}\n{rows}", "text/csv")})
    assert t.ok(response)["accepted"] == 1

    from openpyxl import Workbook
    book = Workbook()
    book.active.append(["external_id", "name", "group"])
    book.active.append(["L1", "New Customer", "Sundry Debtors"])
    buffer = io.BytesIO()
    book.save(buffer)
    response = client.post("/api/portal/import", headers=t.h, data={"company_id": t.company, "type": "ledger"},
                           files={"file": ("a.xlsx", buffer.getvalue(), "application/octet-stream")})
    assert t.ok(response)["accepted"] == 1


def test_webhooks_refuse_private_addresses_and_inbound_needs_signature():
    t = Tenant()
    for url in ("https://127.0.0.1/x", "https://10.0.0.5/x", "https://192.168.1.10:8100/x",
                "https://169.254.169.254/", "http://example.com/x", "https://[::1]/x"):
        assert t.post("/api/portal/webhooks", {"url": url, "events": ["transaction.failed"]}).status_code == 422, url

    t.map_all()
    source = t.ok(t.post("/api/portal/inbound-sources",
                         {"company_id": t.company, "name": "shop", "type": "sales_invoice"}))
    body = json.dumps(invoice("W1")).encode()
    stamp = str(int(time.time()))
    signature = webhooks.sign(source["secret"], stamp, body)
    assert signature == hmac.new(source["secret"].encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    headers = {"X-Timestamp": stamp, "X-Signature": signature, "Content-Type": "application/json"}
    assert client.post(source["path"], content=body, headers=headers).status_code == 202
    assert client.post(source["path"], content=body + b" ", headers=headers).status_code == 401
    old = str(int(time.time()) - 3600)
    stale = {**headers, "X-Timestamp": old, "X-Signature": webhooks.sign(source["secret"], old, body)}
    assert client.post(source["path"], content=body, headers=stale).status_code == 401


def test_retention_erases_financial_detail():
    t = Tenant()
    t.map_all()
    _, key = t.key()
    txn = t.ok(submit(t, key, invoice()))
    t.result(t.jobs()[0]["id"])
    with db.tx(system=True) as conn:
        conn.execute("UPDATE transactions SET updated_at = now() - interval '200 days' WHERE id = %s", (txn["id"],))
    tasks.apply_retention()
    assert t.get(f"/api/portal/transactions/{txn['id']}")["data"] is None


def test_admin_portal_is_hidden_and_audited():
    t = Tenant()
    assert client.get("/api/admin/overview", headers=t.user["auth"]).status_code == 404
    boss = user()
    with db.tx(system=True) as conn:
        pass
    with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"]) as owner:
        owner.execute("INSERT INTO tally.platform_admins (user_id, email) VALUES (%s, 'boss@test.local')",
                      (boss["id"],))
    try:
        for path in ("overview", "organisations", "connectors", "failures", "usage", "plans", "support", "audit"):
            assert client.get(f"/api/admin/{path}", headers=boss["auth"]).status_code == 200, path
        entries = client.get("/api/admin/audit", headers=boss["auth"]).json()
        assert any(e["action"] == "admin.access" and e["actor_id"] == boss["id"] for e in entries)
        t.ok(client.patch(f"/api/admin/organisations/{t.org}", headers=boss["auth"], json={"status": "suspended"}))
        assert t.post("/api/portal/pairing-codes").status_code == 403
    finally:
        with psycopg.connect(os.environ["MIGRATE_DATABASE_URL"]) as owner:
            owner.execute("DELETE FROM tally.platform_admins WHERE user_id = %s", (boss["id"],))


def test_pairing_is_rate_limited(monkeypatch):
    from app.routers import public
    monkeypatch.setattr(public, "settings", type("S", (), {"pair_limit_per_minute": 3}))
    ip = {"X-Real-IP": f"203.0.113.{uuid.uuid4().int % 250}-{uuid.uuid4().hex}"}
    body = {"code": "AAAA-BBBB-CCCC", "machine_name": "x", "version": "1"}
    codes = [client.post("/api/connector/pair", json=body, headers=ip).status_code for _ in range(5)]
    assert codes.count(400) <= 3 and codes[-1] == 429


def test_reinstalling_on_the_same_computer_keeps_the_company():
    t = Tenant()
    code = t.ok(t.post("/api/portal/pairing-codes"))["code"]
    paired = t.ok(client.post("/api/connector/pair", json={"code": code, "machine_name": "PC", "version": "0.1.0"}))
    company = t.get("/api/portal/companies")[0]
    assert (company["id"], company["connector_id"], company["active"]) == (t.company, paired["connector_id"], True)
    assert client.get("/api/connector/jobs", headers=t.k).status_code == 401


def test_ledgers_refresh_while_viewed_and_can_be_created_from_the_website(monkeypatch):
    from app.routers import portal
    t = Tenant(activate=False)
    monkeypatch.setattr(portal, "LEDGER_REFRESH_SECONDS", 0)
    t.get(f"/api/portal/companies/{t.company}/ledgers")
    t.get(f"/api/portal/companies/{t.company}/ledgers")
    assert [j["kind"] for j in t.jobs()] == ["list_ledgers"]
    t.ok(t.post(f"/api/portal/companies/{t.company}/ledgers", {"name": "Web Sales", "group": "Sales Accounts"}))
    assert [j["kind"] for j in t.jobs()] == ["post_ledger"]


def test_a_users_own_spreadsheet_can_be_matched_previewed_and_sent():
    t = Tenant()
    sheet = b"Bill No,Bill Date,Customer,Taxable Value,CGST,Total\nB-1,01/04/2026,Acme,\"1,000.00\",90,1090\n"
    file = {"file": ("bills.csv", sheet, "text/csv")}
    found = t.ok(client.post("/api/portal/import/columns", headers=t.h, files=file))
    assert found["columns"][0] == "Bill No"
    columns = {"voucher_number": "Bill No", "date": "Bill Date", "party": "Customer", "total": "Total",
               "taxable_amount": "Taxable Value", "sales_account": "=sales", "tax1": "=CGST", "tax1_amount": "CGST"}
    form = {"company_id": t.company, "type": "sales_invoice", "field_map": json.dumps(columns)}
    seen = t.ok(client.post("/api/portal/import", headers=t.h, files=file, data={**form, "dry_run": "true"}))
    assert seen["results"][0]["data"]["date"] == "2026-04-01" and seen["results"][0]["data"]["total"] == "1090"
    first = t.ok(client.post("/api/portal/import", headers=t.h, files=file, data=form))["results"][0]
    again = t.ok(client.post("/api/portal/import", headers=t.h, files=file, data=form))["results"][0]
    assert first["ok"] and again["duplicate"] and again["id"] == first["id"]
