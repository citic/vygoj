""" The professors of the academic units (#248): who works, or worked, with each unit, with their
appointment, their hours per week, and their status, which the head of the unit keeps. A professor
may be in several units of an institution, and one of them, always one, is their base unit. Who is
active but teaches no section of the unit is shown as inactive, until they have one: it is computed
each time, never stored. See "Professors of the units" in design/readme.adoc """
import typing

import flask
from flask_babel import lazy_gettext
from sqlalchemy.orm import contains_eager, joinedload

from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
from courses.section_unit import SectionUnit
from db import db, is_id
from offers.assigned_sections import assigned_professors
from repos.professor_repo import ProfessorRepo
from units.academic_unit import AcademicUnit, branch, unit_tree
from users import User

# Most professors of a unit, the current and the former ones
MAX_PROFESSORS = 1000
# Most hours per week of a professor in a unit. A full time has 40, and some have more
MAX_WEEKLY_HOURS = 60
# Kinds of appointment, as {value: name}
APPOINTMENTS = {
    'interim': lazy_gettext('Interim'),
    'continuous': lazy_gettext('Continuous'),
    'tenured': lazy_gettext('Tenured'),
}
# Statuses of a professor in a unit, as {value: name}
PROFESSOR_STATUSES = {
    'active': lazy_gettext('Active'),
    'on_leave': lazy_gettext('On leave'),
    'sabbatical': lazy_gettext('On sabbatical'),
    'sick_leave': lazy_gettext('On sick leave'),
    'retired': lazy_gettext('Retired'),
    'inactive': lazy_gettext('Inactive'),
}
# The ones of who does not work with the unit anymore
FORMER_STATUSES = ('retired', 'inactive')
# Units of the logged professor that the header of the pages has room for
MAX_HEADER_UNITS = 10

class UnitProfessor(db.Model):
    """ A user who is, or was, a professor of an academic unit """
    __tablename__ = 'unit_professors'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'unit_id', name='unit_professors_user_id_key'),
        db.CheckConstraint('weekly_hours >= 0', name='unit_professors_weekly_hours_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # A unit with professors is not deleted
    unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False, index=True)
    # The institution of the unit, where a professor has a single base unit. A unit never moves to
    # another one
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False)
    # Deleting the user deletes the row
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # Whether it is their base unit, true in one of their units of the institution
    is_base = db.Column(db.Boolean, nullable=False)
    # A key of APPOINTMENTS
    appointment = db.Column(db.String(16), nullable=False)
    weekly_hours = db.Column(db.Integer, nullable=False)
    # A key of PROFESSOR_STATUSES, the one that the head of the unit chose (ProfessorRow.status()).
    # It may be health data: never log it
    status = db.Column(db.String(16), nullable=False)
    unit = db.relationship(AcademicUnit, foreign_keys=[unit_id])
    user = db.relationship(User)

    @staticmethod
    def find(professor_id: int) -> 'UnitProfessor | None':
        """ Return the professor of a unit of the given id, or None """
        return db.session.get(UnitProfessor, professor_id) if is_id(professor_id) else None

    def is_former(self) -> bool:
        """ Return whether the head of the unit says that they do not work with it anymore """
        return self.status in FORMER_STATUSES

    def form_values(self) -> dict:
        """ Return the values of the fields of the form that changes them """
        return { 'appointment': self.appointment, 'weekly_hours': self.weekly_hours,
            'status': self.status }

    def logged_values(self) -> dict:
        """ Return the fields for the activity log, without the status """
        return { 'appointment': self.appointment, 'weekly_hours': self.weekly_hours,
            'is_base': self.is_base }

# A professor has at most one base unit in an institution
db.Index('unit_professors_base_key', UnitProfessor.user_id, UnitProfessor.institution_id,
    unique=True, postgresql_where=UnitProfessor.is_base)

class ProfessorRow(typing.NamedTuple):
    """ A professor in the tables of a unit """
    professor: UnitProfessor
    # Whether they teach a section of the unit now, or will (teacher_ids())
    teaches: bool
    # Their rows in all their units of the institution, also this one (units_of())
    places: list

    def is_idle(self) -> bool:
        """ Return whether they are active, as the head of the unit says, but teach no section """
        return self.professor.status == 'active' and not self.teaches

    def status(self) -> str:
        """ Return the status that the pages show, a key of PROFESSOR_STATUSES """
        return 'inactive' if self.is_idle() else self.professor.status

    def is_former(self) -> bool:
        """ Return whether they are among the former professors """
        return self.status() in FORMER_STATUSES

    def has_page(self) -> bool:
        """ Return whether every logged user sees their page """
        return self.professor.user.has_professor_page()

    def is_public(self) -> bool:
        """ Return whether who does not manage the unit sees them """
        return self.professor.user.has_public_name()

    def base_unit(self) -> AcademicUnit:
        """ Return their base unit """
        return base_of(self.places).unit

    def next_base(self) -> AcademicUnit | None:
        """ Return the unit that will be their base one if they are removed from this one, or None
        if it does not change, or if they have no other """
        others = [place for place in self.places if place is not self.professor]
        return choose_base(others).unit if self.professor.is_base and others else None

    def base_view(self) -> dict:
        """ Return what the form tells about their base unit (base_view()) """
        return base_view(self.places, self.professor.unit)

def professor_rows(unit: AcademicUnit) -> list:
    """ Return the professors of the unit, the current and the former ones, by their full names """
    professors = db.session.scalars(db.select(UnitProfessor).join(UnitProfessor.user)
        .options(contains_eager(UnitProfessor.user)).where(UnitProfessor.unit_id == unit.id)
        .order_by(db.func.lower(User.fullname), User.id)).all()
    if not professors:
        return []
    teachers = teacher_ids(unit)
    places = units_of([professor.user_id for professor in professors], unit.institution())
    return [ProfessorRow(professor, professor.user_id in teachers, places[professor.user_id])
        for professor in professors]

def units_of(user_ids: list, institution: AcademicUnit) -> dict:
    """ Return the rows of the given users in the units of the institution where they are or were
    professors, in the order in which they were added, as {user id: [UnitProfessor]}, with an empty
    list for the ones who are in none """
    found = { user_id: [] for user_id in user_ids }
    for professor in db.session.scalars(db.select(UnitProfessor)
            .options(joinedload(UnitProfessor.unit))
            .where(UnitProfessor.user_id.in_(found),
                UnitProfessor.institution_id == institution.id).order_by(UnitProfessor.id)):
        found[professor.user_id].append(professor)
    return found

def logged_units() -> list:
    """ Return the rows of the logged user in the units where they work as a professor, for the
    header of every page, the base ones first. They follow the status that the head of each unit
    chose, not the computed one, so nobody loses the links between two terms. Only who has the
    role of professor costs a query """
    user = flask.session.get('user')
    if not user or 'professor' not in user.get('roles', ()):
        return []
    return db.session.scalars(db.select(UnitProfessor).join(UnitProfessor.user)
        .options(joinedload(UnitProfessor.unit))
        .where(User.username == user.get('email'), UnitProfessor.status.not_in(FORMER_STATUSES))
        .order_by(UnitProfessor.is_base.desc(), UnitProfessor.id).limit(MAX_HEADER_UNITS)).all()

def base_of(places: list) -> UnitProfessor | None:
    """ Return the row of the base unit among the ones of a professor (units_of()), or None """
    return next((place for place in places if place.is_base), None)

def base_view(places: list, unit: AcademicUnit) -> dict:
    """ Return what the form of a professor of the unit, maybe a new one, tells about their base
    unit, from their rows in the institution (units_of()): its name, None if they are in no other
    unit, and whether it is the given one """
    base = base_of(places)
    has_others = any(place.unit_id != unit.id for place in places)
    return { 'unit': base.unit.short_name() if has_others else None,
        'is_here': base is not None and base.unit_id == unit.id }

def choose_base(places: list) -> UnitProfessor:
    """ Return the row of the unit that takes the place of the base one of a professor who was
    removed from it, among the others: one where they still work, the one with more hours """
    return max(places, key=lambda place: (not place.is_former(), place.weekly_hours, -place.id))

def teacher_ids(unit: AcademicUnit) -> set:
    """ Return the ids of the users who teach a section that has not ended, also one that has not
    started, offered by the unit or by one inside it. The professor of a section is the owner of
    the repo of its course, and in the ones of the published offers, also who the unit assigned
    them to, before anybody opens them """
    if unit.parent_id is None:
        offered = CourseSection.institution_id == unit.id
    else:
        unit_ids = [row.unit.id for row in branch(unit_tree(unit.institution()), unit)]
        offered = CourseSection.id.in_(db.select(SectionUnit.section_id)
            .where(SectionUnit.unit_id.in_(unit_ids)))
    owners = (db.select(ProfessorRepo.user_id)
        .join(RepoCourse, RepoCourse.repo_id == ProfessorRepo.id)
        .join(CourseSection, CourseSection.course_id == RepoCourse.id)
        .where(offered, CourseSection.ongoing_condition()))
    return set(db.session.scalars(owners.union(assigned_professors(offered))))

def units_with_professors() -> set:
    """ Return the ids of the units that have professors, which are not deleted """
    return set(db.session.scalars(db.select(UnitProfessor.unit_id).distinct()))
