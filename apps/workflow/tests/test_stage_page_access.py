"""A lecturer opens the approval page for their own section and sees nothing beyond it."""

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.results.tests.helpers import make_results_env
from apps.tenancy.services import college_context
from apps.workflow import services

pytestmark = [pytest.mark.integration]


def _login(username: str) -> Client:
    c = Client()
    assert (
        c.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code == 302
    )
    return c


def test_the_task_link_of_a_lecturer_opens(committed_db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        tasks = services.inbox(r.env.lecturer_a)
    submit = [t for t in tasks if t.kind == "submit"]
    assert submit, "the lecturer has marks to submit in the demo data"
    url = f"/workflow/{submit[0].offering_id}/{submit[0].programme_id}/"
    page = _login("a.lecturer_a").get(url)
    assert page.status_code == 200
    text = page.content.decode()
    assert "Submit" in text and "Section A" in text
    assert "Section B" not in text  # another lecturer's section
    assert "Mark reviewed" not in text and "Approve and lock" not in text
    assert "Approvals and signatures" not in text


def test_a_lecturer_can_press_submit_from_that_page(committed_db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        task = next(t for t in services.inbox(r.env.lecturer_a) if t.kind == "submit")
    c = _login("a.lecturer_a")
    url = f"/workflow/section/{task.section_id}/{task.assessment_id}/submit/"
    assert c.post(url).status_code == 302
    with college_context(r.college.id):
        assert not any(
            t.kind == "submit" and t.assessment_id == task.assessment_id
            for t in services.inbox(r.env.lecturer_a)
        )


def test_the_whole_course_user_still_sees_the_review_steps(committed_db: None) -> None:
    r = make_results_env()
    text = _login("a.iqac").get(f"/workflow/{r.offering.pk}/{r.programme.pk}/").content.decode()
    assert "Section A" in text and "Section B" in text
    assert "Approvals and signatures" in text


def test_someone_with_no_section_in_the_course_is_refused(committed_db: None) -> None:
    r = make_results_env()
    # the exam branch has college scope, so use a user from a different course: the other college
    other = make_results_env("b")
    assert other.college.id != r.college.id
    assert _login("b.hod").get(f"/workflow/{r.offering.pk}/{r.programme.pk}/").status_code in (
        403,
        404,
    )


def test_buttons_follow_the_right_to_press_them(committed_db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        task = next(t for t in services.inbox(r.env.lecturer_a) if t.kind == "submit")
    text = (
        _login("a.iqac").get(f"/workflow/{task.offering_id}/{task.programme_id}/").content.decode()
    )
    # IQAC holds no right to submit a section's marks, so no Submit button is offered to them
    assert "/submit/" not in text and ">Submit<" not in text
