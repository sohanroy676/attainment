"""Result screens: course and section pages, Explain, indirect entry, Excel export."""

import io
import uuid
from decimal import InvalidOperation

import openpyxl
from django.contrib.auth.decorators import login_required
from django.contrib.messages import add_message, constants
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from apps.academics.models import Batch, Course, CourseOffering, Programme, Section
from apps.academics.services import offerings_visible_to
from apps.accounts.services import has_permission
from apps.assessments import services as assessment_services
from apps.methodology.models import MethodVersion
from apps.outcomes import services as outcome_services

from . import services
from .models import CalculationRun, IndirectValue
from .present import present, present_batch

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _may_view_course(request: HttpRequest, offering: CourseOffering) -> bool:
    return has_permission(request.user, "reports.view", "offering", offering.pk)


def _programme(request: HttpRequest, offering: CourseOffering) -> Programme | None:
    programmes = services.programmes_of(offering)
    wanted = request.GET.get("programme") or request.POST.get("programme")
    if wanted:
        return next((p for p in programmes if str(p.pk) == wanted), None)
    return programmes[0] if len(programmes) == 1 else None


@login_required
def course_page(request: HttpRequest, offering_id: uuid.UUID) -> HttpResponse:
    offering = get_object_or_404(
        CourseOffering.objects.select_related("course", "term"), pk=offering_id
    )
    if not _may_view_course(request, offering):
        raise PermissionDenied
    programmes = services.programmes_of(offering)
    programme = _programme(request, offering)
    if programme is None:
        return render(
            request, "results/choose.html", {"offering": offering, "programmes": programmes}
        )
    run = services.latest_run(offering, programme)
    shown = None if run is None else present(run)
    sections = list(offering.sections.filter(programme=programme).order_by("name"))
    may_open_papers = has_permission(
        request.user, "paper.edit", "offering", offering.pk
    ) or has_permission(request.user, "override.apply", "offering", offering.pk)
    definition = outcome_services.newest_definition(offering.course)
    return render(
        request,
        "results/course.html",
        {
            "papers": assessment_services.papers_of(offering) if may_open_papers else [],
            "can_copy_papers": has_permission(request.user, "paper.edit", "offering", offering.pk),
            "mapping_definition": definition
            if definition is not None and has_permission(request.user, "outcomes.edit")
            else None,
            "offering": offering,
            "programme": programme,
            "run": run,
            "p": shown,
            "sections": sections,
            "can_indirect": has_permission(request.user, "indirect.enter"),
            "batches": services.batches_of(offering, programme)
            if has_permission(request.user, "reports.view", "programme", programme.pk)
            else [],
            "differs": services.differs_from_signed(offering, programme),
            "overrides": services.overrides_of(offering),
            "proposal": None if run is None else services.proposed_target(run),
        },
    )


@login_required
@require_POST
def recalculate(request: HttpRequest, offering_id: uuid.UUID) -> HttpResponse:
    offering = get_object_or_404(CourseOffering, pk=offering_id)
    if not _may_view_course(request, offering):
        raise PermissionDenied
    programme = _programme(request, offering)
    if programme is None:
        raise PermissionDenied
    if "snapshot" in request.POST:
        services.snapshot(offering, programme, request.user)
        add_message(request, constants.SUCCESS, "A snapshot of this result was kept.")
    else:
        services.calculate(offering, programme, actor=request.user)
        add_message(request, constants.SUCCESS, "The result was recalculated.")
    return redirect(f"/results/{offering.pk}/?programme={programme.pk}")


@login_required
def section_page(
    request: HttpRequest, offering_id: uuid.UUID, section_id: uuid.UUID
) -> HttpResponse:
    offering = get_object_or_404(CourseOffering, pk=offering_id)
    section = get_object_or_404(
        Section.objects.select_related("programme"), pk=section_id, offering=offering
    )
    if not has_permission(request.user, "reports.view", "section", section.pk):
        raise PermissionDenied
    run = services.latest_run(offering, section.programme)
    shown = None if run is None else present(run, section.name)
    return render(
        request,
        "results/section.html",
        {"offering": offering, "section": section, "p": shown, "run": run},
    )


@login_required
def explain_page(request: HttpRequest, run_id: uuid.UUID) -> HttpResponse:
    run = get_object_or_404(
        CalculationRun.objects.select_related("offering", "method_version"), pk=run_id
    )
    key = request.GET.get("key", "")
    allowed_course = _may_view_course(request, run.offering)
    entries = services.explain_visible(run, key, request.user)
    if not entries and not allowed_course:
        raise PermissionDenied
    return render(
        request,
        "results/explain.html",
        {"run": run, "key": key, "entries": entries},
    )


@login_required
@require_http_methods(["GET", "POST"])
def indirect_page(request: HttpRequest, offering_id: uuid.UUID) -> HttpResponse:
    offering = get_object_or_404(CourseOffering, pk=offering_id)
    if not has_permission(request.user, "indirect.enter"):
        raise PermissionDenied
    definition = services.latest_definition(offering)
    cos = [] if definition is None else [co.code for co in definition.outcomes.all()]
    current = {i.co_code: i for i in IndirectValue.objects.filter(offering=offering)}
    if request.method == "POST":
        values = {
            c: request.POST[f"co:{c}"] for c in cos if request.POST.get(f"co:{c}", "").strip()
        }
        try:
            services.set_indirect(offering, values, request.POST.get("note", ""), request.user)
        except (ValidationError, InvalidOperation) as error:
            messages = getattr(error, "messages", ["Please enter numbers."])
            for message in messages:
                add_message(request, constants.ERROR, message)
        else:
            add_message(
                request, constants.SUCCESS, "Saved. These values are entered, not measured."
            )
            return redirect(request.path)
    rows = [(c, current[c].value if c in current else "") for c in cos]
    return render(request, "results/indirect.html", {"offering": offering, "rows": rows})


@login_required
def export(request: HttpRequest, offering_id: uuid.UUID) -> HttpResponse:
    offering = get_object_or_404(CourseOffering, pk=offering_id)
    if not _may_view_course(request, offering):
        raise PermissionDenied
    programme = _programme(request, offering)
    run = None if programme is None else services.latest_run(offering, programme)
    if run is None:
        raise PermissionDenied
    shown = present(run)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Result"
    sheet.append(
        [
            str(offering),
            shown.method_name,
            f"engine {run.engine_version}",
            f"input {run.input_hash}",
        ]
    )
    sheet.append(["Status", "Provisional" if not shown.complete else "Complete"])
    for table in shown.tables:
        sheet.append([])
        sheet.append([table.title, *table.header])
        for label, cells in table.rows:
            sheet.append([label, *[c.text for c in cells]])
    sheet.append([])
    sheet.append(["Course attainment", shown.course_text, f"unrounded {shown.course_unrounded}"])
    sheet.append(["Target", shown.target])
    sheet.append(["Attained", {True: "Yes", False: "No", None: ""}[shown.attained]])
    for line in shown.checklist + shown.flags:
        sheet.append(["Note", line])
    out = io.BytesIO()
    book.save(out)
    response = HttpResponse(out.getvalue(), content_type=XLSX)
    response["Content-Disposition"] = 'attachment; filename="result.xlsx"'
    return response


# batch pages -----------------------------------------------
def _batch_or_404(batch_id: uuid.UUID) -> Batch:
    return get_object_or_404(Batch.objects.select_related("programme"), pk=batch_id)


@login_required
@require_http_methods(["GET", "POST"])
def batch_page(request: HttpRequest, batch_id: uuid.UUID) -> HttpResponse:
    batch = _batch_or_404(batch_id)
    programme_id = batch.programme_id
    if not has_permission(request.user, "reports.view", "programme", programme_id):
        raise PermissionDenied
    can_prepare = has_permission(request.user, "batch.prepare", "programme", programme_id)
    if request.method == "POST":
        if not can_prepare:
            raise PermissionDenied
        services.calculate_batch(
            batch,
            actor=request.user,
            include_unsigned=request.POST.get("include_unsigned") == "1",
            keep="snapshot" in request.POST,
        )
        add_message(
            request,
            constants.SUCCESS,
            "A snapshot of the batch result was kept."
            if "snapshot" in request.POST
            else "The batch result was recalculated.",
        )
        return redirect(request.path)
    run = services.latest_batch_run(batch)
    return render(
        request,
        "results/batch.html",
        {
            "batch": batch,
            "p": None if run is None else present_batch(run),
            "can_prepare": can_prepare,
            "include_unsigned": bool(run and run.include_unsigned),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def batch_inputs_page(request: HttpRequest, batch_id: uuid.UUID) -> HttpResponse:
    """Targets per outcome (batch.prepare) and indirect values (indirect.enter)."""
    batch = _batch_or_404(batch_id)
    if not has_permission(request.user, "batch.prepare", "programme", batch.programme_id):
        raise PermissionDenied
    rows = services.batch_inputs(batch)
    if request.method == "POST":
        targets = {
            code: request.POST[f"target:{code}"]
            for code, _t, _i in rows
            if request.POST.get(f"target:{code}", "").strip()
        }
        indirect = {
            code: request.POST[f"indirect:{code}"]
            for code, _t, _i in rows
            if request.POST.get(f"indirect:{code}", "").strip()
        }
        try:
            if indirect and not has_permission(request.user, "indirect.enter"):
                raise PermissionDenied
            with transaction.atomic():
                services.set_batch_targets(batch, targets, request.user)
                if indirect:
                    services.set_batch_indirect(
                        batch, indirect, request.POST.get("note", ""), request.user
                    )
        except PermissionDenied:
            add_message(request, constants.ERROR, "Only IQAC may enter indirect values.")
        except (ValidationError, InvalidOperation) as error:
            for message in getattr(error, "messages", ["Please enter numbers."]):
                add_message(request, constants.ERROR, message)
        else:
            add_message(
                request, constants.SUCCESS, "Saved. Indirect values are entered, not measured."
            )
            return redirect(request.path)
    return render(request, "results/batch_inputs.html", {"batch": batch, "rows": rows})


@login_required
def course_trend_page(request: HttpRequest, course_id: uuid.UUID) -> HttpResponse:
    """One course across the terms it was taught, for one programme (terms the viewer may see)."""
    course = get_object_or_404(Course, pk=course_id)
    programmes = list(
        Programme.objects.filter(sections__offering__course=course).distinct().order_by("name")
    )
    wanted = request.GET.get("programme")
    programme = next((p for p in programmes if str(p.pk) == wanted), None) or (
        programmes[0] if programmes else None
    )
    points: list[services.TrendPoint] = []
    if programme is not None:
        visible = [
            o
            for o in CourseOffering.objects.filter(
                course=course, sections__programme=programme
            ).distinct()
            if _may_view_course(request, o)
        ]
        if not visible:
            raise PermissionDenied
        points = services.course_trend(course, programme, visible)
    elif not has_permission(request.user, "reports.view"):
        raise PermissionDenied
    codes = sorted({k for pt in points for k in pt.cos})
    return render(
        request,
        "results/course_trend.html",
        {
            "course": course,
            "programme": programme,
            "programmes": programmes,
            "points": points,
            "codes": codes,
            "rows": [(c, [pt.cos.get(c) for pt in points]) for c in codes],
        },
    )


@login_required
def batch_compare_page(request: HttpRequest, batch_id: uuid.UUID) -> HttpResponse:
    """This batch beside the two before it, and its computed values beside its old workbook."""
    batch = _batch_or_404(batch_id)
    if not has_permission(request.user, "reports.view", "programme", batch.programme_id):
        raise PermissionDenied
    codes = [o.code for o in services.batch_outcomes(batch.programme)]
    columns = services.comparison_columns(batch)
    table = [(code, [c.values.get(code) for c in columns]) for code in codes]
    return render(
        request,
        "results/batch_compare.html",
        {
            "batch": batch,
            "columns": columns,
            "table": table,
            "side_by_side": services.compare_with_imported(batch),
            "can_prepare": has_permission(
                request.user, "batch.prepare", "programme", batch.programme_id
            ),
        },
    )


@login_required
def course_gaps_page(request: HttpRequest, offering_id: uuid.UUID) -> HttpResponse:
    """COs under the target and the weakest questions of one course result."""
    offering = get_object_or_404(
        CourseOffering.objects.select_related("course", "term"), pk=offering_id
    )
    if not _may_view_course(request, offering):
        raise PermissionDenied
    programme = _programme(request, offering)
    if programme is None:
        return render(
            request,
            "results/choose.html",
            {"offering": offering, "programmes": services.programmes_of(offering)},
        )
    return render(
        request,
        "results/gaps.html",
        {
            "offering": offering,
            "programme": programme,
            "gaps": services.course_gaps(offering, programme),
        },
    )


@login_required
def batch_gaps_page(request: HttpRequest, batch_id: uuid.UUID) -> HttpResponse:
    batch = _batch_or_404(batch_id)
    if not has_permission(request.user, "reports.view", "programme", batch.programme_id):
        raise PermissionDenied
    found = services.batch_gaps(batch)
    return render(
        request,
        "results/batch_gaps.html",
        {
            "batch": batch,
            "run": None if found is None else found[0],
            "rows": [] if found is None else found[1],
        },
    )


@login_required
def method_preview(request: HttpRequest, version_id: uuid.UUID) -> HttpResponse:
    """Try a method version on a course's real marks and list what would change (a dry run)."""
    if not has_permission(request.user, "method.edit"):
        raise PermissionDenied
    version = get_object_or_404(MethodVersion.objects.select_related("method"), pk=version_id)
    offerings = [
        o
        for o in offerings_visible_to(request.user)
        if has_permission(request.user, "reports.view", "offering", o.pk)
    ]
    chosen = next((o for o in offerings if str(o.pk) == request.GET.get("offering")), None)
    programmes: list[Programme] = []
    programme = None
    preview = None
    if chosen is not None:
        programmes = services.programmes_of(chosen)
        wanted = request.GET.get("programme")
        programme = next((p for p in programmes if str(p.pk) == wanted), None) or (
            programmes[0] if len(programmes) == 1 else None
        )
        if programme is not None:
            preview = services.preview_method(chosen, programme, version)
    return render(
        request,
        "results/method_preview.html",
        {
            "version": version,
            "offerings": offerings,
            "chosen": chosen,
            "programmes": programmes,
            "programme": programme,
            "preview": preview,
        },
    )


@login_required
def course_compare_page(request: HttpRequest, offering_id: uuid.UUID) -> HttpResponse:
    """A course's computed CO and course values beside the ones typed in its old workbook."""
    offering = get_object_or_404(
        CourseOffering.objects.select_related("course", "term"), pk=offering_id
    )
    if not _may_view_course(request, offering):
        raise PermissionDenied
    programme = _programme(request, offering)
    if programme is None:
        return render(
            request,
            "results/choose.html",
            {"offering": offering, "programmes": services.programmes_of(offering)},
        )
    return render(
        request,
        "results/course_compare.html",
        {
            "offering": offering,
            "programme": programme,
            "side_by_side": services.compare_course_with_imported(offering, programme),
            "can_upload": has_permission(request.user, "batch.prepare", "programme", programme.pk),
        },
    )
