"""Copying last year's question papers to a new offering of the same course."""

import pytest
from django.test import Client

from apps.academics.models import AcademicYear, CourseOffering, Term
from apps.accounts.models import Role, ScopeType
from apps.accounts.services import assign_role
from apps.accounts.tests.helpers import PASSWORD
from apps.assessments import services
from apps.assessments.models import Assessment
from apps.audit.models import AuditEvent
from apps.tenancy.services import college_context
from apps.workflow.tests.helpers import make_wf_env

pytestmark = [pytest.mark.integration]


def _next_offering(w):  # type: ignore[no-untyped-def]
    with college_context(w.college.id):
        year = AcademicYear.objects.create(
            label="2026-27", start_date="2026-06-01", end_date="2027-05-31"
        )
        term = Term.objects.create(academic_year=year, number=7)
        return CourseOffering.objects.create(course=w.offering.course, term=term)


def _coordinate(w, target) -> None:  # type: ignore[no-untyped-def]
    """The coordinator of the old offering also coordinates the new one (the right is per offering)."""
    with college_context(w.college.id):
        assign_role(w.coordinator, Role.COORDINATOR, ScopeType.OFFERING, target.pk)


def _login(username: str) -> Client:
    client = Client()
    assert (
        client.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code
        == 302
    )
    return client


def test_only_papers_the_new_offering_does_not_have_are_offered(db: None) -> None:
    w = make_wf_env()
    target = _next_offering(w)
    with college_context(w.college.id):
        offered = services.copyable_papers(target)
        assert {p.tool for p in offered} == {"INT1", "SEE"}
        services.copy_paper(offered[0], target)
        assert {p.tool for p in services.copyable_papers(target)} == (
            {"INT1", "SEE"} - {offered[0].tool}
        )
        assert services.copyable_papers(w.offering) == []  # nothing newer to copy from


def test_the_page_copies_the_chosen_papers_as_drafts_without_overrides(committed_db: None) -> None:
    w = make_wf_env()
    target = _next_offering(w)
    with college_context(w.college.id):
        source = Assessment.objects.get(offering=w.offering, tool="INT1")
    _coordinate(w, target)
    client = _login("a.coordinator")
    page = client.get(f"/papers/copy/{target.pk}/")
    assert page.status_code == 200 and b"Internal-I" in page.content
    done = client.post(f"/papers/copy/{target.pk}/", {"paper": [str(source.pk)]})
    assert done.status_code == 302
    with college_context(w.college.id):
        copy = Assessment.objects.get(offering=target)
        assert copy.tool == "INT1" and copy.status == "draft"
        assert copy.parts.count() == source.parts.count()
        assert AuditEvent.objects.filter(
            action__startswith="assessments.assessment.created"
        ).count()


def test_nothing_is_copied_when_one_choice_is_not_allowed(committed_db: None) -> None:
    w = make_wf_env()
    target = _next_offering(w)
    with college_context(w.college.id):
        good = Assessment.objects.get(offering=w.offering, tool="INT1")
        services.copy_paper(good, target)  # INT1 now exists in the target
        see = Assessment.objects.get(offering=w.offering, tool="SEE")
    _coordinate(w, target)
    client = _login("a.coordinator")
    refused = client.post(f"/papers/copy/{target.pk}/", {"paper": [str(see.pk), str(good.pk)]})
    assert refused.status_code == 200 and b"cannot be copied" in refused.content
    with college_context(w.college.id):
        assert Assessment.objects.filter(offering=target).count() == 1  # SEE was not copied


def test_a_paper_of_another_course_or_college_cannot_be_copied(committed_db: None) -> None:
    a, b = make_wf_env("a"), make_wf_env("b")
    target = _next_offering(a)
    with college_context(b.college.id):
        foreign = Assessment.objects.get(offering=b.offering, tool="INT1")
    _coordinate(a, target)
    client = _login("a.coordinator")
    response = client.post(f"/papers/copy/{target.pk}/", {"paper": [str(foreign.pk)]})
    assert response.status_code == 200 and b"cannot be copied" in response.content
    with college_context(a.college.id):
        assert Assessment.objects.filter(offering=target).count() == 0
    assert _login("b.coordinator").get(f"/papers/copy/{target.pk}/").status_code == 404


def test_only_those_who_may_edit_papers_can_copy(committed_db: None) -> None:
    w = make_wf_env()
    target = _next_offering(w)
    assert _login("a.iqac").get(f"/papers/copy/{target.pk}/").status_code == 403  # no right
    assert _login("a.lecturer_a").get(f"/papers/copy/{target.pk}/").status_code == 403
    assert _login("a.lecturer_a").post(f"/papers/copy/{target.pk}/", {}).status_code == 403
    assert Client().get(f"/papers/copy/{target.pk}/").status_code == 302


def test_choosing_nothing_says_so(committed_db: None) -> None:
    w = make_wf_env()
    target = _next_offering(w)
    _coordinate(w, target)
    response = _login("a.coordinator").post(f"/papers/copy/{target.pk}/", {})
    assert response.status_code == 200 and b"Choose at least one paper" in response.content
