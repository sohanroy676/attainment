"""Two-factor sign-in: turning it on, the second step of login, lockout, recovery, turning off."""

import time

import pytest
from django.test import Client

from apps.accounts import totp, twofactor
from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.tenancy.services import college_context

from .helpers import PASSWORD, make_college, make_user

pytestmark = [pytest.mark.integration]


def _now_code(secret: str, offset: int = 0) -> str:
    return totp.code_at(secret, totp.step_at(time.time()) + offset)


def _user(username: str = "a.u", code: str = "a"):  # type: ignore[no-untyped-def]
    college = make_college(code)
    make_user(college, username)
    return college


def _enable(college, username: str = "a.u") -> tuple[str, list[str]]:  # type: ignore[no-untyped-def]
    """Turn two-factor on for a user, as the person does on the security page."""
    with college_context(college.id):
        user = User.objects.get(username=username)
        secret = twofactor.begin_enrolment(user)
        codes = twofactor.confirm_enrolment(user, _now_code(secret))
    return secret, codes


def _password_step(client: Client, username: str = "a.u"):  # type: ignore[no-untyped-def]
    return client.post("/accounts/login/", {"username": username, "password": PASSWORD})


def _fresh(college, username: str = "a.u"):  # type: ignore[no-untyped-def]
    with college_context(college.id):
        return User.objects.get(username=username)


def test_a_person_without_two_factor_logs_in_as_before(committed_db: None) -> None:
    _user()
    client = Client()
    assert _password_step(client)["Location"] == "/"
    assert client.get("/").status_code == 200


def test_the_password_alone_does_not_log_in_when_two_factor_is_on(committed_db: None) -> None:
    college = _user()
    _enable(college)
    client = Client()
    response = _password_step(client)
    assert response["Location"] == "/accounts/two-factor/"
    assert client.get("/").status_code == 302  # still not logged in
    assert "_auth_user_id" not in client.session


def test_the_right_code_completes_the_login_and_the_same_code_cannot_be_reused(
    committed_db: None,
) -> None:
    college = _user()
    secret, _ = _enable(college)
    # The code used to confirm is already spent; the next step's code is not.
    client = Client()
    _password_step(client)
    code = _now_code(secret, 1)
    response = client.post("/accounts/two-factor/", {"code": code})
    assert response.status_code == 302 and client.get("/").status_code == 200
    again = Client()
    _password_step(again)
    assert again.post("/accounts/two-factor/", {"code": code}).status_code == 200
    assert again.get("/").status_code == 302


def test_a_wrong_code_is_refused_and_logs_nothing_in(committed_db: None) -> None:
    college = _user()
    _enable(college)
    client = Client()
    _password_step(client)
    response = client.post("/accounts/two-factor/", {"code": "000000"})
    assert response.status_code == 200 and b"not right" in response.content
    assert client.get("/").status_code == 302


def test_five_wrong_codes_lock_the_step_even_for_the_right_code(committed_db: None) -> None:
    college = _user()
    secret, _ = _enable(college)
    client = Client()
    _password_step(client)
    for _ in range(5):
        client.post("/accounts/two-factor/", {"code": "000000"})
    right = client.post("/accounts/two-factor/", {"code": _now_code(secret, 1)})
    assert right.status_code == 200 and b"Too many wrong codes" in right.content
    assert client.get("/").status_code == 302
    # A new password step does not clear the lock either.
    other = Client()
    _password_step(other)
    assert other.post("/accounts/two-factor/", {"code": _now_code(secret, 1)}).status_code == 200


def test_a_recovery_code_works_once(committed_db: None) -> None:
    college = _user()
    _, codes = _enable(college)
    client = Client()
    _password_step(client)
    assert client.post("/accounts/two-factor/", {"code": codes[0]}).status_code == 302
    assert client.get("/").status_code == 200
    again = Client()
    _password_step(again)
    assert again.post("/accounts/two-factor/", {"code": codes[0]}).status_code == 200
    assert len(_fresh(college).totp_recovery) == 7


def test_the_second_step_without_a_password_step_goes_back_to_login(committed_db: None) -> None:
    college = _user()
    secret, _ = _enable(college)
    client = Client()
    response = client.post("/accounts/two-factor/", {"code": _now_code(secret, 1)})
    assert response["Location"] == "/accounts/login/"


def test_an_old_pending_login_expires(committed_db: None) -> None:
    college = _user()
    secret, _ = _enable(college)
    client = Client()
    _password_step(client)
    session = client.session
    session[twofactor.PENDING_KEY]["at"] = time.time() - twofactor.PENDING_SECONDS - 5
    session.save()
    response = client.post("/accounts/two-factor/", {"code": _now_code(secret, 1)})
    assert response["Location"] == "/accounts/login/"


def test_a_next_address_on_another_site_is_not_followed(committed_db: None) -> None:
    college = _user()
    secret, _ = _enable(college)
    client = Client()
    client.post(
        "/accounts/login/",
        {"username": "a.u", "password": PASSWORD, "next": "https://evil.example/x"},
    )
    response = client.post("/accounts/two-factor/", {"code": _now_code(secret, 1)})
    assert response["Location"] == "/"


def test_the_security_page_turns_it_on_shows_codes_once_and_turns_it_off(
    committed_db: None,
) -> None:
    college = _user()
    client = Client()
    _password_step(client)
    page = client.post("/accounts/security/", {"action": "start"}, follow=True)
    secret = _fresh(college).totp_secret
    assert totp.group_secret(secret).encode() in page.content and not twofactor.is_enabled(
        _fresh(college)
    )
    done = client.post("/accounts/security/", {"action": "confirm", "code": _now_code(secret)})
    assert b"Save these recovery codes" in done.content and twofactor.is_enabled(_fresh(college))
    assert b"Save these recovery codes" not in client.get("/accounts/security/").content
    # Turning off needs the password and a fresh code.
    refused = client.post(
        "/accounts/security/",
        {"action": "disable", "password": "wrong", "code": _now_code(secret, 1)},
    )
    assert refused.status_code == 200 and twofactor.is_enabled(_fresh(college))
    client.post(
        "/accounts/security/",
        {"action": "disable", "password": PASSWORD, "code": _now_code(secret, 1)},
    )
    user = _fresh(college)
    assert not twofactor.is_enabled(user) and user.totp_secret == "" and user.totp_recovery == []


def test_a_wrong_confirmation_code_leaves_it_off(committed_db: None) -> None:
    college = _user()
    client = Client()
    _password_step(client)
    client.post("/accounts/security/", {"action": "start"})
    client.post("/accounts/security/", {"action": "confirm", "code": "000000"})
    assert not twofactor.is_enabled(_fresh(college))


def test_the_security_page_needs_a_login(committed_db: None) -> None:
    assert Client().get("/accounts/security/").status_code == 302


def test_the_secret_and_recovery_hashes_never_reach_the_audit_log(committed_db: None) -> None:
    college = _user()
    secret, codes = _enable(college)
    client = Client()
    _password_step(client)
    client.post("/accounts/two-factor/", {"code": codes[0]})
    with college_context(college.id):
        user = User.objects.get(username="a.u")
        from apps.audit import services as audit

        snapshot = audit.snapshot(user)
        assert not {"password", "totp_secret", "totp_recovery"} & set(snapshot)
        text = " ".join(str(e.__dict__) for e in AuditEvent.objects.all())
    assert secret not in text
    assert all(totp.hash_recovery_code(c) not in text for c in codes)
    assert "auth.2fa_enabled" in text and "auth.2fa_recovery_used" in text


def test_two_factor_belongs_to_one_person_only(committed_db: None) -> None:
    college = _user()
    make_user(college, "a.v")
    _enable(college)
    client = Client()
    assert _password_step(client, "a.v")["Location"] == "/"


def test_asking_again_keeps_the_unconfirmed_key_until_renewed(committed_db: None) -> None:
    college = _user()
    with college_context(college.id):
        user = User.objects.get(username="a.u")
        first = twofactor.begin_enrolment(user)
        assert twofactor.begin_enrolment(user) == first
        assert twofactor.begin_enrolment(user, renew=True) != first


def test_the_page_survives_a_refresh_and_shows_the_qr(committed_db: None) -> None:
    _user()
    client = Client()
    _password_step(client)
    page = client.post("/accounts/security/", {"action": "start"}, follow=True)
    first = page.context["secret"]
    again = client.post("/accounts/security/", {"action": "start"}, follow=True)
    assert again.context["secret"] == first
    assert "<svg" in again.content.decode() and "UTC" in again.content.decode()
    renewed = client.post("/accounts/security/", {"action": "renew"}, follow=True)
    assert renewed.context["secret"] != first


def test_a_wrong_code_from_a_skewed_clock_says_so(committed_db: None) -> None:
    college = _user()
    with college_context(college.id):
        user = User.objects.get(username="a.u")
        secret = twofactor.begin_enrolment(user)
        with pytest.raises(Exception, match="phone's clock is ahead"):
            twofactor.confirm_enrolment(user, _now_code(secret, 6))
        with pytest.raises(Exception, match="shows the key you typed"):
            twofactor.confirm_enrolment(
                user, "123456" if _now_code(secret) != "123456" else "654321"
            )
