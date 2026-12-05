from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.http import HttpRequest

from apps.audit import services as audit
from apps.tenancy.services import set_auth_identity, set_current_college


class TenantAuthBackend(ModelBackend):
    """Finds the user by username before any college is known, then pins the college.

    Row-level security hides every user row except the one named in the pre-login setting,
    so this lookup cannot see other users. Passwords are checked here; lockout is handled by
    django-axes, which runs before this backend.
    """

    def authenticate(  # type: ignore[override]
        self,
        request: HttpRequest | None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> Any:
        if not username or password is None:
            return None
        user_model = get_user_model()
        set_auth_identity(login=username)
        try:
            user = user_model.auth_lookup.get(username=username)
        except user_model.DoesNotExist:
            user_model().set_password(password)  # same cost as a real check
            return None
        finally:
            set_auth_identity()
        if user.check_password(password) and self.user_can_authenticate(user):
            set_current_college(user.college_id)
            return user
        self._record_failure(request, user)
        return None

    @staticmethod
    def _record_failure(request: HttpRequest | None, user: Any) -> None:
        """Write a failed sign-in of a known user name to that college's audit log.

        An unknown user name has no college, so it cannot be written. The password is never
        logged. The college setting is cleared again: nobody is signed in.
        """
        set_current_college(user.college_id)
        try:
            audit.record(
                "auth.login_failed",
                "user",
                entity_id=user.pk,
                ip=audit.client_ip(request) if request is not None else None,
            )
        finally:
            set_current_college(None)
