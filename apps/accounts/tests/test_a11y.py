"""Small accessibility and orientation checks on every page that extends the base template."""

import pytest
from django.test import Client

from .helpers import PASSWORD, make_college, make_user

pytestmark = [pytest.mark.integration]


def _page(url: str = "/") -> str:
    college = make_college("a")
    make_user(college, "a.u")
    client = Client()
    client.post("/accounts/login/", {"username": "a.u", "password": PASSWORD})
    return client.get(url).content.decode()


def test_every_page_has_a_skip_link_to_the_main_area(committed_db: None) -> None:
    html = _page()
    assert '<a class="skip" href="#main">' in html and '<main id="main"' in html


def test_the_login_page_has_it_too(committed_db: None) -> None:
    html = Client().get("/accounts/login/").content.decode()
    assert 'href="#main"' in html and 'id="main"' in html


def test_the_home_page_says_where_to_start(committed_db: None) -> None:
    html = _page()
    assert "Getting started" in html and "Help" in html


def test_messages_are_announced_to_screen_readers(committed_db: None) -> None:
    college = make_college("a")
    make_user(college, "a.u")
    client = Client()
    client.post("/accounts/login/", {"username": "a.u", "password": PASSWORD})
    client.post("/accounts/security/", {"action": "start"})
    refused = client.post("/accounts/security/", {"action": "confirm", "code": "000000"})
    assert 'class="messages" role="status"' in refused.content.decode()
