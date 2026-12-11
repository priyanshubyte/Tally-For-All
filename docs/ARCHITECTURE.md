# Architecture

```
Customer's Windows PC                         Server (Coolify project)
┌─────────────┐  XML/HTTP   ┌────────────┐    ┌───────────────────────────────────────────┐
│ TallyPrime  │◄──loopback──│ Connector  │    │ web (nginx + React)                       │
└─────────────┘             │ (service + │───►│   /api  ─► api (FastAPI) ─► PostgreSQL    │
                            │  tray)     │    │   /auth ─► Supabase Auth      (Supabase)  │
                            └────────────┘    │ worker (RQ) ◄─ Valkey ◄─ scheduler        │
                             outbound only    └───────────────────────────────────────────┘
Third-party applications ──REST / signed webhooks / CSV+Excel──► web
```

## Components

| Path | Purpose |
|---|---|
| `backend/app/engine.py` | Idempotent submission, mapping gate, job building, results, reconciliation |
| `backend/app/routers/portal.py` | Dashboard API (Supabase user + `X-Org-Id`) |
| `backend/app/routers/public.py` | Public API, connector protocol, inbound webhooks |
| `backend/app/routers/admin.py` | UniMisk super admin API |
| `backend/app/webhooks.py`, `tasks.py` | Outbound webhooks, data retention |
| `backend/migrations/` | SQL schema |
| `connector/src/Core` | Tally XML, job processing, local journal, server client |
| `connector/src/Service`, `Tray` | Windows service and tray icon |
| `connector/src/Cli` | Cross-platform console used only for testing |
| `connector/installer` | Inno Setup script |
| `frontend/` | Customer site (`index.html`) and admin portal (`admin/`) |
| `simulator/` | Tally **simulator** for tests |
| `deploy/` | Compose files, build and test scripts |

## Transaction life cycle

```
submit ─► needs_mapping ─(a person approves mappings)─► pending_approval ─(approve)─► queued
submit ─► queued (all mapped and approval not required)
queued ─► processing ─► succeeded | failed | queued again (temporary problem, with backoff)
```

- `(company, type, external_id)` is unique. The same data again returns the first record; different data is refused (409).
- The server builds a structured job (ledger names, signed entries). The connector builds the XML itself, so the
  server cannot make it run arbitrary Tally requests or TDL.
- Every voucher narration carries `[UTX:<id>]`. Before posting, the connector looks for it in the Day Book.
- A `posting` note is written to disk before anything is sent. If the answer is lost and the voucher cannot be
  found afterwards, the connector does **not** repost: it reports `outcome_unknown` and a person decides.
- While Tally is down or the internet is out, work waits on the server; finished results wait on the connector.

## Database

Schema `tally` (not exposed by Supabase's REST API):
`organisations, plans, memberships, invitations, platform_admins, pairing_codes, connectors, tally_companies,
tally_ledgers (names and groups only), mappings, transactions, connector_jobs, api_keys, api_usage, webhooks,
webhook_deliveries, inbound_sources, support_tickets, audit_logs`.

Migration history is `public.tally_migrations` (row level security on, no policies). The API connects as the
restricted role `tally_app`; see [SECURITY.md](SECURITY.md).

## Design decisions

| Decision | Reason |
|---|---|
| XML over HTTP, not native JSON | JSON needs TallyPrime 7.0+; XML is the long-standing documented interface |
| No TDL file installed in Tally | Nothing to load or maintain on customer machines |
| Accounting-voucher view for sales | Simplest reliable form. Item-level and GST-detail invoices are not produced |
| Plain SQL via psycopg, no ORM | Few queries, explicit tenant scoping |
| RQ on Valkey | Small, BSD-licensed task queue; a short loop does the scheduling |
