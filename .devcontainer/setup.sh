#!/usr/bin/env bash
# One-time setup for a Codespace (also safe to run again): installs dependencies, writes .env,
# creates the database roles, migrates and loads the synthetic demo data.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v pg_isready >/dev/null 2>&1 || [ -z "${DB_HOST:-}" ]; then
    echo "This is not the Attainment dev container (no PostgreSQL client or DB_HOST)." >&2
    echo "Run the command palette action 'Codespaces: Full Rebuild Container'." >&2
    echo "If it opens in Recovery Mode, open 'View Creation Log' and send the error." >&2
    exit 1
fi

uv sync

if [ ! -f .env ]; then
    uv run python scripts/init_env.py
    sed -i "s|^DB_HOST=.*|DB_HOST=${DB_HOST}|" .env
    sed -i "s|^DJANGO_SETTINGS_MODULE=.*|DJANGO_SETTINGS_MODULE=config.settings.codespaces|" .env
    sed -i "s|^DEMO_PASSWORD=.*|DEMO_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))')|" .env
fi
set -a
# shellcheck disable=SC1091
. ./.env
set +a

until pg_isready -q -h "$DB_HOST" -p "$DB_PORT" -U "$POSTGRES_USER"; do
    echo "Waiting for PostgreSQL at $DB_HOST:$DB_PORT ..."
    sleep 2
done

export PGHOST="$DB_HOST" PGPORT="$DB_PORT"
if [ -z "$(psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
    "SELECT 1 FROM pg_roles WHERE rolname = '$DB_APP_USER'")" ]; then
    sh docker/db/init-roles.sh
fi

uv run python manage.py migrate --database owner --noinput
uv run python manage.py seed_demo
uv run python manage.py seed_demo_course

# Browser for tests/e2e (optional: a failure here does not stop the setup).
if [ "${SKIP_BROWSER:-0}" != "1" ]; then
    sudo env "PATH=$PATH" uv run playwright install-deps chromium \
        && uv run playwright install chromium \
        || echo "Playwright browser not installed; tests/e2e will not run."
fi

cat <<MSG

Setup done.
  Start the app:  uv run python manage.py runserver 0.0.0.0:8000
  Demo login:     a.iqac, a.lecturer, ... (see docs/demo-script.md); password: grep DEMO_PASSWORD .env
  Run the tests:  uv run pytest
MSG
