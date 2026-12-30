""" The courses that the academic units teach for the careers of other units (#252), which are in
the study plans of their service courses (degrees/unit_degree.py): whether a study plan may take a
course of another unit, and the careers that have the ones of a plan. The units agree on it out of
VygOJ: the one that teaches a course adds it to its service courses, and then the other ones to the
plans of their careers, as any other course. See "Service courses" in design/readme.adoc """
import collections
import dataclasses

from sqlalchemy.orm import contains_eager

from data_table import fold
from db import db
from degrees.degree import SERVICE_LEVEL, UNIT_LEVELS, Degree, StudyPlan
from degrees.plan_course import ELECTIVES, InstitutionCourse, PlanCourse, term_name
from units.academic_unit import AcademicUnit

def active_items(courses: list, condition) -> list:
    """ Return the courses of the plans (PlanCourse) that are one of the given ones
    (InstitutionCourse), by their terms, the electives at the end, in the plans that are, or will
    be, in force, of the degrees that meet the SQL condition """
    items = db.session.scalars(db.select(PlanCourse)
        .join(PlanCourse.plan).join(StudyPlan.degree)
        .options(contains_eager(PlanCourse.plan).contains_eager(StudyPlan.degree)
            .selectinload(Degree.plans))
        .where(PlanCourse.course_id.in_([course.id for course in courses]), condition)
        .order_by(PlanCourse.term, PlanCourse.id)).all() if courses else []
    return [item for item in items if item.plan in item.plan.degree.active_plans()]

def service_units(courses: list) -> dict:
    """ Return the units that have each of the given courses among their service courses, as
    {course id: {AcademicUnit}} """
    units = collections.defaultdict(set)
    for item in active_items(courses, Degree.level == SERVICE_LEVEL):
        units[item.course_id].add(item.plan.unit)
    return units

def may_have(unit: AcademicUnit, teacher: AcademicUnit, offering_units: set) -> bool:
    """ Return whether the study plans of the unit may take a course that the teacher, another unit,
    teaches: it is of the unit, or inside it, or else the course is a service one of the teacher, or
    of a unit that contains it, one of offering_units (service_units()) """
    path = teacher.path()
    return unit in path or not offering_units.isdisjoint(path)

@dataclasses.dataclass
class CareerCourse:
    """ A service course in the study plan of a career """
    course: InstitutionCourse
    plan: StudyPlan
    # The terms that have it, usually one, from 1, or ELECTIVES. The emphases of a plan may have it
    # in different terms
    terms: list = dataclasses.field(default_factory=list)

    def term_names(self) -> str:
        """ Return the names of its terms, e.g. Term IV """
        return ', '.join(term_name(term, self.plan) for term in self.terms)

def career_courses(courses: list) -> list:
    """ Return the careers of the institution, also the ones of the unit that teaches them, that
    have the given courses in a plan that is, or will be, in force, as CareerCourse, in the order of
    the courses, and then by the names of their units """
    found = {}
    for item in active_items(courses, Degree.level.not_in(UNIT_LEVELS)):
        row = found.setdefault((item.course_id, item.plan_id), CareerCourse(item.course, item.plan))
        term = item.term or ELECTIVES
        if term not in row.terms:
            row.terms.append(term)
    order = { course.id: number for number, course in enumerate(courses) }
    return sorted(found.values(), key=lambda row: (order[row.course.id], fold(row.plan.unit.name),
        row.plan.degree.code, row.plan.code))
