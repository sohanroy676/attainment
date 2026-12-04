"""What is still missing on a marks sheet: counts and roll numbers, never a guess."""

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.marks import services as marks
from apps.tenancy.services import college_context

from .helpers import make_env

pytestmark = [pytest.mark.integration]


def _fill(env, enrolments, assessment, code: str, texts: list[str]) -> None:  # type: ignore[no-untyped-def]
    part = assessment.parts.get(code=code)
    for enrolment, text in zip(enrolments, texts, strict=True):
        state, value = marks.parse_mark_text(text, part.max)
        row = marks.get_row(enrolment, assessment, create=True)
        marks.save_cell(row, part, state, value, env.lecturer_a)


def test_an_untouched_sheet_is_entirely_missing(db: None) -> None:
    env = make_env()
    with college_context(env.college.id):
        c = marks.completeness(env.internal, env.s.section_a)
    assert (c.students, c.complete, c.incomplete, c.missing_cells) == (5, 0, 5, 10)
    assert c.missing_rolls == ["1", "2", "3", "4", "5"]


def test_partly_filled_rows_are_counted_and_named(db: None) -> None:
    env = make_env()
    with college_context(env.college.id):
        _fill(env, env.enrolments_a, env.internal, "1a", ["4"] * 5)
        _fill(env, env.enrolments_a[:3], env.internal, "1b", ["2", "0", "AB"])
        c = marks.completeness(env.internal, env.s.section_a)
    assert (c.students, c.complete, c.incomplete, c.missing_cells) == (5, 3, 2, 2)
    assert c.missing_rolls == ["4", "5"]


def test_zero_and_absent_count_as_filled_but_a_cleared_cell_does_not(db: None) -> None:
    env = make_env()
    with college_context(env.college.id):
        _fill(env, env.enrolments_a[:1], env.internal, "1a", ["0"])
        _fill(env, env.enrolments_a[:1], env.internal, "1b", ["AB"])
        assert marks.completeness(env.internal, env.s.section_a).complete == 1
        _fill(env, env.enrolments_a[:1], env.internal, "1b", [""])
        assert marks.completeness(env.internal, env.s.section_a).complete == 0


def test_other_sections_do_not_count(db: None) -> None:
    env = make_env()
    with college_context(env.college.id):
        _fill(env, env.enrolments_a, env.internal, "1a", ["4"] * 5)
        c = marks.completeness(env.internal, env.s.section_b)
    assert c.students == 2 and c.missing_cells == 4


def test_a_long_list_of_missing_rolls_is_cut_short(db: None) -> None:
    env = make_env(students_a=30)
    with college_context(env.college.id):
        c = marks.completeness(env.internal, env.s.section_a)
    assert c.incomplete == 30 and len(c.missing_rolls) == marks.MAX_ROLLS_LISTED


def test_the_start_page_and_the_grid_show_it(committed_db: None) -> None:
    env = make_env()
    with college_context(env.college.id):
        _fill(env, env.enrolments_a, env.internal, "1a", ["4"] * 5)
    client = Client()
    client.post("/accounts/login/", {"username": env.lecturer_a.username, "password": PASSWORD})
    page = client.get("/marks/").content.decode()
    assert "0 of 5 students complete" in page
    grid = client.get(f"/marks/{env.internal.pk}/{env.s.section_a.pk}/").content.decode()
    assert "Still missing" in grid and "5 students" in grid
