"""Email reminders: one digest a day to each person who has something waiting.

Run by `python manage.py send_reminders` (a daily schedule). A person is mailed when they are
active, have an address, have not switched reminders off, were not mailed today, and `inbox`
finds at least one task they may act on. The email names tasks (course, assessment, section)
and links to the site; it never carries marks, names or roll numbers.
"""

from datetime import date

from django.conf import settings
from django.core.mail import send_mail

from apps.accounts.models import User

from . import services

MAX_LISTED = 20


def digest(user: User, site_url: str) -> tuple[str, str] | None:
    """Subject and body for this person, or None when nothing is waiting."""
    tasks = services.inbox(user)
    if not tasks:
        return None
    count = len(tasks)
    lines = [f"- {task.label}" for task in tasks[:MAX_LISTED]]
    if count > MAX_LISTED:
        lines.append(f"- and {count - MAX_LISTED} more")
    link = f"\nOpen your tasks: {site_url}/workflow/\n" if site_url else ""
    body = (
        f"Hello {user.full_name or user.username},\n\n"
        f"{count} thing{'s are' if count != 1 else ' is'} waiting for you in Attainment:\n\n"
        + "\n".join(lines)
        + f"\n{link}\n"
        "You get at most one of these a day. To stop them, open your account page "
        "(your user name at the top right) and untick the reminder box.\n"
    )
    subject = f"Attainment: {count} thing{'s' if count != 1 else ''} waiting for you"
    return subject, body


def send_reminders(today: date, site_url: str | None = None) -> int:
    """Mail the digests for the current college. Returns how many were sent."""
    base = settings.SITE_URL if site_url is None else site_url
    sent = 0
    people = (
        User.objects.filter(is_active=True, email_reminders=True)
        .exclude(email="")
        .order_by("username")
    )
    for user in people:
        if user.reminded_on == today:
            continue
        content = digest(user, base)
        if content is None:
            continue
        send_mail(content[0], content[1], None, [user.email])
        user.reminded_on = today
        user.save(update_fields=["reminded_on"])
        sent += 1
    return sent
