""" The students of a section in the Students tab of its page (#93): the enrolled ones and the
pending invitations, the ones who withdrew (#97), the ones that its professor adds from a list
(courses/class_list.py), and whether the section keeps work of its students, also of the ones who
withdrew. See "Students
of a section" in design/readme.adoc """
import dataclasses
import datetime
import re

from flask_babel import gettext

from courses.class_list import MAX_CODE_LENGTH, join_codes
from courses.concept_assessment import ConceptAssessment
from courses.course_section import CourseSection, Enrollment, section_code
from courses.section_calendar import local_date
from courses.section_invitation import MAX_INVITATIONS, SectionInvitation, log_student
from courses.task_grade import TaskGrade
from daily_activity import DailyActivity, LastActivity
from data_table import fold
from db import commit_unique, db
from pages.answer import Answer
from runs import Run
from users import EMAIL_PATTERN, MAX_USERNAME_LENGTH, Progress, User

@dataclasses.dataclass(frozen=True)
class RosterRow:
    """ A student of the Students tab: enrolled, with the id of their user, invited, with the id
    of their invitation and why it is pending, or who withdrew, with when and who did it """
    name: str
    email: str
    enrollment_type: str
    # Their code in the institution of the section, or empty
    student_code: str
    # When they were enrolled or invited
    date: datetime.date
    user_id: int | None = None
    avatar_guid: str | None = None
    # When they were active in the section for the last time, or None if they never were
    last_active: LastActivity | None = None
    invitation_id: int | None = None
    pending: str = ''
    withdrawn: str = ''

    def status(self) -> str:
        """ Return the state of the student in the section, for the scripts and the styles """
        if self.withdrawn:
            return 'withdrawn'
        return 'pending' if self.pending else 'enrolled'

@dataclasses.dataclass(frozen=True)
class Account:
    """ What adding a student needs to know about the user of their email """
    id: int
    status: str

class SectionRoster:
    """ What the Students tab shows: the students of a section, by their names, and after the
    professor adds some, what happened with each one (RosterChange.report), or the text of a list
    that could not be read, so they correct it """

    def __init__(self, section: CourseSection, report: list = None, text: str = ''):
        # The students of the section, and then the table, which also has the ones who withdrew
        self.rows = sorted_rows(enrolled_rows(section) + pending_rows(section))
        withdrawn = withdrawn_rows(section)
        self.table_rows = sorted_rows(self.rows + withdrawn)
        self.withdrawn_count = len(withdrawn)
        self.report = report
        self.text = text

    def has_types(self) -> bool:
        """ True if the list of a student had their type of enrollment, so the tab shows them """
        return any(row.enrollment_type for row in self.table_rows)

    def has_codes(self) -> bool:
        """ True if the list of a student had their student code, so the tab shows them """
        return any(row.student_code for row in self.table_rows)

def sorted_rows(rows: list) -> list:
    """ Return the rows (RosterRow) sorted by the names of the students """
    return sorted(rows, key=lambda row: (fold(row.name or row.email), row.email))

def enrolled_rows(section: CourseSection) -> list:
    """ Return the students enrolled in the section, as RosterRow """
    return enrollment_rows(section, Enrollment.is_active())

def withdrawn_rows(section: CourseSection) -> list:
    """ Return the students who withdrew from the section, by themselves or by its professor, as
    RosterRow, without the ones that the professor invited again """
    invited = { invitation.email for invitation in SectionInvitation.of_section(section.id) }
    return [row for row in enrollment_rows(section, Enrollment.withdrawn_at.is_not(None))
        if row.email.lower() not in invited]

def enrollment_rows(section: CourseSection, condition) -> list:
    """ Return the students with an enrollment in the section that meets the SQL condition, as
    RosterRow """
    rows = db.session.execute(db.select(User, Enrollment)
        .join(Enrollment, Enrollment.user_id == User.id)
        .where(Enrollment.section_id == section.id, condition)).all()
    moments = DailyActivity.last_active_students(section)
    return [RosterRow(user.fullname, user.email or user.username, enrollment.enrollment_type,
        enrollment.student_code, local_date(enrollment.enrolled_at), user_id=user.id,
        avatar_guid=user.avatar_guid, last_active=LastActivity.of(moments.get(user.id)),
        withdrawn=withdrawal(enrollment)) for user, enrollment in rows]

def withdrawal(enrollment: Enrollment) -> str:
    """ Return when the student withdrew, and who did it, or an empty text if they did not """
    if enrollment.withdrawn_at is None:
        return ''
    date = local_date(enrollment.withdrawn_at).isoformat()
    if enrollment.self_withdrawn:
        return gettext('by themselves, on %(date)s', date=date)
    return gettext('by the professor, on %(date)s', date=date)

def pending_rows(section: CourseSection) -> list:
    """ Return the invitations to the section, as RosterRow, without the ones of users who enrolled
    themselves meanwhile, which their next login deletes """
    invitations = SectionInvitation.of_section(section.id)
    accounts = find_accounts([invitation.email for invitation in invitations])
    return [RosterRow(invitation.fullname, invitation.email, invitation.enrollment_type,
        invitation.student_code, local_date(invitation.invited_at), invitation_id=invitation.id,
        pending=pending_reason(section, accounts.get(invitation.email)))
        for invitation in invitations if invitation.email not in accounts
            or not Enrollment.exists(section, accounts[invitation.email].id)]

def pending_reason(section: CourseSection, account: Account | None) -> str:
    """ Return why an invitation to the section is pending, given the account of its email """
    if section.has_ended():
        return gettext('the section ended')
    if account is None:
        return gettext('has not logged in yet')
    if account.status != 'active':
        return gettext('their account is suspended')
    overlap = Enrollment.find_overlap(section, account.id)
    if overlap:
        return overlap_reason(overlap)
    return gettext('will be enrolled when they log in')

def overlap_reason(section: CourseSection) -> str:
    """ Return why a student of the given section cannot enroll in another one of its course """
    return gettext('is in section %(code)s, whose dates overlap', code=section_code(section))

def find_accounts(emails: list) -> dict:
    """ Return the accounts of the emails, in lowercase, as {email: Account}, without the ones that
    have none. The usernames are often emails too, as in the logins with single sign-on, but the
    email of an account goes first """
    emails = set(emails)
    username, email = db.func.lower(User.username), db.func.lower(User.email)
    rows = db.session.execute(db.select(User.id, User.status, username, email)
        .where(db.or_(username.in_(emails), email.in_(emails)))).all()
    accounts = { row[2]: Account(row[0], row[1]) for row in rows }
    accounts.update({ row[3]: Account(row[0], row[1]) for row in rows if row[3] })
    return { key: account for key, account in accounts.items() if key in emails }

def has_student_work(section: CourseSection) -> bool:
    """ Return whether the section has students, or keeps grades, answers, runs, or saved solutions
    of students who withdrew, which are stored by its code, so it cannot change """
    if CourseSection.student_counts([section]) or DailyActivity.workers(section):
        return True
    course, code = section.course_name, section_code(section)
    return any(db.session.scalar(db.select(model.id)
        .filter_by(course=course, section_code=code).limit(1)) is not None
        for model in (Progress, Answer, ConceptAssessment, TaskGrade, Run))

def is_used(section: CourseSection) -> bool:
    """ Return whether the section has or had students (has_student_work()), or has invited ones, so
    the unit that offers it neither deletes it nor hides it from them """
    return has_student_work(section) or bool(SectionInvitation.of_section(section.id))

class RosterChange:
    """ The students of a list that the professor adds to a section. The ones who have an account
    are enrolled, and the others invited: nobody gets an account """

    def __init__(self, section: CourseSection, students: list):
        self.section = section
        # Read once: each commit makes SQLAlchemy read the section again
        self.number, self.professor_ids = section.number, set(section.professor_ids)
        self.students = students
        emails = [student.email for student in students if student.email]
        self.accounts = find_accounts(emails)
        # The student codes of each email in all its rows of the list, which must be the same one
        self.codes = {}
        for student in students:
            self.codes[student.email] = join_codes(self.codes.get(student.email, ()),
                student.student_codes)
        self.invited = { invitation.email for invitation
            in SectionInvitation.of_section(section.id) }
        self.seen = set()

    def apply(self) -> list:
        """ Add the students, and return what happened with each one, in their order, as (line,
        email or name, result, reason), with result enrolled, invited, skipped, or rejected """
        report = []
        for student in self.students:
            result, reason = self.check(student) or self.add(student)
            self.seen.add(student.email)
            report.append((student.line, student.email or student.fullname, result, reason))
        return report

    def check(self, student) -> tuple | None:
        """ Return the result and reason of a student who is not added whatever their account, or
        None """
        if not student.email:
            return 'rejected', gettext('it has no email')
        if (len(student.email) > MAX_USERNAME_LENGTH or not student.email.isprintable()
                or not re.match(EMAIL_PATTERN, student.email)):
            return 'rejected', gettext('the email is not valid')
        code_error = self.code_error(self.codes[student.email])
        if code_error:
            return 'rejected', code_error
        if student.group is not None and student.group != self.number:
            return 'rejected', gettext('is of section %(number)s', number=f'{student.group:03d}')
        if student.email in self.seen:
            return 'skipped', gettext('is repeated in the list')
        return None

    @staticmethod
    def code_error(codes: tuple) -> str:
        """ Return why the student codes that the list has for a student are wrong, or an empty
        text: a student has a single code in the institution of the section """
        if len(codes) > 1:
            return gettext('the list has two student codes for them, %(first)s and %(second)s',
                first=codes[0], second=codes[1])
        if any(len(code) > MAX_CODE_LENGTH or not code.isprintable() for code in codes):
            return gettext('the student code is not valid')
        return ''

    def listed_fields(self, student) -> dict:
        """ Return what the list tells of the student that their enrollment or invitation keeps,
        after check(), empty if it does not tell it """
        return { 'enrollment_type': student.enrollment_type,
            'student_code': next(iter(self.codes[student.email]), '') }

    def add(self, student) -> tuple:
        """ Enroll the student if they have an account, or else invite them, and return the result
        and its reason, if any """
        account = self.accounts.get(student.email)
        if account is None:
            return self.invite(student)
        if account.id in self.professor_ids or account.status != 'active':
            return 'rejected', (gettext('they are a professor of the section')
                if account.id in self.professor_ids else gettext('their account is suspended'))
        if Enrollment.exists(self.section, account.id):
            return self.update(Enrollment, student, user_id=account.id)
        # An invitation made before their account. Its deletion is in the same transaction
        SectionInvitation.remove(self.section.id, [student.email])
        if Enrollment.add(self.section, account.id, **self.listed_fields(student)):
            log_student(self.section, 'add', student_user_id=account.id)
            return 'enrolled', ''
        overlap = Enrollment.find_overlap(self.section, account.id)
        if overlap and overlap != self.section:
            return 'rejected', overlap_reason(overlap)
        # Another request enrolled them meanwhile, e.g. a double click
        return 'skipped', ''

    def invite(self, student) -> tuple:
        """ Store the invitation of a student without an account, and return the result and its
        reason, if any """
        if student.email in self.invited:
            return self.update(SectionInvitation, student, email=student.email)
        if len(self.invited) >= MAX_INVITATIONS:
            return 'rejected', gettext('the section has too many pending invitations')
        invitation = SectionInvitation(section_id=self.section.id, email=student.email,
            fullname=student.fullname, **self.listed_fields(student))
        db.session.add(invitation)
        if not commit_unique():
            return 'skipped', ''
        self.invited.add(student.email)
        log_student(self.section, 'invite', invitation_id=invitation.id)
        return 'invited', ''

    def update(self, model, student, **row) -> tuple:
        """ Store the type of enrollment and the student code of a student who is in the section
        already, enrolled or invited (model), if the list has others, and return the result and its
        reason. A student who enrolled by themselves is one of the professor since then, who is the
        only one who withdraws them """
        reasons = { 'enrollment_type': gettext('their type of enrollment changed'),
            'student_code': gettext('their student code changed'),
            'self_enrolled': gettext('they had enrolled by themselves, and now only you withdraw'
                ' them') }
        listed = { name: value for name, value in self.listed_fields(student).items() if value }
        if model is Enrollment:
            listed['self_enrolled'] = False
        changed = [name for name, value in listed.items()
            if db.session.execute(db.update(model)
                .filter_by(section_id=self.section.id, **row)
                .where(getattr(model, name) != value).values({ name: value })).rowcount]
        db.session.commit()
        return 'skipped', ', '.join(reasons[name] for name in changed)
