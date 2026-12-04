"""The home page, the menu and the marks start page: what each role is shown and linked to."""

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD

from .helpers import make_env

pytestmark = [pytest.mark.integration]


def _login(username: str) -> Client:
    client = Client()
    assert (
        client.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code
        == 302
    )
    return client


def test_a_lecturer_sees_their_course_and_only_the_menu_entries_they_can_use(
    committed_db: None,
) -> None:
    env = make_env()
    page = _login("a.lecturer_a").get("/").content.decode()
    assert env.s.course.title in page
    assert 'href="/marks/"' in page and 'href="/accounts/help/"' in page
    assert 'href="/workflow/"' in page
    for hidden in ("/methods/", "/workflow/audit/", "/privacy/retention/", "/imports/", "/admin/"):
        assert f'href="{hidden}"' not in page
    assert 'class="current"' in page  # the menu marks where you are


def test_the_auditor_and_the_exam_branch_get_their_own_entries(committed_db: None) -> None:
    make_env()
    auditor = _login("a.auditor").get("/").content.decode()
    assert 'href="/workflow/audit/"' in auditor and 'href="/imports/"' not in auditor
    exam = _login("a.exam").get("/").content.decode()
    assert 'href="/marks/"' in exam and 'href="/workflow/audit/"' not in exam


def test_the_marks_page_lists_only_the_lecturers_own_section(committed_db: None) -> None:
    env = make_env()
    page = _login("a.lecturer_a").get("/marks/").content.decode()
    assert f"/marks/{env.internal.pk}/{env.s.section_a.pk}/" in page
    assert f"/marks/{env.internal.pk}/{env.s.section_b.pk}/" not in page
    assert f"/marks/{env.internal.pk}/{env.s.section_a.pk}/template/" in page
    # The SEE is the exam branch's to enter: a lecturer may only look at it.
    assert f"/marks/{env.see.pk}/scripts/" not in page and f"/marks/{env.see.pk}/see/" not in page
    other = _login("a.lecturer_b").get("/marks/").content.decode()
    assert f"/marks/{env.internal.pk}/{env.s.section_b.pk}/" in other
    assert f"/marks/{env.internal.pk}/{env.s.section_a.pk}/" not in other


def test_the_exam_branch_sees_the_see_with_its_upload_steps_only(committed_db: None) -> None:
    env = make_env()
    page = _login("a.exam").get("/marks/").content.decode()
    assert f"/marks/{env.see.pk}/scripts/" in page and f"/marks/{env.see.pk}/see/" in page
    assert f"/marks/{env.internal.pk}/" not in page


def test_the_auditor_can_open_marks_but_not_edit_or_upload(committed_db: None) -> None:
    env = make_env()
    page = _login("a.auditor").get("/marks/").content.decode()
    assert f"/marks/{env.internal.pk}/{env.s.section_a.pk}/" in page and "View marks" in page
    assert "/template/" not in page and "Upload filled sheet" not in page


def test_another_colleges_courses_never_appear(committed_db: None) -> None:
    a = make_env("a")
    b = make_env("b")
    assert a.s.course.title == b.s.course.title  # same names, so only the ids can tell them apart
    page = _login("b.lecturer_a").get("/marks/").content.decode()
    assert f"/marks/{b.internal.pk}/{b.s.section_a.pk}/" in page
    assert str(a.internal.pk) not in page and str(a.s.section_a.pk) not in page
    home = _login("b.lecturer_a").get("/").content.decode()
    assert str(a.s.offering.pk) not in home


def test_a_paper_that_is_not_set_up_says_who_to_ask(committed_db: None) -> None:
    from apps.tenancy.services import college_context

    env = make_env()
    with college_context(env.college.id):
        env.internal.parts.all().delete()
    page = _login("a.lecturer_a").get("/marks/").content.decode()
    assert "Ask the course coordinator to set up the question paper first" in page
    assert f"/marks/{env.internal.pk}/{env.s.section_a.pk}/" not in page


def test_the_help_page_needs_a_login_and_a_message_shows_exactly_once(
    committed_db: None,
) -> None:
    env = make_env()
    assert Client().get("/accounts/help/")["Location"].startswith("/accounts/login/")
    client = _login("a.lecturer_a")
    assert b"How Attainment works" in client.get("/accounts/help/").content
    url = f"/marks/{env.internal.pk}/{env.s.section_a.pk}/"
    posted = client.post(url, {f"cell:{env.enrolments_a[0].pk}:1a": "3"}, follow=True)
    assert posted.content.decode().count("Saved 1 marks.") == 1


def test_the_home_page_says_whether_anything_is_waiting_and_pages_link_back(
    committed_db: None,
) -> None:
    env = make_env()
    lecturer = _login("a.lecturer_a")
    assert "Nothing is waiting for you right now" in lecturer.get("/").content.decode()
    # Marks entered: the section is ready to submit, so a task appears.
    url = f"/marks/{env.internal.pk}/{env.s.section_a.pk}/"
    lecturer.post(url, {f"cell:{env.enrolments_a[0].pk}:1a": "3"})
    page = lecturer.get("/").content.decode()
    assert "waiting for you" in page and "Nothing is waiting" not in page
    section = lecturer.get(f"/results/{env.s.offering.pk}/section/{env.s.section_a.pk}/")
    assert section.status_code == 200
    assert 'class="crumbs"' in section.content.decode()  # a way back to the home page
