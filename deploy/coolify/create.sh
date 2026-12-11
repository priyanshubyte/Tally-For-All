#!/bin/sh
# Usage: sh deploy/coolify/create.sh supabase | app
set -eu
cd "$(dirname "$0")/.."
docker cp coolify/create.php coolify:/tmp/utx-create.php
docker cp compose.coolify.yml coolify:/tmp/utx-compose.yml
docker exec -e UTX_STAGE="$1" coolify php artisan tinker --execute="require '/tmp/utx-create.php';"
