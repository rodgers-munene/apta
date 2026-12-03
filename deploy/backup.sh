#!/usr/bin/env bash
# Back up Apta off the server (docs/HOSTING.md, "Backups"). Runs on the server, daily from cron:
#
#   deploy/backup.sh s3://<bucket>      the database and the PDFs, to S3
#   deploy/backup.sh <directory>        the same into a local folder (for testing)
#
# Each run writes <stamp>/apta.dump (pg_dump custom format) and <stamp>/pdfs.tar.gz, after
# checking the dump can be read back. S3 needs the AWS CLI and the server's IAM role; the
# bucket's lifecycle rule removes old backups.
set -euo pipefail

[ $# -eq 1 ] || { sed -n 4,5p "$0" >&2; exit 2; }
dest=${1%/}
cd "$(dirname "$0")/.."
compose="docker compose -f docker-compose.yml -f docker-compose.prod.yml"
[ -f docker-compose.public.yml ] && grep -q "^APTA_DOMAIN=." .env 2>/dev/null && compose="$compose -f docker-compose.public.yml"
stamp=$(date -u +%Y-%m-%dT%H%MZ)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

$compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' >"$tmp/apta.dump"
# A dump that pg_restore can't list is no backup.
$compose exec -T db pg_restore --list <"$tmp/apta.dump" >/dev/null
docker run --rm -v apta_pdfs:/v:ro alpine tar -czf - -C /v . >"$tmp/pdfs.tar.gz"

case $dest in
s3://*)
  for f in apta.dump pdfs.tar.gz; do aws s3 cp --only-show-errors "$tmp/$f" "$dest/$stamp/$f"; done
  ;;
*)
  mkdir -p "$dest/$stamp"
  cp "$tmp/apta.dump" "$tmp/pdfs.tar.gz" "$dest/$stamp/"
  ;;
esac
echo "$(date -u +%FT%TZ) backed up to $dest/$stamp ($(du -h "$tmp/apta.dump" | cut -f1) database, $(du -h "$tmp/pdfs.tar.gz" | cut -f1) PDFs)"
