"""Results' public interface: build the input, run the engine, store the run, explain it.

The engine itself never touches the database. This module collects an input snapshot from the
other modules (through their services), runs `engine.run_offering`, and stores the outcome with
the method version, engine version and input hash.
"""

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from apps.academics.models import Batch, Course, CourseOffering, Programme, Section
from apps.accounts.models import User
from apps.accounts.services import has_permission
from apps.assessments import services as papers
from apps.audit import services as audit
from apps.marks import services as marks
from apps.methodology import services as methods
from apps.outcomes import services as outcomes
from apps.outcomes.models import CourseDefinitionVersion, ProgrammeOutcome, Target
from apps.roster.models import Enrolment
from apps.tenancy.services import college_context, get_current_college_id
from engine.batch import BatchCourse, BatchInput, batch_result_to_dict, run_batch
from engine.compare import compare_values
from engine.diff import Change, diff_methods
from engine.display import display
from engine.errors import EngineError
from engine.gaps import Gap, below_target, weakest_questions
from engine.hashing import result_to_dict
from engine.model import CourseInput, OfferingInput, Override
from engine.pipeline import run_offering
from engine.precision import decimal_text
from engine.schema import MethodConfig
from engine.steps.targets import revise_target
from engine.trace import Trace

from .models import (
    BatchIndirect,
    BatchRun,
    CalculationRun,
    CourseHistoric,
    HistoricResult,
    IndirectValue,
    ResultValue,
)

log = logging.getLogger(__name__)


@dataclass
class Built:
    offering_input: OfferingInput | None = None
    config: MethodConfig | None = None
    version: Any = None
    checklist: list[str] = field(default_factory=list)


def programmes_of(offering: CourseOffering) -> list[Programme]:
    ids = offering.sections.values_list("programme_id", flat=True).distinct()
    return list(Programme.objects.filter(pk__in=ids).order_by("name"))


def latest_definition(offering: CourseOffering) -> CourseDefinitionVersion | None:
    return offering.course.definitions.order_by("-version").first()


def build(offering: CourseOffering, programme: Programme) -> Built:
    """The input snapshot for one offering as seen by one programme (its sections only)."""
    built = Built()
    found = methods.method_for_offering(offering, programme_id=programme.pk)
    if found is None:
        built.checklist.append("No method is assigned to this course (or none is active yet).")
        return built
    version, _assignment = found
    built.version, built.config = version, methods.parse_config(version.config_text)
    definition = latest_definition(offering)
    if definition is None:
        built.checklist.append("The course has no outcomes (COs) defined.")
        return built
    cos = tuple(co.code for co in definition.outcomes.all())
    sections = list(offering.sections.filter(programme=programme).order_by("name"))
    if not sections:
        built.checklist.append("No section of this course belongs to this programme.")
        return built

    tools = built.config.tools
    assessments = {a.tool: a for a in offering.assessments.all() if a.tool in tools}
    overrides = {
        key: Override(pass_mark, reason)
        for key, (pass_mark, reason) in papers.approved_overrides(offering).items()
    }
    for tool in tools:
        if tool not in assessments:
            built.checklist.append(f"There is no paper for {tool}.")
        else:
            for problem in papers.validate_paper(assessments[tool]):
                built.checklist.append(f"{tool}: {problem}")
    section_inputs: dict[str, CourseInput] = {}
    for section in sections:
        enrolled = list(Enrolment.objects.filter(section=section, status=Enrolment.Status.ENROLLED))
        students = tuple(sorted(str(e.student_id) for e in enrolled))
        engine_assessments = {}
        for tool, assessment in assessments.items():
            data = marks.engine_assessment(assessment, [section])
            engine_assessments[tool] = data
            missing = len(students) - len(data.marks)
            if missing > 0:
                built.checklist.append(
                    f"Section {section.name}: {missing} enrolled student(s) have no marks for "
                    f"{assessment.name}."
                )
        section_inputs[section.name] = CourseInput(
            cos=cos, students=students, assessments=engine_assessments, overrides=overrides
        )
    indirect = {i.co_code: i.value for i in IndirectValue.objects.filter(offering=offering)}
    if built.config.final.indirect > 0:
        for co in cos:
            if co not in indirect:
                built.checklist.append(f"No indirect value has been entered for {co}.")
    target = Target.objects.filter(offering=offering).first()
    if target is None:
        built.checklist.append("No target has been set for this course.")
    mapping = outcomes.engine_mapping(definition, programme)
    if not any(mapping.values()):
        built.checklist.append("The CO-PO map is empty, so no PO or PSO values are produced.")
    built.offering_input = OfferingInput(
        cos=cos,
        sections=section_inputs,
        indirect=indirect,
        target=None if target is None else target.value,
        mapping={co: row for co, row in mapping.items() if row},
    )
    return built


def _trace_json(trace: Trace) -> list[dict[str, Any]]:
    return [
        {"step": e.step, "key": e.key, "message": e.message, "data": e.data} for e in trace.entries
    ]


def calculate(
    offering: CourseOffering,
    programme: Programme,
    actor: User | None = None,
    keep: bool = False,
) -> CalculationRun:
    """Run the engine for an offering and one programme and store the result.

    An automatic run replaces the previous latest run that was not kept; a kept run (snapshot)
    stays for good. The run is provisional until nothing is blocked and nothing is missing.
    """
    built = build(offering, programme)
    outputs: dict[str, Any] = {}
    trace: dict[str, Any] = {}
    status = CalculationRun.Status.PROVISIONAL
    engine_version = input_hash = ""
    result = None
    if built.offering_input is not None and built.config is not None:
        out = run_offering(built.config, built.offering_input)
        result = out.result
        engine_version, input_hash = result.engine_version, result.input_hash
        outputs = {
            "course": result_to_dict(result),
            "sections": {s: result_to_dict(o.result) for s, o in out.sections.items()},
            "cos": list(built.offering_input.cos),
            "attained": result.attained,
        }
        trace = {
            "offering": _trace_json(out.trace),
            "sections": {s: _trace_json(o.trace) for s, o in out.sections.items()},
        }
        if result.complete and not built.checklist:
            status = CalculationRun.Status.COMPLETE
        for tool, per_co in result.tool_values.items():
            for co, value in per_co.items():
                if value.status == "blocked":
                    built.checklist.append(
                        f"{tool} for {co} is stopped for review: {value.flag or 'blocked'}."
                    )
        for co, final in result.final.items():
            if final.status == "blocked" and final.note:
                built.checklist.append(f"{co} is stopped for review: {final.note}.")
    with transaction.atomic():
        CalculationRun.objects.filter(
            offering=offering, programme=programme, is_latest=True, kept=False
        ).delete()
        CalculationRun.objects.filter(
            offering=offering, programme=programme, is_latest=True
        ).update(is_latest=False)
        run = CalculationRun.objects.create(
            offering=offering,
            programme=programme,
            method_version=built.version,
            engine_version=engine_version,
            input_hash=input_hash,
            started_by=actor,
            at=timezone.now(),
            status=status,
            kept=keep,
            outputs=outputs,
            trace=trace,
            checklist=built.checklist,
        )
        if result is not None and built.config is not None:
            _store_values(run, built.config, result)
        audit.record_model(
            "created", run, actor_id=None if actor is None else actor.pk,
            after={"status": status, "kept": keep, "input_hash": input_hash},
        )  # fmt: skip
    return run


def _store_values(run: CalculationRun, config: MethodConfig, result: Any) -> None:
    def put(
        entity: str, key: str, value: Decimal | None, status: str, level: str, flags: list[str]
    ) -> None:
        shown = "" if value is None else str(display(config.precision, level, value))
        ResultValue.objects.create(
            run=run, entity=entity, key=key, status=status, flags=flags,
            value=decimal_text(value) or "", display=shown,
        )  # fmt: skip

    for co, v in result.direct.items():
        put("co_direct", co, v.value, v.status, "co", [])
    for co, v in result.final.items():
        put("co_final", co, v.value, v.status, "co", [v.note] if v.note else [])
    course_status = "ok" if result.course is not None else "missing"
    put("course", "course", result.course, course_status, "course", list(result.flags))
    for po, v in result.po.items():
        put("po", po, v.value, v.status, "po", [v.note] if v.note else [])


def latest_run(offering: CourseOffering, programme: Programme) -> CalculationRun | None:
    return CalculationRun.objects.filter(
        offering=offering, programme=programme, is_latest=True
    ).first()


def snapshot(offering: CourseOffering, programme: Programme, actor: User) -> CalculationRun:
    """Keep a run permanently (design 6.6: at submit, approve, sign, or on request)."""
    return calculate(offering, programme, actor=actor, keep=True)


def run_content_hash(run: CalculationRun) -> str:
    """SHA-256 over everything a signature vouches for: inputs, method version and outputs."""
    payload = {
        "input_hash": run.input_hash,
        "engine_version": run.engine_version,
        "method_hash": "" if run.method_version is None else run.method_version.content_hash,
        "outputs": run.outputs,
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def seal(run: CalculationRun, actor: User) -> CalculationRun:
    """Freeze a kept, complete run at sign-off. After this the database refuses any change."""
    if run.signed:
        raise ValidationError("This run is already signed.")
    if not run.kept:
        raise ValidationError("Only a kept run can be signed.")
    if run.status != CalculationRun.Status.COMPLETE:
        raise ValidationError("A result that is stopped for review cannot be signed.")
    run.signed = True
    run.content_hash = run_content_hash(run)
    run.save(update_fields=["signed", "content_hash", "updated_at"])
    audit.record_model(
        "updated", run, actor_id=actor.pk, after={"signed": True, "content_hash": run.content_hash}
    )
    return run


def signed_run(offering: CourseOffering, programme: Programme) -> CalculationRun | None:
    """The newest signed run, or None."""
    return (
        CalculationRun.objects.filter(offering=offering, programme=programme, signed=True)
        .order_by("-at")
        .first()
    )


def overrides_of(offering: CourseOffering) -> list[tuple[str, str, str, str]]:
    """Approved pass-mark overrides as (tool, part, pass mark, reason), for the "overridden"
    marker on result pages."""
    return [
        (tool, part, str(mark.normalize()), reason)
        for (tool, part), (mark, reason) in sorted(papers.approved_overrides(offering).items())
    ]


@dataclass
class TargetProposal:
    current: str
    proposed: str
    rule: str


def proposed_target(run: CalculationRun) -> TargetProposal | None:
    """The target the method's revision rule would set for next time, shown for a person to
    accept (it is never applied by itself). None under the default `manual` rule, or when there
    is no target or no verdict yet."""
    config = _config_of(run)
    course = (run.outputs or {}).get("course") or {}
    if config is None or course.get("target") is None or course.get("attained") is None:
        return None
    rule = config.targets.revise
    if rule.rule == "manual":
        return None
    current = Decimal(course["target"])
    new = revise_target(rule, current, bool(course["attained"]))
    return TargetProposal(
        str(current.normalize()), str(new.normalize()), f"{rule.rule} {rule.value}"
    )


def differs_from_signed(offering: CourseOffering, programme: Programme) -> bool:
    """True when the current result no longer matches the signed one (marks or method moved on)."""
    signed = signed_run(offering, programme)
    latest = latest_run(offering, programme)
    if signed is None or latest is None or latest.pk == signed.pk:
        return False
    return latest.input_hash != signed.input_hash


# explaining a number ---------------------------------------
def explain(run: CalculationRun, key: str) -> list[tuple[str, dict[str, Any]]]:
    """The trace entries behind one value: (scope, entry) pairs, scope being "course" or a section.

    `key` is "TOOL/CO" (for example SEE/CO2), "direct/CO1", "final/CO1", "PO3", or "course".
    For TOOL/CO the entries are the parts tagged to that CO, the aggregation, the band, and the
    choice-selection and normalisation steps of the tool.
    """
    found: list[tuple[str, dict[str, Any]]] = []
    traces = {"course": run.trace.get("offering", [])} | {
        f"section {name}": entries for name, entries in run.trace.get("sections", {}).items()
    }
    tool, _, co = key.partition("/") if "/" in key else (key, "", "")
    for scope, entries in traces.items():
        for entry in entries:
            k, step = entry["key"], entry["step"]
            if k == key:
                found.append((scope, entry))
            elif co and step == "QuestionPass" and k.startswith(tool + "/"):
                if entry["data"].get("co") == co:
                    found.append((scope, entry))
            elif co and step in ("ChoiceSelect", "NormaliseStates") and k.split("/")[0] == tool:
                found.append((scope, entry))
    return found


def explain_visible(run: CalculationRun, key: str, user: User) -> list[tuple[str, dict[str, Any]]]:
    """`explain`, limited to the entries the viewer may see: course entries need `reports.view`
    over the offering, a section's entries need it over that section."""
    allowed_course = has_permission(user, "reports.view", "offering", run.offering_id)
    sections = {s.name: s for s in run.offering.sections.all()}
    entries = []
    for scope, entry in explain(run, key):
        if scope == "course" and allowed_course:
            entries.append((scope, entry))
        elif scope.startswith("section "):
            section = sections.get(scope[8:])
            if section is not None and has_permission(user, "reports.view", "section", section.pk):
                entries.append((scope, entry))
    return entries


# indirect values -------------------------------------------
def set_indirect(
    offering: CourseOffering, values: dict[str, Decimal | str], note: str, actor: User
) -> None:
    """Enter indirect values (one per CO). They are labelled "entered, not measured"."""
    definition = latest_definition(offering)
    known = {co.code for co in definition.outcomes.all()} if definition else set()
    for code, raw in values.items():
        if code not in known:
            raise ValidationError(f"{code} is not an outcome of this course.")
        value = Decimal(raw)
        if not 0 <= value <= 10:
            raise ValidationError(f"{code}: the value must be between 0 and 10.")
    with transaction.atomic():
        for code, raw in values.items():
            row, created = IndirectValue.objects.update_or_create(
                offering=offering, co_code=code,
                defaults={"value": Decimal(raw), "source_note": note, "entered_by": actor},
            )  # fmt: skip
            audit.record_model(
                "created" if created else "updated", row, actor_id=actor.pk,
                after=audit.snapshot(row), reason="indirect value entered, not measured",
            )  # fmt: skip


# automatic recalculation -----------------------------------
def mark_dirty(offering_id: uuid.UUID) -> None:
    """Ask for the offering to be recalculated once, after the current transaction commits."""
    college_id = get_current_college_id()
    if college_id is None:
        return
    pending: set[tuple[uuid.UUID, uuid.UUID]] | None = getattr(connection, "_results_dirty", None)
    if pending is None:
        pending = connection._results_dirty = set()  # type: ignore[attr-defined]
    pending.add((college_id, offering_id))
    # Registered every time on purpose: a rolled-back transaction leaves its entries behind, so
    # a "register once" flag would silence later commits. The flush is idempotent, so the first
    # callback to run does all the work and the others find nothing pending.
    transaction.on_commit(_flush_dirty)


def _flush_dirty() -> None:
    pending: set[tuple[uuid.UUID, uuid.UUID]] = getattr(connection, "_results_dirty", None) or set()
    connection._results_dirty = None  # type: ignore[attr-defined]
    for college_id, offering_id in sorted(pending, key=str):
        try:
            with college_context(college_id):
                offering = CourseOffering.objects.filter(pk=offering_id).first()
                if offering is not None:
                    for programme in programmes_of(offering):
                        calculate(offering, programme)
        except Exception:  # noqa: BLE001 - saving marks must never fail because a recalculation did
            log.exception("Recalculation of offering %s failed", offering_id)


def offerings_with_runs() -> list[uuid.UUID]:
    return list(CalculationRun.objects.values_list("offering_id", flat=True).distinct())


def section_result(run: CalculationRun, section: Section) -> dict[str, Any] | None:
    return run.outputs.get("sections", {}).get(section.name)


# batch roll-up ---------------------------------------------
def batch_outcomes(programme: Programme) -> list[ProgrammeOutcome]:
    """The POs then the PSOs of a programme (latest version of each code), in report order."""
    newest: dict[str, ProgrammeOutcome] = {}
    for row in ProgrammeOutcome.objects.filter(
        programme=programme, kind__in=[ProgrammeOutcome.Kind.PO, ProgrammeOutcome.Kind.PSO]
    ).order_by("version"):
        newest[row.code] = row

    def order(row: ProgrammeOutcome) -> tuple[bool, int, str]:
        digits = "".join(ch for ch in row.code if ch.isdigit())
        return (row.kind == ProgrammeOutcome.Kind.PSO, int(digits or 0), row.code)

    return sorted(newest.values(), key=order)


def batches_of(offering: CourseOffering, programme: Programme) -> list[Batch]:
    """The batches (intakes) whose students sit this course, for one programme."""
    ids = (
        Section.objects.filter(offering=offering, programme=programme)
        .values_list("batch_id", flat=True)
        .distinct()
    )
    return list(Batch.objects.filter(pk__in=ids).order_by("start_year"))


def batch_offerings(batch: Batch) -> list[CourseOffering]:
    """Every offering that has a section of this batch (and its programme)."""
    ids = (
        Section.objects.filter(programme=batch.programme, batch=batch)
        .values_list("offering_id", flat=True)
        .distinct()
    )
    return list(
        CourseOffering.objects.filter(pk__in=ids)
        .select_related("course", "term")
        .order_by("course__title", "term__academic_year__start_date", "term__number")
    )


def set_batch_indirect(
    batch: Batch, values: dict[str, Decimal | str], note: str, actor: User
) -> None:
    """Enter indirect values per PO or PSO of a batch. They are "entered, not measured"."""
    known = {o.code for o in batch_outcomes(batch.programme)}
    for code, raw in values.items():
        if code not in known:
            raise ValidationError(f"{code} is not an outcome of this programme.")
        if not 0 <= Decimal(raw) <= 10:
            raise ValidationError(f"{code}: the value must be between 0 and 10.")
    with transaction.atomic():
        for code, raw in values.items():
            row, created = BatchIndirect.objects.update_or_create(
                batch=batch, outcome_code=code,
                defaults={"value": Decimal(raw), "source_note": note, "entered_by": actor},
            )  # fmt: skip
            audit.record_model(
                "created" if created else "updated", row, actor_id=actor.pk,
                after=audit.snapshot(row), reason="indirect value entered, not measured",
            )  # fmt: skip


def _course_po_values(run: CalculationRun) -> dict[str, Decimal | None]:
    return {v.key: (Decimal(v.value) if v.value else None) for v in run.values.filter(entity="po")}


def calculate_batch(
    batch: Batch,
    actor: User | None = None,
    include_unsigned: bool = False,
    keep: bool = False,
) -> BatchRun:
    """Roll the course results of a programme batch up into PO and PSO values.

    By default only signed course runs go in, and the ones left out are listed with the reason.
    With `include_unsigned` the newest run of an unsigned course is used and marked as such.
    The batch is provisional while anything is left out, unsigned, missing or stopped.
    """
    programme = batch.programme
    outcome_rows = batch_outcomes(programme)
    checklist: list[str] = []
    offerings = batch_offerings(batch)
    included: list[tuple[CourseOffering, CalculationRun]] = []
    excluded: list[dict[str, str]] = []
    for offering in offerings:
        run = signed_run(offering, programme)
        if run is None and include_unsigned:
            run = latest_run(offering, programme)
        if run is None:
            reason = "no result yet" if include_unsigned else "not signed yet"
            excluded.append(
                {"offering": str(offering.pk), "name": offering.course.title, "reason": reason}
            )
            checklist.append(f"{offering.course.title} is left out: {reason}.")
            continue
        if not run.signed:
            checklist.append(f"{offering.course.title} is included but not signed.")
        if run.status != CalculationRun.Status.COMPLETE:
            checklist.append(f"{offering.course.title} is included but its result is provisional.")
        if (
            Section.objects.filter(offering=offering, programme=programme)
            .exclude(batch=batch)
            .exists()
        ):
            checklist.append(
                f"{offering.course.title} also has sections of another batch; its course "
                "result counts in each batch it serves."
            )
        included.append((offering, run))

    version = None
    if offerings:
        found = methods.method_for_offering(offerings[0], programme_id=programme.pk)
        version = None if found is None else found[0]
    if version is None and included:
        version = included[0][1].method_version
    outputs: dict[str, Any] = {"outcomes_order": [o.code for o in outcome_rows]}
    trace: list[dict[str, Any]] = []
    engine_version = input_hash = ""
    status = "provisional"
    if version is None:
        checklist.append("No method is assigned to this programme (or none is active yet).")
    elif not outcome_rows:
        checklist.append("The programme has no POs or PSOs defined.")
    else:
        config = methods.parse_config(version.config_text)
        targets = {
            t.outcome.code: t.value
            for t in Target.objects.filter(batch=batch).select_related("outcome")
        }
        indirect = {i.outcome_code: i.value for i in BatchIndirect.objects.filter(batch=batch)}
        for row in outcome_rows:
            if row.code not in targets:
                checklist.append(f"No target has been set for {row.code}.")
            if config.batch.indirect > 0 and row.code not in indirect:
                checklist.append(f"No indirect value has been entered for {row.code}.")
        batch_input = BatchInput(
            courses=tuple(
                BatchCourse(
                    str(offering.pk),
                    offering.course.title,
                    offering.course.category,
                    _course_po_values(run),
                    run.outputs.get("attained"),
                )  # fmt: skip
                for offering, run in included
            ),
            outcomes=tuple(o.code for o in outcome_rows),
            targets=targets,
            indirect=indirect,
        )
        out = run_batch(config, batch_input)
        engine_version, input_hash = out.result.engine_version, out.result.input_hash
        outputs.update(batch_result_to_dict(out.result))
        trace = _trace_json(out.trace)
        if out.result.complete and not checklist:
            status = "complete"
    used = [
        {
            "offering": str(offering.pk), "name": offering.course.title,
            "category": offering.course.category, "run": str(run.pk), "signed": run.signed,
            "run_hash": run.content_hash or run.input_hash,
        }
        for offering, run in included
    ]  # fmt: skip
    with transaction.atomic():
        BatchRun.objects.filter(batch=batch, is_latest=True, kept=False).delete()
        BatchRun.objects.filter(batch=batch, is_latest=True).update(is_latest=False)
        batch_run = BatchRun.objects.create(
            batch=batch, method_version=version, include_unsigned=include_unsigned,
            engine_version=engine_version, input_hash=input_hash, started_by=actor,
            at=timezone.now(), status=status, kept=keep, outputs=outputs, trace=trace,
            courses=used, excluded=excluded, checklist=checklist,
        )  # fmt: skip
        audit.record_model(
            "created", batch_run, actor_id=None if actor is None else actor.pk,
            after={"status": status, "kept": keep, "courses": len(used)},
        )  # fmt: skip
    return batch_run


def latest_batch_run(batch: Batch) -> BatchRun | None:
    return BatchRun.objects.filter(batch=batch, is_latest=True).first()


def set_batch_targets(batch: Batch, values: dict[str, Decimal | str], actor: User) -> None:
    """Set the target of each named PO or PSO for a batch (one value each, 0 to 10)."""
    wanted = {o.code: o for o in batch_outcomes(batch.programme)}
    for code in values:
        if code not in wanted:
            raise ValidationError(f"{code} is not an outcome of this programme.")
    with transaction.atomic():
        for code, raw in values.items():
            outcomes.set_target(raw, outcome=wanted[code], batch=batch, actor=actor)


def batch_inputs(batch: Batch) -> list[tuple[str, str, str]]:
    """(outcome code, target text, indirect text) for every PO and PSO of the batch."""
    targets = {
        t.outcome.code: t.value
        for t in Target.objects.filter(batch=batch).select_related("outcome")
    }
    indirect = {i.outcome_code: i.value for i in BatchIndirect.objects.filter(batch=batch)}
    return [
        (
            o.code,
            "" if o.code not in targets else str(targets[o.code].normalize()),
            "" if o.code not in indirect else str(indirect[o.code].normalize()),
        )
        for o in batch_outcomes(batch.programme)
    ]


def batch_content_hash(run: BatchRun) -> str:
    """SHA-256 over everything a batch signature vouches for: the inputs, the course runs that
    went in (and the ones left out), the method version and the outputs."""
    payload = {
        "input_hash": run.input_hash,
        "engine_version": run.engine_version,
        "method_hash": "" if run.method_version is None else run.method_version.content_hash,
        "courses": run.courses,
        "excluded": run.excluded,
        "outputs": run.outputs,
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def seal_batch(run: BatchRun, actor: User) -> BatchRun:
    """Freeze a kept, complete batch run at sign-off. After this the database refuses changes."""
    if run.signed:
        raise ValidationError("This batch result is already signed.")
    if not run.kept:
        raise ValidationError("Only a kept batch result can be signed.")
    if run.status != "complete":
        raise ValidationError("A batch result that is not complete cannot be signed.")
    if run.include_unsigned:
        raise ValidationError("A batch result with unsigned courses cannot be signed.")
    run.signed = True
    run.content_hash = batch_content_hash(run)
    run.save(update_fields=["signed", "content_hash", "updated_at"])
    audit.record_model(
        "updated", run, actor_id=actor.pk, after={"signed": True, "content_hash": run.content_hash}
    )
    return run


def signed_batch_run(batch: Batch) -> BatchRun | None:
    """The newest signed batch run, or None."""
    return BatchRun.objects.filter(batch=batch, signed=True).order_by("-at").first()


def batch_differs_from_signed(batch: Batch) -> bool:
    """True when the current batch result no longer matches the signed one."""
    signed = signed_batch_run(batch)
    latest = latest_batch_run(batch)
    if signed is None or latest is None or latest.pk == signed.pk:
        return False
    return latest.input_hash != signed.input_hash


# earlier batches and the old workbook (design 8.13) ---------
def store_historic(
    batch: Batch,
    values: dict[tuple[str, str], Decimal],
    source: Any,
    actor: User | None = None,
) -> int:
    """Store PO values typed in an old workbook for a batch: (kind, outcome code) -> value.

    The values for the kinds in `values` are replaced as a whole (the audit log keeps the old
    ones). Returns how many values were stored.
    """
    known = {o.code for o in batch_outcomes(batch.programme)}
    kinds = {kind for kind, _code in values}
    for kind, code in values:
        if kind not in HistoricResult.Kind.values:
            raise ValidationError(f"{kind} is not a kind of earlier result.")
        if code not in known:
            raise ValidationError(f"{code} is not an outcome of this programme.")
    for (_kind, code), value in values.items():
        if not 0 <= value <= 10:
            raise ValidationError(f"{code}: the value {value} must be between 0 and 10.")
    actor_id = None if actor is None else actor.pk
    with transaction.atomic():
        for old in HistoricResult.objects.filter(batch=batch, kind__in=kinds):
            audit.record_model(
                "deleted", old, actor_id=actor_id, before=audit.snapshot(old),
                reason="replaced by a new upload",
            )  # fmt: skip
            old.delete()
        for (kind, code), value in sorted(values.items()):
            row = HistoricResult.objects.create(
                batch=batch, kind=kind, key=code, value=decimal_text(value) or "", source=source
            )
            audit.record_model("created", row, actor_id=actor_id, after=audit.snapshot(row))
    return len(values)


def historic_values(batch: Batch, kind: str) -> dict[str, Decimal]:
    return {h.key: Decimal(h.value) for h in HistoricResult.objects.filter(batch=batch, kind=kind)}


def earlier_batches(batch: Batch, count: int = 2) -> list[Batch]:
    """The `count` batches of the same programme that finished before this one, oldest first."""
    found = Batch.objects.filter(
        programme=batch.programme, start_year__lt=batch.start_year
    ).order_by("-start_year")[:count]
    return list(reversed(list(found)))


@dataclass
class BatchColumn:
    batch: Batch
    source: str  # "signed", "imported", "calculated", "provisional" or "none"
    values: dict[str, str | None] = field(default_factory=dict)  # code -> shown text


def _run_totals(run: BatchRun, codes: list[str]) -> dict[str, str | None]:
    config = (
        None if run.method_version is None else methods.parse_config(run.method_version.config_text)
    )
    shown: dict[str, str | None] = {}
    for code in codes:
        raw = run.outputs.get("outcomes", {}).get(code)
        total = None if raw is None else raw[3]
        shown[code] = (
            None
            if total is None or config is None
            else str(display(config.precision, "batch", Decimal(total)))
        )
    return shown


def comparison_columns(batch: Batch) -> list[BatchColumn]:
    """PO and PSO totals of this batch and the two before it, side by side.

    This batch shows its newest result. An earlier batch shows its signed result if it has one,
    else the values imported from its workbook, else its newest calculated result.
    """
    codes = [o.code for o in batch_outcomes(batch.programme)]
    columns: list[BatchColumn] = []
    for earlier in earlier_batches(batch):
        signed = signed_batch_run(earlier)
        imported = historic_values(earlier, HistoricResult.Kind.PO_TOTAL)
        latest = latest_batch_run(earlier)
        if signed is not None:
            columns.append(BatchColumn(earlier, "signed", _run_totals(signed, codes)))
        elif imported:
            columns.append(
                BatchColumn(earlier, "imported", {c: _text(imported.get(c)) for c in codes})
            )
        elif latest is not None:
            columns.append(BatchColumn(earlier, "provisional", _run_totals(latest, codes)))
        else:
            columns.append(BatchColumn(earlier, "none", dict.fromkeys(codes)))
    run = latest_batch_run(batch)
    if run is None:
        columns.append(BatchColumn(batch, "none", dict.fromkeys(codes)))
    else:
        label = (
            "signed" if run.signed else "calculated" if run.status == "complete" else "provisional"
        )
        columns.append(BatchColumn(batch, label, _run_totals(run, codes)))
    return columns


def _text(value: Decimal | None) -> str | None:
    return None if value is None else decimal_text(value)


@dataclass
class SideBySideRow:
    code: str
    kind: str
    computed: str
    imported: str
    difference: str
    differs: bool
    note: str


def compare_with_imported(batch: Batch) -> list[SideBySideRow]:
    """The newest computed PO values against the ones typed in the batch's old workbook.

    A row differs when the two values differ at the method's batch display precision.
    """
    run = latest_batch_run(batch)
    if run is None or run.method_version is None:
        return []
    config = methods.parse_config(run.method_version.config_text)
    rows: list[SideBySideRow] = []
    for kind, position in ((HistoricResult.Kind.PO_DIRECT, 1), (HistoricResult.Kind.PO_TOTAL, 3)):
        imported = historic_values(batch, kind)
        if not imported:
            continue
        for code in run.outputs.get("outcomes_order", []):
            raw = run.outputs.get("outcomes", {}).get(code)
            computed = None if raw is None or raw[position] is None else Decimal(raw[position])
            result = compare_values(config.precision, "batch", computed, imported.get(code))

            def shown(value: Decimal | None) -> str:
                return "-" if value is None else str(display(config.precision, "batch", value))

            rows.append(
                SideBySideRow(
                    code,
                    str(HistoricResult.Kind(kind).label),
                    shown(result.computed),
                    "-" if result.imported is None else decimal_text(result.imported) or "-",
                    "-" if result.difference is None else decimal_text(result.difference) or "0",
                    result.differs,
                    result.note,
                )  # fmt: skip
            )
    return rows


def store_course_historic(
    offering: CourseOffering,
    programme: Programme,
    values: dict[tuple[str, str], Decimal],
    source: Any,
    actor: User | None = None,
) -> int:
    """Store the CO and course values typed in a course's old workbook: (kind, key) -> value.

    The values of the kinds in `values` are replaced as a whole (the audit log keeps the old
    ones). Returns how many values were stored.
    """
    for kind, _key in values:
        if kind not in CourseHistoric.Kind.values:
            raise ValidationError(f"{kind} is not a kind of old-workbook value.")
    for (_kind, key), value in values.items():
        if not 0 <= value <= 10:
            raise ValidationError(f"{key}: the value {value} must be between 0 and 10.")
    kinds = {kind for kind, _key in values}
    actor_id = None if actor is None else actor.pk
    with transaction.atomic():
        for old in CourseHistoric.objects.filter(
            offering=offering, programme=programme, kind__in=kinds
        ):
            audit.record_model(
                "deleted", old, actor_id=actor_id, before=audit.snapshot(old),
                reason="replaced by a new upload",
            )  # fmt: skip
            old.delete()
        for (kind, key), value in sorted(values.items()):
            row = CourseHistoric.objects.create(
                offering=offering, programme=programme, kind=kind, key=key,
                value=decimal_text(value) or "", source=source,
            )  # fmt: skip
            audit.record_model("created", row, actor_id=actor_id, after=audit.snapshot(row))
    return len(values)


def compare_course_with_imported(
    offering: CourseOffering, programme: Programme
) -> list[SideBySideRow]:
    """The newest computed CO and course values against the ones typed in the old workbook.

    A row differs when the two values differ at the method's display precision for that level.
    """
    run = latest_run(offering, programme)
    if run is None or run.method_version is None:
        return []
    config = methods.parse_config(run.method_version.config_text)
    computed = {(v.entity, v.key): v for v in run.values.all()}
    rows: list[SideBySideRow] = []
    for kind, level in (
        (CourseHistoric.Kind.CO_DIRECT, "co"),
        (CourseHistoric.Kind.CO_FINAL, "co"),
        (CourseHistoric.Kind.COURSE, "course"),
    ):
        imported = {
            h.key: Decimal(h.value)
            for h in CourseHistoric.objects.filter(
                offering=offering, programme=programme, kind=kind
            )
        }
        for key in sorted(imported):
            stored = computed.get((kind.value, key))
            value = Decimal(stored.value) if stored is not None and stored.value else None
            result = compare_values(config.precision, level, value, imported[key])
            rows.append(
                SideBySideRow(
                    "Course" if kind == CourseHistoric.Kind.COURSE else key,
                    str(kind.label),
                    "-"
                    if result.computed is None
                    else str(display(config.precision, level, result.computed)),
                    decimal_text(imported[key]) or "-",
                    "-" if result.difference is None else decimal_text(result.difference) or "0",
                    result.differs,
                    result.note,
                )  # fmt: skip
            )
    return rows


# the gap view (design 8.9) ---------------------------------
@dataclass
class GapRow:
    key: str
    value: str
    target: str
    shortfall: str


@dataclass
class QuestionRow:
    tool: str
    part: str
    co: str
    passed: int
    denominator: int
    percent: str
    small_group: bool


@dataclass
class CourseGaps:
    run: CalculationRun
    cos: list[GapRow]
    questions: list[QuestionRow]
    complete: bool


def _config_of(run: CalculationRun | BatchRun) -> MethodConfig | None:
    return (
        None if run.method_version is None else methods.parse_config(run.method_version.config_text)
    )


def _gap_rows(gaps: list[Gap], config: MethodConfig, level: str) -> list[GapRow]:
    return [
        GapRow(
            g.key,
            str(display(config.precision, level, g.value)),
            str(g.target.normalize()),
            str(display(config.precision, level, g.shortfall)),
        )
        for g in gaps
    ]


def course_gaps(
    offering: CourseOffering, programme: Programme, question_limit: int = 10
) -> CourseGaps | None:
    """COs under the course target and the weakest question parts, from the newest run."""
    run = latest_run(offering, programme)
    config = None if run is None else _config_of(run)
    if run is None or config is None:
        return None
    course = run.outputs.get("course", {})
    target = course.get("target")
    final = {
        co: (None if v[0] is None else Decimal(v[0])) for co, v in course.get("final", {}).items()
    }
    targets = {} if target is None else dict.fromkeys(final, Decimal(target))
    cos = _gap_rows(below_target(final, targets, config.precision, "co"), config, "co")
    entries = [e for trace in run.trace.get("sections", {}).values() for e in trace]
    questions = [
        QuestionRow(
            q.tool,
            q.part,
            q.co or "",
            q.passed,
            q.denominator,
            "-" if q.percent is None else str(display(config.precision, "question_pct", q.percent)),
            q.small_group,
        )  # fmt: skip
        for q in weakest_questions(entries, question_limit)
    ]
    return CourseGaps(run, cos, questions, run.status == CalculationRun.Status.COMPLETE)


def batch_gaps(batch: Batch) -> tuple[BatchRun, list[GapRow]] | None:
    """The POs and PSOs whose batch total is under their target, from the newest batch run."""
    run = latest_batch_run(batch)
    config = None if run is None else _config_of(run)
    if run is None or config is None:
        return None
    totals: dict[str, Decimal | None] = {}
    targets: dict[str, Decimal] = {}
    for code, raw in run.outputs.get("outcomes", {}).items():
        totals[code] = None if raw[3] is None else Decimal(raw[3])
        if raw[4] is not None:
            targets[code] = Decimal(raw[4])
    return run, _gap_rows(below_target(totals, targets, config.precision, "batch"), config, "batch")


def runs_by_id(ids: list[str]) -> dict[str, CalculationRun]:
    """Course runs by id (the ones a batch run listed as used), with the method version loaded."""
    rows = CalculationRun.objects.filter(pk__in=ids).select_related("method_version")
    return {str(r.pk): r for r in rows}


# dry run of a method ---------------------------------------------------------------------
AREA = {
    "tool": "Tool result",
    "direct": "Direct CO",
    "final": "Final CO",
    "course": "Course",
    "po": "PO or PSO",
}
KIND = {
    "percent": "percentage passing",
    "level": "level",
    "value": "value",
    "status": "status",
    "attained": "target",
    "complete": "result",
    "course_status": "course value",
}


@dataclass
class PreviewRow:
    area: str
    item: str
    what: str
    before: str
    after: str
    flip: bool


@dataclass
class Preview:
    current: str  # the method in force for this course now
    candidate: str  # the version being tried
    rows: list[PreviewRow] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # why no comparison, or data warnings
    compared: bool = False  # False when the two methods could not be run side by side


def _display_level(change: Change) -> str:
    if change.kind == "percent":
        return "question_pct"
    return {"course": "course", "po": "po"}.get(change.scope, "co")


def _shown(change: Change, value: Any, config: MethodConfig, full: bool = False) -> str:
    """A value as that method shows it (its own rounding), or in full when `full` is set."""
    if value is None:
        return "none"
    if change.kind == "attained":
        return "attained" if value else "not attained"
    if change.kind == "complete":
        return "final" if value else "provisional"
    if isinstance(value, Decimal):
        if full:
            return decimal_text(value)
        return decimal_text(display(config.precision, _display_level(change), value))
    return str(value)


def _preview_row(change: Change, now: MethodConfig, then: MethodConfig) -> PreviewRow:
    before, after = _shown(change, change.before, now), _shown(change, change.after, then)
    if before == after:  # different values that round to the same text: show them in full
        before = _shown(change, change.before, now, full=True)
        after = _shown(change, change.after, then, full=True)
    return PreviewRow(
        AREA.get(change.scope, change.scope), change.key, KIND.get(change.kind, change.kind),
        before, after, change.is_flip,
    )  # fmt: skip


def preview_method(offering: CourseOffering, programme: Programme, version: Any) -> Preview:
    """Run a method version on a course's real marks beside the one now in force and list what
    would change. Nothing is stored: no run, no value, no audit entry is written."""
    built = build(offering, programme)
    candidate = f"{version.method.name} version {version.number}"
    current = (
        "no method yet"
        if built.version is None
        else (f"{built.version.method.name} version {built.version.number}")
    )
    preview = Preview(current=current, candidate=candidate)
    if built.offering_input is None or built.config is None:
        preview.problems = list(built.checklist)
        return preview
    try:
        other = methods.parse_config(version.config_text)
        diff = diff_methods(built.config, other, built.offering_input)
    except ValidationError as error:
        preview.problems = ["This version is not a valid method: " + "; ".join(error.messages)]
        return preview
    except EngineError as error:
        preview.problems = [f"This version cannot be run on this course: {error}"]
        return preview
    preview.compared = True
    preview.problems = list(built.checklist)  # data gaps that make both results provisional
    preview.rows = [_preview_row(c, built.config, other) for c in diff.changes]
    return preview


@dataclass
class TrendPoint:
    offering: CourseOffering
    source: str  # "signed", "calculated", "provisional" or "none"
    course: str | None = None
    cos: dict[str, str | None] = field(default_factory=dict)


def course_trend(
    course: Course, programme: Programme, offerings: list[CourseOffering] | None = None
) -> list[TrendPoint]:
    """The same course in every term it was taught to one programme, oldest first.

    Each term shows its signed result if it has one, else its newest run. Values are the ones
    stored with the run, shown as the run showed them.
    """
    found = CourseOffering.objects.filter(course=course, sections__programme=programme).distinct()
    if offerings is not None:
        allowed = {o.pk for o in offerings}
        found = found.filter(pk__in=allowed)
    found = found.select_related("term__academic_year").order_by(
        "term__academic_year__start_date", "term__number"
    )
    points: list[TrendPoint] = []
    for offering in found:
        signed = signed_run(offering, programme)
        run = signed or latest_run(offering, programme)
        if run is None:
            points.append(TrendPoint(offering, "none"))
            continue
        shown = {v.key: v for v in run.values.filter(entity__in=["co_final", "course"])}
        course_value = shown.get("course")
        source = "signed" if signed else "calculated" if run.status == "complete" else "provisional"
        points.append(
            TrendPoint(
                offering,
                source,
                course_value.display or None if course_value else None,
                {
                    k: (v.display or None)
                    for k, v in sorted(shown.items())
                    if v.entity == "co_final"
                },
            )
        )
    return points
