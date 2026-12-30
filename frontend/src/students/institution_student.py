""" The students that the academic units of an institution admit to their degrees (#256), as the
registry office of the institution gives them: their student code, name, and institutional email. A
student is once in an institution, whatever its degrees. They may have no account yet: nobody
creates it for them, and the first login of the owner of the email gives it to them. See "Students
of the degrees" in design/readme.adoc """
from activity_log import log_event
from courses.class_list import MAX_CODE_LENGTH
from courses.section_roster import find_accounts
from db import commit_unique, db
from users import MAX_FULLNAME_LENGTH, MAX_USERNAME_LENGTH, User

class InstitutionStudent(db.Model):
    """ A person who studies in an institution """
    __tablename__ = 'institution_students'
    __table_args__ = (
        db.UniqueConstraint('student_code', 'institution_id'),
        db.UniqueConstraint('email', 'institution_id'),
        # An account is of one student of the institution
        db.UniqueConstraint('user_id', 'institution_id'),
        db.CheckConstraint("student_code <> ''", name='institution_students_student_code_check'),
        db.CheckConstraint("email <> ''", name='institution_students_email_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False)
    # Their code in the institution, in uppercase, e.g. the carné of the University of Costa Rica
    student_code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False)
    # As the unit wrote it, which may not be the one that they chose in their preferences
    fullname = db.Column(db.String(MAX_FULLNAME_LENGTH), nullable=False)
    # In lowercase. It finds their account
    email = db.Column(db.String(MAX_USERNAME_LENGTH), nullable=False)
    # Their account, or None while they have none. The unit keeps its student if it is deleted
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    user = db.relationship(User)

    def values(self) -> dict:
        """ Return the fields that a unit writes, for the form. Never log their values, which are
        personal data """
        return { 'student_code': self.student_code, 'fullname': self.fullname,
            'email': self.email }

def link_accounts(institution_id: int, students: list) -> None:
    """ Give the students of the institution, new ones or whose email changed, the accounts of
    their emails, or none, in the transaction of the request. An account that is already of another
    student of the institution stays with them """
    for student in students:
        student.user_id = None
    # Before the others take the accounts that they leave
    db.session.flush()
    accounts = find_accounts([student.email for student in students])
    taken = set(db.session.scalars(db.select(InstitutionStudent.user_id).where(
        InstitutionStudent.institution_id == institution_id,
        InstitutionStudent.user_id.in_([account.id for account in accounts.values()]))))
    for student in students:
        account = accounts.get(student.email)
        if account and account.id not in taken:
            student.user_id = account.id
            taken.add(account.id)

def link_students(user: User, sso_email: str = None) -> None:
    """ Give the user who has just logged in to the students without an account that have the email
    of their account, their username, which is often their email, or the email that their single
    sign-on provider verified """
    emails = { value.lower() for value in (user.email, user.username, sso_email) if value }
    students = db.session.scalars(db.select(InstitutionStudent)
        .where(InstitutionStudent.email.in_(emails), InstitutionStudent.user_id.is_(None))
        .order_by(InstitutionStudent.id)).all()
    if not students:
        return
    linked = set(db.session.scalars(db.select(InstitutionStudent.institution_id)
        .where(InstitutionStudent.user_id == user.id)))
    events = []
    for student in students:
        if student.institution_id not in linked:
            student.user_id = user.id
            linked.add(student.institution_id)
            events.append({ 'action': 'link', 'institution_student_id': student.id })
    # Another login of the same user may have linked them meanwhile
    if commit_unique():
        for event in events:
            log_event('plan_student', event)
