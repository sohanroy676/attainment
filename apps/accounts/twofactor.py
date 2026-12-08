"""Two-factor sign-in with an authenticator app: turning it on and off, and checking a code.

Optional per person. A person who has turned it on is asked for a code after the password; a
single-use recovery code works in place of one. Five wrong codes lock the code step for 15
minutes (the password lock of django-axes does not see this second step). The secret and the
recovery hashes never go into the audit log; the events do.
"""

import time
from datetime import timedelta
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.audit import services as audit

from . import totp
from .services import has_permission

MAX_FAILURES = 5
LOCK = timedelta(minutes=15)
FIELDS = ["totp_failures", "totp_locked_until", "totp_last_step", "totp_recovery"]


def is_enabled(user: Any) -> bool:
    return bool(user.totp_confirmed and user.totp_secret)


def is_locked(user: Any) -> bool:
    return user.totp_locked_until is not None and user.totp_locked_until > timezone.now()


def begin_enrolment(user: Any, renew: bool = False) -> str:
    """A fresh secret, not yet in force. Asking again keeps the unconfirmed secret (a page
    refresh must not change the key the person already typed into their app); only `renew`
    replaces it."""
    if is_enabled(user):
        raise ValidationError("Two-factor sign-in is already on.")
    if user.totp_secret and not renew:
        return str(user.totp_secret)
    user.totp_secret = totp.new_secret()
    user.save(update_fields=["totp_secret"])
    return str(user.totp_secret)


def confirm_enrolment(user: Any, code: str, ip: str | None = None) -> list[str]:
    """Turn it on when the person's app shows the right code. Returns the recovery codes, once."""
    if is_enabled(user) or not user.totp_secret:
        raise ValidationError("Start by asking for a new secret.")
    step = totp.verify(user.totp_secret, code)
    if step is None:
        offset = totp.clock_offset_seconds(user.totp_secret, code)
        if offset is not None:
            who = "your phone's clock is ahead of" if offset > 0 else "your phone's clock is behind"
            raise ValidationError(
                f"The code is right for this key, but {who} this server by about "
                f"{abs(offset) // 60} min {abs(offset) % 60} s. Set the phone's time to automatic "
                "(and check the server's clock) and try again."
            )
        raise ValidationError(
            "That code is not right. Check that the app shows the key you typed here, "
            "and try the next code."
        )
    codes = totp.new_recovery_codes()
    user.totp_confirmed = True
    user.totp_last_step = step
    user.totp_recovery = [totp.hash_recovery_code(c) for c in codes]
    user.totp_failures = 0
    user.totp_locked_until = None
    user.save(update_fields=["totp_confirmed", *FIELDS])
    audit.record("auth.2fa_enabled", "user", entity_id=user.pk, actor_id=user.pk, ip=ip)
    return codes


def check_code(user: Any, code: str, ip: str | None = None, now: float | None = None) -> bool:
    """True for a right app code or an unused recovery code; counts and locks on failures."""
    if not is_enabled(user) or is_locked(user):
        return False
    step = totp.verify(user.totp_secret, code, now, user.totp_last_step)
    if step is not None:
        user.totp_last_step = step
        user.totp_failures = 0
        user.save(update_fields=["totp_last_step", "totp_failures"])
        return True
    hashed = totp.hash_recovery_code(code)
    if hashed in user.totp_recovery:
        user.totp_recovery = [h for h in user.totp_recovery if h != hashed]
        user.totp_failures = 0
        user.save(update_fields=["totp_recovery", "totp_failures"])
        audit.record("auth.2fa_recovery_used", "user", entity_id=user.pk, actor_id=user.pk, ip=ip)
        return True
    user.totp_failures += 1
    if user.totp_failures >= MAX_FAILURES:
        user.totp_locked_until = timezone.now() + LOCK
        user.totp_failures = 0
    user.save(update_fields=["totp_failures", "totp_locked_until"])
    audit.record("auth.2fa_failed", "user", entity_id=user.pk, actor_id=user.pk, ip=ip)
    return False


def disable(user: Any, password: str, code: str, ip: str | None = None) -> None:
    """Turn it off. Needs the password and a current code, so a borrowed session cannot do it."""
    if not is_enabled(user):
        raise ValidationError("Two-factor sign-in is not on.")
    if not user.check_password(password):
        raise ValidationError("The password is not right.")
    if not check_code(user, code, ip=ip):
        raise ValidationError("That code is not right, or too many wrong codes were tried.")
    user.totp_secret = ""
    user.totp_confirmed = False
    user.totp_last_step = None
    user.totp_recovery = []
    user.totp_failures = 0
    user.totp_locked_until = None
    user.save(update_fields=["totp_secret", "totp_confirmed", *FIELDS])
    audit.record("auth.2fa_disabled", "user", entity_id=user.pk, actor_id=user.pk, ip=ip)


def admin_reset(user: Any, actor: Any, reason: str, ip: str | None = None) -> None:
    """A college administrator clears someone else's two-factor sign-in (lost phone and codes).

    The person then signs in with the password alone and can set it up again. You cannot reset
    your own: that would let a borrowed session skip the password and code `disable` asks for.
    """
    if not has_permission(actor, "users.manage"):
        raise PermissionDenied
    if actor.pk == user.pk:
        raise ValidationError("You cannot reset your own two-factor sign-in; turn it off instead.")
    if user.college_id != actor.college_id:
        raise PermissionDenied
    reason = reason.strip()
    if not reason:
        raise ValidationError("Say why the two-factor sign-in is being reset.")
    if not is_enabled(user) and not user.totp_secret:
        raise ValidationError("Two-factor sign-in is not on for this person.")
    user.totp_secret = ""
    user.totp_confirmed = False
    user.totp_last_step = None
    user.totp_recovery = []
    user.totp_failures = 0
    user.totp_locked_until = None
    user.save(update_fields=["totp_secret", "totp_confirmed", *FIELDS])
    audit.record(
        "auth.2fa_reset",
        "user",
        entity_id=user.pk,
        actor_id=actor.pk,
        ip=ip,
        reason=reason[:300],
    )


def recovery_codes_left(user: Any) -> int:
    return len(user.totp_recovery)


PENDING_KEY = "two_factor_pending"
PENDING_SECONDS = 300


def start_pending(request: Any, user: Any, next_url: str) -> None:
    """Remember a person who gave the right password but still owes the code."""
    request.session[PENDING_KEY] = {
        "user": str(user.pk),
        "backend": user.backend,
        "next": next_url,
        "at": time.time(),
    }
