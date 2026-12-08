import time
import uuid
from typing import Any

from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LoginView,
    PasswordResetConfirmView,
    PasswordResetView,
)
from django.contrib.messages import add_message, constants
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_http_methods

from apps.academics.services import offerings_visible_to, sections_visible_to
from apps.audit import services as audit
from apps.tenancy.services import set_auth_identity, set_current_college

from . import totp, twofactor
from .forms import LoginForm, TenantPasswordResetForm
from .services import has_permission, holds_anywhere, roles_of


class TenantLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form: Any) -> HttpResponse:
        user = form.get_user()
        if not twofactor.is_enabled(user):
            return super().form_valid(form)
        # Right password, but the code is still owed: nobody is logged in until it is given.
        twofactor.start_pending(self.request, user, self.get_success_url())
        return redirect("accounts:two_factor")


@require_http_methods(["GET", "POST"])
def two_factor_login(request: HttpRequest) -> HttpResponse:
    """The second step of signing in, for people who turned on an authenticator app."""
    pending = request.session.get(twofactor.PENDING_KEY)
    if not pending or time.time() - pending.get("at", 0) > twofactor.PENDING_SECONDS:
        request.session.pop(twofactor.PENDING_KEY, None)
        return redirect("accounts:login")
    try:
        user_id = uuid.UUID(pending["user"])
    except (KeyError, ValueError):
        request.session.pop(twofactor.PENDING_KEY, None)
        return redirect("accounts:login")
    set_auth_identity(user_id=user_id)
    user = get_user_model().auth_lookup.filter(pk=user_id, is_active=True).first()
    if user is None or not twofactor.is_enabled(user):
        request.session.pop(twofactor.PENDING_KEY, None)
        return redirect("accounts:login")
    set_current_college(user.college_id)
    error = ""
    if twofactor.is_locked(user):
        error = "Too many wrong codes. Please wait 15 minutes, or ask your administrator."
    elif request.method == "POST":
        if twofactor.check_code(user, request.POST.get("code", ""), ip=audit.client_ip(request)):
            request.session.pop(twofactor.PENDING_KEY, None)
            target = pending.get("next") or "/"
            login(request, user, backend=pending["backend"])
            if not url_has_allowed_host_and_scheme(
                target, {request.get_host()}, request.is_secure()
            ):
                target = "/"
            return redirect(target)
        error = (
            "Too many wrong codes. Please wait 15 minutes, or ask your administrator."
            if twofactor.is_locked(user)
            else "That code is not right. Please try the next code, or use a recovery code."
        )
    return render(request, "accounts/two_factor_login.html", {"error": error})


@login_required
@require_http_methods(["GET", "POST"])
def security(request: HttpRequest) -> HttpResponse:
    """Turn two-factor sign-in on or off."""
    user = request.user
    context: dict[str, Any] = {}
    if request.method == "POST":
        action = request.POST.get("action")
        ip = audit.client_ip(request)
        try:
            if action in ("start", "renew"):
                twofactor.begin_enrolment(user, renew=action == "renew")
                return redirect("accounts:security")
            elif action == "confirm":
                context["new_codes"] = twofactor.confirm_enrolment(
                    user, request.POST.get("code", ""), ip=ip
                )
            elif action == "reminders":
                user.email_reminders = request.POST.get("reminders") == "on"
                user.save(update_fields=["email_reminders"])
                add_message(request, constants.SUCCESS, "Your reminder choice was saved.")
                return redirect("accounts:security")
            elif action == "disable":
                twofactor.disable(
                    user, request.POST.get("password", ""), request.POST.get("code", ""), ip=ip
                )
                add_message(request, constants.SUCCESS, "Two-factor sign-in is now off.")
                return redirect("accounts:security")
        except ValidationError as error:
            for message in error.messages:
                add_message(request, constants.ERROR, message)
    context["enabled"] = twofactor.is_enabled(user)
    context["codes_left"] = twofactor.recovery_codes_left(user)
    if user.totp_secret and not context["enabled"]:
        context["secret"] = user.totp_secret
        context["uri"] = totp.provisioning_uri(user.totp_secret, user.username)
        context["secret_grouped"] = totp.group_secret(user.totp_secret)
        context["qr"] = mark_safe(totp.qr_svg(context["uri"]))  # noqa: S308 (made by segno)
        context["server_time"] = timezone.now()
    return render(request, "accounts/security.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def people(request: HttpRequest) -> HttpResponse:
    """Everyone in the college, whether two-factor sign-in is on, and a reset for lost phones."""
    if not has_permission(request.user, "users.manage"):
        raise PermissionDenied
    if request.method == "POST":
        target = get_object_or_404(get_user_model(), pk=request.POST.get("user"))
        try:
            twofactor.admin_reset(
                target,
                request.user,
                request.POST.get("reason", ""),
                ip=audit.client_ip(request),
            )
            add_message(
                request, constants.SUCCESS, f"Two-factor sign-in was reset for {target.username}."
            )
        except ValidationError as error:
            for message in error.messages:
                add_message(request, constants.ERROR, message)
        return redirect("accounts:people")
    users = get_user_model().objects.order_by("username")
    return render(
        request,
        "accounts/people.html",
        {"people": [(u, twofactor.is_enabled(u)) for u in users]},
    )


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
