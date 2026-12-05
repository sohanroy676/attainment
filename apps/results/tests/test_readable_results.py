"""The plain summary at the top of a course result page."""

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.results import services
from apps.results.present import present
from apps.tenancy.services import college_context

from .helpers import make_results_env

pytestmark = [pytest.mark.integration]


def _page(r, user=None):  # type: ignore[no-untyped-def]
    with college_context(r.college.id):
        services.calculate(r.offering, r.programme)
    client = Client()
    user = user or r.iqac
    client.post("/accounts/login/", {"username": user.username, "password": PASSWORD})
    return client.get(f"/results/{r.offering.pk}/").content.decode()


def test_the_page_opens_with_one_plain_sentence_and_the_weakest_outcome(committed_db: None) -> None:
    r = make_results_env()
    html = _page(r)
    assert "Course attainment <strong>2.92</strong> against a target of 2.2" in html
    assert "<strong>attained</strong>" in html
    assert "The weakest course outcome is CO1 (2.84)." in html
    assert "How to read these tables" in html


def test_the_weakest_outcome_is_worked_out_from_the_stored_values(db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        run = services.calculate(r.offering, r.programme)
        assert present(run).lowest_co == "CO1 (2.84)"


def test_no_summary_when_nothing_could_be_calculated(committed_db: None) -> None:
    r = make_results_env(with_marks=False)
    html = _page(r)
    assert "Course attainment <strong>" not in html
