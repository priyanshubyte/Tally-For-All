#!/bin/sh
# Fast redeploy on the server after `git pull`: rebuilds only what changed, no test run.
#   sh deploy/update.sh          website and API
#   sh deploy/update.sh all      also the Windows connector and installer
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" = all ]; then
  sh deploy/build.sh
else
  docker build -q -t unimisk-tally-api:dev backend
  docker build -q -f deploy/Dockerfile.web -t unimisk-tally-web:dev .
fi
sh deploy/coolify/create.sh app
