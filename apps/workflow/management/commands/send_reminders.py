"""Email each person a digest of what is waiting for them (once a day at most).

    python manage.py send_reminders --all
    python manage.py send_reminders --college <id> [--college <id> ...]

A failure in one college is reported and does not stop the others; the exit status is 1 then.
"""

import uuid
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.tenancy import ops
from apps.tenancy.services import college_context
from apps.workflow import reminders


class Command(BaseCommand):
    help = "Send the daily reminder emails."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--college", action="append", default=[], help="a college id")
        parser.add_argument("--all", action="store_true", help="every college (needs POSTGRES_*)")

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
        today = timezone.localdate()
        failed = 0
        for college_id in ids:
            try:
                with college_context(college_id):
                    sent = reminders.send_reminders(today)
            except Exception as error:  # one college's mail trouble must not stop the rest
                failed += 1
                self.stderr.write(f"{college_id}: {type(error).__name__}")
                continue
            self.stdout.write(f"{college_id}: {sent} reminder(s) sent")
        if failed:
            raise CommandError(f"Reminders failed for {failed} college(s).")
