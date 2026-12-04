"""What would change if a method changed (a dry run).

Two methods are run on the same inputs and their results are compared value by value. Nothing
is stored here: this module only reads two results and reports the differences. Decimal values
are compared numerically (2.50 equals 2.5), never as text and never through float.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from .model import CourseInput, CourseResult, CoValue, OfferingInput
from .pipeline import run, run_offering
from .schema import MethodConfig

Value = Decimal | str | bool | None

# Changes of these kinds can change what a person is told, not just a number.
FLIP_KINDS = frozenset({"attained", "complete", "status", "course_status"})


@dataclass(frozen=True)
class Change:
    scope: str  # "tool", "direct", "final", "course" or "po"
    key: str  # for example "T/CO1", "CO1", "course", "PO1"
    kind: str  # "percent", "level", "value", "status", "attained", "complete", "course_status"
    before: Value
    after: Value

    @property
    def is_flip(self) -> bool:
        return self.kind in FLIP_KINDS


@dataclass(frozen=True)
class Diff:
    changes: tuple[Change, ...]

    @property
    def is_empty(self) -> bool:
        return not self.changes

    @property
    def flips(self) -> tuple[Change, ...]:
        return tuple(c for c in self.changes if c.is_flip)


def _equal(before: Value, after: Value) -> bool:
    if isinstance(before, Decimal) and isinstance(after, Decimal):
        return before == after
    return before == after and type(before) is type(after)


def _compare(
    out: list[Change], scope: str, key: str, kind: str, before: Value, after: Value
) -> None:
    if not _equal(before, after):
        out.append(Change(scope, key, kind, before, after))


def _co_values(
    out: list[Change], scope: str, before: Mapping[str, CoValue], after: Mapping[str, CoValue]
) -> None:
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        _compare(out, scope, key, "value", old.value if old else None, new.value if new else None)
        _compare(
            out, scope, key, "status", old.status if old else None, new.status if new else None
        )


def diff_results(before: CourseResult, after: CourseResult) -> Diff:
    """Every value, level and status that differs between two results, in a stable order."""
    out: list[Change] = []
    for tool in sorted(set(before.tool_values) | set(after.tool_values)):
        old_tool, new_tool = before.tool_values.get(tool, {}), after.tool_values.get(tool, {})
        for co in sorted(set(old_tool) | set(new_tool)):
            old, new = old_tool.get(co), new_tool.get(co)
            key = f"{tool}/{co}"
            _compare(out, "tool", key, "percent", old.percent if old else None,
                     new.percent if new else None)  # fmt: skip
            _compare(out, "tool", key, "level", old.level if old else None,
                     new.level if new else None)  # fmt: skip
            _compare(out, "tool", key, "status", old.status if old else None,
                     new.status if new else None)  # fmt: skip
    _co_values(out, "direct", before.direct, after.direct)
    _co_values(out, "final", before.final, after.final)
    _compare(out, "course", "course", "value", before.course, after.course)
    _compare(out, "course", "course", "course_status", before.course_status, after.course_status)
    _compare(out, "course", "course", "attained", before.attained, after.attained)
    _compare(out, "course", "course", "complete", before.complete, after.complete)
    _co_values(out, "po", before.po, after.po)
    return Diff(tuple(out))


def diff_methods(
    before: MethodConfig, after: MethodConfig, inputs: CourseInput | OfferingInput
) -> Diff:
    """Run both methods on the same inputs and compare the course results."""
    runner: Callable[[MethodConfig], CourseResult]
    if isinstance(inputs, OfferingInput):

        def runner(method: MethodConfig) -> CourseResult:
            return run_offering(method, inputs).result

    else:

        def runner(method: MethodConfig) -> CourseResult:
            return run(method, inputs).result

    return diff_results(runner(before), runner(after))
