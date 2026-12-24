""" The dates that the professor of a section sets by hand (#214): the deadlines of the contents,
e.g. to give more time for a problem, and when they open, which only changes with their deadline or
with the ones that shift together (courses/deadline_shift.py, #235). The others come from the
catalog of the course, by the calendar of the section (courses/section_calendar.py). The dates of a
section of the contents are also the ones of the materials inside it that have none of their own, by
hand or in the catalog, as the ones of the catalog (CourseDates of courses/material_dates.py joins
both). A section without a deadline by hand closes with its last activity. A student may have dates
of their own over these ones (courses/student_deadline.py, #234). See "Dates of the contents" in
design/readme.adoc """
import datetime
import typing

import vyg
from sqlalchemy.dialects import postgresql

from courses.course_section import MAX_YEAR, MIN_YEAR
from db import db

# Longest name of a material that may have dates by hand. The names of problems are shorter
# (NAME_PATTERN of repos/student_repo.py), but the ones of sections are their folders
MAX_MATERIAL_LENGTH = 255
# Longest text of a date and time in ISO 8601 that check_deadline() reads
MAX_TIME_LENGTH = 40
# Most days that a change shifts the deadlines that follow it, a year
MAX_SHIFT_DAYS = 366

class DatesByHand:
    """ The dates by hand of a material of a course, and the statements that read and change them,
    which the tables of the dates of a section (SectionDeadline) and of a student (StudentDeadline
    of courses/student_deadline.py) share. The owner of the dates is the columns that tell whose
    they are, e.g. section_id=3 """
    id = db.Column(db.Integer, primary_key=True)
    # Name of the section of the contents, problem, or page in the catalog of the course, as the
    # grades have it (Progress). A material that the version of the section does not have keeps its
    # dates, in case that another version has it again
    material = db.Column(db.String(MAX_MATERIAL_LENGTH), nullable=False)
    # When the material opens, or None if the professor did not change it
    start = db.Column(db.DateTime(timezone=True))
    # The last minute when the material is open, as the professor reads and types it, e.g. 23:59,
    # or None if only its start changed
    deadline = db.Column(db.DateTime(timezone=True))

    @classmethod
    def load(cls, **owner) -> tuple:
        """ Return the dates by hand of the owner, as dates_by_name() """
        return dates_by_name(db.session.execute(db.select(cls.material, cls.start, cls.deadline)
            .filter_by(**owner)))

    @classmethod
    def replace(cls, dates: dict, **owner):
        """ Set the dates by hand of the materials for the owner, {material name: (start,
        deadline)}, replacing the previous ones, each of them None for the automatic one, and
        commit them all or none """
        automatic = [name for name, moments in dates.items() if moments == (None, None)]
        rows = [{ **owner, 'material': name, 'start': start, 'deadline': deadline }
            for name, (start, deadline) in dates.items() if name not in automatic]
        if automatic:
            db.session.execute(db.delete(cls).filter_by(**owner)
                .where(cls.material.in_(automatic)))
        if rows:
            # In one statement, so two changes at the same time never store two rows
            statement = postgresql.insert(cls).values(rows)
            db.session.execute(statement.on_conflict_do_update(
                index_elements=[*owner, 'material'],
                set_={ 'start': statement.excluded.start,
                    'deadline': statement.excluded.deadline }))
        db.session.commit()

def dates_by_name(rows) -> tuple:
    """ Return the dates by hand of the rows, as two dictionaries: when the materials open,
    {material name: start}, and their deadlines, {material name: deadline} """
    rows = list(rows)
    return ({ row.material: row.start for row in rows if row.start },
        { row.material: row.deadline for row in rows if row.deadline })

class SectionDeadline(DatesByHand, db.Model):
    """ The dates by hand of a material of the course for the students of a section """
    __tablename__ = 'section_deadlines'
    __table_args__ = (db.UniqueConstraint('section_id', 'material'),
        db.CheckConstraint('start IS NOT NULL OR deadline IS NOT NULL',
            name='section_deadlines_dates_check'))
    # Deleting the section deletes its deadlines
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        nullable=False)

    @staticmethod
    def of_section(section_id: int | None) -> tuple:
        """ Return the dates by hand of the section of the given id (dates_by_name()), none for a
        section that is not stored yet (None) """
        return ({}, {}) if section_id is None else SectionDeadline.load(section_id=section_id)

    @staticmethod
    def store(section_id: int, dates: dict):
        """ Set the dates by hand of the materials in the section (DatesByHand.replace()) """
        SectionDeadline.replace(dates, section_id=section_id)

def accepts_deadline(material: vyg.Material) -> bool:
    """ True if the material may have dates by hand, which are stored by its name. A section of
    the contents without name nor folder has none, and the catalog is written by hand, so a name
    may be of another type """
    return isinstance(material.name, str) and 0 < len(material.name) <= MAX_MATERIAL_LENGTH

class DeadlineChange(typing.NamedTuple):
    """ A change of the deadline of a material that the professor asks for """
    # The name of the material
    material: str
    # Its new deadline, with its time zone in whole minutes, or None to take the automatic one again
    deadline: datetime.datetime | None
    # The days that the deadlines that follow it shift too, negative to earlier dates, or 0 if they
    # stay
    shift_days: int
    # Whether the material also opens as many days later or earlier as its deadline, when the others
    # stay: a shift moves the openings already
    shift_start: bool = False

def check_deadline(body) -> DeadlineChange:
    """ Return the change of a deadline of the JSON body, e.g. { 'material': 'sum',
    'deadline': '2026-12-27T23:59-06:00', 'shift_days': 7, 'shift_start': False }. Raise
    ValueError if it is not valid """
    if not isinstance(body, dict) or set(body) != { 'material', 'deadline', 'shift_days',
            'shift_start' }:
        raise ValueError('not a deadline of a material')
    material, text, days = body['material'], body['deadline'], body['shift_days']
    shift_start = body['shift_start']
    if not isinstance(material, str):
        raise ValueError('the name of the material is not a text')
    if isinstance(days, bool) or not isinstance(days, int) or abs(days) > MAX_SHIFT_DAYS:
        raise ValueError('the days to shift are not an integer, or are too many')
    if not isinstance(shift_start, bool) or shift_start and (text is None or days):
        raise ValueError('the opening shifts only with a deadline that changes alone')
    if text is None:
        return DeadlineChange(material, None, days)
    if not isinstance(text, str) or len(text) > MAX_TIME_LENGTH:
        raise ValueError('the deadline is not a date and time')
    deadline = datetime.datetime.fromisoformat(text)
    # Without a time zone, it would be another moment in each computer. The years are the ones of
    # the sections, and none is out of the range of the dates in any time zone
    if deadline.utcoffset() is None or not MIN_YEAR <= deadline.year <= MAX_YEAR:
        raise ValueError('the deadline has no time zone, or its year is out of range')
    return DeadlineChange(material, deadline.replace(second=0, microsecond=0), days, shift_start)
