# API

Interactive reference: `/api/docs` (OpenAPI at `/api/openapi.json`).

## Authentication

| Caller | Credential |
|---|---|
| Third-party application | `Authorization: Bearer <API key>` (scopes below) |
| Dashboard | Supabase Auth access token plus `X-Org-Id` |
| Connector | Token issued once at pairing |
| Inbound webhook | HMAC signature |

Scopes: `transactions:write`, `transactions:read`, `ledgers:read`, `reconcile`.

## Public API (`/api/v1`)

| Method and path | Scope |
|---|---|
| `GET /companies` | transactions:read |
| `GET /companies/{id}/ledgers` | ledgers:read |
| `POST /companies/{id}/ledgers` | transactions:write |
| `POST /companies/{id}/sales-invoices` | transactions:write |
| `POST /companies/{id}/receipts` | transactions:write |
| `POST /companies/{id}/payments` | transactions:write |
| `GET /transactions/{id}`, `GET /transactions?external_id=` | transactions:read |
| `POST /companies/{id}/reconcile` `{start,end}`, `GET /reconciliations/{job_id}` | reconcile |

Writes return `202` with `status` and `duplicate`. Amounts have at most two decimals; currency is INR only.

### Examples

```bash
BASE=http://localhost:8720
AUTH="Authorization: Bearer $KEY"
curl -H "$AUTH" $BASE/api/v1/companies

curl -X POST $BASE/api/v1/companies/$CO/ledgers -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"external_id":"CUST-1","name":"Acme Traders","group":"Sundry Debtors"}'

curl -X POST $BASE/api/v1/companies/$CO/sales-invoices -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"external_id":"INV-1001","date":"2026-04-01","voucher_number":"INV-1001","party":"Acme Traders",
       "lines":[{"account":"sales","amount":"1000.00"}],
       "taxes":[{"tax":"CGST","amount":"90.00"},{"tax":"SGST","amount":"90.00"}],"total":"1180.00"}'

curl -X POST $BASE/api/v1/companies/$CO/receipts -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"external_id":"RC-1","date":"2026-04-02","party":"Acme Traders","account":"bank","amount":"1180.00",
       "allocations":[{"type":"against","reference":"INV-1001","amount":"1180.00"}]}'
```

`party`, `account`, `lines[].account` and `taxes[].tax` are **your** names. They post only after someone maps each to
a Tally ledger. `allocations[].type` is `against`, `advance` or `on_account`; amounts must add up to `amount`.

Python:

```python
import requests
r = requests.post(f"{BASE}/api/v1/companies/{company}/payments", headers={"Authorization": f"Bearer {key}"},
                  json={"external_id": "PM-1", "date": "2026-04-02", "party": "Gold Suppliers",
                        "account": "bank", "amount": "500.00"}, timeout=30)
r.raise_for_status()
```

## Webhooks

**Outbound** (`transaction.succeeded`, `transaction.failed`): HTTPS only, public addresses only, no redirects,
up to 8 attempts with backoff. Verify `X-UniMisk-Signature` = hex HMAC-SHA256(secret, `X-UniMisk-Timestamp` + "." + body).

**Inbound** `POST /api/inbound/{source_id}`: send `X-Timestamp` (unix seconds, within 5 minutes) and `X-Signature`,
computed the same way. The body is the standard format above, or a flat object translated by the source's field map.

## Connector protocol (`/api/connector`)

`POST /pair`, `POST /heartbeat`, `GET /jobs`, `POST /jobs/{id}/result`, `POST /unpair`.
Job kinds: `list_ledgers`, `post_ledger`, `post_voucher`, `reconcile`.
