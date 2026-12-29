""" The degree of the free courses (cursos libres, #253) of an academic unit, the ones that people
who are in no degree take. It is a degree as the others, so its courses have study plans, offers,
and teams, but every unit has one without adding it: it is stored with its first study plan, and
deleted with the last one, and until then only who manages the unit sees it. See "Free courses" in
design/readme.adoc """
import itertools

from courses.section_calendar import today
from db import db
from degrees.degree import FREE_LEVEL, MAX_CODE_LENGTH, Degree, free_title
from units.academic_unit import AcademicUnit

# What the code of the degree has after the one of its unit, e.g. 420799 for the unit 4207
FREE_SUFFIX = '99'
# Digits that the code of a plan has after the one of the degree, e.g. 42079901
PLAN_DIGITS = 2

def free_degree(unit: AcademicUnit) -> Degree:
    """ Return the degree of the free courses of the unit, or a new one, not stored, if it has no
    study plans yet """
    degree = db.session.scalar(db.select(Degree).filter_by(unit_id=unit.id, level=FREE_LEVEL))
    return degree or Degree(unit_id=unit.id, institution_id=unit.institution().id,
        unit=unit, code=free_code(unit), level=FREE_LEVEL, title=free_title(unit))

def free_code(unit: AcademicUnit) -> str:
    """ Return the code of the degree of the free courses of the unit: the code of the unit, or else
    its acronym, or else its id, and FREE_SUFFIX. The codes of its plans have room for their
    digits """
    code = unit.code or unit.acronym or f'U{unit.id}'
    return code[:MAX_CODE_LENGTH - len(FREE_SUFFIX) - PLAN_DIGITS] + FREE_SUFFIX

def next_plan(degree: Degree) -> dict:
    """ Return what the form of a new plan of the degree of free courses suggests: the first code
    that no plan of it has, and this year, so the plan is in force and its courses may be offered at
    once """
    taken = { plan.code.lower() for plan in degree.plans }
    codes = (f'{degree.code}{number:0{PLAN_DIGITS}d}' for number in itertools.count(1))
    return { 'code': next(code for code in codes if code.lower() not in taken)[:MAX_CODE_LENGTH],
        'start_year': today().year }
