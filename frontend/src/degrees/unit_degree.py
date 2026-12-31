""" The degrees that every academic unit has without adding them, for the courses that it teaches
out of its careers: the service courses (cursos de servicio, #252), which the careers of other units
have in their study plans, the complementary courses (cursos complementarios, #260), which are of no
career, and any student of the institution may take, and the free courses (cursos libres, #253),
which are the same, but also for people who are in no degree. They are degrees as the others, so
their courses have study plans, offers, and teams, but each one is stored with its first study plan,
and deleted with the last one, and until then only who manages the unit sees it. See
"Service courses", "Free courses", and "Complementary courses" in design/readme.adoc """
import itertools

from courses.section_calendar import today
from db import db
from degrees.degree import (COMPLEMENTARY_LEVEL, FREE_LEVEL, MAX_CODE_LENGTH, SERVICE_LEVEL, Degree,
    degree_order, degrees_of, unit_degree_title)
from units.academic_unit import AcademicUnit

# What the code of each degree has after the one of its unit, e.g. 420798 for the unit 4207
UNIT_SUFFIXES = { SERVICE_LEVEL: '98', COMPLEMENTARY_LEVEL: '97', FREE_LEVEL: '99' }
# Digits that the code of a plan has after the one of the degree, e.g. 42079801
PLAN_DIGITS = 2

def unit_degree(unit: AcademicUnit, level: str) -> Degree:
    """ Return the degree of the unit of the given level, a key of UNIT_SUFFIXES, or a new one, not
    stored, if it has no study plans yet """
    degree = db.session.scalar(db.select(Degree).filter_by(unit_id=unit.id, level=level))
    return degree or Degree(unit_id=unit.id, institution_id=unit.institution().id,
        unit=unit, code=unit_degree_code(unit, level), level=level,
        title=unit_degree_title(unit, level))

def with_unit_degrees(unit: AcademicUnit) -> list:
    """ Return the degrees of the unit in order, also the ones that it has without study plans """
    degrees = degrees_of(unit)
    levels = { degree.level for degree in degrees }
    return sorted([*degrees, *(unit_degree(unit, level) for level in UNIT_SUFFIXES
        if level not in levels)], key=degree_order)

def unit_degree_code(unit: AcademicUnit, level: str) -> str:
    """ Return the code of the degree of the unit of the given level: the code of the unit, or else
    its acronym, or else its id, and the suffix of the level. The codes of its plans have room for
    their digits """
    code, suffix = unit.code or unit.acronym or f'U{unit.id}', UNIT_SUFFIXES[level]
    return code[:MAX_CODE_LENGTH - len(suffix) - PLAN_DIGITS] + suffix

def next_plan(degree: Degree) -> dict:
    """ Return what the form of a new plan of one of these degrees suggests: the first code that no
    plan of it has, and this year, so the plan is in force and its courses may be offered at
    once """
    taken = { plan.code.lower() for plan in degree.plans }
    codes = (f'{degree.code}{number:0{PLAN_DIGITS}d}' for number in itertools.count(1))
    return { 'code': next(code for code in codes if code.lower() not in taken)[:MAX_CODE_LENGTH],
        'start_year': today().year }
