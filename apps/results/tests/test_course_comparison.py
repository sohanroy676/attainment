"""A course's computed values beside the ones typed in its old workbook (design 8.13)."""

import openpyxl
import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from apps.accounts.tests.helpers import PASSWORD
from apps.audit.models import AuditEvent
from apps.imports.historic_course import import_course_historic
from apps.imports.parsers import UnreadableFile
from apps.results import services
from apps.results.models import CourseHistoric, ResultValue
from apps.tenancy.services import college_context

from .helpers import make_results_env

pytestmark = [pytest.mark.integration]


def _computed(r):  # type: ignore[no-untyped-def]
    """The stored values of the latest run, as text."""
    with college_context(r.college.id):
        run = services.latest_run(r.offering, r.programme) or services.calculate(
            r.offering, r.programme
        )
        return {(v.entity, v.key): v.value for v in ResultValue.objects.filter(run=run)}


def _rows(r):  # type: ignore[no-untyped-def]
    with college_context(r.college.id):
        return {
            (x.code, x.kind): x
            for x in services.compare_course_with_imported(r.offering, r.programme)
        }


def _file(r, **changes: str) -> bytes:  # type: ignore[no-untyped-def]
    """A correct old-workbook file for the course; `changes` replace single cells."""
    values = _computed(r)
    cells = {
        "CO1": (values[("co_direct", "CO1")], values[("co_final", "CO1")]),
        "CO2": (values[("co_direct", "CO2")], values[("co_final", "CO2")]),
    }
    lines = ["Outcome,Direct,Final"]
    for code, (direct, final) in cells.items():
        lines.append(f"{code},{changes.get(code + 'd', direct)},{changes.get(code + 'f', final)}")
    lines.append(f"Course,,{changes.get('course', values[('course', 'course')])}")
    return ("\n".join(lines) + "\n").encode()


def _import(r, content: bytes, name: str = "old.csv"):  # type: ignore[no-untyped-def]
    with college_context(r.college.id):
        return import_course_historic(r.offering, r.programme, name, content, r.iqac)


def test_a_matching_old_workbook_shows_no_difference(db: None) -> None:
    r = make_results_env()
    _import(r, _file(r))
    rows = _rows(r)
    assert len(rows) == 5  # CO1 and CO2 direct, CO1 and CO2 final, the course
    assert not any(x.differs for x in rows.values())


def test_a_different_value_is_marked_with_the_difference(db: None) -> None:
    r = make_results_env()
    _import(r, _file(r, CO1f="2.5", course="2.9"))
    rows = _rows(r)
    assert rows[("CO1", "Final CO")].differs and rows[("CO1", "Final CO")].imported == "2.5"
    assert rows[("Course", "Course")].differs
    assert not rows[("CO2", "Final CO")].differs


def test_values_are_compared_at_the_precision_the_method_shows(db: None) -> None:
    r = make_results_env()
    # the computed course value is 2.92; "2.9200" and "2.920" are the same number to the method
    _import(r, _file(r, course="2.9200"))
    assert not _rows(r)[("Course", "Course")].differs


def test_nothing_to_compare_until_the_course_is_calculated_and_uploaded(db: None) -> None:
    r = make_results_env(with_marks=False)
    with college_context(r.college.id):
        assert services.compare_course_with_imported(r.offering, r.programme) == []


def test_a_new_upload_replaces_the_same_kinds_and_the_old_values_stay_in_the_audit_log(
    db: None,
) -> None:
    r = make_results_env()
    _import(r, _file(r, CO1f="1"))
    _import(r, _file(r))
    with college_context(r.college.id):
        assert CourseHistoric.objects.count() == 5
        assert CourseHistoric.objects.get(kind="co_final", key="CO1").value != "1"
        assert AuditEvent.objects.filter(action="results.coursehistoric.deleted").count() == 5


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "empty"),
        (b"Code,Final\nCO1,2\n", "must be 'Outcome'"),
        (b"Outcome,Other\nCO1,2\n", "'Direct' or a 'Final'"),
        (b"Outcome,Final\nCO9,2\n", "CO9 is not an outcome"),
        (b"Outcome,Final\nPO1,2\n", "PO1 is not an outcome"),
        (b"Outcome,Final\nCO1,abc\n", "not a number"),
        (b"Outcome,Final\nCO1,11\n", "outside 0 to 10"),
        (b"Outcome,Final\nCO1,-1\n", "outside 0 to 10"),
        (b"Outcome,Final\nCO1,NaN\n", "outside 0 to 10"),
        (b"Outcome,Final\nCO1,2\nCO1,3\n", "appears again"),
        (b"Outcome,Final\n,\n", "no values"),
        (b"Outcome,Direct\nCourse,2\n", "Course value belongs in the Final"),
    ],
)
def test_a_bad_file_is_refused_whole_and_stores_nothing(
    db: None, content: bytes, message: str
) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        with pytest.raises((ValidationError, UnreadableFile)) as error:
            import_course_historic(r.offering, r.programme, "x.csv", content, r.iqac)
        assert message in " ".join(getattr(error.value, "messages", [str(error.value)]))
        assert CourseHistoric.objects.count() == 0


def test_wrong_kinds_of_file_are_refused(db: None) -> None:
    r = make_results_env()
    with college_context(r.college.id):
        for name, content in (
            ("x.txt", b"Outcome,Final\nCO1,2\n"),
            ("x.xlsx", b"not a zip"),
            ("x.xlsx", b"PK\x03\x04garbage"),
            ("x.csv", b"Outcome,Final\n" + b"CO1,2\n" * 2_000_000),
        ):
            with pytest.raises(UnreadableFile):
                import_course_historic(r.offering, r.programme, name, content, r.iqac)
        assert CourseHistoric.objects.count() == 0


def test_an_excel_file_works_like_a_csv(db: None) -> None:
    r = make_results_env()
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Outcome", "Final"])
    sheet.append(["CO1", 2.84])
    import io

    out = io.BytesIO()
    book.save(out)
    _import(r, out.getvalue(), "old.xlsx")
    with college_context(r.college.id):
        assert CourseHistoric.objects.get().key == "CO1"


def _client(r, role_user) -> Client:  # type: ignore[no-untyped-def]
    client = Client()
    assert (
        client.post(
            "/accounts/login/", {"username": role_user.username, "password": PASSWORD}
        ).status_code
        == 302
    )
    return client


def test_the_pages_and_who_may_use_them(committed_db: None) -> None:
    r = make_results_env()
    compare = f"/results/{r.offering.pk}/compare/"
    upload = f"/imports/historic-course/{r.offering.pk}/?programme={r.programme.pk}"
    iqac, hod, lecturer = _client(r, r.iqac), _client(r, r.hod), _client(r, r.env.lecturer_a)
    assert iqac.get(compare).status_code == 200 and hod.get(compare).status_code == 200
    assert iqac.get(upload).status_code == 200
    assert hod.get(upload).status_code == 403 and lecturer.get(upload).status_code == 403
    assert lecturer.get(compare).status_code == 403
    done = iqac.post(
        upload,
        {"file": SimpleUploadedFile("old.csv", _file(r))},
    )
    assert done.status_code == 302 and done["Location"].startswith(compare)
    page = iqac.get(compare).content
    assert b"Same" in page and b"Differs" not in page
    refused = iqac.post(upload, {"file": SimpleUploadedFile("bad.csv", b"Outcome,Final\nCO9,2\n")})
    assert refused.status_code == 200 and b"CO9 is not an outcome" in refused.content
    assert Client().get(compare).status_code == 302


def test_another_college_sees_nothing_and_cannot_reach_the_pages(committed_db: None) -> None:
    a, b = make_results_env("a"), make_results_env("b")
    _import(a, _file(a))
    with college_context(b.college.id):
        assert CourseHistoric.objects.count() == 0  # row-level security hides a's rows
    client = _client(b, b.iqac)
    assert client.get(f"/results/{a.offering.pk}/compare/").status_code == 404
    assert client.get(f"/imports/historic-course/{a.offering.pk}/").status_code == 404
    before = None
    with college_context(a.college.id):
        before = CourseHistoric.objects.count()
    client.post(
        f"/imports/historic-course/{a.offering.pk}/",
        {"file": SimpleUploadedFile("x.csv", b"Outcome,Final\nCO1,1\n")},
    )
    with college_context(a.college.id):
        assert CourseHistoric.objects.count() == before
