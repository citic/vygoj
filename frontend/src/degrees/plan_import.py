""" The import of the curriculum of a study plan from a file, a table with a row per course: its
courses as the plan would have them, with the units that teach them and the emphases that they
name, checked with the rules of the form of a course (degrees/plan_course_form.py). A file with any
error imports nothing, and the courses that the institution already has keep their names and units.
See "Import of a curriculum" in design/readme.adoc """
import collections
import dataclasses
import itertools
import re

from flask_babel import gettext
from werkzeug.datastructures import MultiDict

from activity_log import log_event
from data_table import fold
from db import db
from degrees.degree import StudyPlan
from degrees.plan_course import (ELECTIVES, MAX_PLAN_COURSES, MAX_TERMS, InstitutionCourse,
    PlanCourse, is_slot, roman_number, term_name)
from degrees.plan_course_form import PlanCourseForm, repeated_error
from degrees.plan_emphasis import MAX_EMPHASES, MAX_EMPHASIS_NAME_LENGTH, PlanEmphasis
from forms import clean_line
from table_file import TableFileError, TableRow, read_rows
from units.academic_unit import AcademicUnit, prefix_units, unit_tree
from units.unit_access import UnitAccess

# Columns of the file. The names of an existing course may be empty
REQUIRED_COLUMNS = ('code', 'name', 'credits', 'term')
OPTIONAL_COLUMNS = ('unit', 'requisites', 'corequisites', 'emphases')
# The terms by the texts of the file, e.g. 4 or iv, as the official documents write them. An
# elective has none
TERM_NUMBERS = { '': ELECTIVES, **{ text: number for number in range(1, MAX_TERMS + 1)
    for text in (str(number), roman_number(number).lower()) } }

class CourseError(ValueError):
    """ A course of the file that cannot be imported. Its message is for the user """

@dataclasses.dataclass
class ImportedCourse:
    """ A course of the file as the plan would have it """
    # Stored only when the user confirms the import
    item: PlanCourse
    # Whether the institution does not have it yet, or it is a slot, which is only of the plan
    is_new: bool
    # Whether the file has another name or unit than the ones that the institution has for it
    differs: bool

    def term_name(self, plan: StudyPlan) -> str:
        """ Return the name of its term in the plan, or the one of the electives """
        return term_name(self.item.term or ELECTIVES, plan)

class PlanImport: # pylint: disable=too-many-instance-attributes
    """ The courses that the rows of a file (read_courses()) add to a study plan without courses """

    def __init__(self, plan: StudyPlan, access: UnitAccess, rows: list):
        self.plan, self.access = plan, access
        institution = plan.unit.institution()
        # The units of the institution by their names and acronyms, and by their prefixes
        self.units = collections.defaultdict(list)
        for unit, _ in unit_tree(institution):
            names = (unit.name, unit.acronym or '', unit.full_name())
            for name in set(map(fold, names)):
                self.units[name].append(unit)
        self.prefixes = prefix_units(institution)
        # The courses of the file that the institution has, or that a row before adds, and the codes
        # of all of them as the plan will write them, by their codes in lower case
        codes = { row.values['code'].lower(): row.values['code'] for row in reversed(rows) }
        self.courses = { course.code.lower(): course for course in db.session.scalars(
            db.select(InstitutionCourse).where(InstitutionCourse.institution_id == institution.id,
                db.func.lower(InstitutionCourse.code).in_(codes))) }
        self.codes = codes | { key: course.code for key, course in self.courses.items() }
        # The emphases of the plan, and the new ones, by their names in lower case
        self.emphases = { emphasis.name.lower(): emphasis for emphasis in plan.emphases }
        # How many courses each term has
        self.places = collections.Counter()
        # The courses, as ImportedCourse, and the errors, as the rows of table_report of macros.html
        self.courses_read, self.errors = [], []
        for row in rows:
            try:
                self.courses_read.append(self.read(row))
            except CourseError as error:
                self.errors.append((row.line, row.values['code'], 'rejected', str(error)))

    @property
    def rows(self) -> list:
        """ Return the courses by their terms, the electives at the end """
        return sorted(self.courses_read, key=lambda course: course.item.term or MAX_TERMS + 1)

    @property
    def new_emphases(self) -> list:
        """ Return the emphases that the plan does not have, in the order of the file """
        return [emphasis for emphasis in self.emphases.values() if emphasis.id is None]

    # Rows -----------------------------------------------------------------------------------------

    def read(self, row: TableRow) -> ImportedCourse:
        """ Return the course of the row, or raise CourseError """
        if row.error:
            raise CourseError(row.error)
        values = collections.defaultdict(str, row.values)
        code, course = values['code'], self.courses.get(values['code'].lower())
        is_new = course is None or course.id is None
        unit = self.find_unit(values['unit'])
        differs = course is not None and (values['name'] not in ('', course.name)
            or unit not in (None, course.unit))
        if differs and is_new:
            raise CourseError(gettext('a line before it has this course with another name or'
                ' unit'))
        item = PlanCourse(plan_id=self.plan.id, emphases=self.find_emphases(values['emphases']))
        form = self.check(values, item, course, unit)
        if course is None and not is_slot(code):
            course = self.courses[code.lower()] = InstitutionCourse(code=code,
                institution_id=self.plan.degree.institution_id, name=form.name.data,
                unit=AcademicUnit.find(form.unit_id.data))
        item.course = course
        if course is None:
            item.slot_code, item.slot_name = code, form.name.data
            item.slot_unit = AcademicUnit.find(form.unit_id.data)
        item.credits, item.term = form.credits.data, form.term.data or None
        item.requisites, item.corequisites = form.requisites.data, form.corequisites.data
        item.position = self.places[item.term]
        self.places[item.term] += 1
        return ImportedCourse(item, is_new, differs)

    def check(self, values: dict, item: PlanCourse, course: InstitutionCourse | None,
            unit: AcademicUnit | None) -> PlanCourseForm:
        """ Return the form of the course with the values of its row, valid, or raise CourseError
        with its first error. An existing course goes without name, so its own one stays """
        term = TERM_NUMBERS.get(values['term'].lower())
        if term is None:
            raise CourseError(gettext('its term is not a number from 1 to %(count)d, nor empty, as'
                ' the one of an elective', count=MAX_TERMS))
        if course is None:
            name, unit = values['name'], unit or self.infer_unit(values['code'])
        else:
            name, unit = '' if course.id else course.name, course.unit
        form = PlanCourseForm(self.plan, MAX_TERMS, meta={ 'csrf': False }, formdata=MultiDict({
            'code': values['code'], 'name': name, 'credits': values['credits'], 'term': str(term),
            'unit_id': str(unit.id), 'requisites': values['requisites'],
            'corequisites': values['corequisites'] }))
        if form.validate():
            form.check(self.plan, item, self.access, self.codes)
        if form.errors:
            field, errors = next(iter(form.errors.items()))
            raise CourseError(f'{form[field].label.text}: {errors[0]}')
        # The form only knows the courses of the database, and the plan has none there
        error = course and repeated_error([other.item for other in self.courses_read
            if other.item.course is course], item.emphases)
        if error:
            raise CourseError(error)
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
        if names and self.plan.is_free:
            raise CourseError(gettext('a plan of open courses has no emphases'))
        if any(len(name) > MAX_EMPHASIS_NAME_LENGTH for name in names):
            raise CourseError(gettext('the name of an emphasis has more than %(count)d characters',
                count=MAX_EMPHASIS_NAME_LENGTH))
        if len(self.emphases.keys() | { name.lower() for name in names }) > MAX_EMPHASES:
            raise CourseError(gettext('A study plan has at most %(count)d emphases.',
                count=MAX_EMPHASES))
        return list(dict.fromkeys(self.emphases.setdefault(name.lower(), PlanEmphasis(name=name))
            for name in names))

    # Changes --------------------------------------------------------------------------------------

    def store(self):
        """ Add the courses and the new emphases to the plan, and log it. The file must have no
        errors, and the units must be locked since it was read (find_for_change()) """
        event = { 'action': 'import', 'plan_id': self.plan.id, 'courses': len(self.courses_read),
            'emphases': len(self.new_emphases) }
        self.plan.emphases.extend(self.new_emphases)
        db.session.add_all(course.item for course in self.courses_read)
        db.session.commit()
        log_event('study_plan', event)

def read_courses(text: str) -> list:
    """ Return the rows (TableRow) of the text of a file, a course each. Raise TableFileError if it
    has none, too many, or other columns """
    rows = list(itertools.islice(read_rows(text, REQUIRED_COLUMNS, OPTIONAL_COLUMNS),
        MAX_PLAN_COURSES + 1))
    if not rows:
        raise TableFileError(gettext('The file has no courses.'))
    if len(rows) > MAX_PLAN_COURSES:
        raise TableFileError(gettext('A study plan has at most %(count)d courses.',
            count=MAX_PLAN_COURSES))
    return rows
