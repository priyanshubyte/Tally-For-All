"""End-to-end test against the local stack, SIMULATED Tally: nginx -> Supabase Auth -> API ->
real connector code (Linux console build) -> Tally simulator. Run by deploy/test.sh."""
import json
import pathlib
import subprocess
import time
import urllib.error
import urllib.request
import uuid

WEB = "http://127.0.0.1:8725"
SIM = "http://127.0.0.1:8726"
COMPANY = "Test Company (SIMULATED)"
DEPLOY = pathlib.Path(__file__).resolve().parent.parent / "deploy"
passed = 0


def check(condition, label):
    global passed
    if not condition:
        raise SystemExit(f"FAIL: {label}")
    passed += 1
    print("ok  ", label)


def call(url, body=None, headers=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})},
                                     method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw[:1] in (b"{", b"[") else raw.decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def compose(*args):
    return subprocess.run(["docker", "compose", "--env-file", ".env", "-f", "compose.local.yml", "--profile", "test",
                           *args], cwd=DEPLOY, check=True, capture_output=True, text=True).stdout


def wait(read, accept, label, seconds=90):
    end = time.time() + seconds
    value = None
    while time.time() < end:
        value = read()
        if accept(value):
            check(True, label)
            return value
        time.sleep(2)
    raise SystemExit(f"FAIL: {label} (last: {value})")


def sim_state():
    return call(f"{SIM}/_sim/state")[1][COMPANY]


call(f"{SIM}/_sim/reset", {})
compose("rm", "-sf", "connector")
subprocess.run(["docker", "volume", "rm", "-f", "unimisk-tally-dev_connector"], check=True, capture_output=True)

email = f"e2e-{uuid.uuid4().hex[:8]}@test.local"
status, session = call(f"{WEB}/auth/v1/signup", {"email": email, "password": "e2e-" + uuid.uuid4().hex})
check(status == 200 and "access_token" in session, "register through Supabase Auth")
auth = {"Authorization": f"Bearer {session['access_token']}"}

status, org = call(f"{WEB}/api/portal/organisations", {"name": "E2E Org"}, auth)
check(status == 201, "create organisation")
h = {**auth, "X-Org-Id": org["id"]}


def portal(path, body=None, method=None):
    status, result = call(f"{WEB}/api/portal/{path}", body, h, method)
    if status >= 300:
        raise SystemExit(f"FAIL: {path} -> {status} {result}")
    return result


code = portal("pairing-codes", method="POST", body={})["code"]
compose("run", "--rm", "--no-deps", "connector", "dotnet", "/app/utx-cli.dll", "pair",
        "--server", "http://localhost", "--code", code, "--tally", "http://sim:9000")
compose("up", "-d", "--no-deps", "connector")

connector = wait(lambda: portal("connectors")["connectors"],
                 lambda c: c and c[0]["online"] and c[0]["tally_reachable"], "connector online and Tally detected")[0]
check([c["name"] for c in connector["open_companies"]] == [COMPANY], "open company reported")

company = portal("companies", {"connector_id": connector["id"], "name": COMPANY})["id"]
wait(lambda: portal(f"companies/{company}/ledgers"), lambda rows: len(rows) >= 7, "ledgers read from Tally")
portal(f"companies/{company}/mappings", [
    {"kind": "sales_account", "source_key": "sales", "target": "Sales"},
    {"kind": "tax", "source_key": "CGST", "target": "Output CGST"},
    {"kind": "tax", "source_key": "SGST", "target": "Output SGST"},
    {"kind": "bank_cash", "source_key": "bank", "target": "HDFC Bank"}], "PUT")
portal(f"companies/{company}", {"active": True, "require_approval": False}, "PATCH")
key = portal("api-keys", {"name": "e2e", "scopes": ["transactions:write", "transactions:read", "reconcile"]})["key"]
k = {"Authorization": f"Bearer {key}"}


def send(path, body):
    status, result = call(f"{WEB}/api/v1/companies/{company}/{path}", body, k)
    if status != 202:
        raise SystemExit(f"FAIL: {path} -> {status} {result}")
    return result


def finished(txn_id, label, expected="succeeded"):
    return wait(lambda: call(f"{WEB}/api/v1/transactions/{txn_id}", headers=k)[1],
                lambda t: t["status"] == expected, label)


# A ledger with non-ASCII and XML-special characters, which also becomes an approved party mapping.
party = "Shri & Sons <आभूषण>"
ledger = send("ledgers", {"external_id": "CUST-1", "name": party, "group": "Sundry Debtors"})
check(finished(ledger["id"], "ledger created in Tally and verified")["verified"], "ledger verification flag")
check(party in sim_state()["ledgers"], "ledger name arrived intact")

invoice = {"external_id": "INV-1", "date": "2026-04-01", "voucher_number": "INV-1", "party": party,
           "lines": [{"account": "sales", "amount": "1000.00"}],
           "taxes": [{"tax": "CGST", "amount": "90.00"}, {"tax": "SGST", "amount": "90.00"}], "total": "1180.00"}
txn = send("sales-invoices", invoice)
check(finished(txn["id"], "sales invoice posted")["verified"], "sales invoice read back and matched")
check(send("sales-invoices", invoice)["duplicate"], "resubmission is recognised as a duplicate")

receipt = send("receipts", {"external_id": "RC-1", "date": "2026-04-02", "party": party, "account": "bank",
                            "amount": "1180.00", "allocations": [{"reference": "INV-1", "amount": "1180.00"}]})
check(finished(receipt["id"], "receipt posted against the invoice")["verified"], "receipt verified")

portal(f"companies/{company}/mappings", [{"kind": "party", "source_key": "Gold Suppliers",
                                          "target": "Gold Suppliers"}], "PUT")
payment = send("payments", {"external_id": "PM-1", "date": "2026-04-02", "party": "Gold Suppliers",
                            "account": "bank", "amount": "500.00"})
check(finished(payment["id"], "payment posted")["verified"], "payment verified")
check(len(sim_state()["vouchers"]) == 3, "exactly three vouchers in Tally")

# Tally applies the voucher but the connector never hears back.
call(f"{SIM}/_sim/drop-next-import-response", {})
lost = send("sales-invoices", {**invoice, "external_id": "INV-2", "voucher_number": "INV-2"})
finished(lost["id"], "lost response recovered by reading Tally")
check(len(sim_state()["vouchers"]) == 4, "no duplicate voucher after the lost response")

# Tally goes down: work waits, then completes.
compose("stop", "sim")
wait(lambda: portal("connectors")["connectors"][0], lambda c: not c["tally_reachable"], "Tally outage reported")
queued = send("payments", {"external_id": "PM-2", "date": "2026-04-02", "party": "Gold Suppliers",
                           "account": "bank", "amount": "10.00"})
time.sleep(8)
check(call(f"{WEB}/api/v1/transactions/{queued['id']}", headers=k)[1]["status"] == "queued",
      "transaction waits while Tally is down")
compose("start", "sim")  # the simulator forgets its data on restart, like opening a fresh company
wait(lambda: portal("connectors")["connectors"][0], lambda c: c["tally_reachable"], "Tally recovery reported")
finished(queued["id"], "queued payment posted after Tally returned")

# Reconciliation: earlier vouchers are gone after the restart, so they must show as missing.
status, job = call(f"{WEB}/api/v1/companies/{company}/reconcile", {"start": "2026-04-01", "end": "2026-04-30"}, k)
check(status == 202, "reconciliation requested")
done = wait(lambda: call(f"{WEB}/api/v1/reconciliations/{job['job_id']}", headers=k)[1],
            lambda j: j["status"] == "done", "reconciliation completed")["result"]
check(done["matched"] == 1 and done["missing"] == 4 and done["mismatch"] == 0, f"reconciliation figures {done}")

portal(f"connectors/{connector['id']}/revoke", {}, "POST")
wait(lambda: compose("logs", "--tail", "20", "connector"), lambda log: "disconnected" in log,
     "revoked connector stops working")

for path in ("/", "/admin/", "/api/docs", "/api/openapi.json", "/swagger/swagger-ui-bundle.js"):
    check(call(WEB + path)[0] == 200, f"serves {path}")

print(f"\nSIMULATED end-to-end run: {passed} checks passed")
