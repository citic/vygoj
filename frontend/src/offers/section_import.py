""" The import of the sections of an offer of courses (offers/plan_offer.py) from a file, a table
with a row per section, checked with the rules of the form of a section
(offers/offered_section_form.py). The courses that the offer does not have, and the professors
without an account, are left out, and the page of the review tells which ones, since the official
schedules of an academic unit have them too. The sections that the offer already has take what the
file tells, but the import never deletes a section, nor removes its professors. A file with any
other error imports nothing. See "Import of sections" in design/readme.adoc """
import dataclasses
import itertools
import re

from flask_babel import force_locale, gettext
from werkzeug.datastructures import MultiDict

from activity_log import log_event
from courses.course_section import CourseSection
from courses.offered_section import MAX_SECTION_PROFESSORS, VIRTUALITIES
from courses.section_audience import MAX_RESERVED_DEGREES
from courses.section_repository import join_team, suggest_modality
from courses.section_team import lock_teams
from data_table import fold
from db import commit_unique, db
from degrees.plan_course import InstitutionCourse, bare_code
from forms import clean_line
from offers.degree_search import reservable_degrees
from offers.offered_course import (OfferedSection, new_section, offer_sections, taken_in_term,
    taught_courses)
from offers.offered_section_form import OfferedSectionForm
from offers.plan_offer import MAX_OFFER_SECTIONS, PlanOffer
from offers.professor_search import ProfessorIndex, professor_view
from table_file import TableFileError, TableRow, read_rows
from units.unit_access import UnitAccess
from units.unit_change import changed_values
from users import LANGUAGES

# Columns of the file. The name of the course only helps people to read it
REQUIRED_COLUMNS = ('code', 'number')
OPTIONAL_COLUMNS = ('name', 'professors', 'schedule', 'room', 'virtuality', 'reserved')

class SectionError(ValueError):
    """ A section of the file that cannot be imported. Its message is for the user """

@dataclasses.dataclass
class ImportedSection:
    """ A section of the file """
    course: InstitutionCourse
    # The new section, or the one that the course already has with that number
    section: CourseSection
    # What the file changes in it, everything in a new one, as {attribute of the section: value}.
    # The section gets it only when the user confirms the import
    changes: dict
    # The professors that it will have, as professor_view(), and the ids of the ones that the file
    # adds to a section that exists, and of the ones that it does not name, who stay
    professors: list
    added_ids: set = dataclasses.field(default_factory=set)
    unnamed_ids: set = dataclasses.field(default_factory=set)
    # The names of the file that are not of a professor
    missing: list = dataclasses.field(default_factory=list)
    # Whether the unit may change it: the section of a shared course may be of another unit
    is_own: bool = True

    @property
    def state(self) -> str:
        """ Return what the import does with it: new, changed, or exists, nothing """
        if self.section.id is None:
            return 'new'
        return 'changed' if self.changes else 'exists'

    def value(self, name: str):
        """ Return the attribute that the section will have """
        return self.changes[name] if name in self.changes else getattr(self.section, name)

    def replaced(self, name: str):
        """ Return the attribute that the section has now if the file changes it, or None """
        return getattr(self.section, name) if self.state == 'changed' and name in self.changes \
            else None

class SectionImport: # pylint: disable=too-many-instance-attributes
    """ The sections that the rows of a file (read_sections()) add to an offer, or change in it """

    def __init__(self, offer: PlanOffer, access: UnitAccess, rows: list):
        self.offer, self.access = offer, access
        courses = taught_courses(offer.plan)
        # The professors and coordinators who configure the sections of these courses wait until the
        # request ends, so the import changes the ones that it read
        lock_teams(list(courses), offer)
        # The courses of the offer by their codes, and its sections by their course and number. The
        # course may have sections with the same number in the campus of another unit
        self.courses = { bare_code(offered.course.code): offered.course
            for offered in courses.values() }
        campus_code, sections = offer.unit.own_campus()[1], offer_sections(offer, list(courses))
        self.stored = { (section.offered_course_id, section.number): section
            for section in sections
            if section.campus_code == campus_code or section.unit.id == offer.unit.id }
        # The numbers of the sections of the courses in the term, also of the ones that the offer
        # does not show, e.g. the free ones
        self.taken = taken_in_term(offer, [offered.course for offered in courses.values()])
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

    def with_state(self, state: str) -> list:
        """ Return the sections in the given state, in the order of the file """
        return [imported for imported in self.sections.values() if imported.state == state]

    @property
    def missing_names(self) -> list:
        """ Return the names of the file that are not of a professor, once each """
        return sorted({ name for imported in self.sections.values()
            for name in imported.missing }, key=fold)

    @property
    def has_reserved(self) -> bool:
        """ Whether a section of the file is, or will be, reserved for some careers """
        return any(imported.value('reserved_degrees') for imported in self.sections.values())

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
        found, missing = self.find_professors(row.values.get('professors') or '')
        values = { 'virtuality': form.virtuality.data, 'room': form.room.data,
            'lesson_times': form.lesson_times }
        reserved = row.values.get('reserved') or ''
        if key in self.stored:
            # An empty cell, or a column that the file does not have, changes nothing
            told = { 'virtuality': 'virtuality', 'room': 'room', 'lesson_times': 'schedule',
                'reserved_degrees': 'reserved' }
            values['reserved_degrees'] = self.find_degrees(reserved, self.stored[key])
            return self.compare(self.stored[key], { name: value for name, value in values.items()
                if row.values.get(told[name]) }, found, missing)
        if form.number.data in self.taken[course.id]:
            raise SectionError(gettext('the course has another section with this number, which is'
                ' not of the offer'))
        section = new_section(self.offer, course.id)
        section.number = form.number.data
        values['reserved_degrees'] = self.find_degrees(reserved, section)
        return ImportedSection(course, section, { **values, 'professor_ids': list(found) },
            list(found.values()), missing=missing)

    def compare(self, section: CourseSection, values: dict, found: dict,
            missing: list) -> ImportedSection:
        """ Return what the values and the professors of a row, {id: professor_view()}, change in a
        section that exists, or raise SectionError. The import only adds professors: one who is not
        in the file may be there because of its spelling, or have configured the section """
        current = { link.user_id: professor_view(link.user) for link in section.professor_links }
        if not self.access.may_add(section.unit):
            return ImportedSection(section.offered_course, section, {}, list(current.values()),
                is_own=False)
        professors = { **current, **found }
        if len(professors) > MAX_SECTION_PROFESSORS:
            raise SectionError(gettext('A section has at most %(max)d professors, and this one'
                ' already has others.', max=MAX_SECTION_PROFESSORS))
        values = { **values, 'professor_ids': list(professors) }
        return ImportedSection(section.offered_course, section,
            { name: value for name, value in values.items() if getattr(section, name) != value },
            list(professors.values()), added_ids=found.keys() - current.keys(),
            unnamed_ids=current.keys() - found.keys() if found or missing else set(),
            missing=missing)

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
        """ Return the professors that the text names, between semicolons, as
        {id: professor_view()}, and the names that are not of only one, or raise SectionError. The
        commas may be part of a name: Mora, Ana """
        names = [name for name in map(clean_line, text.split(';')) if name]
        if len(names) > MAX_SECTION_PROFESSORS:
            raise SectionError(gettext('A section has at most %(max)d professors.',
                max=MAX_SECTION_PROFESSORS))
        found = [(name, self.professors.find(name)) for name in names]
        return { user.id: professor_view(user) for _, user in found if user is not None }, \
            [name for name, user in found if user is None]

    @staticmethod
    def find_degrees(text: str, section: CourseSection) -> list:
        """ Return the careers whose codes the text has, between semicolons, in the order of their
        codes, which the section will be reserved for, or raise SectionError. Another code would
        leave the section open to everybody, so it is never left out """
        codes = { fold(code): code for code in map(clean_line, text.split(';')) if code }
        if not codes:
            return []
        if len(codes) > MAX_RESERVED_DEGREES:
            raise SectionError(gettext('A section is reserved for at most %(max)d degrees.',
                max=MAX_RESERVED_DEGREES))
        degrees = { fold(degree.code): degree for degree in reservable_degrees(section) }
        unknown = [text for code, text in codes.items() if code not in degrees]
        if unknown:
            raise SectionError(gettext('no degree with the course in its study plan has these'
                ' codes: %(codes)s', codes=', '.join(unknown)))
        return sorted((degrees[code] for code in codes), key=lambda degree: degree.code)

    # Changes --------------------------------------------------------------------------------------

    def store(self) -> bool:
        """ Add the new sections to the offer, change the ones that the file changes, and log it, or
        return False if something that they refer to changed meanwhile. The file must have no
        errors, and the units must be locked since it was read (find_for_change()) """
        new, changed = self.with_state('new'), self.with_state('changed')
        if self.count + len(new) > MAX_OFFER_SECTIONS:
            raise TableFileError(gettext('An offer has at most %(count)d sections.',
                count=MAX_OFFER_SECTIONS))
        event = { 'action': 'import', 'offer_id': self.offer.id, 'sections': len(new),
            'changed_sections': len(changed) }
        old_values = [OfferedSection.values(imported.section) for imported in changed]
        for imported in new + changed:
            for name, value in imported.changes.items():
                setattr(imported.section, name, value)
        for imported in changed:
            suggest_modality(imported.section)
        for imported in new:
            join_team(imported.section)
            db.session.add(imported.section)
        if not commit_unique():
            return False
        log_event('plan_offer', event)
        for imported, old in zip(changed, old_values):
            OfferedSection.log(imported.section, 'update',
                changes=changed_values(old, OfferedSection.values(imported.section)))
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
