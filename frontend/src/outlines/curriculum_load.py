""" The load of a curriculum file (outlines/curriculum_file.py) in its study plan: what the file
changes in the courses of the plan, which ones it adds, and the outlines that it brings, which the
user reviews before they confirm it. A file with any error changes nothing. The courses of the plan
that the file does not have stay, and so do the fields that it does not tell, so a file may have
only some courses. The outlines are stored without publishing them (outlines/course_outline.py).

Who manages the plan changes the names, units, and outlines of the courses that their units teach,
as in the form of a course (degrees/plan_course_form.py), and only the places in the plan of the
other ones. See "Load of a curriculum" in design/readme.adoc """
import collections
import dataclasses
import datetime

from flask_babel import get_locale, gettext
from sqlalchemy.exc import IntegrityError

from activity_log import log_event
from db import db
from degrees.degree import StudyPlan
from degrees.plan_course import (ELECTIVES, MAX_PLAN_COURSES, MAX_TERMS, InstitutionCourse,
    PlanCourse, is_slot, term_name)
from degrees.plan_course_form import repeated_error
from degrees.plan_reader import CourseError, PlanReader
from degrees.requisites import shown_requisites
from outlines.course_outline import CourseOutline
from outlines.curriculum_file import CourseEntry, CurriculumError, CurriculumFile
from outlines.outline_content import OUTLINE_FIELDS, outline_warnings, read_content
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

@dataclasses.dataclass
class LoadedCourse: # pylint: disable=too-many-instance-attributes
    """ A course of the file, as the plan would have it """
    # The course of the plan that it changes, or a new one, which is stored with the load
    item: PlanCourse
    # The course of the institution, which may be new too, or None for a slot
    course: InstitutionCourse | None
    # What the plan would have: code, name, unit, credits, term, requisites, corequisites, emphases
    values: dict
    # What changes, as [(name of the field, old text, new text)], empty for a new course
    changes: list
    # Its outline (outlines/outline_content.py), {} without one, and the names of its fields that
    # change, if the course has another outline
    content: dict
    outline_changes: list
    # new, changed, or same, or empty without an outline
    outline_state: str
    # Texts for the user
    warnings: list

    @property
    def is_new(self) -> bool:
        """ Whether the plan does not have it """
        return self.item.id is None

    @property
    def state(self) -> str:
        """ What the load does with the course of the plan: new, changed, or same """
        return 'new' if self.is_new else 'changed' if self.changes else 'same'

    @property
    def emphases(self) -> list:
        """ The emphases that would have it, as PlanCourse, for repeated_error() """
        return self.values['emphases']

    @property
    def stores_outline(self) -> bool:
        """ Whether the load stores its outline """
        return self.outline_state in ('new', 'changed')

class CurriculumLoad(PlanReader):
    """ What a curriculum file changes in its study plan """

    def __init__(self, plan: StudyPlan, access: UnitAccess, curriculum: CurriculumFile):
        """ Compare the file with the plan. Raise CurriculumError if it is the one of another
        plan """
        if curriculum.plan_code.lower() != plan.code.lower():
            raise CurriculumError(gettext('The file is the curriculum of the plan %(other)s, not of'
                ' %(plan)s.', other=curriculum.plan_code, plan=plan.code))
        super().__init__(plan, access, [entry.code for entry in curriculum.courses if entry.code])
        self.locales = curriculum.locales
        # The courses of the plan that no course of the file matches yet, by their codes in lower
        # case, in the order of the plan. At the end, the ones that the file does not have
        self.unmatched = collections.defaultdict(list)
        for item in sorted(plan.courses, key=lambda item: (item.term or MAX_TERMS + 1,
                item.position, item.id)):
            self.unmatched[item.code.lower()].append(item)
            self.codes[item.code.lower()] = item.code
        self.outlines = CourseOutline.of_courses([course.id for course in self.courses.values()])
        # The courses of the file, LoadedCourse[], and the errors, as [(place, code, text)]
        self.rows, self.errors = [], []
        for entry in curriculum.courses:
            self.add(entry)
        added = sum(row.is_new for row in self.rows)
        if len(plan.courses) + added > MAX_PLAN_COURSES:
            raise CurriculumError(gettext('A study plan has at most %(count)d courses.',
                count=MAX_PLAN_COURSES))

    @property
    def missing(self) -> list:
        """ Return the courses of the plan that the file does not have, which stay """
        return [item for items in self.unmatched.values() for item in items]

    @property
    def has_changes(self) -> bool:
        """ Return whether the load changes something """
        return any(row.state != 'same' or row.stores_outline for row in self.rows)

    def add(self, entry: CourseEntry):
        """ Read the course of the file, and keep it or its errors """
        values = entry.values()
        content, errors = read_content(entry.data, self.locales)
        errors = entry.errors + errors
        if not entry.code and not entry.errors:
            errors.append(gettext('it has no code'))
        if not errors:
            try:
                self.rows.append(self.read(entry.code.lower(), values, content))
            except CourseError as error:
                errors = [str(error)]
        self.errors += [(entry.place, entry.code, error) for error in errors]

    # Courses --------------------------------------------------------------------------------------

    def read(self, key: str, values: dict, content: dict) -> LoadedCourse:
        """ Return the course of the code of the key, in lower case, with the given texts of its
        fields and its outline, or raise CourseError """
        code, course, warnings = self.codes[key], self.courses.get(key), []
        item = self.match(key, values) or PlanCourse(plan_id=self.plan.id)
        name, unit = self.read_teaching(values, item, course, warnings)
        if 'emphases' in values or item.id is None:
            emphases = self.find_emphases(values.get('emphases', ''))
        else:
            emphases = list(item.emphases)
        form = self.check_form(item, { 'code': code, 'name': name, 'unit_id': str(unit.id),
            **self.place_texts(values, item) }, emphases)
        if course and (error := repeated_error([row for row in self.rows
                if row.course is course], emphases)):
            raise CourseError(error)
        if course is None and not is_slot(code):
            course = self.courses[key] = InstitutionCourse(code=code, name=name, unit=unit,
                institution_id=self.plan.degree.institution_id)
        new = { 'code': code, 'name': name or course.name, 'unit': unit,
            'credits': form.credits.data, 'term': form.term.data or None,
            'requisites': form.requisites.data, 'corequisites': form.corequisites.data,
            'emphases': emphases }
        return LoadedCourse(item, course, new, self.find_changes(item, new),
            *self.read_outline(course, unit, content, warnings), warnings)

    def place_texts(self, values: dict, item: PlanCourse) -> dict:
        """ Return the texts of the form of the place of the course in the plan: the ones of the
        file, or else the ones that the plan has """
        term = self.read_term(values['term']) if 'term' in values else item.term or ELECTIVES
        return { 'term': str(term),
            'credits': values.get('credits', '' if item.id is None else str(item.credits)),
            'requisites': values.get('requisites', item.requisites or ''),
            'corequisites': values.get('corequisites', item.corequisites or '') }

    def match(self, key: str, values: dict) -> PlanCourse | None:
        """ Take the course of the plan that the one of the file changes, among the ones with its
        code that are not taken: the one in the same emphases and term, or else the nearest one to
        that, or None if the plan has none """
        items = self.unmatched[key]
        if not items:
            return None
        names = { emphasis.name.lower() for emphasis in self.find_emphases(
            values.get('emphases', '')) }
        term = self.read_term(values.get('term', '')) or None
        # The first one of the best ones
        item = max(items, key=lambda item: ({ emphasis.name.lower() for emphasis in item.emphases }
            == names, item.term == term))
        items.remove(item)
        return item

    def read_teaching(self, values: dict, item: PlanCourse, course: InstitutionCourse | None,
            warnings: list) -> tuple:
        """ Return the name of the course for its form, and the unit that teaches it. A course of a
        unit that the user does not manage goes without name, so it keeps both, with a warning if
        the file has others """
        name, unit = values.get('name', ''), self.find_unit(values.get('unit', ''))
        if course is None:
            # A slot of the plan, or a new course
            return name or item.slot_name or '', unit or item.slot_unit or self.infer_unit(
                values['code'])
        # A course is several times in the plan if only some emphases have it
        row = next((row for row in self.rows if row.course is course), None)
        if row:
            old_name, old_unit = row.values['name'], row.values['unit']
            if name not in ('', old_name) or unit not in (None, old_unit):
                raise CourseError(gettext('the file has this course before with another name or'
                    ' unit'))
            return old_name, old_unit
        if course.may_change(self.access):
            return name or course.name, unit or course.unit
        if name not in ('', course.name) or unit not in (None, course.unit):
            warnings.append(gettext('It keeps its name, %(name)s, and its unit, %(unit)s, which is'
                ' the only one that changes them.', name=course.name,
                unit=course.unit.full_name()))
        return '', course.unit

    def find_changes(self, item: PlanCourse, new: dict) -> list:
        """ Return what the new values change in the course of the plan, LoadedCourse.changes """
        if item.id is None:
            return []
        old = { 'name': item.name, 'unit': item.teaching_unit, 'credits': item.credits,
            'term': item.term, 'requisites': item.requisites, 'corequisites': item.corequisites,
            'emphases': item.emphases }
        # Each field with its name and the text of its values
        fields = { 'name': (gettext('Name'), str),
            'unit': (gettext('Academic unit'), AcademicUnit.full_name),
            'credits': (gettext('Credits'), str),
            'term': (gettext('Term') if self.plan.is_career else gettext('Level'),
                lambda term: term_name(term or ELECTIVES, self.plan)),
            'requisites': (gettext('Requisites'), shown_requisites),
            'corequisites': (gettext('Corequisites'), shown_requisites),
            'emphases': (gettext('Emphases'), lambda emphases: ', '.join(sorted(emphasis.name
                for emphasis in emphases)) or gettext('Common courses')) }
        texts = [(name, write(old[field]), write(new[field]))
            for field, (name, write) in fields.items()]
        return [(name, before, after) for name, before, after in texts if before != after]

    # Outlines -------------------------------------------------------------------------------------

    def read_outline(self, course: InstitutionCourse | None, unit: AcademicUnit, content: dict,
            warnings: list) -> tuple:
        """ Return the outline of the course that the load stores, or {}, the names of the fields
        that it changes, and its state (LoadedCourse.outline_state), with its warnings. Raise
        CourseError if the course cannot have it """
        if not content:
            return {}, [], ''
        if course is None:
            raise CourseError(gettext('only the courses have an outline, not the groups of courses'
                ' that the student chooses, whose codes end with a hyphen'))
        if any(row.content and row.course is course for row in self.rows):
            raise CourseError(gettext('the file has its outline twice: write it only once'))
        # The unit of the file, if the user may give it the course
        if not self.access.may_add(unit):
            warnings.append(gettext('Its outline was left out: only %(unit)s, which teaches the'
                ' course, loads it.', unit=unit.full_name()))
            return {}, [], ''
        warnings += outline_warnings(content, str(get_locale()))
        versions = self.outlines.get(course.id, [])
        if not versions:
            return content, [], 'new'
        # The one that is not published, or else the last one
        old = versions[0]
        if old.has_content(content):
            return content, [], 'same'
        return content, [str(name) for field, name in OUTLINE_FIELDS.items()
            if old.content.get(field) != content.get(field)], 'changed'

    # Changes --------------------------------------------------------------------------------------

    def store(self, source: dict):
        """ Store the changes of the courses and their outlines, and log them with the source of
        the file. The file must have no errors, and the units must be locked since it was read
        (find_for_change()). Raise CurriculumError if the database refuses them """
        event = { 'action': 'load', 'plan_id': self.plan.id, **source,
            'added': [row.values['code'] for row in self.rows if row.is_new],
            'changed': [row.values['code'] for row in self.rows if row.changes],
            'outlines': [row.values['code'] for row in self.rows if row.stores_outline] }
        try:
            self.store_rows()
            db.session.commit()
        except IntegrityError as error:
            # Codes or names that the database reads as equal, but not Python
            db.session.rollback()
            raise CurriculumError(gettext('Two courses or emphases of the file have the same name,'
                ' so nothing was loaded.')) from error
        log_event('study_plan', event)

    def store_rows(self):
        """ Give the plan the new emphases, and its courses and their outlines the values of the
        file """
        self.plan.emphases.extend(self.new_emphases)
        positions = collections.Counter()
        for item in self.plan.courses:
            positions[item.term] = max(positions[item.term], item.position + 1)
        for row in self.rows:
            self.store_course(row, positions)
            if row.stores_outline:
                self.store_outline(row)

    def store_course(self, row: LoadedCourse, positions: collections.Counter):
        """ Give the course of the plan its new values, at the end of its term if it was not in it
        (positions has the next one of each term) """
        item, values = row.item, row.values
        if row.is_new or item.term != values['term']:
            item.position = positions[values['term']]
            positions[values['term']] += 1
        for field in ('credits', 'term', 'requisites', 'corequisites'):
            setattr(item, field, values[field])
        item.emphases = values['emphases']
        if row.course:
            row.course.name, row.course.unit = values['name'], values['unit']
            item.course = row.course
        else:
            item.slot_code, item.slot_name = values['code'], values['name']
            item.slot_unit = values['unit']
        db.session.add(item)

    def store_outline(self, row: LoadedCourse):
        """ Store the outline of the course as the one that is not published, instead of the one
        that the course had, if any """
        versions = self.outlines.get(row.course.id, [])
        draft = versions[0] if versions and not versions[0].is_published else CourseOutline(
            course=row.course)
        draft.content = row.content
        draft.loaded_at = datetime.datetime.now(datetime.timezone.utc)
        db.session.add(draft)
