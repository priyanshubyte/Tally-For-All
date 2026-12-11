# Implementation tracker

Nothing here is production-ready. "Done" means built and passing **simulated** tests.

## Done
- Organisations, Supabase sign-in, roles, invitations, tenant isolation, audit trail
- Windows connector (service, tray, pairing, queue, duplicate protection) and unsigned test installer
- Ledger create/update, sales invoice (accounting view), receipt, payment, bill allocations, advances
- Mappings with explicit approval, approval workflow, retries, reconciliation
- REST API with scoped keys, CSV/Excel import, inbound and outbound webhooks
- Customer site with four-step onboarding (installer needs no typing); admin portal; plan limits

## Pending
- Purchase invoices, sales/purchase orders, credit and debit notes, journal and contra vouchers
- Stock items, inventory and item-level invoices; GST return details; multiple currencies (INR only)
- Outstanding balances; pulling vouchers from Tally to other applications (only ledgers flow Tally to platform)
- Altering or cancelling a posted voucher; conflict resolution beyond the ledger "keep Tally / update" setting
- Voucher-type mapping has an API but no row to add it in the website
- Ready-made connectors (PesoWise, Miligram). The jewellery template is a guessed set of names, not Miligram's
  confirmed requirements
- Online billing; e-mail sending; alerts outside the admin screen; support attachments
- Code signing, auto-update, scheduled backups, multi-factor authentication

## Blocked (needs someone)
| Item | Needs |
|---|---|
| Real Tally verification | A dedicated test company, and permission to write to it |
| Windows installer and service verification | A test Windows machine |
| Miligram integration | Miligram's accounting requirements and sample documents |
| Public access | Domain name and a decision to expose it |
| Commercial release | Code-signing certificate; Tally's confirmation on licensing and naming; Inno Setup licence check |
