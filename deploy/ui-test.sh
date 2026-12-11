#!/bin/sh
# Browser test against the local stack (run deploy/test.sh first). Screenshots land in dist/ui.
set -eu
cd "$(dirname "$0")"
EMAIL="admin-$(date +%s)@test.local"
PASSWORD="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')"
curl -fsS -o /dev/null -X POST http://127.0.0.1:8725/auth/v1/signup -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}"
docker compose --env-file .env -f compose.local.yml run --rm --no-deps migrate python -m app.cli make-admin "$EMAIL"
mkdir -p ../dist/ui
docker run --rm --network container:unimisk-tally-dev-web-1 -e ADMIN_EMAIL="$EMAIL" -e ADMIN_PASSWORD="$PASSWORD" \
  -v "$PWD/../tests/ui:/test:ro" -v "$PWD/../dist/ui:/shots" mcr.microsoft.com/playwright:v1.55.0-noble \
  sh -c 'mkdir /tmp/t && cp /test/ui.mjs /tmp/t/ && cd /tmp/t && npm install --silent --no-audit --no-fund playwright@1.55.0 && node ui.mjs'
