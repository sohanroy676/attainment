"""The method wizard: plain fields that edit a draft's key settings without hand-written JSON."""

import json
from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.test import Client

from apps.accounts.models import Role
from apps.accounts.services import assign_role
from apps.accounts.tests.helpers import PASSWORD, make_college, make_user
from apps.methodology import services
from apps.tenancy.services import college_context

pytestmark = [pytest.mark.integration]


def _draft():  # type: ignore[no-untyped-def]
    return services.create_from_template("vasavi_theory")


def test_the_settings_are_read_from_the_config(db: None) -> None:
    college = make_college("a")
    with college_context(college.id):
        settings = services.wizard_settings(_draft().config_text)
    assert [b["min_pct"] for b in settings["bands"]] == ["60", "50", "10"]
    assert settings["pass_pct"]["SEE"] == "60"
    assert settings["direct"]["SEE"] == "0.6"
    assert settings["final"] == {"direct": "0.8", "indirect": "0.2"}
    assert settings["precision"] == {"mode": "truncate", "places": "2"}


def test_changes_are_applied_and_the_rest_of_the_config_is_left_alone(db: None) -> None:
    college = make_college("a")
    with college_context(college.id):
        text = _draft().config_text
        new = services.apply_wizard(text, {"pass_SEE": "55", "band_1_min_pct": "45"})
    before, after = json.loads(text), json.loads(new)
    assert after["tools"]["SEE"]["pass_pct"] == 55
    assert after["levels"]["bands"][1]["min_pct"] == 45
    after["tools"]["SEE"]["pass_pct"] = before["tools"]["SEE"]["pass_pct"]
    after["levels"]["bands"][1]["min_pct"] = before["levels"]["bands"][1]["min_pct"]
    assert after == before


def test_decimals_stay_exact(db: None) -> None:
    college = make_college("a")
    with college_context(college.id):
        new = services.apply_wizard(
            _draft().config_text, {"direct_SEE": "0.55", "direct_INTERNAL": "0.35"}
        )
    assert '"SEE": 0.55' in new and '"INTERNAL": 0.35' in new
    services.parse_config(new)


@pytest.mark.parametrize("value", ["abc", "", "1e400", "-5", "NaN", "101"])
def test_a_bad_number_is_refused_naming_the_field(db: None, value: str) -> None:
    college = make_college("a")
    with college_context(college.id), pytest.raises(ValidationError, match="Pass mark for SEE"):
        services.apply_wizard(_draft().config_text, {"pass_SEE": value})


def test_unknown_fields_are_ignored(db: None) -> None:
    college = make_college("a")
    with college_context(college.id):
        text = _draft().config_text
        assert json.loads(services.apply_wizard(text, {"pass_NOPE": "5", "x": "1"})) == json.loads(
            text
        )


def test_weights_that_do_not_add_up_are_refused_by_the_schema(db: None) -> None:
    college = make_college("a")
    with college_context(college.id):
        draft = _draft()
        new = services.apply_wizard(draft.config_text, {"direct_SEE": "0.9"})
        with pytest.raises(ValidationError):
            services.update_draft(draft, new)


def _login(role: str, code: str = "a"):  # type: ignore[no-untyped-def]
    college = make_college(code)
    user = make_user(college, f"{code}.u")
    with college_context(college.id):
        assign_role(user, role)
    client = Client()
    assert (
        client.post("/accounts/login/", {"username": f"{code}.u", "password": PASSWORD}).status_code
        == 302
    )
    return college, client


def test_the_wizard_page_saves_a_draft(committed_db: None) -> None:
    college, client = _login(Role.IQAC, "a")
    with college_context(college.id):
        draft = _draft()
    url = f"/methods/version/{draft.pk}/wizard/"
    page = client.get(url)
    assert page.status_code == 200 and b'name="pass_SEE"' in page.content
    response = client.post(
        url, {"pass_SEE": "55", "rounding_mode": "round", "rounding_places": "1"}
    )
    assert response.status_code == 302
    with college_context(college.id):
        draft.refresh_from_db()
    raw = json.loads(draft.config_text)
    assert raw["tools"]["SEE"]["pass_pct"] == 55
    assert raw["precision"]["default"] == {"mode": "round", "places": 1}


def test_a_bad_value_shows_the_error_and_saves_nothing(committed_db: None) -> None:
    college, client = _login(Role.IQAC, "a")
    with college_context(college.id):
        draft = _draft()
        before = draft.config_text
    response = client.post(f"/methods/version/{draft.pk}/wizard/", {"pass_SEE": "abc"})
    assert response.status_code == 200 and b"Pass mark for SEE" in response.content
    with college_context(college.id):
        draft.refresh_from_db()
    assert draft.config_text == before


def test_an_active_version_has_no_wizard(committed_db: None) -> None:
    college, client = _login(Role.IQAC, "a")
    with college_context(college.id):
        draft = _draft()
        services.activate(draft, date(2025, 6, 1))
    assert client.get(f"/methods/version/{draft.pk}/wizard/").status_code == 404
    assert (
        client.post(f"/methods/version/{draft.pk}/wizard/", {"pass_SEE": "55"}).status_code == 404
    )


def test_only_a_method_editor_may_use_the_wizard(committed_db: None) -> None:
    college, client = _login(Role.LECTURER)
    with college_context(college.id):
        draft = _draft()
    assert client.get(f"/methods/version/{draft.pk}/wizard/").status_code == 403


def test_another_colleges_draft_is_not_found(committed_db: None) -> None:
    _, client = _login(Role.IQAC, "a")
    other = make_college("b")
    with college_context(other.id):
        draft = _draft()
    assert client.get(f"/methods/version/{draft.pk}/wizard/").status_code == 404
