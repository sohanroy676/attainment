"""One course across the terms it was taught (synthetic data)."""

from datetime import date

import pytest
from django.test import Client
from django.utils import timezone

from apps.academics.models import AcademicYear, CourseOffering, Section, Term
from apps.accounts.tests.helpers import PASSWORD
from apps.results import services
from apps.results.models import CalculationRun, ResultValue
from apps.tenancy.services import college_context

from .helpers import make_results_env

pytestmark = [pytest.mark.integration]


def _earlier_offering(r, course_value="1.50", signed=False):  # type: ignore[no-untyped-def]
    """The same course a year before, with a hand-made run."""
    with college_context(r.college.id):
        year = AcademicYear.objects.create(
            college=r.college,
            label="2019-20",
            start_date=date(2019, 6, 1),
            end_date=date(2020, 5, 31),
        )
        term = Term.objects.create(college=r.college, academic_year=year, number=1)
        offering = CourseOffering.objects.create(
            college=r.college, course=r.offering.course, term=term
        )
        template = Section.objects.filter(offering=r.offering).first()
        Section.objects.create(
            college=r.college,
            offering=offering,
            name="Z",
            programme=template.programme,
            batch=template.batch,
        )
        run = CalculationRun.objects.create(
            college=r.college,
            offering=offering,
            programme=r.programme,
            at=timezone.now(),
            status="complete",
            signed=False,
        )
        ResultValue.objects.create(
            college=r.college,
            run=run,
            entity="course",
            key="course",
            value=course_value,
            display=course_value,
            status="ok",
        )
        ResultValue.objects.create(
            college=r.college,
            run=run,
            entity="co_final",
            key="CO1",
            value=course_value,
            display=course_value,
            status="ok",
        )
    return offering


def test_terms_come_oldest_first_with_their_values(db: None) -> None:
    r = make_results_env()
    _earlier_offering(r)
    with college_context(r.college.id):
        services.calculate(r.offering, r.programme)
        points = services.course_trend(r.offering.course, r.programme)
    assert len(points) == 2
    assert str(points[0].offering.term.academic_year.label) == "2019-20"
    assert points[0].course == "1.50" and points[0].source == "calculated"
    assert points[1].course == "2.92"
    assert points[1].cos["CO1"] == "2.84"


def test_a_term_without_a_run_is_listed_as_no_result(db: None) -> None:
    r = make_results_env(with_marks=False)
    with college_context(r.college.id):
        points = services.course_trend(r.offering.course, r.programme)
    assert [p.source for p in points] == ["none"]


def _login(username: str) -> Client:
    c = Client()
    assert (
        c.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code == 302
    )
    return c


def test_page_shows_all_terms_to_iqac_and_refuses_other_colleges(committed_db: None) -> None:
    a = make_results_env("a")
    b = make_results_env("b")
    _earlier_offering(a)
    with college_context(a.college.id):
        services.calculate(a.offering, a.programme)
    url = f"/results/trend/{a.offering.course.pk}/"
    page = _login("a.iqac").get(url)
    assert page.status_code == 200
    text = page.content.decode()
    assert "2019-20" in text and "1.50" in text and "2.92" in text
    assert _login("b.iqac").get(url).status_code == 404
    assert b.college.id != a.college.id


def test_the_course_page_links_to_the_batch_results_for_those_who_may_see_them(
    committed_db: None,
) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        services.calculate(r.offering, r.programme)
        batch = services.batches_of(r.offering, r.programme)[0]
    page = _login("a.iqac").get(f"/results/{r.offering.pk}/").content.decode()
    assert f"/results/batch/{batch.pk}/" in page and f"/workflow/batch/{batch.pk}/" in page
    # a lecturer sees section pages only, and no batch link
    assert (
        f"/results/batch/{batch.pk}/"
        not in _login("a.lecturer_a")
        .get(f"/results/{r.offering.pk}/section/{r.env.s.section_a.pk}/")
        .content.decode()
    )
