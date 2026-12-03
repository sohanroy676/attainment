#!/usr/bin/env bash
# Rehearse an update without Docker: install the PREVIOUS tag on a scratch database with demo
# data, back it up, migrate with the CURRENT checkout, check health and row counts, then drop
# the database and restore the backup (the rollback) and check again.
#
#   PREVIOUS_TAG=v1.0.1 scripts/ops/upgrade_check.sh
#
# Needs a local PostgreSQL, the role script already run (docker/db/init-roles.sh), the usual
# database variables in the shell (POSTGRES_PASSWORD, DB_OWNER_PASSWORD, DB_APP_PASSWORD, ...),
# `psql`, `pg_dump`, `pg_restore`, and a virtualenv at .venv. It never touches the database named
# in POSTGRES_DB: it uses the scratch database attainment_upgrade_check.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$(pwd)
: "${PREVIOUS_TAG:?set PREVIOUS_TAG to the tag being updated from, for example v1.0.1}"
: "${POSTGRES_USER:=postgres}"
: "${DB_OWNER_USER:=attainment_owner}"
: "${DB_APP_USER:=attainment_app}"
: "${DB_HOST:=127.0.0.1}"
: "${DB_PORT:=5432}"
SCRATCH=attainment_upgrade_check
PY="$ROOT/.venv/bin/python"
WORK=$(mktemp -d)
export PGHOST=$DB_HOST PGPORT=$DB_PORT PGPASSWORD=$POSTGRES_PASSWORD
export POSTGRES_DB=$SCRATCH DJANGO_SETTINGS_MODULE=config.settings.dev

cleanup() {
    git -C "$ROOT" worktree remove --force "$WORK/previous" >/dev/null 2>&1 || true
    psql -U "$POSTGRES_USER" -d postgres -qc "DROP DATABASE IF EXISTS $SCRATCH WITH (FORCE)" || true
    rm -rf "$WORK"
}
trap cleanup EXIT

new_database() {
    psql -U "$POSTGRES_USER" -d postgres -qc "DROP DATABASE IF EXISTS $SCRATCH WITH (FORCE)"
    psql -U "$POSTGRES_USER" -d postgres -qc "CREATE DATABASE $SCRATCH OWNER $DB_OWNER_USER"
    psql -U "$POSTGRES_USER" -d "$SCRATCH" -q <<SQL
REVOKE ALL ON DATABASE $SCRATCH FROM PUBLIC;
GRANT CONNECT ON DATABASE $SCRATCH TO $DB_APP_USER;
ALTER SCHEMA public OWNER TO $DB_OWNER_USER;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO $DB_APP_USER;
SQL
}

counts() {
    psql -U "$POSTGRES_USER" -d "$SCRATCH" -Atc "
      SELECT 'users=' || count(*) FROM accounts_user UNION ALL
      SELECT 'cells=' || count(*) FROM marks_markcell UNION ALL
      SELECT 'runs=' || count(*) FROM results_calculationrun UNION ALL
      SELECT 'audit=' || count(*) FROM audit_auditevent" | sort | tr '\n' ' '
}

health() {
    (cd "$1" && "$PY" - <<'PY'
import django
django.setup()
from django.test import Client
response = Client().get("/healthz")
raise SystemExit(0 if response.status_code == 200 else 1)
PY
    )
}

echo "1/6 installing $PREVIOUS_TAG on a scratch database"
git worktree add --detach "$WORK/previous" "$PREVIOUS_TAG" >/dev/null
new_database
(cd "$WORK/previous" && "$PY" manage.py migrate --database owner -v0 \
    && "$PY" manage.py seed_demo >/dev/null && "$PY" manage.py seed_demo_course >/dev/null)
health "$WORK/previous"
before=$(counts)
echo "    $before"

echo "2/6 backing up"
pg_dump -U "$POSTGRES_USER" -Fc -f "$WORK/before.dump" "$SCRATCH"

echo "3/6 migrating with the current checkout"
(cd "$ROOT" && "$PY" manage.py migrate --database owner -v0 && "$PY" manage.py makemigrations --check --dry-run >/dev/null)

echo "4/6 health check and row counts after the update"
health "$ROOT"
after=$(counts)
echo "    $after"
[ "$before" = "$after" ] || { echo "row counts changed during the update" >&2; exit 1; }

echo "5/6 rollback: drop the database and restore the backup"
new_database
pg_restore -U "$POSTGRES_USER" -d "$SCRATCH" --no-owner --role="$DB_OWNER_USER" "$WORK/before.dump"
(cd "$WORK/previous" && "$PY" manage.py migrate --database owner -v0)  # re-applies the app role's grants

echo "6/6 health check and row counts after the rollback"
health "$WORK/previous"
restored=$(counts)
echo "    $restored"
[ "$before" = "$restored" ] || { echo "the restore did not bring the data back" >&2; exit 1; }
echo "upgrade check passed: $PREVIOUS_TAG -> current and back"
