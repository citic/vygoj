""" The deadlines that the professor of a section sets by hand (#214), e.g. to move a week by a
holiday. The others come from the catalog of the course, by the calendar of the section
(courses/section_calendar.py). The deadline of a section of the contents is also the one of the
materials inside it that have none of their own, by hand or in the catalog, as the ones of the
catalog (CourseDates of courses/material_dates.py joins both). A section without a deadline by hand
closes with its last activity. See "Dates of the contents" in
design/readme.adoc """
import datetime

import vyg
from sqlalchemy.dialects import postgresql

from courses.course_section import MAX_YEAR, MIN_YEAR
from db import db

# Longest name of a material that may have a deadline by hand. The names of problems are shorter
# (NAME_PATTERN of repos/student_repo.py), but the ones of sections are their folders
MAX_MATERIAL_LENGTH = 255
# Longest text of a date and time in ISO 8601 that check_deadline() reads
MAX_TIME_LENGTH = 40

class SectionDeadline(db.Model):
    """ The deadline by hand of a material of the course for the students of a section """
    __tablename__ = 'section_deadlines'
    __table_args__ = (db.UniqueConstraint('section_id', 'material'),)
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the section deletes its deadlines
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        nullable=False)
    # Name of the section of the contents, problem, or page in the catalog of the course, as the
    # grades have it (Progress). A material that the version of the section does not have keeps its
    # deadline, in case that another version has it again
    material = db.Column(db.String(MAX_MATERIAL_LENGTH), nullable=False)
    # The last minute when the material is open, as the professor reads and types it, e.g. 23:59
    deadline = db.Column(db.DateTime(timezone=True), nullable=False)

    @staticmethod
    def of_section(section_id: int | None) -> dict:
        """ Return the deadlines by hand of the section of the given id, as {material name:
        deadline}, none for a section that is not stored yet (None) """
        if section_id is None:
            return {}
        rows = db.session.execute(db.select(SectionDeadline.material, SectionDeadline.deadline)
            .where(SectionDeadline.section_id == section_id))
        return dict(rows.all())

    @staticmethod
    def store(section_id: int, material: str, deadline: datetime.datetime | None):
        """ Set the deadline of the material of the given name in the section, replacing the
        previous one, or delete it if None, so the material takes the automatic one again, and
        commit it """
        if deadline is None:
            db.session.execute(db.delete(SectionDeadline).where(
                SectionDeadline.section_id == section_id, SectionDeadline.material == material))
        else:
            # In one statement, so two changes at the same time never store two rows
            statement = postgresql.insert(SectionDeadline).values(section_id=section_id,
                material=material, deadline=deadline)
            db.session.execute(statement.on_conflict_do_update(
                index_elements=['section_id', 'material'],
                set_={ 'deadline': statement.excluded.deadline }))
        db.session.commit()

def accepts_deadline(material: vyg.Material) -> bool:
    """ True if the material may have a deadline by hand, which is stored by its name. A section of
    the contents without name nor folder has none, and the catalog is written by hand, so a name
    may be of another type """
    return isinstance(material.name, str) and 0 < len(material.name) <= MAX_MATERIAL_LENGTH

def check_deadline(body) -> tuple:
    """ Return the name of the material and its new deadline, a datetime with its time zone in whole
    minutes, or None to take the automatic one again, of the JSON body of a change, e.g.
    { 'material': 'sum', 'deadline': '2026-12-27T23:59-06:00' }. Raise ValueError if it is not
    valid """
    if not isinstance(body, dict) or set(body) != { 'material', 'deadline' }:
        raise ValueError('not a deadline of a material')
    material, text = body['material'], body['deadline']
    if not isinstance(material, str):
        raise ValueError('the name of the material is not a text')
    if text is None:
        return material, None
    if not isinstance(text, str) or len(text) > MAX_TIME_LENGTH:
        raise ValueError('the deadline is not a date and time')
    deadline = datetime.datetime.fromisoformat(text)
    # Without a time zone, it would be another moment in each computer. The years are the ones of
    # the sections, and none is out of the range of the dates in any time zone
    if deadline.utcoffset() is None or not MIN_YEAR <= deadline.year <= MAX_YEAR:
        raise ValueError('the deadline has no time zone, or its year is out of range')
    return material, deadline.replace(second=0, microsecond=0)
