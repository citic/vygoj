""" The import of the sections of an offer of courses (offers/plan_offer.py) from a file, a table
with a row per section, checked with the rules of the form of a section
(offers/offered_section_form.py). The courses that the offer does not have, and the professors
without an account, are left out, and the page of the review tells which ones, since the official
schedules of an academic unit have them too. A file with any other error imports nothing. See
"Import of sections" in design/readme.adoc """
import dataclasses
import itertools
import re

from flask_babel import force_locale, gettext
from werkzeug.datastructures import MultiDict

from activity_log import log_event
from courses.course_section import CourseSection
from courses.offered_section import MAX_SECTION_PROFESSORS, VIRTUALITIES
from data_table import fold
from db import commit_unique, db
from degrees.plan_course import InstitutionCourse
from forms import clean_line
from offers.offered_course import bare_code, new_section, offer_sections, taught_courses
from offers.offered_section_form import OfferedSectionForm
from offers.plan_offer import MAX_OFFER_SECTIONS, PlanOffer
from offers.professor_search import ProfessorIndex, professor_view
from table_file import TableFileError, TableRow, read_rows
from users import LANGUAGES

# Columns of the file. The name of the course only helps people to read it
REQUIRED_COLUMNS = ('code', 'number')
OPTIONAL_COLUMNS = ('name', 'professors', 'schedule', 'room', 'virtuality')

class SectionError(ValueError):
    """ A section of the file that cannot be imported. Its message is for the user """

@dataclasses.dataclass
class ImportedSection:
    """ A section of the file """
    course: InstitutionCourse
    # The new section, stored only when the user confirms the import, or the one that the course
    # already has with that number, which does not change
    section: CourseSection
    is_new: bool
    # Its professors, as professor_view(), and the names of the file that are not of one
    professors: list
    missing: list

class SectionImport:
    """ The sections that the rows of a file (read_sections()) add to an offer """

    def __init__(self, offer: PlanOffer, rows: list):
        self.offer = offer
        courses = taught_courses(offer.plan)
        # The courses of the offer by their codes, and its sections by their course and number. The
        # course may have sections with the same number in the campus of another unit
        self.courses = { bare_code(offered.course.code): offered.course
            for offered in courses.values() }
        campus_code, sections = offer.unit.own_campus()[1], offer_sections(offer, list(courses))
        self.stored = { (section.offered_course_id, section.number): section
            for section in sections
            if section.campus_code == campus_code or section.unit.id == offer.unit.id }
        self.count = sum(section.offer_id == offer.id for section in sections)
        self.professors = ProfessorIndex()
        self.virtualities = virtuality_names()
        # The sections, as ImportedSection, by their course and number
        self.sections = {}
        # The rows of the courses that the offer does not have, and the errors, as the rows of
        # table_report of macros.html
        self.skipped, self.errors = [], []
        for row in rows:
            self.add(row)

    @property
    def new_sections(self) -> list:
        """ Return the sections that the import adds, in the order of the file """
        return [imported for imported in self.sections.values() if imported.is_new]

    @property
    def missing_names(self) -> list:
        """ Return the names of the new sections that are not of a professor, once each """
        return sorted({ name for imported in self.new_sections for name in imported.missing },
            key=fold)

    # Rows -----------------------------------------------------------------------------------------

    def add(self, row: TableRow):
        """ Add the section of the row, or tell why it is left out, or its error """
        code = row.values['code']
        course = self.courses.get(bare_code(code))
        if not row.error and code and course is None:
            self.skipped.append((row.line, code, 'skipped', ''))
            return
        try:
            if row.error or course is None:
                raise SectionError(row.error or gettext('it has no course code'))
            imported = self.read(row, course)
        except SectionError as error:
            self.errors.append((row.line, code, 'rejected', str(error)))
        else:
            self.sections[course.id, imported.section.number] = imported

    def read(self, row: TableRow, course: InstitutionCourse) -> ImportedSection:
        """ Return the section of the course that the row has, or raise SectionError """
        form = self.check(row)
        key = course.id, form.number.data
        if key in self.sections:
            raise SectionError(gettext('a line before it has the same section'))
        professors, missing = self.find_professors(row.values.get('professors') or '')
        if key in self.stored:
            section = self.stored[key]
            return ImportedSection(course, section, False,
                [professor_view(link.user) for link in section.professor_links], [])
        section = new_section(self.offer, course.id)
        section.number, section.virtuality = form.number.data, form.virtuality.data
        section.room, section.lesson_times = form.room.data, form.lesson_times
        section.professor_ids = [professor['id'] for professor in professors]
        return ImportedSection(course, section, True, professors, missing)

    def check(self, row: TableRow) -> OfferedSectionForm:
        """ Return the form of the section with the values of the row, valid, or raise SectionError
        with its first error. The official documents write G1 for the number 1 """
        values = { name: value for name, value in row.values.items() if value }
        data = { 'number': re.sub(r'^[gG](?=\d)', '', values.get('number', '')),
            'schedule': values.get('schedule', ''), 'room': values.get('room', '') }
        if 'virtuality' in values:
            data['virtuality'] = self.virtualities.get(fold(values['virtuality']))
            if data['virtuality'] is None:
                raise SectionError(gettext('its level of virtuality is none of these ones:'
                    ' %(levels)s', levels=', '.join(map(str, VIRTUALITIES.values()))))
        else:
            data['virtuality'] = OfferedSectionForm.DEFAULT_VIRTUALITY
        form = OfferedSectionForm(formdata=MultiDict(data), meta={ 'csrf': False })
        if not form.validate():
            field, errors = next(iter(form.errors.items()))
            raise SectionError(f'{form[field].label.text}: {errors[0]}')
        return form

    def find_professors(self, text: str) -> tuple:
        """ Return the professors that the text names, between semicolons, and the names that are
        not of only one, or raise SectionError. The commas may be part of a name: Mora, Ana """
        names = [name for name in map(clean_line, text.split(';')) if name]
        if len(names) > MAX_SECTION_PROFESSORS:
            raise SectionError(gettext('A section has at most %(max)d professors.',
                max=MAX_SECTION_PROFESSORS))
        found = [(name, self.professors.find(name)) for name in names]
        professors = { user.id: professor_view(user) for _, user in found if user is not None }
        return list(professors.values()), [name for name, user in found if user is None]

    # Changes --------------------------------------------------------------------------------------

    def store(self) -> bool:
        """ Add the new sections to the offer, and log it, or return False if something that they
        refer to changed meanwhile. The file must have no errors, and the units must be locked since
        it was read (find_for_change()) """
        sections = [imported.section for imported in self.new_sections]
        event = { 'action': 'import', 'offer_id': self.offer.id, 'sections': len(sections) }
        if self.count + len(sections) > MAX_OFFER_SECTIONS:
            raise TableFileError(gettext('An offer has at most %(count)d sections.',
                count=MAX_OFFER_SECTIONS))
        db.session.add_all(sections)
        if not commit_unique():
            return False
        log_event('plan_offer', event)
        return True

def virtuality_names() -> dict:
    """ Return the levels of virtuality by their values and by their names in any language of the
    interface, folded, since a file may come from a user of another language """
    names = { value: value for value in VIRTUALITIES }
    for language in LANGUAGES:
        with force_locale(language):
            names.update({ fold(str(name)): value for value, name in VIRTUALITIES.items() })
    return names

def read_sections(text: str) -> list:
    """ Return the rows (TableRow) of the text of a file, a section each. Raise TableFileError if it
    has none, too many, or other columns """
    rows = list(itertools.islice(read_rows(text, REQUIRED_COLUMNS, OPTIONAL_COLUMNS),
        MAX_OFFER_SECTIONS + 1))
    if not rows:
        raise TableFileError(gettext('The file has no sections.'))
    if len(rows) > MAX_OFFER_SECTIONS:
        raise TableFileError(gettext('An offer has at most %(count)d sections.',
            count=MAX_OFFER_SECTIONS))
    return rows
