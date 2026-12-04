"""Email reminders: one short digest a day to people who have something waiting."""

import io
from datetime import date, timedelta

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, override_settings

from apps.accounts.models import User
from apps.accounts.tests.helpers import PASSWORD
from apps.tenancy.services import college_context
from apps.workflow import reminders

from .helpers import make_wf_env

pytestmark = [pytest.mark.integration]

TODAY = date(2026, 12, 4)


def _set(college, user, **fields):  # type: ignore[no-untyped-def]
    with college_context(college.id):
        User.objects.filter(pk=user.pk).update(**fields)


def _send(w, today: date = TODAY) -> int:  # type: ignore[no-untyped-def]
    with college_context(w.college.id):
        return reminders.send_reminders(today, site_url="https://attainment.example")


def test_a_person_with_a_task_and_an_address_gets_one_digest(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="lecturer@example.org")
    assert _send(w) == 1
    message = mail.outbox[0]
    assert message.to == ["lecturer@example.org"]
    assert "waiting" in message.subject
    assert "Submit" in message.body and "https://attainment.example/workflow/" in message.body


def test_nobody_is_emailed_twice_on_the_same_day(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="lecturer@example.org")
    assert _send(w) == 1
    assert _send(w) == 0
    assert _send(w, TODAY + timedelta(days=1)) == 1
    assert len(mail.outbox) == 2


def test_no_task_means_no_email(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.principal, email="principal@example.org")
    assert _send(w) == 0 and mail.outbox == []


def test_no_address_or_opted_out_or_switched_off_means_no_email(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="")
    _set(w.college, w.env.lecturer_b, email="b@example.org", email_reminders=False)
    _set(w.college, w.env.exam, email="exam@example.org", is_active=False)
    assert _send(w) == 0 and mail.outbox == []


def test_a_digest_names_only_what_the_person_may_act_on(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="a@example.org")
    _set(w.college, w.env.lecturer_b, email="b@example.org")
    _send(w)
    by_address = {m.to[0]: m.body for m in mail.outbox}
    assert "section A" in by_address["a@example.org"]
    assert "section B" not in by_address["a@example.org"]
    assert "section B" in by_address["b@example.org"]


def test_the_email_carries_no_marks_or_student_data(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="a@example.org")
    _send(w)
    body = mail.outbox[0].body
    assert "roll" not in body.lower()


def test_without_a_site_address_the_digest_has_no_link(db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="a@example.org")
    with college_context(w.college.id):
        reminders.send_reminders(TODAY, site_url="")
    assert "http" not in mail.outbox[0].body


def test_one_college_never_gets_another_colleges_tasks(committed_db: None) -> None:
    a, b = make_wf_env("a"), make_wf_env("b")
    _set(a.college, a.env.lecturer_a, email="a@example.org")
    _set(b.college, b.env.lecturer_a, email="b@example.org")
    with college_context(a.college.id):
        assert reminders.send_reminders(TODAY, site_url="") == 1
    assert [m.to[0] for m in mail.outbox] == ["a@example.org"]


def test_the_command_sends_for_the_named_college(committed_db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="a@example.org")
    out = io.StringIO()
    call_command("send_reminders", "--college", str(w.college.id), stdout=out)
    assert "1 reminder" in out.getvalue() and len(mail.outbox) == 1


def test_the_command_needs_to_be_told_which_colleges(db: None) -> None:
    with pytest.raises(CommandError, match="--all or at least one"):
        call_command("send_reminders")


@override_settings(SITE_URL="https://attainment.example")
def test_a_person_can_opt_out_and_back_in_on_the_account_page(committed_db: None) -> None:
    w = make_wf_env()
    _set(w.college, w.env.lecturer_a, email="a@example.org")
    client = Client()
    assert (
        client.post(
            "/accounts/login/", {"username": w.env.lecturer_a.username, "password": PASSWORD}
        ).status_code
        == 302
    )
    page = client.get("/accounts/security/")
    assert b'name="reminders"' in page.content
    client.post("/accounts/security/", {"action": "reminders"})  # box unticked: opted out
    with college_context(w.college.id):
        assert User.objects.get(pk=w.env.lecturer_a.pk).email_reminders is False
        assert reminders.send_reminders(TODAY, site_url="") == 0
    client.post("/accounts/security/", {"action": "reminders", "reminders": "on"})
    with college_context(w.college.id):
        assert User.objects.get(pk=w.env.lecturer_a.pk).email_reminders is True
