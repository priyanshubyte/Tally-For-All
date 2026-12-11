# Testing

**All Tally testing so far is SIMULATED.** `simulator/tally_sim.py` imitates the few XML requests the connector sends.
It was written from Tally's public documentation and common integration practice, so passing tests do not prove
real TallyPrime behaves the same.

## Run

```bash
sh deploy/build.sh     # connector unit tests, Windows binaries, installer, images
sh deploy/test.sh      # backend tests and end-to-end run
sh deploy/ui-test.sh   # browser test (after test.sh); screenshots in dist/ui
```

## Results (2026-12-11, on the build server)

| Suite | Type | Result |
|---|---|---|
| Connector unit tests (xUnit) | simulated Tally (in-memory fake) | 11 passed |
| Backend (pytest) | real PostgreSQL 15 and Valkey; connector played by the test | 18 passed |
| End to end (`tests/e2e.py`) | real Supabase Auth, API and connector code (Linux console build); Tally simulator | 31 checks passed |
| Browser (`tests/ui/ui.mjs`) | headless Chromium; connector played by the test | 30 checks passed |

Covered: tenant isolation, row level security, append-only audit, pairing and revocation, mapping gate,
idempotency, lost responses without duplicate vouchers, Tally outage and recovery, retries, reconciliation,
roles, key scopes and rotation, plan limits, CSV/Excel import, webhook SSRF refusal and signatures, retention.

## Not tested (real Tally integration: none)

- Any request against real TallyPrime, including company list, ledger list, ledger and voucher import,
  Day Book date filtering, bill allocations, GST ledger fields and non-ASCII names.
- The installer, Windows service, tray icon, DPAPI and folder permissions on a real Windows machine.
- Load and long-running stability; outbound webhook delivery to a real receiver.

## Real-Tally acceptance checklist

Use a **new, empty test company**, never live books.

1. Confirm the release and that the company list appears on the website.
2. Check ledgers load with correct groups.
3. Create a customer ledger with `&`, `<` and a Hindi name; compare in Tally.
4. Post a sales invoice, receipt (bill-wise) and payment; check signs, bill references and narration marker.
5. Confirm "Verified" appears (proves the Day Book read-back works for that release).
6. Post the same `external_id` again; confirm no second voucher.
7. Close Tally mid-queue; reopen; confirm the queue drains once.
8. Reconcile; delete a voucher in Tally and reconcile again: it must show as missing.
9. Check behaviour with automatic voucher numbering and, if applicable, Educational mode dates.

## Coolify deployment check (2026-12-11)

On the deployed instance (self-hosted Supabase with PostgreSQL 17): migrations applied; website, admin page, API
reference, health check and installer download returned 200; sign-up through Supabase Auth, organisation creation
and pairing-code creation worked; the admin API refused a normal user. This was a smoke check only: the full test
suites were not rerun against this instance, and no connector was paired with it.
