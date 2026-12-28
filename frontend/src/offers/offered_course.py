""" The courses of an offer (offers/plan_offer.py) with their sections: the ones that the unit
teaches in the study plan, and the ones that left it but have sections. A course that several plans
share has its sections once, so the offers of those plans in the term show the same ones. See
"Sections of an offer" in design/readme.adoc """
import dataclasses
import itertools
import re

from flask import current_app as app
from flask_babel import gettext
from sqlalchemy.orm import joinedload, selectinload

from activity_log import log_event
from courses.course_section import MAX_NUMBER, CourseSection
from courses.offered_section import SectionProfessor
from db import db, is_id
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.plan_course import ELECTIVES, InstitutionCourse, term_name
from offers.plan_offer import PlanOffer

@dataclasses.dataclass
class OfferedCourse:
    """ A course of an offer """
    course: InstitutionCourse
    # The terms of the plan that have it, usually one, from 1, or ELECTIVES. The emphases of a plan
    # may have it in different terms. None for a course that the unit no longer teaches in the plan
    terms: list = dataclasses.field(default_factory=list)
    # Its sections in the term of the offer, by their numbers
    sections: list = dataclasses.field(default_factory=list)

    def term_names(self) -> str:
        """ Return the names of its terms, e.g. Term IV """
        return ', '.join(map(term_name, self.terms)) or gettext('No longer in the plan')

    def next_number(self, campus_code: int) -> int | None:
        """ Return the first number that no section has in the campus, or None without any """
        taken = { section.number for section in self.sections
            if section.campus_code == campus_code }
        return next((number for number in itertools.count(1) if number not in taken), None) \
            if len(taken) < MAX_NUMBER else None

class OfferedSection:
    """ The sections of the offers, for the requests that change them (find_for_change()), and the
    events of the activity log about them """

    @staticmethod
    def find(section_id: int) -> CourseSection | None:
        """ Return the section of an offer of the given id, opened by a professor or not, or
        None """
        section = db.session.get(CourseSection, section_id) if is_id(section_id) else None
        return section if section is not None and section.offer_id is not None else None

    @staticmethod
    def values(section: CourseSection) -> dict:
        """ Return what the unit decided of the section, for the activity log. The lessons do not
        depend on the language, e.g. [[1, '09:00', '12:00']] """
        return { 'number': section.number, 'professor_user_ids': section.professor_ids,
            'lessons': [[day, start.isoformat('minutes'), end.isoformat('minutes')]
                for day, start, end in section.lesson_times],
            'room': section.room, 'virtuality': section.virtuality }

    @staticmethod
    def log(section: CourseSection, action: str, **data):
        """ Log a change of the section """
        log_event('offered_section', { 'action': action, 'section_id': section.id,
            'course_code': section.offered_course.code, **data })

def bare_code(code: str) -> str:
    """ Return the letters and digits of the code of a course, so CI-0112 is CI0112 """
    return re.sub(r'[\W_]', '', code).casefold()

def taught_courses(plan: StudyPlan) -> dict:
    """ Return the courses of the plan, in every emphasis, that its unit, or one inside it, teaches,
    as {course id: OfferedCourse}, in the order of the curriculum, with the electives at the end.
    The other units offer their own courses, and the slots (e.g. OPT-) are not courses """
    courses = {}
    for item in Curriculum(plan).plan_items:
        if item.course is None or plan.unit not in item.teaching_unit.path():
            continue
        offered = courses.setdefault(item.course_id, OfferedCourse(item.course))
        term = item.term or ELECTIVES
        if term not in offered.terms:
            offered.terms.append(term)
    return courses

def new_section(offer: PlanOffer, course_id: int) -> CourseSection:
    """ Return a new section of the course of the institution of the given id for the offer, with
    the institution, unit, and campus of the unit, and the dates of the offer. The unit decides the
    rest """
    unit, (campus, campus_code) = offer.unit, offer.unit.own_campus()
    return CourseSection(offer_id=offer.id, offered_course_id=course_id, year=offer.year,
        term=offer.term, campus=campus, campus_code=campus_code,
        institution_id=unit.institution().id, modality='regular',
        # An institution that offers degrees by itself is not one of its units
        unit_ids=[unit.id] if unit.parent_id is not None else [],
        currency=app.config['SECTION_CURRENCIES'][0], **offer.section_dates())

def offer_sections(offer: PlanOffer, course_ids) -> list:
    """ Return the sections of the offer, and the ones of the courses of the given ids that other
    offers have in its term, by their numbers """
    shared = db.and_(CourseSection.offered_course_id.in_(course_ids),
        CourseSection.year == offer.year, CourseSection.term == offer.term)
    return db.session.scalars(db.select(CourseSection)
        .options(joinedload(CourseSection.offer), joinedload(CourseSection.offered_course),
            joinedload(CourseSection.course),
            selectinload(CourseSection.lessons), selectinload(CourseSection.professor_links)
                .joinedload(SectionProfessor.user))
        .where(CourseSection.offer_id.is_not(None),
            db.or_(CourseSection.offer_id == offer.id, shared))
        .order_by(CourseSection.number, CourseSection.campus_code, CourseSection.id)).all()

def offered_courses(offer: PlanOffer) -> list:
    """ Return the courses of the offer with their sections, as OfferedCourse. The ones that left
    the plan go last, only while they have sections """
    courses = taught_courses(offer.plan)
    for section in offer_sections(offer, list(courses)):
        courses.setdefault(section.offered_course_id, OfferedCourse(section.offered_course)) \
            .sections.append(section)
    return list(courses.values())
