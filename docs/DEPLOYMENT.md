# Deployment

## Current: development instance on the server (Coolify)

| Item | Value |
|---|---|
| Coolify project | `UniMisk Tally Universal` |
| Services | `supabase-tally-universal` (own database and Auth), `tally-app` |
| Website | `127.0.0.1:8720` on the server only |
| Source and images | `~/tally-universal`; images `unimisk-tally-api:dev`, `unimisk-tally-web:dev` built on the server |

Open it from your PC:

```powershell
ssh -L 8720:127.0.0.1:8720 USER@SERVER
```

then browse to <http://localhost:8720> (admin: `/admin/`, API reference: `/api/docs`).
Register, then grant yourself admin on the server: `SUPABASE_UUID=<SUPABASE_UUID> sh deploy/coolify/make-admin.sh you@example.com`.

**Update:** copy the files to the server, `sh deploy/build.sh`, then `sh deploy/coolify/create.sh app`.

The Coolify definitions were created with `deploy/coolify/create.php` through Coolify's own models (no API token).
It follows Coolify's internal code, so re-check it after a Coolify upgrade.

Notes: the Supabase service has Coolify's usual gateway address on the LAN, and e-mail auto-confirm is on, so
anyone on the LAN can create an account in it. Coolify gives every container in a service all of its environment
variables, including the database owner password to `web`; split `migrate` into its own service before production.

## Local test stack

`deploy/compose.local.yml` (port 8725) runs everything with the Tally simulator. Stop it with
`docker compose --env-file .env -f compose.local.yml --profile test down` in `deploy/`.

## Production plan (not executed)

1. Close the "required before real customers" list in [SECURITY.md](SECURITY.md) and the real-Tally checklist in
   [TESTING.md](TESTING.md).
2. New Coolify environment `production` with its own Supabase; new secrets; auto-confirm off; SMTP configured.
3. Public domain with TLS through Coolify's proxy, forwarding only to `web`. Keep the Supabase gateway and Studio
   private. Set the real client IP header from the proxy so rate limits are per customer.
4. Build images in CI with fixed versions (lock files, image digests) instead of `:dev` on the server.
5. Code-sign the connector and installer; add signed updates.
6. Scheduled encrypted backups, restore drill, uptime and error alerts.
7. Frontend can stay in the `web` container; moving it to Vercel needs the same `/api` and `/auth` routing there.
8. Roll out to one test customer with a test company before any live books.

## Backup and restore

Not scheduled yet. Manual backup of this project's database:

```bash
docker exec supabase-db-<SUPABASE_UUID> pg_dump -U postgres -d postgres -n tally -n auth -Fc > tally-$(date +%F).dump
```

Restore into a fresh instance with `pg_restore -U postgres -d postgres --clean --if-exists`, then redeploy `tally-app`
(which recreates the `tally_app` role). The restore path has not been tested.

## If a service does not start

On this busy server Coolify's start job can time out while creating the Supabase containers, leaving them in
`Created`. Start them without recreating:

```bash
d=/data/coolify/services/<SUPABASE_UUID>
sudo docker compose --project-directory $d -f $d/docker-compose.yml --project-name <SUPABASE_UUID> up -d --no-recreate
```
