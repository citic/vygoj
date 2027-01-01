""" Degrees (careers) and their study plans. An academic unit offers any number of degrees, e.g. a
bachelor in computing, each one with the code that identifies it in its institution. The courses of
a degree change with the years, so it has a study plan for each selection of courses. Only one of
them is in force: the last one that started, which replaces the one before it little by little. A
plan without a start is in preparation. They are not called programs, which are the code that the
judge runs. See "Degrees" in design/readme.adoc """
import datetime

import sqlalchemy
from flask_babel import force_locale, gettext, lazy_gettext
from sqlalchemy.orm import selectinload

from courses.section_audience import COMPLEMENTARY, FREE, REGULAR
from courses.section_calendar import today
from data_table import fold
from db import db, is_id
from degrees.coordinated import Coordinated
from units.academic_unit import AcademicUnit
from users import LANGUAGES

# Longest code of a degree and of a plan, and longest title of both, the sizes of their columns
MAX_CODE_LENGTH = 16
MAX_TITLE_LENGTH = 200
# Most degrees of a unit, and most study plans of a degree
MAX_DEGREES = 50
MAX_PLANS = 30
# Levels of the degrees that every unit has for its courses out of the careers
# (degrees/unit_degree.py), which nobody chooses: the service courses, the complementary ones, and
# the free ones. The last two name the kind of their sections too
SERVICE_LEVEL, COMPLEMENTARY_LEVEL, FREE_LEVEL = UNIT_LEVELS = ('service', COMPLEMENTARY, FREE)
# The levels of the ones that are of no career, so any student of the institution, or anybody, may
# take them
EXTRACURRICULAR_LEVELS = (COMPLEMENTARY_LEVEL, FREE_LEVEL)
# Levels of the degrees, from the first one that a student gets, as {value: name}. The free courses
# may have a cost, so their name does not say free
DEGREE_LEVELS = {
    'bachelor': lazy_gettext("Bachelor's degree"),
    'licentiate': lazy_gettext('Licentiate degree'),
    'master': lazy_gettext("Master's degree"),
    'doctorate': lazy_gettext('Doctorate'),
    SERVICE_LEVEL: lazy_gettext('Service courses'),
    COMPLEMENTARY_LEVEL: lazy_gettext('Complementary courses'),
    FREE_LEVEL: lazy_gettext('Open courses'),
}
# Range of the years when the plans start. There are plans older than the judge
MIN_START_YEAR, MAX_START_YEAR = 1900, 2100
# Month when each term of a year starts, only to know which plan is in force. Institutions start
# their terms on different days, which VygOJ does not know, so it is an approximation
TERM_MONTHS = { '': 1, 'I': 1, 'II': 7, 'III': 9 }
# States of the plans of a degree, as {value: name}
PLAN_STATES = {
    'preparation': lazy_gettext('In preparation'),
    'upcoming': lazy_gettext('Upcoming'),
    'current': lazy_gettext('In force'),
    'former': lazy_gettext('Former'),
}

class Degree(db.Model):
    """ A career that an academic unit offers """
    __tablename__ = 'degrees'
    # Its changes may change the requisites of the courses (find_for_change())
    RULES_COURSES = True
    __table_args__ = (
        db.CheckConstraint("code <> ''", name='degrees_code_check'),
        db.CheckConstraint("title <> ''", name='degrees_title_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The unit that offers it. A unit with degrees is not deleted
    unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False, index=True)
    # The institution of the unit, where the code is unique. A unit never moves to another one
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False)
    # Its code in the institution, e.g. 4207
    code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False)
    # A key of DEGREE_LEVELS
    level = db.Column(db.String(16), nullable=False)
    # Its name without the level, e.g. Computación e Informática
    title = db.Column(db.String(MAX_TITLE_LENGTH), nullable=False)
    unit = db.relationship(AcademicUnit, foreign_keys=[unit_id])
    # The database deletes the plans with the degree
    plans = db.relationship('StudyPlan', back_populates='degree', cascade='all, delete-orphan',
        passive_deletes=True)

    @staticmethod
    def find(degree_id: int) -> 'Degree | None':
        """ Return the degree of the given id, or None """
        return db.session.get(Degree, degree_id) if is_id(degree_id) else None

    @property
    def is_career(self) -> bool:
        """ Whether students complete it, instead of being the one of the service, complementary,
        or free courses of its unit (UNIT_LEVELS) """
        return self.level not in UNIT_LEVELS

    @property
    def is_extracurricular(self) -> bool:
        """ Whether it is the degree of the complementary or free courses of its unit, which are of
        no career """
        return self.level in EXTRACURRICULAR_LEVELS

    @property
    def kind(self) -> str:
        """ The kind of the sections of its courses (SectionAudience.kind). The service courses are
        in the plans of the careers, so theirs are the same ones """
        return self.level if self.is_extracurricular else REGULAR

    @property
    def is_service(self) -> bool:
        """ Whether it is the degree of the courses that its unit teaches for the careers of others
        """
        return self.level == SERVICE_LEVEL

    def full_name(self) -> str:
        """ Return the code and the title of the degree """
        return f'{self.code} {self.title}'

    def short_title(self) -> str:
        """ Return the title for the page of the unit, where the ones of the service,
        complementary, and free courses do not repeat the name of the unit, unless somebody wrote
        another one """
        if not self.is_career and self.title in unit_degree_titles(self.unit, self.level):
            return str(DEGREE_LEVELS[self.level])
        return self.title

    def short_name(self) -> str:
        """ Return the code and the short title of the degree """
        return f'{self.code} {self.short_title()}'

    def values(self) -> dict:
        """ Return the fields of the degree for its form and the activity log """
        return { 'code': self.code, 'level': self.level, 'title': self.title }

    def plan_rows(self) -> list:
        """ Return the plans of the degree with their states, as [(plan, state)], a key of
        PLAN_STATES each: first the ones in preparation, and then from the last one that starts to
        the oldest one """
        started = [plan for plan in self.plans if plan.has_started()]
        current = max(started, key=lambda plan: (plan.start_date(), plan.id), default=None)
        def state(plan: 'StudyPlan') -> str:
            if plan.start_date() is None:
                return 'preparation'
            if not plan.has_started():
                return 'upcoming'
            return 'current' if plan is current else 'former'
        plans = sorted(self.plans, key=lambda plan: (plan.start_date() or datetime.date.max,
            plan.id), reverse=True)
        return [(plan, state(plan)) for plan in plans]

    def active_plans(self) -> list:
        """ Return the plan that is in force, if any, and the ones that will be """
        return [plan for plan, state in self.plan_rows() if state in ('current', 'upcoming')]

class StudyPlan(Coordinated, db.Model):
    """ A selection of courses for a degree. Its coordinator is the one of the courses that its
    emphases share, only in a plan with emphases """
    __tablename__ = 'study_plans'
    # As the ones of a degree
    RULES_COURSES = True
    __table_args__ = (
        db.CheckConstraint("code <> ''", name='study_plans_code_check'),
        db.CheckConstraint("start_year IS NOT NULL OR start_term = ''",
            name='study_plans_start_term_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    degree_id = db.Column(db.Integer, db.ForeignKey('degrees.id', ondelete='CASCADE'),
        nullable=False)
    # Its code, unique in the degree without regard to case, e.g. 420705
    code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False)
    # Its name, or empty if its code is enough, e.g. Bachillerato en Computación con varios énfasis
    title = db.Column(db.String(MAX_TITLE_LENGTH), nullable=False, default='')
    # Year and term (one of TERMS of courses/course_section.py, or empty) from which it is in
    # force, or None and empty while it is in preparation
    start_year = db.Column(db.Integer)
    start_term = db.Column(db.String(3), nullable=False, default='')
    degree = db.relationship(Degree, back_populates='plans')
    # Its courses (degrees/plan_course.py), which the database deletes with it
    courses = db.relationship('PlanCourse', back_populates='plan', cascade='all, delete-orphan',
        passive_deletes=True)
    # Its emphases (degrees/plan_emphasis.py), in the order in which they were added
    emphases = db.relationship('PlanEmphasis', back_populates='plan', order_by='PlanEmphasis.id',
        cascade='all, delete-orphan', passive_deletes=True)

    @staticmethod
    def find(plan_id: int) -> 'StudyPlan | None':
        """ Return the plan of the given id, or None """
        return db.session.get(StudyPlan, plan_id) if is_id(plan_id) else None

    @property
    def unit(self) -> AcademicUnit:
        """ The unit that offers the degree of the plan """
        return self.degree.unit

    @property
    def is_career(self) -> bool:
        """ Whether students complete it. The plans of the service, complementary, and free
        courses have levels instead of terms, and neither slots nor emphases """
        return self.degree.is_career

    @property
    def is_extracurricular(self) -> bool:
        """ Whether its courses are the complementary or free ones of its unit """
        return self.degree.is_extracurricular

    @property
    def kind(self) -> str:
        """ The kind of the sections of its courses (SectionAudience.kind) """
        return self.degree.kind

    @property
    def is_service(self) -> bool:
        """ Whether its courses are the ones that its unit teaches for the careers of others """
        return self.degree.is_service

    def keeps_degree(self) -> bool:
        """ Return whether it is the only plan of the service, complementary, or free courses of
        its unit, whose degree is stored, and deleted, with it """
        return not self.is_career and len(self.degree.plans) == 1

    def start_date(self) -> datetime.date | None:
        """ Return the day when the plan starts, estimated from its term (TERM_MONTHS), or None if
        it is in preparation """
        return self.start_year and datetime.date(self.start_year, TERM_MONTHS[self.start_term], 1)

    def has_started(self) -> bool:
        """ Return whether the plan is, or was, in force """
        start_date = self.start_date()
        return start_date is not None and start_date <= today()

    def start_name(self) -> str:
        """ Return the year and term when the plan starts, as the ones of a section, e.g. 2024-I,
        or an empty text while it is in preparation """
        return start_name(self.start_year, self.start_term)

    def values(self) -> dict:
        """ Return the fields of the plan for its form and the activity log """
        return { 'code': self.code, 'title': self.title, 'start_year': self.start_year,
            'start_term': self.start_term }

def start_name(year: int | None, term: str) -> str:
    """ Return the year and term when a study plan or an outline starts, e.g. 2024-I, or an empty
    text without them """
    return '-'.join(str(part) for part in (year, term) if part)

def unit_degree_title(unit: AcademicUnit, level: str) -> str:
    """ Return the title of a new degree of the unit of the given level, one of UNIT_LEVELS """
    titles = { SERVICE_LEVEL: gettext('Service courses of %(unit)s', unit=unit.name),
        COMPLEMENTARY_LEVEL: gettext('Complementary courses of %(unit)s', unit=unit.name),
        FREE_LEVEL: gettext('Open courses of %(unit)s', unit=unit.name) }
    return titles[level][:MAX_TITLE_LENGTH]

def unit_degree_titles(unit: AcademicUnit, level: str) -> set:
    """ Return that title in each language, since the database has it in the one of who added it """
    titles = set()
    for language in LANGUAGES:
        with force_locale(language):
            titles.add(unit_degree_title(unit, level))
    return titles

db.Index('degrees_code_key', Degree.institution_id,
    db.func.lower(Degree.code), unique=True)
# A unit has at most one degree of each of these levels
db.Index('degrees_unit_level_key', Degree.unit_id, Degree.level, unique=True,
    postgresql_where=sqlalchemy.text(
        f"level IN ({', '.join(repr(level) for level in UNIT_LEVELS)})"))
db.Index('study_plans_code_key', StudyPlan.degree_id, db.func.lower(StudyPlan.code), unique=True)

def degrees_of(unit: AcademicUnit) -> list:
    """ Return the degrees that the unit offers, by their levels and titles """
    return sorted(db.session.scalars(db.select(Degree)
        .where(Degree.unit_id == unit.id)
        .options(selectinload(Degree.plans))), key=degree_order)

def degree_order(degree: Degree) -> tuple:
    """ Return the sort key of a degree among the ones of its unit """
    return (list(DEGREE_LEVELS).index(degree.level), fold(degree.title), degree.code)

def units_with_degrees() -> set:
    """ Return the ids of the units that offer degrees, which are not deleted """
    return set(db.session.scalars(db.select(Degree.unit_id).distinct()))
