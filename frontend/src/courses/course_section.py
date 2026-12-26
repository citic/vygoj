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
have not passed, and users enroll in them from their start date """

import collections
import datetime
import hmac

from flask_babel import lazy_gettext
from sqlalchemy.orm import contains_eager

from db import commit_unique, db, is_id
from courses.assessment_scheme import AssessmentScheme
from courses.class_list import MAX_CODE_LENGTH, MAX_TYPE_LENGTH
from courses.repo_course import RepoCourse, now
from courses.section_calendar import today
from courses.section_unit import OfferedByUnits, SectionUnit
from repos.professor_repo import ProfessorRepo
from units.academic_unit import AcademicUnit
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
# Range of the codes of the campuses, e.g. 11 for Sede Rodrigo Facio. 0 is a section without code
MIN_CAMPUS_CODE, MAX_CAMPUS_CODE = 0, 99
# Code of a section: its year (0000 without year), the letter of its term (x without term), the code
# of its campus (00 without code), and its number, e.g. 2026b11002 is section 002 of the second term
# of 2026 in campus 11. It names the folders of the solutions of the students of the section in
# their student repos, so it never changes while the section has students (SECTION_CODE_FIELDS).
# repos/student_repo.py checks it (SECTION_CODE_PATTERN) before it becomes a ref or a path
TERM_LETTERS = { 'I': 'a', 'II': 'b', 'III': 'c' }
NO_TERM_LETTER = 'x'
SECTION_CODE_FIELDS = ('year', 'term', 'campus_code', 'number')
# Code of the solutions of the users who run the problems of a course without being enrolled in it:
# its professor and administrators. Sections are numbered from 001, so no section has it
NO_SECTION_CODE = '0000x00000'
# Longest campus name, and largest cost (the column has 12 digits, 2 of them decimals)
MAX_CAMPUS_LENGTH = 64
MAX_COST = 10 ** 10 - 1
# Sections that a course may have, so a professor cannot fill the database nor the clone with refs
# of commits (repos/professor_repo.py)
MAX_SECTIONS_PER_COURSE = 100

class CourseSection(OfferedByUnits, db.Model):
    """ A section (group) of a course, where students enroll """
    __tablename__ = 'course_sections'
    # Two sections of a course never share their code: the same number in the same year, term,
    # and campus code
    __table_args__ = (db.UniqueConstraint('course_id', *SECTION_CODE_FIELDS,
        name='course_sections_number_key'),)
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the course (its repo or its user) deletes its sections
    course_id = db.Column(db.Integer, db.ForeignKey('repo_courses.id', ondelete='CASCADE'),
        nullable=False)
    # A key of DURATIONS, and its weeks, None if indefinite
    duration = db.Column(db.String(16), nullable=False)
    weeks = db.Column(db.Integer)
    # NO_YEAR (0) for a section without year
    year = db.Column(db.Integer, nullable=False)
    # One of TERMS, or empty
    term = db.Column(db.String(3), nullable=False, default='')
    # The form of the section requires the start date, null only in the sections made before it did.
    # The other dates are optional: without an end date, the section is available forever
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    archive_date = db.Column(db.Date)
    # Campus (recinto) of the section, a place, not a unit that offers it (OfferedByUnits), or empty
    campus = db.Column(db.String(MAX_CAMPUS_LENGTH), nullable=False, default='')
    # Code of the campus in the institution, part of the code of the section, 0 without code. Not
    # null, because unique constraints take nulls as different values
    campus_code = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    # Number of the section in the term, shown with 3 digits, e.g. 001
    number = db.Column(db.Integer, nullable=False)
    # A key of MODALITIES
    modality = db.Column(db.String(16), nullable=False)
    # Methods of enrollment, which do not exclude each other: students enroll themselves, with
    # the password if it has one, or the professor enrolls them
    self_enroll = db.Column(db.Boolean, nullable=False, default=True)
    # Password of self-enrollment, or None for a section without password. It is not a hash, as the
    # ones of the users, because a whole class shares it, and its professor sees it in the form of
    # the section (#240)
    password = db.Column(db.String(256))
    manual_enroll = db.Column(db.Boolean, nullable=False, default=False)
    # Cost in the currency, 0 if free. Payments are not implemented yet
    cost = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    currency = db.Column(db.String(3), nullable=False)
    # Commit of the course repo that the section shows
    commit = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    # How its professor grades its students. A scheme is deleted with its course, not with a
    # section, since other sections may use it too
    assessment_scheme_id = db.Column(db.Integer, db.ForeignKey('assessment_schemes.id'),
        nullable=False)
    course = db.relationship('RepoCourse', back_populates='sections')
    assessment_scheme = db.relationship(AssessmentScheme, foreign_keys=[assessment_scheme_id])

    def __init__(self, **kwargs):
        """ A section with the given values, and an assessment scheme of its own with the defaults
        unless they give one """
        super().__init__(**kwargs)
        if self.assessment_scheme is None and self.assessment_scheme_id is None:
            self.assessment_scheme = AssessmentScheme(course_id=self.course_id)
        if self.assessment_scheme is not None and self.assessment_scheme.id is None:
            self.assessment_scheme.owner_section = self

    @staticmethod
    def find(section_id: int) -> 'CourseSection | None':
        """ Return the section of the given id, or None. Ids out of the range of the column are
        None, instead of an error of the database (#178) """
        if not is_id(section_id):
            return None
        return db.session.get(CourseSection, section_id)

    @staticmethod
    def order() -> tuple:
        """ Return the order of the sections in the lists: by course, and the newest terms first,
        with the ones of each institution, and of each main unit, together """
        institution_name = (db.select(AcademicUnit.name)
            .where(AcademicUnit.id == CourseSection.institution_id).scalar_subquery())
        unit_name = (db.select(AcademicUnit.name).join(SectionUnit)
            .where(SectionUnit.section_id == CourseSection.id, SectionUnit.position == 0)
            .scalar_subquery())
        return (RepoCourse.name, CourseSection.year.desc(), CourseSection.term.desc(),
            institution_name, unit_name, CourseSection.campus, CourseSection.campus_code,
            CourseSection.number)

    @staticmethod
    def taught_by(user_id: int, courses: list = None, student_id: int = None) -> list:
        """ Return the sections of the courses of the repos of the user, also of hidden courses, or
        only the ones of the courses of the given names, or where the student of the given id is or
        was enrolled """
        query = db.select(CourseSection).join(RepoCourse).join(ProfessorRepo).where(
            ProfessorRepo.user_id == user_id)
        if courses is not None:
            query = query.where(RepoCourse.name.in_(courses))
        if student_id is not None:
            query = query.join(Enrollment, Enrollment.section_id == CourseSection.id).where(
                Enrollment.user_id == student_id)
        return db.session.scalars(query.order_by(*CourseSection.order())).all()

    @staticmethod
    def available_to(user_id: int) -> list:
        """ Return the open sections where the user may enroll: not the ones that another section of
        their course where they are enrolled excludes, nor that one """
        enrolled = collections.defaultdict(list)
        for section in Enrollment.sections_of(user_id):
            enrolled[section.course_id].append(section)
        open_sections = db.session.scalars(db.select(CourseSection).join(RepoCourse)
            .where(CourseSection.open_condition()).order_by(*CourseSection.order())).all()
        return [section for section in open_sections
            if not any(section.excludes(other) for other in enrolled[section.course_id])]

    @staticmethod
    def open_condition():
        """ Return the SQL condition of the sections where users may enroll themselves: with
        self-enrollment, before their end date and archive date, if any """
        date = today()
        return db.and_(CourseSection.self_enroll.is_(True),
            db.or_(CourseSection.end_date.is_(None), CourseSection.end_date >= date),
            db.or_(CourseSection.archive_date.is_(None), CourseSection.archive_date > date))

    @staticmethod
    def newest(course_id: int, open_only: bool) -> 'CourseSection | None':
        """ Return the last section offered of the course, or of its open ones if open_only, e.g.
        to show the card of the course to users who are not enrolled in it """
        query = db.select(CourseSection).where(CourseSection.course_id == course_id)
        if open_only:
            query = query.where(CourseSection.open_condition())
        return db.session.scalar(query.order_by(CourseSection.id.desc()).limit(1))

    @staticmethod
    def count(course_id: int) -> int:
        """ Return the number of sections of the course """
        return db.session.scalar(db.select(db.func.count()).select_from(CourseSection)
            .where(CourseSection.course_id == course_id))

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
            .where(Enrollment.section_id.in_(ids)).group_by(Enrollment.section_id))
        return dict(rows.all())

    def is_open(self) -> bool:
        """ True if users may enroll themselves in the section now (see open_condition()) """
        date = today()
        return bool(self.self_enroll and (self.end_date is None or self.end_date >= date)
            and (self.archive_date is None or self.archive_date > date))

    def has_started(self) -> bool:
        """ True if the start date of the section, if any, has come, so users may enroll """
        return self.start_date is None or self.start_date <= today()

    def has_ended(self) -> bool:
        """ True if the last day of the lessons of the section, if any, has passed """
        return self.end_date is not None and self.end_date < today()

    def is_indefinite(self) -> bool:
        """ True if the section is of indefinite duration, which students join at any time, also
        while they take another section of the course (excludes()) """
        return self.duration == INDEFINITE

    def overlaps(self, other: 'CourseSection') -> bool:
        """ True if the periods of both sections share a day. A period goes from the start date to
        the end date, the end of the lessons, not to the archive date, which is often months later,
        when the students who repeat the course are in their new section. A section without a start
        date started always, and one without an end date never ends. A section overlaps with
        itself """
        return all(first.start_date is None or last.end_date is None
            or first.start_date <= last.end_date for first, last in ((self, other), (other, self)))

    def excludes(self, other: 'CourseSection') -> bool:
        """ True if nobody is a student of both sections of a course: they overlap, and both are
        indefinite, or none is. So a student of an indefinite section may take the one of a term
        too, but not two of the same kind at once. A section excludes itself """
        return self.is_indefinite() == other.is_indefinite() and self.overlaps(other)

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
        return '-'.join(part for part in (str(self.year) if self.year else '', self.term) if part)

    def values(self) -> dict:
        """ Return the fields of the section that the professor fills in its form, for the
        activity log, with dates as text, and whether it has a password, never the password """
        values = { name: getattr(self, name) for name in SECTION_FIELDS }
        values.update({ name: value.isoformat() for name, value in values.items()
            if isinstance(value, datetime.date) })
        values['cost'] = str(self.cost)
        values['password'] = self.password is not None
        return values

def current_section(sections: list) -> CourseSection | None:
    """ Return the current section of the given ones of a course, where a user is enrolled: the
    last one that started, also after its end date, since its students may still solve the final
    exercises until the next one starts, or else the first one that will start, or None without
    sections. Who takes an indefinite section and another one has two (courses/student_sections.py)
    """
    started = [section for section in sections if section.has_started()]
    if started:
        return max(started, key=lambda section: (section.start_date or datetime.date.min,
            section.id))
    return min(sections, key=lambda section: (section.start_date, section.id), default=None)

def hides_drafts(code: str) -> bool:
    """ Return whether the user whose solutions are in the section of the given code
    (CourseController.find_course_version()) does not see the drafts: the students of a section,
    but not the professor of the course nor the administrators, who are not enrolled in it """
    return code != NO_SECTION_CODE

def section_code(section: CourseSection) -> str:
    """ Return the code of the section, e.g. 2026b11002 (see TERM_LETTERS) """
    return (f'{section.year:04d}{TERM_LETTERS.get(section.term, NO_TERM_LETTER)}'
        f'{section.campus_code:02d}{section.number:03d}')

def course_sections(course_id: int) -> list:
    """ Return the sections of the course, the newest terms first, by their numbers """
    return db.session.scalars(db.select(CourseSection).where(CourseSection.course_id == course_id)
        .order_by(CourseSection.year.desc(), CourseSection.term.desc(), CourseSection.number,
            CourseSection.campus_code)).all()

def commit_section(course_id: int, commit: str) -> CourseSection | None:
    """ Return a section of the course of the given id that shows the given commit, any of them
    since all show the same version, or None """
    return db.session.scalar(db.select(CourseSection).filter_by(course_id=course_id,
        commit=commit).order_by(CourseSection.id).limit(1))

def unit_section_counts() -> dict:
    """ Return the number of sections of each institution, and the one of the sections that each
    academic unit offers, not the units inside it, as {unit id: number}, without the ones that have
    none. A section that several units offer counts in each of them, but once in its institution """
    institutions = (db.select(CourseSection.institution_id, db.func.count())
        .where(CourseSection.institution_id.is_not(None)).group_by(CourseSection.institution_id))
    units = db.select(SectionUnit.unit_id, db.func.count()).group_by(SectionUnit.unit_id)
    return { unit_id: count for query in (institutions, units)
        for unit_id, count in db.session.execute(query) }

def section_labels(sections: list) -> dict:
    """ Return the shortest label that tells each of the given sections of a course from the others,
    as {id: label}: its number, e.g. 001, or its code if another one has the same number, e.g.
    2026b11001 """
    counts = collections.Counter(section.number for section in sections)
    return { section.id: section.padded_number() if counts[section.number] == 1
        else section_code(section) for section in sections }

def with_section(url: str, section: CourseSection | None) -> str:
    """ Return the URL of a course, or of a problem or page of it, with the section that its
    professor or an administrator chose in the course page (CourseController.chosen_section()), so
    it shows the version of that section, and its links come back to it, or the same URL without
    section """
    return f'{url}?section={section.id}' if section else url

def taken_numbers(section: CourseSection, numbers: list) -> list:
    """ Return the numbers of the given ones that other sections of the course of the section have
    in its year, term, and campus code, which would give them the same code """
    return db.session.scalars(db.select(CourseSection.number).where(
        CourseSection.course_id == section.course_id, CourseSection.year == section.year,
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
    once (find_overlap()) """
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
    section = db.relationship(CourseSection)

    @staticmethod
    def of_user(user_id: int, course_id: int = None) -> list:
        """ Return the enrollments of the user with their sections, also the ones that ended, of
        every course or only of the one of the given id, in the order of the sections """
        query = (db.select(Enrollment).join(Enrollment.section).join(CourseSection.course)
            .options(contains_eager(Enrollment.section)).where(Enrollment.user_id == user_id))
        if course_id is not None:
            query = query.where(CourseSection.course_id == course_id)
        return db.session.scalars(query.order_by(*CourseSection.order())).all()

    @staticmethod
    def sections_of(user_id: int, course_id: int = None) -> list:
        """ Return the sections where the user is or was enrolled, as of_user() """
        return [enrollment.section for enrollment in Enrollment.of_user(user_id, course_id)]

    @staticmethod
    def exists(section: CourseSection, user_id: int) -> bool:
        """ True if the user is enrolled in the section, also if they take its course again in
        another one now """
        return db.session.scalar(db.select(Enrollment.id)
            .filter_by(section_id=section.id, user_id=user_id)) is not None

    @staticmethod
    def find_overlap(section: CourseSection, user_id: int) -> CourseSection | None:
        """ Return the section that stops the user from enrolling in the given one: the given one if
        they are enrolled in it already, or else another one of its course where they are enrolled
        that excludes it (CourseSection.excludes()), or None if they may enroll """
        overlapping = [other for other in Enrollment.sections_of(user_id, section.course_id)
            if other.excludes(section)]
        return section if section in overlapping else next(iter(overlapping), None)

    @staticmethod
    def add(section: CourseSection, user_id: int, enrollment_type: str = '',
            student_code: str = '') -> bool:
        """ Enroll the user in the section, and commit the changes of the session. Return False,
        after a rollback, if they may not (find_overlap()), also because of another request
        meanwhile, e.g. a double click: the requests that enroll the same user wait for each other,
        since the database does not check the periods of the sections """
        db.session.execute(db.select(User.id).filter_by(id=user_id)
            .with_for_update(key_share=True))
        if Enrollment.find_overlap(section, user_id):
            db.session.rollback()
            return False
        db.session.add(Enrollment(user_id=user_id, section_id=section.id,
            enrollment_type=enrollment_type, student_code=student_code))
        return commit_unique()

    @staticmethod
    def course_counts(condition) -> dict:
        """ Return the number of students of each course in the sections that meet the given SQL
        condition, as {course id: number}. The ones who took the course in several of them count
        once """
        rows = db.session.execute(db.select(CourseSection.course_id,
            db.func.count(Enrollment.user_id.distinct())).join(Enrollment)
            .where(condition).group_by(CourseSection.course_id))
        return dict(rows.all())
