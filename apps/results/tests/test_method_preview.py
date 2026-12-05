"""Dry run of a method on a course's real marks: what would change, and that nothing is stored."""

import copy
import json

import pytest
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.audit.models import AuditEvent
from apps.methodology import services as methods
from apps.methodology.models import MethodVersion
from apps.results import services as results
from apps.results.models import CalculationRun, ResultValue
from apps.tenancy.services import college_context

from .helpers import METHOD, make_results_env

pytestmark = [pytest.mark.integration]


def _harsher_levels() -> str:
    """The same rules with the levels worth less: every level 3 becomes 1.5, and so on."""
    raw = copy.deepcopy(METHOD)
    raw["levels"]["bands"] = [
        {"min_pct": 60, "level": "1.5"},
        {"min_pct": 50, "level": "1"},
        {"min_pct": 10, "level": "0.5"},
    ]
    return json.dumps(raw)


def _weights_moved() -> str:
    raw = copy.deepcopy(METHOD)
    raw["final"] = {"direct": "0.9", "indirect": "0.1"}
    return json.dumps(raw)


def _draft(r, text: str):  # type: ignore[no-untyped-def]
    with college_context(r.college.id):
        return methods.create_draft(methods.create_method("Another method"), text)


def test_the_preview_lists_every_changed_value_and_the_status_flip(db: None) -> None:
    r = make_results_env()
    version = _draft(r, _harsher_levels())
    with college_context(r.college.id):
        preview = results.preview_method(r.offering, r.programme, version)
    assert preview.compared and "Test method" in preview.current
    rows = {(x.area, x.item, x.what): (x.before, x.after, x.flip) for x in preview.rows}
    assert rows[("Course", "course", "value")][:2] == ("2.92", "1.76")
    assert rows[("Course", "course", "target")] == ("attained", "not attained", True)
    assert (
        rows[("Tool result", "INT1/CO1", "level")][1]
        != rows[("Tool result", "INT1/CO1", "level")][0]
    )


def test_a_small_change_is_listed_without_a_status_change(db: None) -> None:
    r = make_results_env()
    version = _draft(r, _weights_moved())
    with college_context(r.college.id):
        preview = results.preview_method(r.offering, r.programme, version)
    rows = {(x.area, x.item, x.what): x for x in preview.rows}
    assert rows[("Course", "course", "value")].before == "2.92"
    assert rows[("Course", "course", "value")].after == "2.91"  # shown as the method shows it
    assert not any(x.flip for x in preview.rows)


def test_the_method_already_in_force_changes_nothing(db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        active = MethodVersion.objects.get(status=MethodVersion.Status.ACTIVE)
        preview = results.preview_method(r.offering, r.programme, active)
    assert preview.compared and preview.rows == []


def test_a_preview_stores_nothing_and_writes_no_audit_event(db: None) -> None:
    r = make_results_env()
    version = _draft(r, _harsher_levels())
    with college_context(r.college.id):
        before = (
            CalculationRun.objects.count(),
            ResultValue.objects.count(),
            AuditEvent.objects.count(),
            results.latest_run(r.offering, r.programme),
        )
        results.preview_method(r.offering, r.programme, version)
        after = (
            CalculationRun.objects.count(),
            ResultValue.objects.count(),
            AuditEvent.objects.count(),
            results.latest_run(r.offering, r.programme),
        )
    assert before == after


def test_a_version_that_is_not_a_valid_method_says_so_and_compares_nothing(db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        method = methods.create_method("Broken")
        broken = MethodVersion.objects.create(method=method, number=1, config_text="{not json")
        preview = results.preview_method(r.offering, r.programme, broken)
    assert not preview.compared and preview.rows == []
    assert "not a valid method" in preview.problems[0]


def test_a_course_with_no_method_gives_the_reason_instead_of_a_comparison(db: None) -> None:
    r = make_results_env(with_marks=False)
    version = _draft(r, _harsher_levels())
    with college_context(r.college.id):
        from apps.methodology.models import MethodAssignment

        MethodAssignment.objects.all().delete()
        preview = results.preview_method(r.offering, r.programme, version)
    assert not preview.compared
    assert any("No method is assigned" in p for p in preview.problems)


def _login(username: str) -> Client:
    client = Client()
    assert (
        client.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code
        == 302
    )
    return client


def test_the_preview_page_shows_the_changes_to_the_method_editor_only(committed_db: None) -> None:
    r = make_results_env()
    version = _draft(r, _harsher_levels())
    url = f"/results/method-preview/{version.pk}/"
    iqac = _login("a.iqac")
    page = iqac.get(url).content.decode()
    assert "Preview this method on a course" in page and "Nothing would change" not in page
    chosen = iqac.get(url, {"offering": str(r.offering.pk)}).content.decode()
    assert "would change" in chosen and "status change" in chosen
    assert "not attained" in chosen
    assert _login("a.lecturer_a").get(url).status_code == 403  # no right to edit methods
    assert _login("a.hod").get(url).status_code == 403


def test_another_college_cannot_preview_or_pick_this_colleges_course(committed_db: None) -> None:
    a = make_results_env("a")
    b = make_results_env("b")
    version = _draft(a, _harsher_levels())
    other = _login("b.iqac")
    assert other.get(f"/results/method-preview/{version.pk}/").status_code == 404
    own = _draft(b, _harsher_levels())
    page = other.get(
        f"/results/method-preview/{own.pk}/", {"offering": str(a.offering.pk)}
    ).content.decode()
    assert "Another method version" not in page  # no preview ran for the other college's course
    assert str(a.offering.pk) not in page


def test_values_that_round_to_the_same_text_are_shown_in_full(db: None) -> None:
    r = make_results_env()
    raw = copy.deepcopy(METHOD)
    raw["final"] = {"direct": "0.79", "indirect": "0.21"}
    version = _draft(r, json.dumps(raw))
    with college_context(r.college.id):
        preview = results.preview_method(r.offering, r.programme, version)
    row = next(x for x in preview.rows if (x.area, x.item, x.what) == ("Final CO", "CO1", "value"))
    # Course CO1 is 2.84 now and 2.842 with the new weights: both truncate to 2.84, so a row
    # that read "2.84 to 2.84" would look like a mistake.
    assert (row.before, row.after) == ("2.84", "2.842")
