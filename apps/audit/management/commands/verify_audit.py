"""Check the audit hash chain of one or every college. Exit status 1 when a chain is broken.

    python manage.py verify_audit --all
    python manage.py verify_audit --college <id> [--college <id> ...]

    ... --record   keep each result (the audit page shows the latest)
    ... --email    mail AUDIT_ALERT_EMAILS when a chain is broken

`scripts/ops/nightly_audit.sh` runs it with both; a non-zero exit is also an alert (design 12).
"""

import uuid
from typing import Any

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.audit import services
from apps.audit.models import AuditEvent
from apps.tenancy import ops
from apps.tenancy.services import college_context


class Command(BaseCommand):
    help = "Recompute the audit hash chain and report any college whose chain is broken."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--college", action="append", default=[], help="a college id")
        parser.add_argument("--all", action="store_true", help="every college (needs POSTGRES_*)")
        parser.add_argument("--record", action="store_true", help="store each result")
        parser.add_argument("--email", action="store_true", help="mail a broken-chain alert")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["all"]:
            ids = ops.all_college_ids()
        elif options["college"]:
            try:
                ids = [uuid.UUID(value) for value in options["college"]]
            except ValueError as error:
                raise CommandError("A college id is a UUID.") from error
        else:
            raise CommandError("Give --all or at least one --college.")
        broken = []
        for college_id in ids:
            with college_context(college_id):
                intact = services.verify_chain()
                count = AuditEvent.objects.count()
                if options["record"]:
                    services.record_chain_check(intact, count)
            self.stdout.write(f"{college_id}: {'OK' if intact else 'BROKEN'} ({count} events)")
            if not intact:
                broken.append(college_id)
        if broken and options["email"]:
            self._alert(broken)
        if broken:
            raise CommandError(f"The audit chain is broken for {len(broken)} college(s).")

    def _alert(self, broken: list[uuid.UUID]) -> None:
        recipients = list(getattr(settings, "AUDIT_ALERT_EMAILS", []))
        if not recipients:
            self.stderr.write("No one was emailed: set AUDIT_ALERT_EMAILS to a list of addresses.")
            return
        lines = "\n".join(f"- {college_id}" for college_id in broken)
        send_mail(
            f"Attainment: audit chain BROKEN for {len(broken)} college(s)",
            "The audit hash chain does not verify for:\n"
            f"{lines}\n\n"
            "A row was changed or removed. Stop changes, keep the database as it is, take a "
            "backup now, and follow section 8 of the admin guide.",
            None,
            recipients,
        )
