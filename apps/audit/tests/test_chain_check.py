"""The nightly audit-chain check: recorded results, an alert on a broken chain, and the page."""

import io
from datetime import timedelta

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import Client, override_settings
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import assign_role
from apps.accounts.tests.helpers import PASSWORD, make_college, make_user
from apps.audit import services as audit
from apps.audit.models import ChainCheck
from apps.tenancy.services import college_context
from apps.tenancy.tests.test_v0110_hardening import _forge

pytestmark = [pytest.mark.integration]


def _events(college, n: int = 3) -> None:  # type: ignore[no-untyped-def]
    with college_context(college.id):
        for i in range(n):
            audit.record(f"thing{i}", "thing")


def test_a_recorded_check_keeps_the_result_per_college(committed_db: None) -> None:
    a, b = make_college("a"), make_college("b")
    _events(a)
    _events(b)
    out = io.StringIO()
    call_command("verify_audit", "--college", str(a.id), "--record", stdout=out)
    with college_context(a.id):
        check = audit.latest_chain_check()
        assert check is not None and check.intact and check.events >= 3
        assert audit.chain_status() == "ok"
    with college_context(b.id):
        assert audit.latest_chain_check() is None  # b was not checked, and cannot see a's row
        assert audit.chain_status() == "never"


def test_without_record_nothing_is_stored(committed_db: None) -> None:
    a = make_college("a")
    _events(a)
    call_command("verify_audit", "--college", str(a.id), stdout=io.StringIO())
    with college_context(a.id):
        assert ChainCheck.objects.count() == 0


@override_settings(AUDIT_ALERT_EMAILS=["ops@example.org"])
def test_a_broken_chain_is_recorded_emailed_and_fails_the_command(committed_db: None) -> None:
    a, b = make_college("a"), make_college("b")
    _events(a)
    _events(b)
    _forge(a.id)
    with pytest.raises(CommandError, match="broken for 1 college"):
        call_command(
            "verify_audit",
            "--college",
            str(a.id),
            "--college",
            str(b.id),
            "--record",
            "--email",
            stdout=io.StringIO(),
        )
    with college_context(a.id):
        assert not audit.latest_chain_check().intact  # type: ignore[union-attr]
        assert audit.chain_status() == "broken"
    with college_context(b.id):
        assert audit.chain_status() == "ok"
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["ops@example.org"] and "BROKEN" in message.subject
    assert str(a.id) in message.body and str(b.id) not in message.body


@override_settings(AUDIT_ALERT_EMAILS=["ops@example.org"])
def test_no_email_when_every_chain_is_intact(committed_db: None) -> None:
    a = make_college("a")
    _events(a)
    call_command(
        "verify_audit", "--college", str(a.id), "--record", "--email", stdout=io.StringIO()
    )
    assert mail.outbox == []


@override_settings(AUDIT_ALERT_EMAILS=[])
def test_asking_for_email_with_no_address_configured_still_fails_loudly(
    committed_db: None,
) -> None:
    a = make_college("a")
    _events(a)
    _forge(a.id)
    err = io.StringIO()
    with pytest.raises(CommandError):
        call_command(
            "verify_audit", "--college", str(a.id), "--email", stdout=io.StringIO(), stderr=err
        )
    assert "AUDIT_ALERT_EMAILS" in err.getvalue() and mail.outbox == []


def test_an_old_check_counts_as_stale(committed_db: None) -> None:
    a = make_college("a")
    _events(a)
    with college_context(a.id):
        audit.record_chain_check(True, 3)
        old = ChainCheck.objects.get()
    # Age it with the owner connection: the app role cannot change a check.
    from django.db import connections

    owner = connections["owner"]
    with owner.cursor() as cursor, transaction.atomic(using="owner"):
        cursor.execute("ALTER TABLE audit_chaincheck DISABLE TRIGGER audit_chaincheck_append_only")
        cursor.execute("SELECT set_config('app.college_id', %s, true)", [str(a.id)])
        cursor.execute(
            "UPDATE audit_chaincheck SET checked_at = %s WHERE id = %s",
            [timezone.now() - timedelta(hours=40), old.pk],
        )
        cursor.execute("ALTER TABLE audit_chaincheck ENABLE TRIGGER audit_chaincheck_append_only")
    with college_context(a.id):
        assert audit.chain_status() == "stale"


def test_the_app_role_cannot_change_or_delete_a_recorded_check(committed_db: None) -> None:
    a = make_college("a")
    with college_context(a.id):
        audit.record_chain_check(True, 0)
        for statement in (
            "UPDATE audit_chaincheck SET intact = false",
            "DELETE FROM audit_chaincheck",
        ):
            with (
                pytest.raises(Exception, match="permission denied|append-only"),  # noqa: B017
                transaction.atomic(),
                connection.cursor() as cursor,
            ):
                cursor.execute(statement)


def _admin(college):  # type: ignore[no-untyped-def]
    make_user(college, "a.admin")
    with college_context(college.id):
        assign_role(make_user(college, "a.auditor"), Role.AUDITOR)
    client = Client()
    client.post("/accounts/login/", {"username": "a.auditor", "password": PASSWORD})
    return client


def test_the_audit_page_shows_the_last_check(committed_db: None) -> None:
    a = make_college("a")
    client = _admin(a)
    page = client.get("/workflow/audit/")
    assert page.status_code == 200 and b"has not been checked" in page.content
    with college_context(a.id):
        audit.record_chain_check(True, 12)
    assert b"Chain check passed" in client.get("/workflow/audit/").content
    with college_context(a.id):
        audit.record_chain_check(False, 12)
    assert b"CHAIN BROKEN" in client.get("/workflow/audit/").content
