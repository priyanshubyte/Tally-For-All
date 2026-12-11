# Security controls

## In place

| Area | Control |
|---|---|
| Tenant isolation | Role checks in the API plus PostgreSQL row level security; composite foreign keys stop cross-organisation links |
| Roles | owner, admin, accountant (map/approve), developer (keys/webhooks), viewer |
| Dashboard sign-in | Supabase Auth; JWT signature, audience and expiry checked |
| API keys | Random, stored as SHA-256, scoped, expiring, rotation with 24 h overlap, revocable |
| Pairing | One-time code, 10 minutes, hashed, atomically consumed, rate limited |
| Connector token | DPAPI encrypted; folder readable only by SYSTEM, Administrators and the service account; revocable |
| Connector network | Outbound only; HTTPS required except to localhost; no listening port; no server-supplied XML |
| Admin portal | Separate allow list granted only from the server command line; returns 404 to others; every request audited; no ledger names or payloads |
| Audit trail | Append-only: no UPDATE/DELETE grant, plus a trigger that also stops the owner |
| Duplicates | Unique external id, payload hash, advisory lock, Tally marker lookup, on-disk journal |
| Webhooks | Public HTTPS only with the checked address pinned (SSRF protection), HMAC both directions |
| Abuse | Rate limits by IP, key, user and connector (Valkey, fails closed); upload and row limits |
| Retention | Payloads erased after the organisation's period (default 90 days). Ledger names/groups and amounts remain |
| Exposure | Web bound to 127.0.0.1; database and Valkey publish no ports |

Reconciliation sends only the markers and amounts of vouchers this platform created; other vouchers are just counted.

## Not yet in place (required before real customers)

- TLS on a public address. Today the site is reached through localhost or an SSH tunnel.
- Code-signed installer and signed updates (there is no auto-update).
- Email verification and password reset (sign-ups are auto-confirmed; no mail server is configured). Invitation links
  are copied by hand.
- Multi-factor authentication, especially for administrators.
- Encryption of webhook and inbound secrets at rest (they are needed in clear to sign, and are stored in the database).
- Dashboard tokens are kept in `localStorage`; a strict CSP is the mitigation.
- A user can create several trial organisations (capped at 5 per account).
- Independent penetration test.

## Backup and recovery

The data lives in the Supabase PostgreSQL of this project. See [DEPLOYMENT.md](DEPLOYMENT.md#backup-and-restore).
Backups contain financial data: encrypt them and restrict access.
