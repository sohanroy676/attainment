"""The rate limit counts again when its entry expires between two cache calls."""

from unittest import mock

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory

from apps.tenancy.throttle import throttled

pytestmark = [pytest.mark.unit]


def test_an_entry_that_expires_mid_count_restarts_at_one() -> None:
    request = RequestFactory().get("/")
    request.user = AnonymousUser()
    with mock.patch("apps.tenancy.throttle.cache") as cache:
        cache.incr.side_effect = ValueError
        assert throttled(request, "pdf") is None
    cache.set.assert_called_once()


def test_the_limit_returns_429_with_a_retry_header() -> None:
    request = RequestFactory().get("/")
    request.user = AnonymousUser()
    with mock.patch("apps.tenancy.throttle.cache") as cache:
        cache.incr.return_value = 999
        response = throttled(request, "export")
    assert response is not None and response.status_code == 429
    assert response["Retry-After"] == "3600"
