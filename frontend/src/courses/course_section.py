""" Sections (groups) of courses: the offers of the courses of professor repos, with their students.
When a professor offers a prepared course (courses/repo_course.py), they fill the form of a new
section: its duration, weeks, year, term, dates, institution and academic units
(courses/section_unit.py), campus and its code, number, modality of study, methods of enrollment,
and cost; each section gets an assessment scheme (courses/assessment_scheme.py), which its professor
changes later. The year, term, campus code, and number make the code of the section (section_code(),
e.g. 2026b11002), which names the folders of the solutions of its students in their student repos.
The section shows the commit of the course when it was offered, while the professor goes on changing
the main branch of the repo, until they update it. Students enroll in a section, not in a course,
and may take a course again in another section, but never in two sections of it at once, whose
periods, from the start date to the end date, share a day, unless one of them is of indefinite
duration and the other one is not (#244). /course/<name> shows them the commit of the section that
they see, one of the ones that they take at once (courses/student_sections.py). Offered sections
with self-enrollment are in the Available courses of every user while their end and archive dates
have not passed, and users enroll in them from their start date. From the archive date, the students
of a section only read its course (courses/material_access.py, #96).
An academic unit may offer a section too (#249, courses/offered_section.py), whose professors
configure it, and choose the repo of theirs with the course, or none (#176): then the section has no
exercises nor concepts, but its professors still grade its students in the other components of its
assessment scheme """

import collections
import datetime
import hmac
import urllib.parse

from flask_babel import lazy_gettext
from sqlalchemy.orm import contains_eager, joinedload, selectinload

from db import commit_unique, db, is_id
from courses.assessment_scheme import AssessmentScheme
from courses.class_list import MAX_CODE_LENGTH, MAX_TYPE_LENGTH
from courses.offered_section import OfferedInTerm, SectionProfessor, assigned_ids
from courses.repo_course import RepoCourse, is_course_name, now
from courses.section_audience import REGULAR
from courses.section_calendar import today
from courses.section_grade import NO_WEIGHTS
from courses.section_period import SectionPeriod, period_name
from courses.section_unit import OfferedByUnits, SectionUnit
from repos.professor_repo import ProfessorRepo
from units.academic_unit import MAX_CAMPUS_LENGTH, AcademicUnit
from users import User

# Durations of the sections, from the shortest, as {value: name}
DURATIONS = {
    'intensive': lazy_gettext('Intensive or short'),
    'monthly': lazy_gettext('Monthly'),
    'two_months': lazy_gettext('Two months'),
    'quarter': lazy_gettext('Quarter'),
    'four_months': lazy_gettext('Four months'),
    'semester': lazy_gettext('Semester'),
    'annual': lazy_gettext('Annual'),
    'indefinite': lazy_gettext('Indefinite'),
}
# Weeks that the form suggests for each duration, the longest of its range: intensive 1 to 4,
# quarter 10 to 12, four months 14 to 16, semester 16 to 20, annual 30 to 40. Professors change
# them (e.g. semesters of 16 weeks), and the form estimates the end date (start date plus the
# weeks) and the archive date (twice them) from them. Indefinite sections have no weeks
DURATION_WEEKS = { 'intensive': 4, 'monthly': 4, 'two_months': 8, 'quarter': 12,
    'four_months': 16, 'semester': 20, 'annual': 40 }
# The duration of the sections that students join at any time, and may take with another one
INDEFINITE = 'indefinite'
# Range of the weeks of a section
MIN_WEEKS, MAX_WEEKS = 1, 60
# Terms of a year. A section may have none, e.g. an annual or indefinite one
TERMS = ('I', 'II', 'III')
# Modalities of study, as {value: (short name, long name)}
MODALITIES = {
    'regular': (lazy_gettext('Regular'), lazy_gettext('Regular (lessons with a professor)')),
    'tutoring': (lazy_gettext('Tutoring'), lazy_gettext('Tutoring (individual follow-up)')),
    'challenge': (lazy_gettext('Challenge exam'),
        lazy_gettext('Challenge exam (students already master the subject and take an exam)')),
    'adaptive': (lazy_gettext('Adaptive'),
        lazy_gettext('Adaptive (self-study with scheduled exams)')),
    'self_paced': (lazy_gettext('Self-paced'),
        lazy_gettext('Self-paced (at their own pace, without mediation)')),
}
# Range of the years and numbers of the sections. A section may have no year (NO_YEAR), e.g. an
# indefinite one
MIN_YEAR, MAX_YEAR = 2000, 2100
NO_YEAR = 0
MIN_NUMBER, MAX_NUMBER = 1, 999
# Code of a section: its year (0000 without year), the letter of its term (x without term), the code
# of its campus (00 without code), and its number, e.g. 2026b11002 is section 002 of the second term
# of 2026 in campus 11. It names the folders of the solutions of the students of the section in
# their student repos, so it never changes while the section has students (SECTION_CODE_FIELDS).
# repos/student_repo.py checks it (SECTION_CODE_PATTERN) before it becomes a ref or a path
TERM_LETTERS = { 'I': 'a', 'II': 'b', 'III': 'c' }
NO_TERM_LETTER = 'x'
SECTION_CODE_FIELDS = ('year', 'term', 'campus_code', 'number')
# Code of the solutions of the users who run the problems of a course without being enrolled in it:
# its professors and administrators. Sections are numbered from 001, so no section has it
NO_SECTION_CODE = '0000x00000'
# Largest cost (the column has 12 digits, 2 of them decimals)
MAX_COST = 10 ** 10 - 1
# Sections that the professors may offer of a course of a repo, so they cannot fill the database nor
# the clone with refs of commits (repos/professor_repo.py). The ones of the offers of the units,
# which the coordinator of a course may give the same repo term after term, do not count
MAX_SECTIONS_PER_COURSE = 100

class CourseSection(SectionPeriod, OfferedByUnits, OfferedInTerm, db.Model):
    """ A section (group) of a course, where students enroll """
    __tablename__ = 'course_sections'
    __table_args__ = (
        # Two sections of a course never share their code: the same number in the same year, term,
        # and campus code, also if they show different repos that have the course, since the work of
        # their students is kept by the name of the course and that code (#176)
        db.UniqueConstraint('course_name', *SECTION_CODE_FIELDS,
            name='course_sections_number_key'),
        db.UniqueConstraint('offered_course_id', *SECTION_CODE_FIELDS,
            name='course_sections_offered_number_key'),
        db.CheckConstraint('(course_id IS NULL) = (commit IS NULL)',
            name='course_sections_course_check'),
        db.CheckConstraint('(offer_id IS NULL) = (offered_course_id IS NULL)',
            name='course_sections_offer_check'),
        # Only the units offer sections without a repo
        db.CheckConstraint('course_id IS NOT NULL OR offer_id IS NOT NULL',
            name='course_sections_origin_check'),
        db.CheckConstraint(f"kind = '{REGULAR}' OR offer_id IS NOT NULL",
            name='course_sections_kind_check'),
        # The study plans tell who enrolls by themselves in the ones of the units (enrolls_by_plan)
        db.CheckConstraint(f"offer_id IS NULL OR kind <> '{REGULAR}'"
            ' OR (NOT self_enroll AND password IS NULL)', name='course_sections_enrollment_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The course of the repo that the section shows, or None in one of an offer whose professors
    # chose no repo (courses/section_repository.py). Deleting the course (its repo or its user)
    # deletes the sections that no unit offers; the others lose it before (admin.py)
    course_id = db.Column(db.Integer, db.ForeignKey('repo_courses.id', ondelete='CASCADE'),
        index=True)
    # Its name, which is the same course in every repo that has it, copied by take_name(), or the
    # one of the course of the offer without a repo (InstitutionCourse.section_name()). With the
    # code of the section it finds the work of its students, so it never changes once they have some
    course_name = db.Column(db.String(64), nullable=False)
    # A key of DURATIONS, and its weeks, None if indefinite
    duration = db.Column(db.String(16), nullable=False)
    weeks = db.Column(db.Integer)
    # NO_YEAR (0) for a section without year
    year = db.Column(db.Integer, nullable=False)
    # One of TERMS, or empty
    term = db.Column(db.String(3), nullable=False, default='')
    # Campus (recinto) of the section, a place, not a unit that offers it (OfferedByUnits), or empty
    campus = db.Column(db.String(MAX_CAMPUS_LENGTH), nullable=False, default='')
    # Code of the campus in the institution, part of the code of the section, 0 without code. Not
    # null, because unique constraints take nulls as different values
    campus_code = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    # Number of the section in the term, shown with 3 digits, e.g. 001
    number = db.Column(db.Integer, nullable=False)
    # A key of MODALITIES
    modality = db.Column(db.String(16), nullable=False)
    # Whether a professor saved the settings of the section. Until then, the one of an offer has the
    # dates of the offer, and its students do not enroll by themselves
    configured = db.Column(db.Boolean, nullable=False, default=True, server_default='true')
    # Methods of enrollment, which do not exclude each other: students enroll themselves, with
    # the password if it has one, or the professor enrolls them. The first one is never of a section
    # where the students of the study plans with its course enroll (enrolls_by_plan)
    self_enroll = db.Column(db.Boolean, nullable=False, default=True)
    # Password of self-enrollment, or None for a section without password. It is not a hash, as the
    # ones of the users, because a whole class shares it, and its professor sees it in the form of
    # the section (#240)
    password = db.Column(db.String(256))
    manual_enroll = db.Column(db.Boolean, nullable=False, default=False)
    # Cost in the currency, 0 if free. Payments are not implemented yet
    cost = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    currency = db.Column(db.String(3), nullable=False)
    # Commit of the course repo that the section shows, None without a repo
    commit = db.Column(db.String(64))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    # How its professors grade its students. A scheme is not deleted with a section while other ones
    # use it (remove_unused() of courses/scheme_tree.py)
    assessment_scheme_id = db.Column(db.Integer, db.ForeignKey('assessment_schemes.id'),
        nullable=False)
    course = db.relationship('RepoCourse', back_populates='sections')
    assessment_scheme = db.relationship(AssessmentScheme, foreign_keys=[assessment_scheme_id])

    def __init__(self, **kwargs):
        """ A section with the given values, and an assessment scheme of its own with the defaults
        unless they give one: without a repo, its exercises and concepts weigh nothing """
        super().__init__(**kwargs)
        if self.assessment_scheme is None and self.assessment_scheme_id is None:
            self.assessment_scheme = AssessmentScheme() if self.course is not None \
                else AssessmentScheme(weights=NO_WEIGHTS)
        if self.assessment_scheme is not None and self.assessment_scheme.id is None:
            self.assessment_scheme.owner_section = self

    @db.validates('course')
    def take_name(self, _key: str, course: RepoCourse | None) -> RepoCourse | None:
        """ Copy the name of the course when the section takes it, which stays if the section loses
        its repo. Set course, never course_id """
        if course is not None:
            self.course_name = course.name
        return course

    @staticmethod
    def lock(section_id: int, shared: bool = False):
        """ Make the other requests that lock the section wait until this one ends, e.g. a
        professor configures it while its unit deletes it. The ones that only need that nobody
        configures it meanwhile, e.g. the ones that store a grade of its assessment scheme, share
        the lock, and do not wait for each other. Call it before reading the section, but after
        locking the units (UnitAccess.for_change()), if the request does, always in the same
        order """
        if is_id(section_id):
            db.session.execute(db.select(CourseSection.id).filter_by(id=section_id)
                .with_for_update(read=shared))

    @staticmethod
    def find(section_id: int) -> 'CourseSection | None':
        """ Return the section of the given id, or None. Ids out of the range of the column are
        None, instead of an error of the database (#178), and so is a section of an offer in
        preparation, which only its unit finds (OfferedSection.find()) """
        section = db.session.get(CourseSection, section_id) if is_id(section_id) else None
        return section if section is not None and section.is_shown() else None

    @staticmethod
    def order() -> tuple:
        """ Return the order of the sections in the lists: by course, and the newest terms first,
        with the ones of each institution, and of each main unit, together """
        institution_name = (db.select(AcademicUnit.name)
            .where(AcademicUnit.id == CourseSection.institution_id).scalar_subquery())
        unit_name = (db.select(AcademicUnit.name).join(SectionUnit)
            .where(SectionUnit.section_id == CourseSection.id, SectionUnit.position == 0)
            .scalar_subquery())
        return (CourseSection.course_name, CourseSection.year.desc(), CourseSection.term.desc(),
            institution_name, unit_name, CourseSection.campus, CourseSection.campus_code,
            CourseSection.number)

    @staticmethod
    def taught_by(user_id: int, courses: list = None, student_id: int = None) -> list:
        """ Return the sections whose professors have the user, whoever owns the repo that they
        show, also of hidden courses, or only the ones of the courses of the given names, or where
        the student of the given id is or was enrolled, but not the ones that they withdrew
        from """
        query = db.select(CourseSection).options(*CourseSection.card_options()).where(
            CourseSection.id.in_(taught_ids(user_id)))
        if courses is not None:
            query = query.where(CourseSection.course_name.in_(courses))
        if student_id is not None:
            query = query.join(Enrollment, Enrollment.section_id == CourseSection.id).where(
                Enrollment.user_id == student_id, Enrollment.is_active())
        return db.session.scalars(query.order_by(*CourseSection.order())).all()

    @staticmethod
    def available_to(user_id: int, condition) -> list:
        """ Return the open sections that the user finds to enroll in, the ones that meet the SQL
        condition (Admission.condition() of students/admission.py): not the ones that another
        section of their course where they are enrolled excludes, nor that one """
        enrolled = collections.defaultdict(list)
        for section in Enrollment.sections_of(user_id):
            enrolled[section.course_name].append(section)
        open_sections = db.session.scalars(db.select(CourseSection)
            .options(*CourseSection.card_options()).where(CourseSection.open_condition(), condition)
            .order_by(*CourseSection.order())).all()
        return [section for section in open_sections
            if not any(section.excludes(other) for other in enrolled[section.course_name])]

    @staticmethod
    def card_options() -> tuple:
        """ Return the options of a query of sections that load, for all of them at once, what
        their cards of the home page show: their lessons, the careers that they are reserved for,
        and the professors of the ones without a repo """
        return (selectinload(CourseSection.lessons), selectinload(CourseSection.reserved_degrees),
            selectinload(CourseSection.professor_links).joinedload(SectionProfessor.user))

    @staticmethod
    def open_condition():
        """ Return the SQL condition of the sections where users may enroll themselves: the ones
        that did not end, with self-enrollment, or for the students of the study plans with their
        course (enrolls_by_plan), once a professor configured them. Not everybody may enroll in
        them (students/admission.py) """
        by_plan = db.and_(CourseSection.offer_id.is_not(None), CourseSection.kind == REGULAR)
        return db.and_(db.or_(CourseSection.self_enroll.is_(True), by_plan),
            CourseSection.configured.is_(True),
            CourseSection.ongoing_condition(), CourseSection.shown_condition())

    @staticmethod
    def ongoing_condition():
        """ Return the SQL condition of the sections that did not end (has_ended()): before their
        end date and archive date, if any """
        date = today()
        return db.and_(
            db.or_(CourseSection.end_date.is_(None), CourseSection.end_date >= date),
            db.or_(CourseSection.archive_date.is_(None), CourseSection.archive_date > date))

    @staticmethod
    def count(course_id: int) -> int:
        """ Return the number of sections of the course that its professors offered, without the
        ones of the units, which decide how many there are (MAX_SECTIONS_PER_COURSE) """
        return db.session.scalar(db.select(db.func.count()).select_from(CourseSection)
            .where(CourseSection.course_id == course_id, CourseSection.offer_id.is_(None)))

    @staticmethod
    def shows_commit(repo_id: int, commit: str) -> bool:
        """ True if a section of a course of the repo shows the commit, so its clone keeps it """
        return db.session.scalar(db.select(CourseSection.id).join(RepoCourse)
            .where(RepoCourse.repo_id == repo_id, CourseSection.commit == commit)
            .limit(1)) is not None

    @staticmethod
    def student_counts(sections: list) -> dict:
        """ Return the number of students enrolled in each section, as {section id: number} """
        ids = [section.id for section in sections]
        if not ids:
            return {}
        rows = db.session.execute(db.select(Enrollment.section_id, db.func.count())
            .where(Enrollment.section_id.in_(ids), Enrollment.is_active())
            .group_by(Enrollment.section_id))
        return dict(rows.all())

    def is_open(self) -> bool:
        """ True if users may enroll themselves in the section now (see open_condition()) """
        return bool((self.self_enroll or self.enrolls_by_plan) and self.configured
            and not self.has_ended() and self.is_shown())

    def is_indefinite(self) -> bool:
        """ True if the section is of indefinite duration, which students join at any time, also
        while they take another section of the course (excludes()) """
        return self.duration == INDEFINITE

    def excludes(self, other: 'CourseSection') -> bool:
        """ True if nobody is a student of both sections of a course: they overlap, and both are
        indefinite, or none is. So a student of an indefinite section may take the one of a term
        too, but not two of the same kind at once. A section that was closed early excludes only
        itself, though both share the days before that """
        return self == other or (self.is_indefinite() == other.is_indefinite()
            and self.overlaps(other) and not self.closed_early() and not other.closed_early())

    def place(self) -> str:
        """ Return the units of the section, its institution, and its campus, e.g. 'ECCI, EIE, UCR,
        Sede Rodrigo Facio' """
        names = [unit.short_name() for unit in self.offering_units()]
        return ', '.join([*names, self.campus] if self.campus else names)

    def check_password(self, password: str) -> bool:
        """ True if the section has no password, or the given one is its password. They are compared
        in constant time, as bytes, since compare_digest() refuses texts that are not ASCII """
        return (self.password is None
            or hmac.compare_digest(self.password.encode(), (password or '').encode()))

    def padded_number(self) -> str:
        """ Return the number of the section with 3 digits, e.g. 001. Its code is another value
        (see section_code()) """
        return f'{self.number:03d}'

    def period(self) -> str:
        """ Return the year and term of the section, e.g. 2026-I, 2026 without term, I without
        year, or an empty text without both """
        return period_name(self.year, self.term)

    def values(self) -> dict:
        """ Return the fields of the section that the professor fills in its form, for the
        activity log, with dates as text, and whether it has a password, never the password """
        values = { name: getattr(self, name) for name in SECTION_FIELDS }
        values.update({ name: value.isoformat() for name, value in values.items()
            if isinstance(value, datetime.date) })
        values['cost'] = str(self.cost)
        values['password'] = self.password is not None
        return values

def taught_ids(user_id: int):
    """ Return the query of the ids of the sections that the user of the given id teaches: the ones
    whose professors have them, without the ones of the offers in preparation """
    return assigned_ids(user_id).join(CourseSection,
        CourseSection.id == SectionProfessor.section_id).where(CourseSection.shown_condition())

def expected_end(start):
    """ Return the SQL expression of the day when a section without an end date, which nobody
    configured, ends if it starts on the given one: twice its weeks later, when the form of a
    section suggests to archive it, or null for the ones of indefinite duration """
    return start + 14 * db.func.coalesce(CourseSection.weeks,
        db.case(DURATION_WEEKS, value=CourseSection.duration))

def current_professors(condition):
    """ Return the query of the ids of the professors of the sections that meet the SQL condition
    and have not ended. The sections that nobody configured have no end date: they end some weeks
    after they start (expected_end()), or with their year if the unit did not tell when they start.
    The third term of a year is often in the first months of the next one. The ones of indefinite
    duration, or without a year, do not end """
    date = today()
    in_year = db.or_(CourseSection.year >= date.year, CourseSection.year == NO_YEAR,
        db.and_(CourseSection.year == date.year - 1, CourseSection.term == TERMS[-1]))
    in_term = db.or_(CourseSection.duration == INDEFINITE,
        expected_end(CourseSection.start_date) >= date,
        db.and_(CourseSection.start_date.is_(None), in_year))
    return db.select(SectionProfessor.user_id).join(CourseSection,
        CourseSection.id == SectionProfessor.section_id).where(condition,
            CourseSection.shown_condition(), CourseSection.ongoing_condition(),
            db.or_(CourseSection.configured.is_(True), in_term)).distinct()

def current_section(sections: list) -> CourseSection | None:
    """ Return the current section of the given ones of a course, where a user is enrolled: the
    last one that started, also after its end date, since its students may still solve the final
    exercises until the next one starts, or else the first one that will start, or None without
    sections. A section that was closed early (#97) does not hide the one where its students went
    on, of the same kind, which lasts longer, though it did not start later. Who takes an
    indefinite section and another one has two (courses/student_sections.py) """
    started = [section for section in sections if section.has_started()]
    started = [section for section in started if not (section.closed_early()
        and any(other.is_indefinite() == section.is_indefinite() and other.outlasts(section)
            for other in started))]
    if started:
        return max(started, key=lambda section: (section.start_date or datetime.date.min,
            section.id))
    return min(sections, key=lambda section: (section.start_date, section.id), default=None)

def section_code(section: CourseSection) -> str:
    """ Return the code of the section, e.g. 2026b11002 (see TERM_LETTERS) """
    return (f'{section.year:04d}{TERM_LETTERS.get(section.term, NO_TERM_LETTER)}'
        f'{section.campus_code:02d}{section.number:03d}')

def newest_section(condition) -> CourseSection | None:
    """ Return the last section offered of the ones that meet the SQL condition, or None """
    return db.session.scalar(db.select(CourseSection).where(condition)
        .order_by(CourseSection.id.desc()).limit(1))

def newest_open_section(name: str, commit: str = None) -> CourseSection | None:
    """ Return the last section offered of the open ones of the course of the given name, or of
    the ones of them that show the commit, to show its card to users who may enroll, or None """
    if not is_course_name(name):
        return None
    return newest_section(db.and_(CourseSection.course_name == name,
        CourseSection.open_condition(), CourseSection.commit == commit if commit else db.true()))

def course_sections(name: str, professor_id: int = None) -> list:
    """ Return the sections of the course of the given name, whatever repo they show, or only the
    ones that the professor of the given id teaches, the newest terms first, by their numbers """
    if not is_course_name(name):
        return []
    query = (db.select(CourseSection).options(joinedload(CourseSection.course))
        .where(CourseSection.course_name == name, CourseSection.shown_condition()))
    if professor_id is not None:
        query = query.where(CourseSection.id.in_(taught_ids(professor_id)))
    return db.session.scalars(query.order_by(CourseSection.year.desc(), CourseSection.term.desc(),
        CourseSection.number, CourseSection.campus_code)).all()

def sections_of_others(owner_id: int) -> list:
    """ Return the sections with the courses of the repos of the given user that somebody else
    teaches, also with them, or that nobody teaches until their unit tells who. Deleting the user
    would delete them, or leave their students without the contents of the course """
    others = db.select(SectionProfessor.section_id).where(SectionProfessor.user_id != owner_id)
    return db.session.scalars(db.select(CourseSection).join(RepoCourse).join(ProfessorRepo)
        .where(ProfessorRepo.user_id == owner_id, db.or_(CourseSection.id.in_(others),
            CourseSection.id.not_in(assigned_ids(owner_id))))
        .order_by(*CourseSection.order())).all()

def offered_with_repos_of(owner_id: int) -> list:
    """ Return the sections of the offers of the units that show a repo of the given user """
    return db.session.scalars(db.select(CourseSection).join(RepoCourse).join(ProfessorRepo)
        .where(ProfessorRepo.user_id == owner_id, CourseSection.offer_id.is_not(None))
        .order_by(*CourseSection.order())).all()

def unit_section_counts() -> dict:
    """ Return the number of sections of each institution, and the one of the sections that each
    academic unit offers, not the units inside it, as {unit id: number}, without the ones that have
    none. A section that several units offer counts in each of them, but once in its institution.
    The ones of an offer in preparation are only in the offer """
    institutions = (db.select(CourseSection.institution_id, db.func.count())
        .where(CourseSection.institution_id.is_not(None), CourseSection.shown_condition())
        .group_by(CourseSection.institution_id))
    units = (db.select(SectionUnit.unit_id, db.func.count()).join(CourseSection)
        .where(CourseSection.shown_condition()).group_by(SectionUnit.unit_id))
    return { unit_id: count for query in (institutions, units)
        for unit_id, count in db.session.execute(query) }

def section_labels(sections: list) -> dict:
    """ Return the shortest label that tells each of the given sections of a course from the others,
    as {id: label}: its number, e.g. 001, or its code if another one has the same number, e.g.
    2026b11001 """
    counts = collections.Counter(section.number for section in sections)
    return { section.id: section.padded_number() if counts[section.number] == 1
        else section_code(section) for section in sections }

def section_numbers(sections: list) -> str:
    """ Return the numbers of the sections for a message, e.g. 001, 003, or their codes if two of
    them have the same number, in different campuses """
    return ', '.join(section_labels(sections).values())

def version_args(version: CourseSection | RepoCourse | None) -> dict:
    """ Return the parameters of the URL that choose the version of a course (with_version()): the
    one that a section shows, or the last pull of a repo that has the course """
    if version is None:
        return {}
    return ({ 'section': version.id } if isinstance(version, CourseSection)
        else { 'repo': version.repo_id })

def with_version(url: str, version: CourseSection | RepoCourse | None) -> str:
    """ Return the URL of a course, or of a problem or page of it, with the version that a
    professor or an administrator chose in the course page (CourseController.chosen_version()), a
    section or the last pull of a repo, so it shows that version, and its links come back to it,
    or the same URL without version """
    return f'{url}?{urllib.parse.urlencode(version_args(version))}' if version else url

def taken_numbers(name: str, section: CourseSection, numbers: list) -> list:
    """ Return the numbers of the given ones that the sections of the course of the given name have
    in the year, term, and campus code of the section, which would give them the same code """
    return db.session.scalars(db.select(CourseSection.number).where(
        CourseSection.course_name == name, CourseSection.year == section.year,
        CourseSection.term == section.term, CourseSection.campus_code == section.campus_code,
        CourseSection.number.in_(numbers)).order_by(CourseSection.number)).all()

# Fields of a section that its form fills, in the order of the form
SECTION_FIELDS = ('duration', 'weeks', 'year', 'term', 'start_date', 'end_date', 'archive_date',
    'institution_id', 'unit_ids', 'campus', 'campus_code', 'number', 'modality', 'self_enroll',
    'manual_enroll', 'cost', 'currency')

def repo_commits(repo_id: int) -> list:
    """ Return the commits that the sections of the courses of the repo show, sorted """
    return db.session.scalars(db.select(CourseSection.commit).join(RepoCourse)
        .where(RepoCourse.repo_id == repo_id).distinct().order_by(CourseSection.commit)).all()

class Enrollment(db.Model):
    """ A student enrolled in a section, kept after the section ends. A user may be enrolled in
    several sections of a course, one after the other, or in an indefinite one and another one at
    once (find_overlap()). The row of who withdrew from the section stays, only for its professor,
    who sees when: they are not a student of it, so every query of the students of a section asks
    for is_active() """
    __tablename__ = 'enrollments'
    __table_args__ = (db.UniqueConstraint('user_id', 'section_id'),)
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the user or the section, e.g. with its course, deletes their enrollments
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        nullable=False, index=True)
    # The type of enrollment in the class list of the professor, e.g. Inclusión, as the institution
    # writes it, or empty. VygOJ only shows it (courses/class_list.py)
    enrollment_type = db.Column(db.String(MAX_TYPE_LENGTH), nullable=False, default='',
        server_default='')
    # The code of the student in the institution of the section, e.g. their carné in the University
    # of Costa Rica, as the class list tells it, or empty. It is of the enrollment, not of the user,
    # who has another one in each institution. Personal data, only for the professor: never log it
    student_code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False, default='',
        server_default='')
    enrolled_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    # When the student last chose to see this section instead of the other one of the course that
    # they take at once (courses/student_sections.py), or None if they never did
    entered_at = db.Column(db.DateTime(timezone=True))
    # Whether the student enrolled by themselves, and then they may withdraw too. Only the professor
    # withdraws the ones that the professor added, since the institution enrolled them
    self_enrolled = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    # When the student withdrew, or None while they are enrolled, and whether they did it by
    # themselves, instead of the professor
    withdrawn_at = db.Column(db.DateTime(timezone=True))
    self_withdrawn = db.Column(db.Boolean, nullable=False, default=False, server_default='false')
    section = db.relationship(CourseSection)

    @staticmethod
    def is_active():
        """ Return the SQL condition of the students of the sections, without the ones who
        withdrew """
        return Enrollment.withdrawn_at.is_(None)

    @staticmethod
    def find(section: CourseSection, user_id: int) -> 'Enrollment | None':
        """ Return the enrollment of the user in the section, or None if they are not a student of
        it, or withdrew """
        return db.session.scalar(db.select(Enrollment).where(Enrollment.is_active())
            .filter_by(section_id=section.id, user_id=user_id))

    @staticmethod
    def of_user(user_id: int, name: str = None) -> list:
        """ Return the enrollments of the user with their sections, also the ones that ended, of
        every course or only of the one of the given name, in the order of the sections """
        query = (db.select(Enrollment).join(Enrollment.section)
            .options(contains_eager(Enrollment.section).selectinload(CourseSection.lessons))
            .where(Enrollment.user_id == user_id, Enrollment.is_active()))
        if name is not None:
            query = query.where(CourseSection.course_name == name)
        return db.session.scalars(query.order_by(*CourseSection.order())).all()

    @staticmethod
    def sections_of(user_id: int, name: str = None) -> list:
        """ Return the sections where the user is or was enrolled, as of_user() """
        return [enrollment.section for enrollment in Enrollment.of_user(user_id, name)]

    @staticmethod
    def exists(section: CourseSection, user_id: int) -> bool:
        """ True if the user is enrolled in the section, also if they take its course again in
        another one now """
        return Enrollment.find(section, user_id) is not None

    @staticmethod
    def find_overlap(section: CourseSection, user_id: int) -> CourseSection | None:
        """ Return the section that stops the user from enrolling in the given one: the given one if
        they are enrolled in it already, or else another one of its course where they are enrolled
        that excludes it (CourseSection.excludes()), or None if they may enroll """
        overlapping = [other for other in Enrollment.sections_of(user_id, section.course_name)
            if other.excludes(section)]
        return section if section in overlapping else next(iter(overlapping), None)

    @staticmethod
    def add(section: CourseSection, user_id: int, **fields) -> bool:
        """ Enroll the user in the section, with the given fields of the enrollment
        (self_enrolled, and the ones of the list of the professor), also again after they withdrew,
        and commit the changes of the session. Return False, after a rollback, if they may not
        (find_overlap()), also because of another request meanwhile, e.g. a double click: the
        requests that enroll the same user wait for each other, since the database does not check
        the periods of the sections, or because somebody deleted the section """
        db.session.execute(db.select(User.id).filter_by(id=user_id)
            .with_for_update(key_share=True))
        if Enrollment.find_overlap(section, user_id):
            db.session.rollback()
            return False
        withdrawn = db.session.scalar(db.select(Enrollment)
            .filter_by(section_id=section.id, user_id=user_id))
        if withdrawn is None:
            db.session.add(Enrollment(user_id=user_id, section_id=section.id, **fields))
        else:
            withdrawn.enroll_again(**fields)
        return commit_unique()

    def enroll_again(self, self_enrolled: bool = False, **listed):
        """ Enroll again the student who withdrew. What the list of the professor told of them
        stays, unless a new one (listed) tells something else """
        self.self_enrolled, self.enrolled_at = self_enrolled, now()
        self.withdrawn_at, self.self_withdrawn, self.entered_at = None, False, None
        for name, value in listed.items():
            if value:
                setattr(self, name, value)

    def withdraw(self, by_themselves: bool):
        """ Withdraw the student from the section, by themselves or by its professor. Their
        grades, answers, and solutions stay, by the code of the section """
        self.withdrawn_at, self.self_withdrawn = now(), by_themselves

    @staticmethod
    def course_counts(condition) -> dict:
        """ Return the number of students of each course in the sections that meet the given SQL
        condition, as {(id of the RepoCourse, or None without a repo, name of the course): number}.
        The ones who took the course in several of them count once """
        rows = db.session.execute(db.select(CourseSection.course_id, CourseSection.course_name,
            db.func.count(Enrollment.user_id.distinct())).join(Enrollment)
            .where(condition, Enrollment.is_active())
            .group_by(CourseSection.course_id, CourseSection.course_name))
        return { (course_id, name): count for course_id, name, count in rows }
