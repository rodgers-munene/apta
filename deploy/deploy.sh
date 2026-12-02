#!/usr/bin/env bash
# Deploy Apta to the server over SSH (see docs/HOSTING.md).
#
#   deploy/deploy.sh <ssh-host> <tailscale-name> [--with-data]
#   e.g. deploy/deploy.sh ubuntu@apta apta.tail1234.ts.net --with-data
#
# Every run: sends the committed code (git archive HEAD) to ~/apta, copies your .env
# the first time only, sets PUBLIC_API_URL, PUBLIC_WEB_URL and CORS_ORIGINS in the server's .env,
# then builds and starts the production stack.
# --with-data (the first deploy): also stops the local worker and copies the files git
# doesn't hold, the database and the PDF volume. It replaces the server's database.
set -euo pipefail

[ $# -ge 2 ] || { sed -n 4,5p "$0" >&2; exit 2; }
host=$1 ts=$2 with_data=${3:-}
[ -z "$with_data" ] || [ "$with_data" = --with-data ] || { echo "unknown option: $with_data" >&2; exit 2; }
dir=apta
compose="docker compose -f docker-compose.yml -f docker-compose.prod.yml"

cd "$(git rev-parse --show-toplevel)"
[ -z "$(git status --porcelain --untracked-files=no)" ] || echo "note: uncommitted changes are not sent" >&2

echo "== code"
ssh "$host" "mkdir -p $dir"
git archive HEAD | ssh "$host" "tar -x -C $dir"
rsync --ignore-existing --chmod=F600 .env "$host:$dir/.env"

echo "== config and build"
ssh "$host" bash -s -- "$dir" "$ts" <<'EOF'
set -euo pipefail
cd "$1"
setkey() { if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi; }
setkey PUBLIC_API_URL "https://$2:8443"
setkey PUBLIC_WEB_URL "https://$2"
setkey CORS_ORIGINS "https://$2"
# Encrypts the keys and passwords users save in Settings; made once, kept across deploys.
grep -q "^SECRETS_KEY=." .env || setkey SECRETS_KEY "$(openssl rand -hex 32)"
for k in GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET ADMIN_EMAIL; do
  grep -q "^$k=." .env || echo "note: $k is empty in ~/apta/.env, so nobody can sign in (docs/HOSTING.md, Sign-in)" >&2
done
docker compose -f docker-compose.yml -f docker-compose.prod.yml build
EOF

if [ "$with_data" = --with-data ]; then
  echo "== data files"
  docker compose stop worker # nothing changes locally after the dump
  docker compose up -d --wait db # the dump needs the local database running
  rsync -a --relative --ignore-missing-args \
    backend/data/master_cv.json backend/data/search.json backend/data/companies.json \
    backend/data/eval backend/data/alert_samples "$host:$dir/"

  echo "== database"
  ssh "$host" "cd $dir && $compose create && $compose up -d --wait db"
  docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' |
    ssh "$host" "cd $dir && $compose exec -T db sh -c 'pg_restore -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" --clean --if-exists --no-owner'"

  echo "== PDFs"
  docker run --rm -v apta_pdfs:/v alpine tar -cf - -C /v . |
    ssh "$host" "docker run --rm -i -v apta_pdfs:/v alpine tar -xf - -C /v"
fi

echo "== start"
ssh "$host" "cd $dir && $compose up -d && $compose ps"
[ "$with_data" != --with-data ] || echo "The local worker is stopped; stop the rest with: docker compose stop"
echo "Open https://$ts"
