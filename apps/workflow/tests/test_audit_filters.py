"""The audit viewer's filters and its CSV export."""

import csv
import io
import uuid
from datetime import UTC, datetime

import pytest
from django.core.cache import cache
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.audit import services as audit
from apps.audit.models import AuditEvent
from apps.tenancy.services import college_context

from .helpers import make_wf_env

pytestmark = [pytest.mark.integration]


def _login(username: str) -> Client:
    client = Client()
    assert (
        client.post("/accounts/login/", {"username": username, "password": PASSWORD}).status_code
        == 302
    )
    return client


def _events(w) -> uuid.UUID:  # type: ignore[no-untyped-def]
    actor = uuid.uuid4()
    with college_context(w.college.id):
        audit.record("note.made", "thing", entity_id="t1", actor_id=actor, reason="first")
        audit.record("note.made", "other", entity_id="t2", reason="second")
        audit.record("sign.done", "thing", entity_id="t3", actor_id=actor, reason="third")
    return actor


def _rows(response) -> list[list[str]]:  # type: ignore[no-untyped-def]
    return list(csv.reader(io.StringIO(response.content.decode())))


def test_filters_narrow_the_list_by_action_entity_and_person(committed_db: None) -> None:
    w = make_wf_env()
    actor = _events(w)
    iqac = _login("a.iqac")
    page = iqac.get("/workflow/audit/?action=note&entity=thing").content.decode()
    assert "first" in page and "second" not in page and "third" not in page
    page = iqac.get(f"/workflow/audit/?actor={actor}").content.decode()
    assert "first" in page and "third" in page and "second" not in page


def test_filters_by_date_include_both_end_days(committed_db: None) -> None:
    w = make_wf_env()
    _events(w)
    today = datetime.now(UTC).date().isoformat()
    iqac = _login("a.iqac")
    assert "first" in iqac.get(f"/workflow/audit/?since={today}&until={today}").content.decode()
    assert "first" not in iqac.get("/workflow/audit/?until=2000-01-01").content.decode()
    assert "first" not in iqac.get("/workflow/audit/?since=2999-01-01").content.decode()


def test_a_bad_filter_value_says_so_and_does_not_break_the_page(committed_db: None) -> None:
    w = make_wf_env()
    _events(w)
    response = _login("a.iqac").get("/workflow/audit/?since=yesterday&actor=not-an-id")
    assert response.status_code == 200
    assert b"not a date" in response.content and b"not a valid person id" in response.content


def test_the_csv_export_honours_the_filters_and_leaves_out_the_payloads(
    committed_db: None,
) -> None:
    w = make_wf_env()
    _events(w)
    with college_context(w.college.id):
        audit.record("secret.change", "thing", before={"name": "X"}, after={"name": "Y"})
    response = _login("a.iqac").get("/workflow/audit/?action=note&export=csv")
    assert response["Content-Type"].startswith("text/csv")
    assert "attachment" in response["Content-Disposition"]
    rows = _rows(response)
    assert rows[0] == ["seq", "when", "who", "action", "record", "reason"]
    assert {r[3] for r in rows[1:]} == {"note.made"} and len(rows) == 3
    assert "secret" not in response.content.decode() and '"name"' not in response.content.decode()


def test_a_csv_cell_that_starts_with_a_formula_character_is_defused(committed_db: None) -> None:
    w = make_wf_env()
    with college_context(w.college.id):
        audit.record("note.made", "thing", reason='=HYPERLINK("http://evil")')
    rows = _rows(_login("a.iqac").get("/workflow/audit/?action=note&export=csv"))
    assert rows[1][5].startswith("'=")


def test_an_export_is_itself_audited(committed_db: None) -> None:
    w = make_wf_env()
    _events(w)
    _login("a.iqac").get("/workflow/audit/?action=note&export=csv")
    with college_context(w.college.id):
        event = AuditEvent.objects.filter(action="audit.exported").get()
    assert "action=note" in event.reason


def test_a_hod_exports_only_their_own_department(committed_db: None) -> None:
    w = make_wf_env()
    _events(w)
    with college_context(w.college.id):
        audit.record("note.made", "thing", entity_id=str(w.offering.pk), reason="mine")
    rows = _rows(_login("a.hod").get("/workflow/audit/?export=csv"))
    reasons = {r[5] for r in rows[1:]}
    assert "mine" in reasons and "first" not in reasons


def test_the_export_needs_the_audit_right_and_is_rate_limited(committed_db: None) -> None:
    cache.clear()
    w = make_wf_env()
    _events(w)
    assert _login("a.lecturer_a").get("/workflow/audit/?export=csv").status_code == 403
    iqac = _login("a.iqac")
    codes = [iqac.get("/workflow/audit/?export=csv").status_code for _ in range(7)]
    assert codes[0] == 200 and codes[-1] == 429
    cache.clear()
