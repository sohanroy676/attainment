"""Workflow screens: the task inbox, a course result's approval page, and the audit viewer."""

import csv
import uuid
from datetime import date
from typing import Any

from django.contrib.auth.decorators import login_required
from django.contrib.messages import add_message, constants
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.academics.models import Batch, CourseOffering, Programme, Section
from apps.academics.services import sections_visible_to
from apps.accounts.services import has_permission
from apps.assessments.models import Assessment
from apps.audit import services as audit_services
from apps.results import services as results
from apps.tenancy.throttle import throttled

from . import services
from .machine import BATCH_MOVES, SECTION_MOVES, STAGE_MOVES

EXPORT_LIMIT = 50_000


def _say(request: HttpRequest, error: ValidationError | PermissionDenied) -> None:
    texts = error.messages if isinstance(error, ValidationError) else [str(error)]
    for text in texts:
        add_message(request, constants.ERROR, text)


@login_required
def inbox(request: HttpRequest) -> HttpResponse:
    return render(request, "workflow/inbox.html", {"tasks": services.inbox(request.user)})


@login_required
def progress(request: HttpRequest) -> HttpResponse:
    rows = services.overview(request.user)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.stage] = counts.get(row.stage, 0) + 1
    return render(
        request,
        "workflow/progress.html",
        {"rows": rows, "counts": sorted(counts.items()), "total": len(rows)},
    )


@login_required
@require_POST
def section_action(
    request: HttpRequest, section_id: uuid.UUID, assessment_id: uuid.UUID, action: str
) -> HttpResponse:
    section = get_object_or_404(Section, pk=section_id)
    assessment = get_object_or_404(Assessment, pk=assessment_id)
    if action not in {a for _, a in SECTION_MOVES}:
        raise Http404
    try:
        services.transition_section(
            section, assessment, action, request.user, request.POST.get("reason", "")
        )
        add_message(request, constants.SUCCESS, f"Done: {action}.")
    except (ValidationError, PermissionDenied) as error:
        _say(request, error)
    return redirect("workflow:stage", section.offering_id, section.programme_id)


def _stage_context(
    request: HttpRequest, offering: CourseOffering, programme: Programme
) -> dict[str, object]:
    stage = services.stage_of(offering, programme)
    sections = services.sections_of(offering, programme)
    whole = services.may_open_stage(request.user, offering, programme)[1]
    if not whole:
        mine = set(sections_visible_to(request.user).values_list("pk", flat=True))
        sections = [s for s in sections if s.pk in mine]
    grid = [
        {
            "assessment": a,
            "cells": [
                {
                    "section": s,
                    "status": services.section_status(s, a),
                    "rights": services.cell_rights(request.user, s, a),
                }
                for s in sections
            ],
        }
        for a in offering.assessments.order_by("tool")
    ]
    return {
        "whole_course": whole,
        "offering": offering,
        "programme": programme,
        "stage": stage,
        "sections": sections,
        "grid": grid,
        "signatures": [] if stage is None else list(stage.signatures.order_by("at")),
        "reopenings": [] if stage is None else list(stage.reopenings.order_by("at")),
        "problems": services.review_problems(offering, programme),
        "differs": results.differs_from_signed(offering, programme),
        "signed_run": results.signed_run(offering, programme),
        "may": {
            action: has_permission(request.user, move.permission, "offering", offering.pk)
            for (_, action), move in STAGE_MOVES.items()
        },
    }


@login_required
def stage_page(
    request: HttpRequest, offering_id: uuid.UUID, programme_id: uuid.UUID
) -> HttpResponse:
    offering = get_object_or_404(
        CourseOffering.objects.select_related("course", "term"), pk=offering_id
    )
    programme = get_object_or_404(Programme, pk=programme_id)
    if not services.may_open_stage(request.user, offering, programme)[0]:
        raise PermissionDenied
    return render(request, "workflow/stage.html", _stage_context(request, offering, programme))


@login_required
@require_POST
def stage_action(
    request: HttpRequest, offering_id: uuid.UUID, programme_id: uuid.UUID, action: str
) -> HttpResponse:
    offering = get_object_or_404(CourseOffering, pk=offering_id)
    programme = get_object_or_404(Programme, pk=programme_id)
    try:
        if action == "review":
            services.review(offering, programme, request.user)
        elif action == "approve":
            services.approve(offering, programme, request.user)
        elif action == "sign":
            services.sign(offering, programme, request.user)
        elif action == "reopen":
            services.reopen(offering, programme, request.user, request.POST.get("reason", ""))
        else:
            raise Http404
        add_message(request, constants.SUCCESS, f"Done: {action}.")
    except (ValidationError, PermissionDenied) as error:
        _say(request, error)
    return redirect("workflow:stage", offering.pk, programme.pk)


def _audit_filters(request: HttpRequest) -> tuple[dict[str, Any], list[str]]:
    """The audit filters from the query string: (queryset filters, problems with the values)."""
    found: dict[str, Any] = {}
    problems: list[str] = []
    if action := request.GET.get("action", "").strip():
        found["action__startswith"] = action
    if entity := request.GET.get("entity", "").strip():
        found["entity"] = entity
    if actor := request.GET.get("actor", "").strip():
        try:
            found["actor_id"] = uuid.UUID(actor)
        except ValueError:
            problems.append(f"{actor!r} is not a valid person id.")
    for name, lookup in (("since", "at__date__gte"), ("until", "at__date__lte")):
        if raw := request.GET.get(name, "").strip():
            try:
                found[lookup] = date.fromisoformat(raw)
            except ValueError:
                problems.append(f"{raw!r} is not a date (use year-month-day).")
    return found, problems


def _csv_safe(value: object) -> str:
    """Text for a CSV cell that a spreadsheet will not run as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@login_required
def audit_log(request: HttpRequest) -> HttpResponse:
    """The audit viewer, newest first: all events with the right college-wide, a department's
    events with the right over that department. Filters narrow it; `?export=csv` downloads the
    filtered list (without before/after payloads) and is itself written to the audit log."""
    scope = services.audit_scope(request.user)
    if scope is None:
        raise PermissionDenied
    filters, problems = _audit_filters(request)
    for problem in problems:
        add_message(request, constants.ERROR, problem)
    events = scope.filter(**filters).order_by("-seq")
    if request.GET.get("export") == "csv":
        if (too_many := throttled(request, "export")) is not None:
            return too_many
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="audit-log.csv"'
        writer = csv.writer(response)
        writer.writerow(["seq", "when", "who", "action", "record", "reason"])
        for event in events[:EXPORT_LIMIT]:
            writer.writerow(
                [
                    event.seq,
                    event.at.isoformat(timespec="seconds"),
                    event.actor_id or "system",
                    _csv_safe(event.action),
                    _csv_safe(f"{event.entity} {event.entity_id}".strip()),
                    _csv_safe(event.reason),
                ]
            )
        audit_services.record(
            "audit.exported",
            "auditevent",
            actor_id=request.user.pk,
            reason=request.META.get("QUERY_STRING", "")[:300],
            ip=audit_services.client_ip(request),
        )
        return response
    page = Paginator(events, 50).get_page(request.GET.get("page"))
    check = audit_services.latest_chain_check()
    query = request.GET.copy()
    query.pop("page", None)
    query.pop("export", None)
    return render(
        request,
        "workflow/audit.html",
        {
            "page": page,
            "f": {
                k: request.GET.get(k, "") for k in ("action", "entity", "actor", "since", "until")
            },
            "query": query.urlencode(),
            "chain": audit_services.chain_status(),
            "check": check,
        },
    )


@login_required
def batch_stage_page(request: HttpRequest, batch_id: uuid.UUID) -> HttpResponse:
    batch = get_object_or_404(Batch.objects.select_related("programme"), pk=batch_id)
    if not has_permission(request.user, "reports.view", "programme", batch.programme_id):
        raise PermissionDenied
    stage = services.batch_stage_of(batch)
    signed = results.signed_batch_run(batch)
    return render(
        request,
        "workflow/batch_stage.html",
        {
            "batch": batch,
            "stage": stage,
            "signatures": [] if stage is None else list(stage.signatures.order_by("at")),
            "reopenings": [] if stage is None else list(stage.reopenings.order_by("at")),
            "differs": results.batch_differs_from_signed(batch),
            "signed_run": signed,
            "may": {
                action: has_permission(
                    request.user, move.permission, "programme", batch.programme_id
                )
                for (_, action), move in BATCH_MOVES.items()
            },
        },
    )


@login_required
@require_POST
def batch_stage_action(request: HttpRequest, batch_id: uuid.UUID, action: str) -> HttpResponse:
    batch = get_object_or_404(Batch.objects.select_related("programme"), pk=batch_id)
    try:
        if action == "prepare":
            services.prepare_batch(batch, request.user)
        elif action == "approve":
            services.approve_batch(batch, request.user)
        elif action == "sign":
            services.sign_batch(batch, request.user)
        elif action == "reopen":
            services.reopen_batch(batch, request.user, request.POST.get("reason", ""))
        else:
            raise Http404
        add_message(request, constants.SUCCESS, f"Done: {action}.")
    except (ValidationError, PermissionDenied) as error:
        _say(request, error)
    return redirect("workflow:batch", batch.pk)
