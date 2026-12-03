import uuid
from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LoginView,
    PasswordResetConfirmView,
    PasswordResetView,
)
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse_lazy
from django.utils.http import urlsafe_base64_decode

from apps.academics.services import offerings_visible_to, sections_visible_to
from apps.audit import services as audit
from apps.tenancy.services import set_auth_identity, set_current_college

from .forms import LoginForm, TenantPasswordResetForm
from .services import has_permission, holds_anywhere, roles_of


class TenantLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


class TenantPasswordResetView(PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/password_reset_email.txt"
    subject_template_name = "accounts/password_reset_subject.txt"
    form_class = TenantPasswordResetForm
    success_url = reverse_lazy("accounts:password_reset_done")


class TenantPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")

    def get_user(self, uidb64: str) -> Any:
        try:
            user_id = uuid.UUID(urlsafe_base64_decode(uidb64).decode())
        except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
            return None
        set_auth_identity(user_id=user_id)
        user = get_user_model().auth_lookup.filter(pk=user_id, is_active=True).first()
        if user is not None:
            # The token is checked next; saving the new password needs the user's college.
            set_current_college(user.college_id)
        return user

    def form_valid(self, form: Any) -> HttpResponse:
        response = super().form_valid(form)
        audit.record(
            "auth.password_reset",
            "user",
            entity_id=form.user.pk,
            actor_id=form.user.pk,
            ip=audit.client_ip(self.request),
        )
        return response


def _course_rows(user: Any) -> list[dict[str, Any]]:
    """One row per course the person can see, with the links their rights allow."""
    rows = []
    for offering in offerings_visible_to(user):
        sections = list(sections_visible_to(user).filter(offering=offering).order_by("name"))
        rows.append(
            {
                "offering": offering,
                "sections": [
                    {
                        "section": s,
                        "may_view": has_permission(user, "reports.view", "section", s.pk),
                    }
                    for s in sections
                ],
                "may_view": has_permission(user, "reports.view", "offering", offering.pk),
                "may_note": has_permission(user, "observations.edit", "offering", offering.pk),
            }
        )
    return rows


@login_required
def home(request: HttpRequest) -> HttpResponse:
    from apps.workflow.services import inbox  # imported here: workflow itself uses accounts

    user = request.user
    context = {
        "task_count": len(inbox(user)),
        "roles": roles_of(user),
        "courses": _course_rows(user),
        "may_import": holds_anywhere(user, "roster.manage"),
        "may_marks": any(
            holds_anywhere(user, p) for p in ("marks.enter_internal", "marks.enter_see")
        ),
        "may_methods": holds_anywhere(user, "method.edit"),
        "may_audit": holds_anywhere(user, "audit.view"),
        "may_privacy": holds_anywhere(user, "privacy.manage"),
    }
    return render(request, "accounts/home.html", context)


@login_required
def help_page(request: HttpRequest) -> HttpResponse:
    return render(request, "accounts/help.html")
