""" The invitations to the sections (#93): the students that a professor added to a section by their
emails before they have an account. A professor never creates accounts, so a mistyped email leaves
only a pending invitation, which they withdraw. The account is created when the student logs in for
the first time with single sign-on (sso.py), and then their invitations become enrollments. See
"Students of a section" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.class_list import MAX_CODE_LENGTH, MAX_TYPE_LENGTH
from courses.course_section import CourseSection, Enrollment, section_code
from courses.repo_course import now
from courses.section_calendar import today
from db import db
from users import MAX_FULLNAME_LENGTH, MAX_USERNAME_LENGTH, User

# Most pending invitations of a section, so a professor cannot fill the database
MAX_INVITATIONS = 1000

class SectionInvitation(db.Model):
    """ An email that will be enrolled in a section when its owner logs in """
    __tablename__ = 'section_invitations'
    # An email is invited to a section once
    __table_args__ = (db.UniqueConstraint('section_id', 'email'),)
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the section, e.g. with its course, deletes its invitations
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        nullable=False)
    # In lowercase. It becomes the username of the account, so it has its size
    email = db.Column(db.String(MAX_USERNAME_LENGTH), nullable=False, index=True)
    # As in the list of the professor, or empty. The account takes the one of single sign-on
    fullname = db.Column(db.String(MAX_FULLNAME_LENGTH), nullable=False, default='')
    # The ones that the enrollment will have (Enrollment.enrollment_type and student_code)
    enrollment_type = db.Column(db.String(MAX_TYPE_LENGTH), nullable=False, default='')
    student_code = db.Column(db.String(MAX_CODE_LENGTH), nullable=False, default='',
        server_default='')
    invited_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    section = db.relationship(CourseSection)

    @staticmethod
    def of_section(section_id: int) -> list:
        """ Return the pending invitations of the section """
        return db.session.scalars(db.select(SectionInvitation).filter_by(section_id=section_id)
            .order_by(SectionInvitation.id)).all()

    @staticmethod
    def pending_to(emails) -> list:
        """ Return the invitations to the emails, in lowercase, in the sections that did not end,
        the ones that start first at the beginning """
        return db.session.scalars(db.select(SectionInvitation).join(CourseSection)
            .where(SectionInvitation.email.in_(emails),
                db.or_(CourseSection.end_date.is_(None), CourseSection.end_date >= today()))
            .order_by(CourseSection.start_date.nulls_first(), SectionInvitation.id)).all()

    @staticmethod
    def remove(section_id: int, emails) -> None:
        """ Delete the invitations of the emails to the section, in the transaction of the
        request """
        db.session.execute(db.delete(SectionInvitation).where(
            SectionInvitation.section_id == section_id, SectionInvitation.email.in_(emails)))

def log_student(section: CourseSection, action: str, **data):
    """ Log what happened with a student of the section (action): the professor added, invited, or
    withdrew them, or their login enrolled them, with the id of their user or of their invitation,
    never the email of the latter nor their student code """
    log_event('section_student', { 'section_id': section.id, 'action': action, **data },
        course=section.course.name, section_code=section_code(section))

def accept_invitations(user: User, sso_email: str = None) -> None:
    """ Enroll the user who has just logged in in the sections where they are invited, by the email
    of their account, their username, which is often their email, or the email that their single
    sign-on provider verified, and tell them. The invitations to sections that overlap with another
    one of the user stay pending: the page of the section tells its professor why """
    emails = { value.lower() for value in (user.email, user.username, sso_email) if value }
    invitations = [(invitation.id, invitation.section, { 'student_code': invitation.student_code,
        'enrollment_type': invitation.enrollment_type })
        for invitation in SectionInvitation.pending_to(emails)]
    for invitation_id, section, listed in invitations:
        if user.id == section.course.repo.user_id:
            continue
        enrolled = Enrollment.exists(section, user.id)
        # In the transaction of the enrollment, which rolls it back if the user cannot enroll
        SectionInvitation.remove(section.id, emails)
        if enrolled:
            # E.g. they enrolled themselves meanwhile
            db.session.commit()
        elif Enrollment.add(section, user.id, **listed):
            log_student(section, 'enroll', student_user_id=user.id, invitation_id=invitation_id)
            flask.flash(gettext('Your professor enrolled you in %(name)s, section %(number)s.',
                name=section.course.name, number=section.padded_number()), 'success')
