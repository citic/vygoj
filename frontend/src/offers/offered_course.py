""" The courses of an offer (offers/plan_offer.py) with their sections: the ones that the unit
teaches in the study plan, and the ones that left it but have sections. A course that several plans
share has its sections once, so the offers of those plans in the term show the same ones, but the
sections of the complementary, free, and other courses (SectionAudience.kind) are never in the same
offer. The offer also shows the courses of the plan that other units teach, with the sections that
these published (#252), which it never changes. See "Sections of an offer" in design/readme.adoc """
import collections
import dataclasses

from flask import current_app as app
from flask_babel import gettext
from sqlalchemy.orm import joinedload, selectinload

from activity_log import log_event
from courses.course_section import MAX_NUMBER, MIN_NUMBER, CourseSection
from courses.offered_section import SectionProfessor, in_term_of
from db import db, is_id
from degrees.curriculum import Curriculum
from degrees.degree import EXTRACURRICULAR_LEVELS, Degree, StudyPlan
from degrees.plan_course import ELECTIVES, InstitutionCourse, PlanCourse, term_name
from offers.plan_offer import PlanOffer
from offers.teaching_team import TeachingTeam, find_teams
from users import User

@dataclasses.dataclass
class OfferedCourse:
    """ A course of an offer """
    course: InstitutionCourse
    # The terms of the plan that have it, usually one, from 1, or ELECTIVES. The emphases of a plan
    # may have it in different terms. None for a course that the unit no longer teaches in the plan
    terms: list = dataclasses.field(default_factory=list)
    # Its sections in the term of the offer, by their numbers
    sections: list = dataclasses.field(default_factory=list)
    # Its team in the term of the offer, or None if nobody named its coordinator
    team: TeachingTeam | None = None

    @property
    def coordinator(self) -> User | None:
        """ Who coordinates the course in the term, or None """
        return self.team and self.team.coordinator

    def term_names(self, plan: StudyPlan) -> str:
        """ Return the names of its terms in the plan of the offer, e.g. Term IV """
        return ', '.join(term_name(term, plan) for term in self.terms) \
            or gettext('No longer in the plan')

class OfferedSection:
    """ The sections of the offers, for the requests that change them (find_for_change()), and the
    events of the activity log about them """

    @staticmethod
    def find(section_id: int) -> CourseSection | None:
        """ Return the section of an offer of the given id, also of one in preparation, or None """
        section = db.session.get(CourseSection, section_id) if is_id(section_id) else None
        return section if section is not None and section.offer_id is not None else None

    @staticmethod
    def values(section: CourseSection) -> dict:
        """ Return what the unit decided of the section, for the activity log. The lessons do not
        depend on the language, e.g. [[1, '09:00', '12:00']] """
        return { 'number': section.number, 'professor_user_ids': section.professor_ids,
            'lessons': [[day, start.isoformat('minutes'), end.isoformat('minutes')]
                for day, start, end in section.lesson_times],
            'room': section.room, 'virtuality': section.virtuality,
            'reserved_degree_ids': [degree.id for degree in section.reserved_degrees] }

    @staticmethod
    def log(section: CourseSection, action: str, **data):
        """ Log a change of the section """
        log_event('offered_section', { 'action': action, 'section_id': section.id,
            'course_code': section.offered_course.code, **data })

def plan_courses(plan: StudyPlan) -> dict:
    """ Return the courses of the plan, in every emphasis, as {course id: OfferedCourse}, in the
    order of the curriculum, with the electives at the end. The slots (e.g. OPT-) are not courses
    """
    courses = {}
    for item in Curriculum(plan).plan_items:
        if item.course is None:
            continue
        offered = courses.setdefault(item.course_id, OfferedCourse(item.course))
        term = item.term or ELECTIVES
        if term not in offered.terms:
            offered.terms.append(term)
    return courses

def taught_courses(plan: StudyPlan) -> dict:
    """ Return the courses of the plan (plan_courses()) that its unit, or one inside it, teaches.
    The other units offer their own courses """
    return { course_id: offered for course_id, offered in plan_courses(plan).items()
        if plan.unit in offered.course.unit.path() }

def new_section(offer: PlanOffer, course_id: int) -> CourseSection:
    """ Return a new section of the course of the institution of the given id for the offer, with
    the institution, unit, and campus of the unit, and the dates of the offer. The unit decides the
    rest, but its settings, which its professors save for the first time once the offer is
    published. It has no repo until then """
    unit, (campus, campus_code) = offer.unit, offer.unit.own_campus()
    return CourseSection(offer_id=offer.id, offered_course_id=course_id, configured=False,
        course_name=db.session.get(InstitutionCourse, course_id).section_name(),
        # The study plans tell who enrolls by themselves in a regular section
        kind=offer.kind, self_enroll=offer.is_extracurricular,
        year=offer.year, term=offer.term, campus=campus, campus_code=campus_code,
        institution_id=unit.institution().id, modality='regular',
        # An institution that offers degrees by itself is not one of its units
        unit_ids=[unit.id] if unit.parent_id is not None else [],
        currency=app.config['SECTION_CURRENCIES'][0], **offer.section_dates())

def taken_in_term(offer: PlanOffer, courses: list) -> dict:
    """ Return the numbers that a new section of each course (InstitutionCourse) cannot have in the
    offer, as {course id: set}: the ones of every section of the course in its term and campus,
    also of the other kinds, which the offer does not show, and of the ones that professors offer
    out of the units, since they would have the same code """
    ids, names = [course.id for course in courses], collections.defaultdict(list)
    for course in courses:
        names[course.section_name()].append(course.id)
    taken = { course_id: set() for course_id in ids }
    for number, course_id, name in db.session.execute(db.select(CourseSection.number,
            CourseSection.offered_course_id, CourseSection.course_name).where(
            CourseSection.year == offer.year, CourseSection.term == offer.term,
            CourseSection.campus_code == offer.unit.own_campus()[1],
            db.or_(CourseSection.offered_course_id.in_(ids),
                CourseSection.course_name.in_(list(names))))):
        for same_id in { course_id, *names.get(name, ()) } & taken.keys():
            taken[same_id].add(number)
    return taken

def next_numbers(offer: PlanOffer, courses: list) -> dict:
    """ Return the number that the form of a new section of each course (InstitutionCourse)
    suggests, as {course id: number}, None without any: the first one that nobody has from 001 up,
    or, in the offers of complementary and free courses, from 999 down, so they do not meet the
    regular ones """
    numbers = range(MIN_NUMBER, MAX_NUMBER + 1)
    if offer.is_extracurricular:
        numbers = numbers[::-1]
    return { course_id: next((number for number in numbers if number not in taken), None)
        for course_id, taken in taken_in_term(offer, courses).items() }

def offer_sections(offer: PlanOffer, course_ids) -> list:
    """ Return the sections of the offer, and the ones of the courses of the given ids that other
    offers of its kind have in its term, by their numbers """
    shared = db.and_(CourseSection.offered_course_id.in_(course_ids),
        in_term_of(CourseSection, offer))
    return db.session.scalars(section_query()
        .where(CourseSection.offer_id.is_not(None),
            db.or_(CourseSection.offer_id == offer.id, shared))).all()

def section_query() -> db.Select:
    """ Return the query of the sections with what the offers show of them, by their numbers """
    return db.select(CourseSection).options(joinedload(CourseSection.offer),
        joinedload(CourseSection.offered_course), joinedload(CourseSection.course),
        selectinload(CourseSection.lessons), selectinload(CourseSection.reserved_degrees),
        selectinload(CourseSection.professor_links).joinedload(SectionProfessor.user)) \
        .order_by(CourseSection.number, CourseSection.campus_code, CourseSection.id)

def offered_courses(offer: PlanOffer) -> list:
    """ Return the courses of the offer with their sections and teams, as OfferedCourse. The ones
    that left the plan go last, only while they have sections """
    courses = taught_courses(offer.plan)
    for section in offer_sections(offer, list(courses)):
        courses.setdefault(section.offered_course_id, OfferedCourse(section.offered_course)) \
            .sections.append(section)
    return with_teams(courses, offer)

def other_courses(offer: PlanOffer, own_courses: list) -> list:
    """ Return the courses of the plan of the offer that are not its own ones (offered_courses()),
    because other units teach them, with their teams and the sections that those units published in
    the term of the offer and in the campus of its unit, where its students may take them, as
    OfferedCourse. The ones without such sections are left out """
    own_ids = { offered.course.id for offered in own_courses }
    courses = { course_id: offered for course_id, offered in plan_courses(offer.plan).items()
        if course_id not in own_ids }
    sections = db.session.scalars(section_query().join(CourseSection.offer)
        .where(CourseSection.offered_course_id.in_(courses), in_term_of(CourseSection, offer),
            PlanOffer.published_at.is_not(None),
            CourseSection.campus_code == offer.unit.own_campus()[1])).all() if courses else []
    for section in sections:
        courses[section.offered_course_id].sections.append(section)
    return with_teams({ course_id: offered for course_id, offered in courses.items()
        if offered.sections }, offer)

def with_teams(courses: dict, offer: PlanOffer) -> list:
    """ Return the courses, {course id: OfferedCourse}, with their teams in the term of the offer
    """
    for team in find_teams(list(courses), offer):
        courses[team.course_id].team = team
    return list(courses.values())

def own_teams(offer: PlanOffer) -> list:
    """ Return the teams of the courses of the offer that only it has in its term: no other offer
    of its kind has the course, nor a section of it. They follow the offer to another term, and are
    deleted with it """
    in_offer = db.exists().where(PlanCourse.course_id == TeachingTeam.course_id,
        PlanOffer.plan_id == PlanCourse.plan_id, PlanOffer.id != offer.id,
        PlanOffer.year == offer.year, PlanOffer.term == offer.term,
        StudyPlan.id == PlanOffer.plan_id, Degree.id == StudyPlan.degree_id,
        Degree.level == offer.kind if offer.is_extracurricular
            else Degree.level.not_in(EXTRACURRICULAR_LEVELS))
    in_section = db.exists().where(CourseSection.offered_course_id == TeachingTeam.course_id,
        CourseSection.offer_id != offer.id, in_term_of(CourseSection, offer))
    team_ids = [offered.team.id for offered in offered_courses(offer) if offered.team]
    return db.session.scalars(db.select(TeachingTeam)
        .where(TeachingTeam.id.in_(team_ids), ~in_offer, ~in_section)).all()

def move_teams(teams: list, offer: PlanOffer):
    """ Take the teams to the term of their offer, if it is another one now. The ones of the courses
    that already have a team there are deleted """
    moved = [team for team in teams if (team.year, team.term) != (offer.year, offer.term)]
    taken = { team.course_id for team in find_teams([team.course_id for team in moved], offer) }
    for team in moved:
        if team.course_id in taken:
            db.session.delete(team)
        else:
            team.year, team.term = offer.year, offer.term
