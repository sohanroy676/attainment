#!/usr/bin/env bash
# Nightly check of every college's audit hash chain. Stores each result (the audit page shows
# the latest) and, when a chain is broken, mails AUDIT_ALERT_EMAILS. Exits 1 when a chain is
# broken, so a scheduler that mails failures gives a second alert.
#
#   0 2 * * *  cd /srv/attainment && scripts/ops/nightly_audit.sh >> logs/nightly_audit.log 2>&1
#
# Needs the production stack and the ops profile (it carries the database superuser login that
# lists the colleges; the web app never has it). Set AUDIT_ALERT_EMAILS and the EMAIL_* variables
# in .env.
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${COMPOSE_FILES:=-f docker-compose.yml -f docker-compose.prod.yml}"
echo "$(date -u +%FT%TZ) nightly audit check"
# shellcheck disable=SC2086
docker compose $COMPOSE_FILES --profile ops run --rm ops \
    python manage.py verify_audit --all --record --email
