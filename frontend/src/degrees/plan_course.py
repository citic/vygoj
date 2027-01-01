""" The courses of the study plans, which make the curriculum of each one: a list of courses by the
terms when a student who is never behind takes them. The plans of an institution share its courses
(InstitutionCourse), with their codes, names, and the academic units that teach them, and each plan
has the credits, term, requisites, and emphases that the course has in it (PlanCourse), so a new
plan never changes the previous ones. These courses are not the ones that professors prepare for
the judge (courses/repo_course.py). See "Curriculum of a study plan" in design/readme.adoc """
import dataclasses
import re
import unicodedata

from flask_babel import gettext

from courses.course_section import CourseSection
from db import db, is_id
from degrees.degree import MAX_CODE_LENGTH, Degree, StudyPlan
from degrees.plan_emphasis import PlanEmphasis, plan_course_emphases
from degrees.requisites import MAX_REQUISITES_LENGTH, shown_requisites
from outlines.course_outline import CourseOutline
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

MAX_COURSE_NAME_LENGTH = 200
# Most courses, terms, and credits of a course of a plan
MAX_PLAN_COURSES = 200
MAX_TERMS = 20
MAX_CREDITS = 40
# The number that the page and its requests give to the list of electives, which have no term
ELECTIVES = 0
# End of the code of a slot: a course that each student chooses in a group of them, e.g. OPT-, as
# the official documents of the plans write them
SLOT_END = '-'
# What a course of a plan keeps in a copy of the plan, besides its emphases
COPIED_COLUMNS = ('course_id', 'slot_code', 'slot_name', 'slot_unit_id', 'credits', 'term',
    'position', 'requisites', 'corequisites')
ROMAN_UNITS = ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX')

class InstitutionCourse(db.Model):
    """ A course of an institution, in one or several of its study plans. The ones that no plan has,
    nor any section of an offer, and without a published outline, are deleted
    (delete_unused_courses()), with their teams (offers/teaching_team.py) """
    __tablename__ = 'institution_courses'
    __table_args__ = (
        db.CheckConstraint("code <> ''", name='institution_courses_code_check'),
        db.CheckConstraint("name <> ''", name='institution_courses_name_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False)
    # Its code, unique in the institution without regard to case, e.g. CI-0112
    code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False)
    name = db.Column(db.String(MAX_COURSE_NAME_LENGTH), nullable=False)
    # The unit of the institution that teaches it, which is not deleted while a plan has the course
    unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False, index=True)
    unit = db.relationship(AcademicUnit, foreign_keys=[unit_id])

    @staticmethod
    def with_code(institution_id: int, code: str) -> 'InstitutionCourse | None':
        """ Return the course of the institution with the code, or None """
        return db.session.scalar(db.select(InstitutionCourse).where(
            InstitutionCourse.institution_id == institution_id,
            db.func.lower(InstitutionCourse.code) == db.func.lower(code)))

    def section_name(self) -> str:
        """ Return the name of the course in its sections, as the repos of the professors name it,
        with only capital letters and digits, e.g. CI0112 for CI-0112. It is part of the URLs of the
        course, and of the paths of the solutions of its students """
        plain = unicodedata.normalize('NFKD', self.code)
        return re.sub('[^A-Za-z0-9]', '', plain).upper() or f'C{self.id}'

    def may_change(self, access: UnitAccess) -> bool:
        """ Return whether the user may change the code, name, and unit of the course, which change
        in every plan that has it: they manage the unit that teaches it, whoever has those plans """
        return access.may_add(self.unit)

class PlanCourse(db.Model):
    """ A course in a study plan, or a slot, a course that each student chooses in a group of them
    (e.g. OPT-), which has no course of the institution, and may be several times in a plan. A
    course is once in each emphasis, so it may be again in the plan, with other values, in others
    """
    __tablename__ = 'plan_courses'
    # As the ones of a degree (degrees/degree.py)
    RULES_COURSES = True
    __table_args__ = (
        db.CheckConstraint("(course_id IS NULL) = (slot_code <> '')",
            name='plan_courses_slot_code_check'),
        db.CheckConstraint("(slot_code <> '') = (slot_name <> '')",
            name='plan_courses_slot_name_check'),
        db.CheckConstraint("(slot_code <> '') = (slot_unit_id IS NOT NULL)",
            name='plan_courses_slot_unit_id_check'),
        db.CheckConstraint('credits >= 0', name='plan_courses_credits_check'),
        db.CheckConstraint('term > 0', name='plan_courses_term_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('study_plans.id', ondelete='CASCADE'),
        nullable=False, index=True)
    course_id = db.Column(db.Integer, db.ForeignKey('institution_courses.id'), index=True)
    # The code, name, and unit of a slot, empty for a course
    slot_code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False, default='')
    slot_name = db.Column(db.String(MAX_COURSE_NAME_LENGTH), nullable=False, default='')
    slot_unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), index=True)
    credits = db.Column(db.Integer, nullable=False)
    # The term of the plan, from 1, and the order in it. Positions may have gaps. An elective, which
    # the student may choose for a slot, has no term
    term = db.Column(db.Integer)
    position = db.Column(db.Integer, nullable=False)
    # The courses that the student needs before it, and with it, by their codes, as
    # write_requisites() writes them. They may name courses that the plan does not have
    requisites = db.Column(db.String(MAX_REQUISITES_LENGTH), nullable=False, default='')
    corequisites = db.Column(db.String(MAX_REQUISITES_LENGTH), nullable=False, default='')
    plan = db.relationship(StudyPlan, back_populates='courses')
    course = db.relationship(InstitutionCourse)
    slot_unit = db.relationship(AcademicUnit)
    # The emphases that have it, or none if it is common to all the ones of the plan
    emphases = db.relationship(PlanEmphasis, secondary=plan_course_emphases,
        order_by=PlanEmphasis.id)

    @staticmethod
    def find(item_id: int) -> 'PlanCourse | None':
        """ Return the course of a plan of the given id, or None """
        return db.session.get(PlanCourse, item_id) if is_id(item_id) else None

    @property
    def unit(self) -> AcademicUnit:
        """ The unit that offers the degree of the plan, whose managers change the course """
        return self.plan.unit

    @property
    def teaching_unit(self) -> AcademicUnit:
        """ The unit that teaches the course or slot """
        return self.course.unit if self.course else self.slot_unit

    @property
    def code(self) -> str:
        """ The code of the course or slot """
        return self.course.code if self.course else self.slot_code

    @property
    def name(self) -> str:
        """ The name of the course or slot """
        return self.course.name if self.course else self.slot_name

    def full_name(self) -> str:
        """ Return the code and the name of the course """
        return f'{self.code} {self.name}'

    @property
    def shows_credits(self) -> bool:
        """ Whether the pages tell its credits: not that a complementary or free course, which
        seldom has them, has none """
        return self.credits > 0 or not self.plan.is_extracurricular

    def is_in(self, emphasis: PlanEmphasis | None) -> bool:
        """ Return whether the students of the emphasis have the course, or the ones of every
        emphasis with None """
        return not self.emphases or emphasis in self.emphases

    def needs(self) -> list:
        """ Return the texts of its requisites and corequisites, if any, for its box """
        texts = []
        if self.requisites:
            texts.append(gettext('Requisites: %(courses)s',
                courses=shown_requisites(self.requisites)))
        if self.corequisites:
            texts.append(gettext('Corequisites: %(courses)s',
                courses=shown_requisites(self.corequisites)))
        return texts

    def values(self) -> dict:
        """ Return the fields of the course for the activity log """
        return { 'code': self.code, 'name': self.name, 'unit_id': self.teaching_unit.id,
            'credits': self.credits, 'term': self.term, 'requisites': self.requisites,
            'corequisites': self.corequisites,
            'emphases': [emphasis.id for emphasis in self.emphases] }

    def form_values(self) -> dict:
        """ Return the fields of the course for its form, with the name of its unit, and its
        requisites in the language of the user """
        return { **self.values(), 'unit': self.teaching_unit.full_name(),
            'term': self.term or ELECTIVES,
            'requisites': shown_requisites(self.requisites),
            'corequisites': shown_requisites(self.corequisites) }

@dataclasses.dataclass
class PlanTerm:
    """ A term of a plan, or its electives (ELECTIVES), with their courses in order """
    plan: StudyPlan
    number: int
    courses: list

    @property
    def credits(self) -> int:
        """ The credits of the courses of the term """
        return sum(item.credits for item in self.courses)

    @property
    def shows_credits(self) -> bool:
        """ Whether the pages tell its credits, but the ones of the electives, which are not of the
        plan, and the ones of a level of service courses, which nobody takes at once """
        return self.number != ELECTIVES and not self.plan.is_service \
            and any(item.shows_credits for item in self.courses)

    def name(self) -> str:
        """ Return the name of the term, e.g. Term IV """
        return term_name(self.number, self.plan)

def is_slot(code: str) -> bool:
    """ Return whether the code is the one of a slot, e.g. OPT- """
    return code.endswith(SLOT_END)

def roman_number(number: int) -> str:
    """ Return the number of a term in Roman numerals """
    tens, units = divmod(number, 10)
    return 'X' * tens + ROMAN_UNITS[units]

def term_name(number: int, plan: StudyPlan) -> str:
    """ Return the name of a term of the plan, from 1, with its number in Roman numerals, as the
    official documents of the plans, e.g. Term IV, or the one of the electives. The service,
    complementary, and free courses have levels instead, since nobody takes the ones of a term at
    once: the courses of a series, or no level """
    if number == ELECTIVES:
        return gettext('Electives') if plan.is_career else gettext('Without a level')
    if plan.is_career:
        return gettext('Term %(number)s', number=roman_number(number))
    return gettext('Level %(number)s', number=roman_number(number))

def copy_courses(source: StudyPlan, plan: StudyPlan):
    """ Give a new plan the emphases, with their coordinators, and the courses of another one of the
    same institution, which share the courses of the institution, and change apart from then on. The
    order of the ids stays, since the one of the emphases, and the colors of the units, follow
    it """
    emphases = { emphasis: PlanEmphasis(name=emphasis.name, coordinator_id=emphasis.coordinator_id)
        for emphasis in source.emphases }
    plan.coordinator_id = source.coordinator_id
    plan.emphases.extend(emphases.values())
    for item in sorted(source.courses, key=lambda item: item.id):
        plan.courses.append(PlanCourse(emphases=[emphases[other] for other in item.emphases],
            **{ name: getattr(item, name) for name in COPIED_COLUMNS }))

def course_counts(unit: AcademicUnit) -> dict:
    """ Return how many courses the study plans of the unit have, by the id of the plan. The ones
    without courses are left out """
    return dict(db.session.execute(db.select(PlanCourse.plan_id, db.func.count())
        .join(StudyPlan).join(Degree).where(Degree.unit_id == unit.id)
        .group_by(PlanCourse.plan_id)).all())

def units_with_courses() -> set:
    """ Return the ids of the units that teach courses or slots of study plans, which are not
    deleted """
    return { *db.session.scalars(db.select(InstitutionCourse.unit_id).distinct()),
        *db.session.scalars(db.select(PlanCourse.slot_unit_id).distinct()
            .where(PlanCourse.slot_unit_id.is_not(None))) }

def bare_code(code: str) -> str:
    """ Return the letters and digits of the code of a course, so CI-0112 is ci0112, to compare
    it with the one that somebody wrote in another way """
    return re.sub(r'[\W_]', '', code).casefold()

def delete_unused_courses(institution_id: int):
    """ Delete the courses of the institution that no plan has, after a change that takes one from a
    plan, so a code with a typo does not stay. The ones that have sections in an offer stay with
    them (offers/offered_course.py), and so do the ones with a published outline, which ruled their
    sections. One that is not published is deleted with its course """
    db.session.flush()
    db.session.execute(db.delete(InstitutionCourse).where(
        InstitutionCourse.institution_id == institution_id,
        ~db.exists().where(PlanCourse.course_id == InstitutionCourse.id),
        ~db.exists().where(CourseSection.offered_course_id == InstitutionCourse.id),
        ~db.exists().where(CourseOutline.course_id == InstitutionCourse.id,
            CourseOutline.start_year.is_not(None)))
        .execution_options(synchronize_session=False))

db.Index('institution_courses_code_key', InstitutionCourse.institution_id,
    db.func.lower(InstitutionCourse.code), unique=True)
