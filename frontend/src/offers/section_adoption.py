""" The sections that professors offer by themselves (courses/section_controller.py), and that an
academic unit may take into one of its offers (#253), with their students, grades, and repo, e.g.
the ones of its free courses before it had offers. Only the ones whose professors chose the unit in
their settings, so they agree. See "Sections of professors in an offer" in design/readme.adoc """
import dataclasses

from sqlalchemy.orm import selectinload

from courses.course_section import CourseSection
from courses.offered_section import SectionProfessor
from courses.section_unit import SectionUnit
from db import db
from degrees.plan_course import InstitutionCourse, bare_code
from offers.offered_course import taught_courses
from offers.plan_offer import PlanOffer

@dataclasses.dataclass
class AdoptableSection:
    """ A section that a unit may take into an offer """
    section: CourseSection
    # The course of the offer that it is of, by its code
    course: InstitutionCourse
    # The number of its students
    students: int = 0

def adoptable_sections(offer: PlanOffer) -> list:
    """ Return the sections that the unit may take into the offer, as AdoptableSection: the ones
    that did not end, in no offer, of a course that the unit teaches in the plan, however their
    repos write its code, e.g. CI0112 for CI-0112. They are in the year and term of the offer,
    because these are in the code of the section, which names the solutions of its students """
    unit = offer.unit
    if unit.parent_id is None:
        # An institution that offers degrees by itself is not one of its units
        offered = db.and_(CourseSection.institution_id == unit.id,
            CourseSection.id.not_in(db.select(SectionUnit.section_id)))
    else:
        offered = CourseSection.id.in_(db.select(SectionUnit.section_id)
            .where(SectionUnit.unit_id == unit.id))
    sections = db.session.scalars(db.select(CourseSection)
        .options(selectinload(CourseSection.professor_links).joinedload(SectionProfessor.user))
        .where(CourseSection.offer_id.is_(None), CourseSection.year == offer.year,
            CourseSection.term == offer.term, CourseSection.ongoing_condition(), offered)
        .order_by(CourseSection.course_name, CourseSection.campus_code, CourseSection.number)
        ).all()
    if not sections:
        return []
    courses = { bare_code(offered.course.code): offered.course
        for offered in taught_courses(offer.plan).values() }
    students = CourseSection.student_counts(sections)
    return [AdoptableSection(section, courses[code], students.get(section.id, 0))
        for section in sections if (code := bare_code(section.course_name)) in courses]

def adopt(adoptable: AdoptableSection, offer: PlanOffer):
    """ Put the section in the offer, whose unit decides its UNIT_FIELDS and professors from now on.
    It keeps all that it has, also its campus and dates, and the settings that its professors saved,
    which are apart from the ones of the other sections of the course until who coordinates it, if
    anybody does, saves them. It loses the self-enrollment and its password if the study plans tell
    who enrolls in it (enrolls_by_plan) """
    section = adoptable.section
    section.offer, section.offered_course = offer, adoptable.course
    section.kind = offer.kind
    if not section.is_extracurricular:
        section.self_enroll, section.password = False, None
