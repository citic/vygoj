""" What the files that fill a study plan have in common, the table of its courses
(degrees/plan_import.py) and the curriculum with their outlines (outlines/curriculum_load.py): the
units, courses, and emphases that their texts name """
import collections
import re

from flask_babel import gettext
from werkzeug.datastructures import MultiDict

from data_table import fold
from db import db
from degrees.degree import StudyPlan
from degrees.plan_course import (ELECTIVES, MAX_TERMS, InstitutionCourse, PlanCourse,
    roman_number)
from degrees.plan_course_form import PlanCourseForm
from degrees.plan_emphasis import MAX_EMPHASES, MAX_EMPHASIS_NAME_LENGTH, PlanEmphasis
from forms import clean_line
from units.academic_unit import AcademicUnit, prefix_units, unit_tree
from units.unit_access import UnitAccess

# The terms by the texts of the files, e.g. 4 or iv, as the official documents write them. An
# elective has none
TERM_NUMBERS = { '': ELECTIVES, **{ text: number for number in range(1, MAX_TERMS + 1)
    for text in (str(number), roman_number(number).lower()) } }

class CourseError(ValueError):
    """ A course of a file that cannot be stored. Its message is for the user """

class PlanReader:
    """ Finds what the courses of a file name, in a study plan and its institution """

    def __init__(self, plan: StudyPlan, access: UnitAccess, codes: list):
        """ codes are the ones of the courses of the file, in its order """
        self.plan, self.access = plan, access
        institution = plan.unit.institution()
        # The units of the institution by their names and acronyms, and by their prefixes
        self.units = collections.defaultdict(list)
        for unit, _ in unit_tree(institution):
            names = (unit.name, unit.acronym or '', unit.full_name())
            for name in set(map(fold, names)):
                self.units[name].append(unit)
        self.prefixes = prefix_units(institution)
        # The courses of the file that the institution has, or that the file adds, and the codes of
        # all of them as the plan will write them, by their codes in lower case
        codes = { code.lower(): code for code in reversed(codes) }
        self.courses = { course.code.lower(): course for course in db.session.scalars(
            db.select(InstitutionCourse).where(InstitutionCourse.institution_id == institution.id,
                db.func.lower(InstitutionCourse.code).in_(codes))) }
        self.codes = codes | { key: course.code for key, course in self.courses.items() }
        # The emphases of the plan, and the new ones, by their names in lower case
        self.emphases = { emphasis.name.lower(): emphasis for emphasis in plan.emphases }

    @property
    def new_emphases(self) -> list:
        """ Return the emphases that the plan does not have, in the order of the file """
        return [emphasis for emphasis in self.emphases.values() if emphasis.id is None]

    def read_term(self, text: str) -> int:
        """ Return the number of the term of the text, or ELECTIVES, or raise CourseError """
        term = TERM_NUMBERS.get(text.lower())
        if term is None:
            raise CourseError(gettext('its term is not a number from 1 to %(count)d, nor empty, as'
                ' the one of an elective', count=MAX_TERMS))
        return term

    def check_form(self, item: PlanCourse, values: dict, emphases: list = ()) -> PlanCourseForm:
        """ Return the form of the course of the plan, new or not, with the values of a file as
        texts, and the emphases of the plan that have it, valid, or raise CourseError with its
        first error """
        form = PlanCourseForm(self.plan, MAX_TERMS, meta={ 'csrf': False },
            formdata=MultiDict([*values.items(), *(('emphases', str(emphasis.id))
                for emphasis in emphases if emphasis.id)]))
        if form.validate():
            form.check(self.plan, item, self.access, self.codes)
        if form.errors:
            field, errors = next(iter(form.errors.items()))
            raise CourseError(f'{form[field].label.text}: {errors[0]}')
        return form

    def find_unit(self, name: str) -> AcademicUnit | None:
        """ Return the unit of the institution with the name or acronym, None without a name, or
        raise CourseError if there is none, or several ones """
        if not name:
            return None
        found = self.units.get(fold(name), ())
        if len(found) > 1:
            raise CourseError(gettext('several units have the name or acronym %(unit)s: write one'
                ' that only its unit has', unit=name))
        if not found:
            raise CourseError(gettext('no unit has the name or acronym %(unit)s', unit=name))
        return found[0]

    def infer_unit(self, code: str) -> AcademicUnit:
        """ Return the unit that teaches the courses whose codes start with the letters of the given
        one, or else the unit of the plan, as the form does (static/js/admin/teaching-unit.js) """
        letters = re.match(r'[^\W\d_]*', code)[0].upper()
        return self.prefixes.get(letters, self.plan.unit)

    def find_emphases(self, text: str) -> list:
        """ Return the emphases that the text names, between commas or semicolons, the ones of the
        plan, or else new ones, or raise CourseError """
        names = [name for name in map(clean_line, re.split('[,;]', text)) if name]
        if names and not self.plan.is_career:
            raise CourseError(gettext('this plan has no emphases'))
        if any(len(name) > MAX_EMPHASIS_NAME_LENGTH for name in names):
            raise CourseError(gettext('the name of an emphasis has more than %(count)d characters',
                count=MAX_EMPHASIS_NAME_LENGTH))
        if len(self.emphases.keys() | { name.lower() for name in names }) > MAX_EMPHASES:
            raise CourseError(gettext('A study plan has at most %(count)d emphases.',
                count=MAX_EMPHASES))
        return list(dict.fromkeys(self.emphases.setdefault(name.lower(), PlanEmphasis(name=name))
            for name in names))
