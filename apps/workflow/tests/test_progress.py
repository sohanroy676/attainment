"""The progress overview: one row per course and programme the person may see."""

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.results import services
from apps.results.tests.helpers import make_results_env
from apps.tenancy.services import college_context
from apps.workflow import services as workflow

pytestmark = [pytest.mark.integration]


def _login(username: str) -> Client:
    c = Client()
    assert (
        c.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code == 302
    )
    return c


def test_a_course_with_no_run_is_listed_as_not_started(db: None) -> None:
    r = make_results_env(with_marks=False)
    with college_context(r.college.id):
        rows = workflow.overview(r.iqac)
    assert [(x.stage, x.result, x.signed) for x in rows] == [
        ("Not started", "No result yet", False)
    ]


def test_a_calculated_course_shows_its_result(db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        services.calculate(r.offering, r.programme)
        rows = workflow.overview(r.iqac)
    assert rows[0].result in {"Calculated", "Provisional"} and rows[0].stage == "Not started"


def test_a_person_without_the_right_sees_no_rows(db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        assert workflow.overview(r.env.lecturer_a) == []


def test_page_lists_own_college_only(committed_db: None) -> None:
    a = make_results_env("a")
    make_results_env("b")
    page = _login("a.iqac").get("/workflow/progress/")
    assert page.status_code == 200
    text = page.content.decode()
    assert str(a.offering.course.title) in text
    assert "1 course" in text
    assert "Progress" in text  # in the menu too
    assert Client().get("/workflow/progress/").status_code == 302
