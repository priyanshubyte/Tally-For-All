#!/bin/sh
# Grant the UniMisk admin portal to a registered account on the Coolify deployment.
# Usage: sh deploy/coolify/make-admin.sh you@example.com
set -eu
DB="$(docker ps --format "{{.Names}}" | grep "^supabase-db-${SUPABASE_UUID:?set SUPABASE_UUID to the Supabase service id shown in Coolify}$")"
printf '%s\n' "INSERT INTO tally.platform_admins (user_id, email)
  SELECT id, lower(email) FROM auth.users WHERE lower(email) = lower(:'email') ON CONFLICT DO NOTHING RETURNING email;
INSERT INTO tally.audit_logs (actor_type, actor_id, action, target) VALUES ('operator','cli','admin.granted', :'email');" \
  | docker exec -i "$DB" psql -v ON_ERROR_STOP=1 -v email="$1" -U postgres -d postgres
echo "If no email is listed above, that account does not exist yet or was already an administrator."
