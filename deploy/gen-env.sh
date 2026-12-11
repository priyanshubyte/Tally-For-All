#!/bin/sh
# Creates deploy/.env with random development secrets, once.
set -eu
cd "$(dirname "$0")"
[ -f .env ] && exit 0
rand() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 40; }
umask 077
printf 'POSTGRES_PASSWORD=%s\nAPP_DB_PASSWORD=%s\nJWT_SECRET=%s\n' "$(rand)" "$(rand)" "$(rand)" > .env
