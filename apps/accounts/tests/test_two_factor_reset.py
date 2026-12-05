"""A college administrator can clear someone else's two-factor sign-in, and nobody else can."""

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client

from apps.accounts import twofactor
from apps.accounts.models import Role, User
from apps.accounts.services import assign_role
from apps.accounts.tests.helpers import PASSWORD, make_college, make_user
from apps.audit.models import AuditEvent
from apps.tenancy.services import college_context

pytestmark = [pytest.mark.integration]


def _setup(db):  # type: ignore[no-untyped-def]
    college = make_college("a")
    admin = make_user(college, "a.admin")
    lecturer = make_user(college, "a.lecturer")
    with college_context(college.id):
        assign_role(admin, Role.COLLEGE_ADMIN)
        twofactor.begin_enrolment(lecturer)
        lecturer.totp_confirmed = True
        lecturer.totp_recovery = ["x"]
        lecturer.save()
    return college, admin, lecturer


def test_reset_clears_everything_and_is_audited(db: None) -> None:
    college, admin, lecturer = _setup(db)
    with college_context(college.id):
        twofactor.admin_reset(lecturer, admin, "Lost phone")
        fresh = User.objects.get(pk=lecturer.pk)
        assert not twofactor.is_enabled(fresh)
        assert fresh.totp_secret == "" and fresh.totp_recovery == []
        event = AuditEvent.objects.filter(action="auth.2fa_reset").get()
    assert event.reason == "Lost phone" and str(event.actor_id) == str(admin.pk)


def test_reset_needs_a_reason_the_right_and_someone_else(db: None) -> None:
    college, admin, lecturer = _setup(db)
    with college_context(college.id):
        with pytest.raises(ValidationError):
            twofactor.admin_reset(lecturer, admin, "  ")
        with pytest.raises(PermissionDenied):
            twofactor.admin_reset(admin, lecturer, "I want to")
        twofactor.begin_enrolment(admin)
        admin.totp_confirmed = True
        admin.save()
        with pytest.raises(ValidationError):
            twofactor.admin_reset(admin, admin, "my own")
        assert twofactor.is_enabled(User.objects.get(pk=lecturer.pk))


def test_page_is_for_administrators_only(committed_db: None) -> None:
    college, admin, lecturer = _setup(None)
    make_user(college, "a.plain")  # the lecturer has two-factor on, so sign in as someone else
    for name, expected in (("a.admin", 200), ("a.plain", 403)):
        c = Client()
        c.post("/accounts/login/", {"username": name, "password": PASSWORD})
        assert c.get("/accounts/people/").status_code == expected
    c = Client()
    c.post("/accounts/login/", {"username": "a.admin", "password": PASSWORD})
    response = c.post("/accounts/people/", {"user": str(lecturer.pk), "reason": "Lost phone"})
    assert response.status_code == 302
    with college_context(college.id):
        assert not twofactor.is_enabled(User.objects.get(pk=lecturer.pk))
