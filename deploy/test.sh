#!/bin/sh
# SIMULATED tests: starts the local stack with the Tally simulator and runs backend and end-to-end tests.
set -eu
cd "$(dirname "$0")"
sh gen-env.sh
dc() { docker compose --env-file .env -f compose.local.yml --profile test "$@"; }
docker build -q -t unimisk-tally-api:dev ../backend >/dev/null
dc up -d db auth valkey api worker scheduler web sim
for i in $(seq 1 90); do curl -fs http://127.0.0.1:8725/api/health >/dev/null && break; sleep 2; done
docker build -q --target test -t unimisk-tally-api:test ../backend >/dev/null
. ./.env
docker run --rm --network unimisk-tally-dev_default \
  -e DATABASE_URL="postgresql://tally_app:$APP_DB_PASSWORD@db:5432/postgres" \
  -e MIGRATE_DATABASE_URL="postgresql://postgres:$POSTGRES_PASSWORD@db:5432/postgres" \
  -e JWT_SECRET="$JWT_SECRET" -e VALKEY_URL=redis://valkey:6379/1 -e RATE_LIMIT_PER_MINUTE=100000 -e PAIR_LIMIT_PER_MINUTE=100000 \
  unimisk-tally-api:test python -m pytest -q -p no:cacheprovider tests
python3 ../tests/e2e.py
