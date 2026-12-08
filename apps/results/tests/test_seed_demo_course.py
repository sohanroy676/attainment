"""v1.0.0: the demo data. Two colleges with different roll schemes and a calculated course."""

import io
import uuid

import pytest
from django.core.management import call_command

from apps.academics.models import CourseOffering
from apps.accounts.management.commands.seed_demo import NAMESPACE
from apps.results import services
from apps.results.present import present
from apps.roster import services as roster
from apps.roster.models import Student
from apps.tenancy.services import college_context

pytestmark = [pytest.mark.integration]


def test_the_demo_course_is_seeded_in_both_colleges_with_different_roll_schemes(
    committed_db: None,
) -> None:
    call_command("seed_demo", "--password", "A long demo password 1", stdout=io.StringIO())
    out = io.StringIO()
    call_command("seed_demo_course", stdout=out)
    assert "Added the demo course to college(s) A, B" in out.getvalue()
    for code, sizes in (("a", (40, 27)), ("b", (66, 64))):
        with college_context(uuid.uuid5(NAMESPACE, f"college:{code}")):
            offering = CourseOffering.objects.get()
            counts = [
                roster.enrolled_students(offering, s).count()
                for s in offering.sections.order_by("name")
            ]
            assert tuple(counts) == sizes and Student.objects.count() == sum(sizes)
            programme = services.programmes_of(offering)[0]
            run = services.latest_run(offering, programme)
            shown = present(run)
            assert run is not None and shown.course_text != "-" and shown.tables
    with college_context(uuid.uuid5(NAMESPACE, "college:b")):
        offering = CourseOffering.objects.get()
        section_b = offering.sections.get(name="B")
        assert (
            roster.find_by_identifier("67", batch=section_b.batch) is not None
        )  # 1-66 then 67-130
    with college_context(uuid.uuid5(NAMESPACE, "college:a")):
        offering = CourseOffering.objects.get()
        assert roster.find_by_identifier("1", section=offering.sections.get(name="A")) is not None
        assert roster.find_by_identifier("1", section=offering.sections.get(name="B")) is not None
    again = io.StringIO()
    call_command("seed_demo_course", stdout=again)
    assert again.getvalue().count("already has the course") == 2


def test_seeding_the_course_needs_the_demo_colleges_first(committed_db: None) -> None:
    from django.core.management.base import CommandError

    with pytest.raises(CommandError, match="seed_demo"):
        call_command("seed_demo_course", stdout=io.StringIO())


def test_the_demo_can_be_taken_from_marks_to_a_signed_result_by_its_own_users(
    committed_db: None,
) -> None:
    """The walk-through of the demo script: every step is open to the person the script names."""
    from apps.academics.models import Section
    from apps.accounts.models import User
    from apps.workflow import services as workflow

    call_command("seed_demo", "--password", "A long demo password 1", stdout=io.StringIO())
    call_command("seed_demo_course", stdout=io.StringIO())
    call_command("seed_demo_course", stdout=io.StringIO())  # again: nothing is added twice
    with college_context(uuid.uuid5(NAMESPACE, "college:a")):
        who = {n: User.objects.get(username=f"a.{n}") for n in (
            "lecturer", "lecturer2", "exam", "coordinator", "hod", "principal",
        )}  # fmt: skip
        assert User.objects.filter(username="a.lecturer2").count() == 1
        offering = CourseOffering.objects.get()
        programme = services.programmes_of(offering)[0]
        # each lecturer is offered the submissions of their own section, the exam branch the SEE
        mine = {t.section_id for t in workflow.inbox(who["lecturer"]) if t.kind == "submit"}
        theirs = {t.section_id for t in workflow.inbox(who["lecturer2"]) if t.kind == "submit"}
        assert mine and theirs and not (mine & theirs)
        for assessment in offering.assessments.all():
            for section in Section.objects.filter(offering=offering):
                if assessment.tool == "SEE":
                    actor = who["exam"]
                else:
                    actor = who["lecturer"] if section.name == "A" else who["lecturer2"]
                workflow.transition_section(section, assessment, "submit", actor)
                workflow.transition_section(section, assessment, "accept", who["coordinator"])
        assert [t.kind for t in workflow.inbox(who["coordinator"])] == ["review"]
        workflow.review(offering, programme, who["coordinator"])
        assert [t.kind for t in workflow.inbox(who["hod"])] == ["approve"]
        workflow.approve(offering, programme, who["hod"])
        assert [t.kind for t in workflow.inbox(who["principal"])] == ["sign"]
        workflow.sign(offering, programme, who["principal"])
        assert workflow.stage_of(offering, programme).status == "signed"
