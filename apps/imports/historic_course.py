"""Import a course's old-workbook CO and course values (.csv or .xlsx), to compare them.

Layout: the first row is `Outcome`, then `Direct` and/or `Final`. Each following row is one CO
(CO1, CO2 ...) with its value (0 to 10) in those columns; a row `Course` carries the course value
in the `Final` column. An empty cell is skipped. Everything is checked before anything is saved,
and the uploaded file is kept as the source. The values are only ever compared, never used.
"""

import hashlib
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.academics.models import CourseOffering, Programme
from apps.accounts.models import User
from apps.audit import services as audit
from apps.outcomes import services as outcomes
from apps.results import services as results
from apps.results.models import CourseHistoric

from .models import ImportBatch
from .parsers import MAX_BYTES, MAX_ROWS, ZIP_MAGIC, UnreadableFile, _csv_rows, _xlsx_rows

COLUMNS = {"direct": CourseHistoric.Kind.CO_DIRECT, "final": CourseHistoric.Kind.CO_FINAL}
COURSE_KEY = "course"


@dataclass
class CourseSheet:
    values: dict[tuple[str, str], Decimal] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def _rows(filename: str, content: bytes) -> list[list[str]]:
    if len(content) > MAX_BYTES:
        raise UnreadableFile("The file is larger than 10 MB.")
    lowered = filename.lower()
    if lowered.endswith(".xlsx"):
        if not content.startswith(ZIP_MAGIC):
            raise UnreadableFile("This is not a real Excel (.xlsx) file.")
        return _xlsx_rows(content)
    if lowered.endswith(".csv"):
        return _csv_rows(content)
    raise UnreadableFile("Please upload a .csv or .xlsx file.")


def parse_course_historic(filename: str, content: bytes, offering: CourseOffering) -> CourseSheet:
    rows = _rows(filename, content)
    if not rows:
        raise UnreadableFile("The file is empty.")
    if len(rows) > MAX_ROWS:
        raise UnreadableFile("The file has too many rows.")
    header = [h.strip().lower() for h in rows[0]]
    if not header or header[0] != "outcome":
        raise UnreadableFile("The first cell of the first row must be 'Outcome'.")
    wanted = {col: COLUMNS[name] for col, name in enumerate(header) if name in COLUMNS}
    if not wanted:
        raise UnreadableFile("The first row needs a 'Direct' or a 'Final' column.")
    definition = outcomes.newest_definition(offering.course)
    known = set() if definition is None else {o.code for o in definition.outcomes.all()}
    sheet = CourseSheet()
    seen: set[str] = set()
    for number, row in enumerate(rows[1:], start=2):
        code = row[0].strip() if row else ""
        if not code:
            continue
        is_course = code.lower() == COURSE_KEY
        if not is_course and code not in known:
            sheet.problems.append(f"Row {number}: {code} is not an outcome of this course.")
            continue
        if code.lower() in seen:
            sheet.problems.append(f"Row {number}: {code} appears again.")
            continue
        seen.add(code.lower())
        for col, kind in wanted.items():
            raw = row[col].strip() if col < len(row) else ""
            if raw == "":
                continue
            if is_course and kind != CourseHistoric.Kind.CO_FINAL:
                sheet.problems.append(
                    f"Row {number}: the Course value belongs in the Final column."
                )
                continue
            try:
                value = Decimal(raw)
            except InvalidOperation:
                sheet.problems.append(f"Row {number}, {header[col]}: {raw!r} is not a number.")
                continue
            if not value.is_finite() or not 0 <= value <= 10:
                sheet.problems.append(f"Row {number}, {header[col]}: {raw} is outside 0 to 10.")
                continue
            if is_course:
                sheet.values[(CourseHistoric.Kind.COURSE, COURSE_KEY)] = value
            else:
                sheet.values[(kind, code)] = value
    if not sheet.values and not sheet.problems:
        sheet.problems.append("The sheet has no values.")
    return sheet


def import_course_historic(
    offering: CourseOffering,
    programme: Programme,
    filename: str,
    content: bytes,
    actor: User | None = None,
) -> ImportBatch:
    """Read the file and store its values for the course. All or nothing; the file is kept."""
    sheet = parse_course_historic(filename, content, offering)
    if sheet.problems:
        raise ValidationError(sheet.problems)
    with transaction.atomic():
        record = ImportBatch.objects.create(
            kind=ImportBatch.Kind.HISTORIC,
            status=ImportBatch.Status.COMMITTED,
            filename=filename[:200],
            file_sha256=hashlib.sha256(content).hexdigest(),
            uploaded_by=actor,
            file_content=content,
            report={"values": len(sheet.values)},
        )
        results.store_course_historic(offering, programme, sheet.values, record, actor)
        audit.record_model(
            "created", record, actor_id=None if actor is None else actor.pk,
            after={"status": record.status, "values": len(sheet.values)},
            reason=f"old-workbook values imported for course {offering.course.title}",
        )  # fmt: skip
    return record
