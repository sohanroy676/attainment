"""The reminder command reports bad input and a failing college without stopping."""

from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

pytestmark = [pytest.mark.integration]


def test_a_bad_college_id_is_refused_with_a_clear_message(db: None) -> None:
    with pytest.raises(CommandError, match="UUID"):
        call_command("send_reminders", "--college", "not-a-uuid")


def test_one_failing_college_is_reported_and_the_run_fails_at_the_end(
    db: None, capsys: pytest.CaptureFixture[str]
) -> None:
    first = "11111111-1111-1111-1111-111111111111"
    second = "22222222-2222-2222-2222-222222222222"
    calls: list[str] = []

    def fake(today):  # type: ignore[no-untyped-def]
        calls.append("x")
        if len(calls) == 1:
            raise RuntimeError("mail server down")
        return 0

    with (
        mock.patch("apps.workflow.reminders.send_reminders", fake),
        pytest.raises(CommandError, match="1 college"),
    ):
        call_command("send_reminders", "--college", first, "--college", second)
    assert len(calls) == 2  # the second college was still tried
    assert "RuntimeError" in capsys.readouterr().err
