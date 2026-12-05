"""A wrong password for a known user name is written to that college's audit log."""

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD, make_college, make_user
from apps.audit.models import AuditEvent
from apps.tenancy.services import college_context

pytestmark = [pytest.mark.integration]


def test_a_wrong_password_is_audited_without_the_password(committed_db: None) -> None:
    college = make_college("a")
    user = make_user(college, "a.lecturer")
    response = Client().post(
        "/accounts/login/", {"username": "a.lecturer", "password": "wrong-pass-123"}
    )
    assert response.status_code == 200
    with college_context(college.id):
        events = list(AuditEvent.objects.filter(action="auth.login_failed"))
    assert len(events) == 1
    assert str(events[0].entity_id) == str(user.pk)
    assert "wrong-pass-123" not in str(events[0].__dict__)


def test_an_unknown_user_name_writes_nothing_and_a_good_login_still_works(
    committed_db: None,
) -> None:
    college = make_college("a")
    make_user(college, "a.lecturer")
    c = Client()
    assert c.post("/accounts/login/", {"username": "nobody", "password": "x"}).status_code == 200
    with college_context(college.id):
        assert not AuditEvent.objects.filter(action="auth.login_failed").exists()
    assert (
        c.post("/accounts/login/", {"username": "a.lecturer", "password": PASSWORD}).status_code
        == 302
    )


def test_a_failure_in_one_college_is_not_seen_by_another(committed_db: None) -> None:
    a = make_college("a")
    b = make_college("b")
    make_user(a, "a.lecturer")
    Client().post("/accounts/login/", {"username": "a.lecturer", "password": "wrong-pass-123"})
    with college_context(b.id):
        assert not AuditEvent.objects.filter(action="auth.login_failed").exists()
