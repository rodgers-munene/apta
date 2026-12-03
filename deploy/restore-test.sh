#!/usr/bin/env bash
# Prove a backup can be restored, without touching the real database (docs/HOSTING.md, "Backups"):
#
#   deploy/restore-test.sh <apta.dump> [pdfs.tar.gz]
#
# Restores the dump into a scratch database (apta_restore_test) next to the real one, then
# compares row counts per table with the live database (only counts are printed, never
# data) and shows the migration it is at. With the PDF archive, it also checks it unpacks and
# counts the files. The scratch database is dropped at the end. Run it where the stack
# runs (the server, or here with a copy of the backup).
set -euo pipefail

[ $# -ge 1 ] || { sed -n 4p "$0" >&2; exit 2; }
dump=$(realpath "$1") pdfs=${2:+$(realpath "$2")}
cd "$(dirname "$0")/.."
compose="docker compose"
[ -f .env ] && grep -q "^APTA_DOMAIN=." .env && compose="docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.public.yml"
scratch=apta_restore_test
db() { $compose exec -T db sh -c "$1"; }

db "dropdb -U \"\$POSTGRES_USER\" --if-exists $scratch && createdb -U \"\$POSTGRES_USER\" $scratch"
trap 'db "dropdb -U \"\$POSTGRES_USER\" --if-exists $scratch" || true' EXIT
db "pg_restore -U \"\$POSTGRES_USER\" -d $scratch --no-owner --exit-on-error" <"$dump"

counts() {
  db "psql -U \"\$POSTGRES_USER\" -d $1 -At -F ' ' -c \"
    select table_name, (xpath('/row/n/text()', query_to_xml('select count(*) as n from public.' || quote_ident(table_name), false, true, '')))[1]::text
    from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1\""
}
live_db=$(db 'echo "$POSTGRES_DB"')
echo "table                     restored     live"
join -a1 -a2 -e - -o 0,1.2,2.2 <(counts $scratch) <(counts "$live_db") |
  awk '{ printf "%-25s %8s %8s%s\n", $1, $2, $3, ($2 == $3 ? "" : "   (changed since the backup)") }'
echo "migration: $(db "psql -U \"\$POSTGRES_USER\" -d $scratch -At -c 'select version_num from alembic_version'")"

if [ -n "$pdfs" ]; then
  n=$(tar -tzf "$pdfs" | grep -c '\.pdf$' || true)
  echo "PDF archive: unpacks, $n PDFs"
fi
echo "Restore test passed."
