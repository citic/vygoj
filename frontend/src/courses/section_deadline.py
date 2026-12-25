""" The dates that the professor of a section sets by hand (#214): the deadlines of the contents,
e.g. to give more time for a problem, and when they open, e.g. an exam that moves to an earlier
date, alone or with the ones that shift together (courses/deadline_shift.py, #235). The others come
from the catalog of the course, by the calendar of the section (courses/section_calendar.py). The
dates of a section of the contents are also the ones of the materials inside it that have none of
their own, by hand or in the catalog, as the ones of the catalog (CourseDates of
courses/material_dates.py joins both). A section without a deadline by hand closes with its last
activity. A student may have dates of their own over these ones (courses/student_deadline.py,
#234). See "Dates of the contents" in design/readme.adoc """
import datetime
import typing

import vyg
from sqlalchemy.dialects import postgresql

from courses.course_section import MAX_YEAR, MIN_YEAR
from db import db

# Longest name of a material that may have dates by hand. The names of problems are shorter
# (NAME_PATTERN of repos/student_repo.py), but the ones of sections are their folders
MAX_MATERIAL_LENGTH = 255
# The dates of a material that a change may have (DeadlineChange)
CHANGED_DATES = ('deadline', 'start')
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
    def rows(cls, *columns, **owner) -> list:
        """ Return the rows of the owner, with the dates by hand of each material and the given
        other columns """
        return db.session.execute(db.select(cls.material, cls.start, cls.deadline, *columns)
            .filter_by(**owner)).all()

    @classmethod
    def replace(cls, dates: dict, **owner):
        """ Set the dates by hand of the materials for the owner, {material name: columns}, all of
        them with the same columns (by_hand() of courses/date_rules.py), replacing the previous
        ones, with start and deadline None for the automatic ones, and commit them all or none """
        automatic = [name for name, columns in dates.items()
            if columns['start'] is None and columns['deadline'] is None]
        rows = [{ **owner, 'material': name, **columns } for name, columns in dates.items()
            if name not in automatic]
        if automatic:
            db.session.execute(db.delete(cls).filter_by(**owner)
                .where(cls.material.in_(automatic)))
        if rows:
            # In one statement, so two changes at the same time never store two rows
            statement = postgresql.insert(cls).values(rows)
            db.session.execute(statement.on_conflict_do_update(
                index_elements=[*owner, 'material'],
                set_={ column: statement.excluded[column] for column in rows[0]
                    if column not in (*owner, 'material') }))
        db.session.commit()

def dates_by_name(rows: list) -> tuple:
    """ Return the dates by hand of the rows, as two dictionaries: when the materials open,
    {material name: start}, and their deadlines, {material name: deadline} """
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
        return dates_by_name([] if section_id is None
            else SectionDeadline.rows(section_id=section_id))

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
    """ A change of the dates of a material that the professor asks for """
    # The name of the material
    material: str
    # Its new deadline, when it opens (start), or both (CHANGED_DATES), with their time zone in
    # whole minutes, or None to take the automatic one again. The date that is not here stays
    dates: dict
    # The days that the deadlines that follow it shift with its deadline, negative to earlier dates,
    # or 0 if they stay
    shift_days: int = 0

def check_deadline(body) -> DeadlineChange:
    """ Return the change of the dates of the JSON body, with its deadline, its start, or both, e.g.
    { 'material': 'sum', 'deadline': '2026-12-27T23:59-06:00', 'shift_days': 7 }. Raise ValueError
    if it is not valid """
    if not isinstance(body, dict):
        raise ValueError('not a change of the dates of a material')
    changed = [field for field in CHANGED_DATES if field in body]
    if not changed or set(body) != { 'material', 'shift_days', *changed }:
        raise ValueError('not a change of the dates of a material')
    material, days = body['material'], body['shift_days']
    if not isinstance(material, str):
        raise ValueError('the name of the material is not a text')
    if isinstance(days, bool) or not isinstance(days, int) or abs(days) > MAX_SHIFT_DAYS:
        raise ValueError('the days to shift are not an integer, or are too many')
    if days and 'deadline' not in changed:
        raise ValueError('the others shift only with the deadline')
    return DeadlineChange(material, { field: check_moment(body[field]) for field in changed }, days)

def check_moment(text) -> datetime.datetime | None:
    """ Return the date and time in ISO 8601 of a JSON body in whole minutes, or None for null.
    Raise ValueError if it is not valid """
    if text is None:
        return None
    if not isinstance(text, str) or len(text) > MAX_TIME_LENGTH:
        raise ValueError('not a date and time')
    moment = datetime.datetime.fromisoformat(text)
    # Without a time zone, it would be another moment in each computer. The years are the ones of
    # the sections, and none is out of the range of the dates in any time zone
    if moment.utcoffset() is None or not MIN_YEAR <= moment.year <= MAX_YEAR:
        raise ValueError('the date has no time zone, or its year is out of range')
    return moment.replace(second=0, microsecond=0)
