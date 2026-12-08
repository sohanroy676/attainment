"""The "back" crumb on a page goes to the page the person came from."""

import pytest
from django.test import RequestFactory

from apps.accounts.context import back_link

pytestmark = pytest.mark.unit


def _request(referer: str | None, path: str = "/results/x/"):
    extra = {"HTTP_REFERER": referer} if referer is not None else {}
    return RequestFactory().get(path, **extra)


def test_no_referrer_goes_home():
    assert back_link(_request(None)) == {"url": "/", "label": "Home"}


def test_previous_page_is_used():
    got = back_link(_request("http://testserver/workflow/inbox/?a=1"))
    assert got == {"url": "/workflow/inbox/?a=1", "label": "Back"}


def test_home_as_previous_page_is_called_home():
    assert back_link(_request("http://testserver/")) == {"url": "/", "label": "Home"}


@pytest.mark.parametrize(
    "referer",
    [
        "http://evil.example/steal/",
        "http://testserver/results/x/",  # the page itself
        "http://testserver/accounts/login/",
        "//evil.example/x",
        "javascript:alert(1)",
        "not a url",
    ],
)
def test_unsafe_or_useless_referrer_goes_home(referer):
    assert back_link(_request(referer)) == {"url": "/", "label": "Home"}
