""" What the week schedule of an offer needs (static/js/admin/week-schedule.js): the courses of the
study plan with the ones whose lessons should not be at the same time, and their sections. The
client chooses which ones it shows, and finds the clashes. See "Week schedule" in
design/readme.adoc """
import dataclasses
import itertools

from sqlalchemy.orm import selectinload

from courses.course_section import CourseSection
from courses.offered_section import VIRTUALITIES, SectionProfessor, in_term_of
from db import db
from degrees.curriculum import Curriculum
from degrees.plan_course import InstitutionCourse, PlanCourse
from degrees.requisites import all_codes, parse_requisites
from offers.plan_offer import PlanOffer

@dataclasses.dataclass
class ScheduledCourse:
    """ A course of the plan, with the ids of the courses that its students take with it """
    course: InstitutionCourse
    # The ones that an emphasis has in the same term: who has passed every course takes them at once
    neighbors: set = dataclasses.field(default_factory=set)
    # The ones that it asks for as corequisites, and the ones that ask for it
    corequisites: set = dataclasses.field(default_factory=set)

def share_students(item: PlanCourse, other: PlanCourse) -> bool:
    """ Return whether an emphasis has both courses. One without emphases is in all of them """
    return not item.emphases or not other.emphases or bool({*item.emphases} & {*other.emphases})

def scheduled_courses(curriculum: Curriculum) -> dict:
    """ Return the courses of the plan, in every emphasis, as {course id: ScheduledCourse}. The
    slots (e.g. OPT-) are not courses, and the electives, which have no term, have no neighbors, nor
    do the service and free courses, whose levels nobody takes at once """
    items = [item for item in curriculum.plan_items if item.course is not None]
    courses = { item.course_id: ScheduledCourse(item.course) for item in items }
    ids = { item.code.lower(): item.course_id for item in items }
    for item, other in itertools.combinations(items, 2):
        if curriculum.plan.is_career and item.term is not None and item.term == other.term \
                and share_students(item, other):
            link(courses, 'neighbors', item.course_id, other.course_id)
    for item in items:
        for code in all_codes(parse_requisites(item.corequisites)):
            if code.lower() in ids:
                link(courses, 'corequisites', item.course_id, ids[code.lower()])
    return courses

def link(courses: dict, kind: str, course_id: int, other_id: int):
    """ Add each one of the two courses to the ones of the given kind of the other """
    if course_id != other_id:
        getattr(courses[course_id], kind).add(other_id)
        getattr(courses[other_id], kind).add(course_id)

def other_sections(offer: PlanOffer, course_ids: list) -> list:
    """ Return the sections of the courses of the given ids, which other units teach, in the
    published offers of the term of the offer and in the campus of its unit, by their numbers """
    return db.session.scalars(db.select(CourseSection).join(CourseSection.offer)
        .options(selectinload(CourseSection.lessons), selectinload(CourseSection.professor_links)
            .joinedload(SectionProfessor.user))
        .where(CourseSection.offered_course_id.in_(course_ids),
            in_term_of(CourseSection, offer), PlanOffer.published_at.is_not(None),
            CourseSection.campus_code == offer.unit.own_campus()[1])
        .order_by(CourseSection.number, CourseSection.id)).all() if course_ids else []

def section_view(section: CourseSection, professors: list) -> dict:
    """ Return the section for the client, with its professors (SectionProfessor) that the user sees
    and its lessons as [day, start, end], in minutes since midnight """
    names = ', '.join(link.user.fullname or link.user.username for link in professors)
    details = (names, section.room, str(VIRTUALITIES.get(section.virtuality, '')))
    return { 'id': section.id, 'number': section.padded_number(),
        'details': ' · '.join(filter(None, details)),
        'lessons': [[day, *(time.hour * 60 + time.minute for time in times)]
            for day, *times in section.lesson_times] }

def week_schedule(offer: PlanOffer, curriculum: Curriculum, offered: list,
        professors: dict) -> list:
    """ Return the courses of the plan of the offer, and the ones that left it, with their sections:
    the ones that the user sees in the offer (OfferedCourse), with the professors that they see, as
    { section id: [SectionProfessor] }, and the ones that other units published """
    courses = scheduled_courses(curriculum)
    sections = { item.course.id: [section_view(section, professors[section.id])
        for section in item.sections] for item in offered }
    for item in offered:
        courses.setdefault(item.course.id, ScheduledCourse(item.course))
    for section in other_sections(offer, [course_id for course_id in courses
            if course_id not in sections]):
        sections.setdefault(section.offered_course_id, []).append(section_view(section,
            [link for link in section.professor_links if link.user.has_public_name()]))
    return [{ 'id': course_id, 'code': item.course.code, 'name': item.course.name,
        'neighbors': sorted(item.neighbors), 'corequisites': sorted(item.corequisites),
        'sections': sections.get(course_id, []) } for course_id, item in courses.items()]
