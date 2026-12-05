#!/usr/bin/env bash
# Daily reminder emails: each person with something waiting gets one short digest (at most one
# a day). Needs the email settings and SITE_URL in .env.
#
#   0 7 * * *  cd /srv/attainment && scripts/ops/daily_reminders.sh >> logs/reminders.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${COMPOSE_FILES:=-f docker-compose.yml -f docker-compose.prod.yml}"
echo "$(date -u +%FT%TZ) daily reminders"
# shellcheck disable=SC2086
docker compose $COMPOSE_FILES --profile ops run --rm ops python manage.py send_reminders --all
