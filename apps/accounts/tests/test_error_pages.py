"""Plain, helpful error pages that say nothing about other colleges or the system's insides."""

import pytest
from django.test import Client, RequestFactory
from django.views.defaults import server_error

from .helpers import PASSWORD, make_college, make_user

pytestmark = [pytest.mark.integration]


def _client(enforce_csrf: bool = False) -> Client:
    college = make_college("a")
    make_user(college, "a.u")
    client = Client(enforce_csrf_checks=enforce_csrf)
    if not enforce_csrf:
        client.post("/accounts/login/", {"username": "a.u", "password": PASSWORD})
    return client


def test_a_missing_page_gets_a_friendly_404(committed_db: None) -> None:
    response = _client().get("/no/such/page/")
    assert response.status_code == 404
    assert b"We could not find that page" in response.content
    assert b'href="/"' in response.content  # a way home


def test_a_forbidden_page_gets_a_friendly_403_without_saying_why(committed_db: None) -> None:
    response = _client().get("/methods/")  # a person with no role may not
    assert response.status_code == 403
    assert b"You do not have access to this page" in response.content
    assert b"Traceback" not in response.content


def test_a_failed_csrf_check_explains_what_to_do(committed_db: None) -> None:
    response = _client(enforce_csrf=True).post("/accounts/login/", {"username": "a.u"})
    assert response.status_code == 403 and b"go back and try again" in response.content


def test_the_server_error_page_stands_alone_and_leaks_nothing() -> None:
    response = server_error(RequestFactory().get("/boom/"))
    assert response.status_code == 500
    body = response.content.decode()
    assert "Something went wrong" in body and "Traceback" not in body and "<script" not in body
