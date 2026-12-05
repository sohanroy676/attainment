"""Dry run: what changes when a method changes."""

from decimal import Decimal

import pytest

from engine.diff import _equal, diff_methods, diff_results
from engine.model import OfferingInput
from engine.pipeline import run
from engine.schema import MethodConfig

from .builders import assessment, course, parts, simple_method

pytestmark = pytest.mark.unit


def _method(pass_pct: int = 60, indirect: str = "0") -> MethodConfig:
    return simple_method(
        {"T": {"behaviour": "question_wise", "pass_pct": pass_pct}},
        {"T": "1"},
        final={"direct": str(1 - Decimal(indirect)), "indirect": indirect},
    )


def _near_miss_course(target: str = "2.2"):  # type: ignore[no-untyped-def]
    """Ten students: five score 10 of 10, five score 5.7 (57%). 60% pass mark: 5 of 10 pass
    (level 2). 55% pass mark: all 10 pass (level 3)."""
    rows = {f"s{i}": {"p": 10 if i < 5 else "5.7"} for i in range(10)}
    return course([assessment("T", parts([("p", "1", 10, "CO1", None)]), rows)], target=target)


def test_a_lower_pass_mark_lists_exactly_the_changed_values_and_the_status_flip() -> None:
    diff = diff_methods(_method(60), _method(55), _near_miss_course())
    by_key = {(c.scope, c.key, c.kind): (c.before, c.after) for c in diff.changes}
    assert by_key[("tool", "T/CO1", "percent")] == (Decimal(50), Decimal(100))
    assert by_key[("tool", "T/CO1", "level")] == (Decimal(2), Decimal(3))
    assert by_key[("final", "CO1", "value")] == (Decimal(2), Decimal(3))
    assert by_key[("course", "course", "value")] == (Decimal(2), Decimal(3))
    assert by_key[("course", "course", "attained")] == (False, True)
    # Nothing else changed: the status of every value is still "ok".
    assert not any(c.kind == "status" for c in diff.changes)
    assert [(c.key, c.before, c.after) for c in diff.flips] == [("course", False, True)]


def test_the_same_method_twice_changes_nothing() -> None:
    diff = diff_methods(_method(60), _method(60), _near_miss_course())
    assert diff.is_empty and diff.flips == ()


def test_numerically_equal_values_are_not_a_change() -> None:
    result = run(_method(60), _near_miss_course()).result
    assert diff_results(result, result).is_empty
    assert _equal(Decimal("2.50"), Decimal("2.5"))
    assert not _equal(Decimal(1), True)  # a number is never the same as a flag


def test_a_result_that_stops_being_blocked_is_reported_as_flips() -> None:
    # Everyone scores 5.7 of 10. At a 60% pass mark nobody passes (0% is below the lowest band,
    # so the value is stopped for review); at 55% everybody passes.
    rows = {f"s{i}": {"p": "5.7"} for i in range(10)}
    marks = course([assessment("T", parts([("p", "1", 10, "CO1", None)]), rows)])
    diff = diff_methods(_method(60), _method(55), marks)
    flips = {(c.scope, c.key, c.kind): (c.before, c.after) for c in diff.flips}
    assert flips[("tool", "T/CO1", "status")] == ("blocked", "ok")
    assert flips[("course", "course", "complete")] == (False, True)
    reverse = diff_methods(_method(55), _method(60), marks)
    reverse_flips = {(c.scope, c.key, c.kind): (c.before, c.after) for c in reverse.flips}
    assert reverse_flips[("course", "course", "complete")] == (True, False)


def test_an_offering_is_compared_through_its_rolled_up_result() -> None:
    offering = OfferingInput(
        cos=("CO1",), sections={"A": _near_miss_course(), "B": _near_miss_course()}, target=None
    )
    diff = diff_methods(_method(60), _method(55), offering)
    assert any(c.scope == "course" and c.kind == "value" for c in diff.changes)


def test_changes_come_in_a_stable_order() -> None:
    first = diff_methods(_method(60), _method(55), _near_miss_course())
    second = diff_methods(_method(60), _method(55), _near_miss_course())
    assert first == second
