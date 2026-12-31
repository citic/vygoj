""" The requests of institutions (#257): a professor who does not work for any institution of VygOJ,
or who teaches by themself, asks for one of their own, and an administrator accepts it, which makes
the institution, headed by the professor, or rejects it with a reason. A request is not an
institution yet, so it is in a table of its own, which only its professor and the administrators
see. See "Requests of institutions" in design/readme.adoc """
from flask_babel import format_date
from sqlalchemy.dialects import postgresql

from courses.section_calendar import local_date
from db import db, is_id
from units.academic_unit import (INSTITUTION_TYPES, MAX_ACRONYM_LENGTH, MAX_NAME_LENGTH,
    MAX_WEBSITE_LENGTH)
from users import User, has_role, is_admin

# Longest message of the professor and longest reason of the administrator, the sizes of their
# columns
MAX_MESSAGE_LENGTH = 500
MAX_REASON_LENGTH = 500

class InstitutionRequest(db.Model):
    """ An institution that a professor asks for, until an administrator accepts it """
    __tablename__ = 'institution_requests'
    id = db.Column(db.Integer, primary_key=True)
    # The professor. A single request for each one, so they ask for one institution at a time.
    # Deleting the user deletes it
    requester_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False, unique=True)
    # What the institution starts with, as in academic_units
    name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False)
    acronym = db.Column(db.String(MAX_ACRONYM_LENGTH))
    institution_type = db.Column(db.String(16), nullable=False)
    website = db.Column(db.String(MAX_WEBSITE_LENGTH))
    # What the professor tells the administrators about it, maybe empty
    message = db.Column(db.String(MAX_MESSAGE_LENGTH), nullable=False)
    # Why an administrator rejected it, or None while it is pending
    reject_reason = db.Column(db.String(MAX_REASON_LENGTH))
    # When the professor sent it for the last time, which tells an administrator whether they
    # answer what they read
    sent_at = db.Column(db.DateTime(timezone=True), nullable=False)
    requester = db.relationship(User)

    @staticmethod
    def of_user(user_id: int) -> 'InstitutionRequest | None':
        """ Return the request of the user of the given id, or None """
        return db.session.scalar(db.select(InstitutionRequest).filter_by(requester_id=user_id))

    @staticmethod
    def pending() -> list:
        """ Return the requests that no administrator answered, the oldest first """
        return db.session.scalars(db.select(InstitutionRequest)
            .where(InstitutionRequest.reject_reason.is_(None))
            .order_by(InstitutionRequest.sent_at, InstitutionRequest.id)).all()

    @staticmethod
    def count_pending() -> int:
        """ Return the number of requests that no administrator answered, which the header of the
        administrators shows """
        return db.session.scalar(db.select(db.func.count()).select_from(InstitutionRequest)
            .where(InstitutionRequest.reject_reason.is_(None)))

    @staticmethod
    def find_pending(request_id: int, lock: bool = False) -> 'InstitutionRequest | None':
        """ Return the request of the given id, if no administrator answered it, or None. With
        lock, nobody else changes it until the end of the transaction """
        if not is_id(request_id):
            return None
        query = db.select(InstitutionRequest).where(InstitutionRequest.id == request_id,
            InstitutionRequest.reject_reason.is_(None))
        return db.session.scalar(query.with_for_update() if lock else query)

    @staticmethod
    def send(user_id: int, values: dict) -> int:
        """ Store the request of the user with the given values, in the place of the one that they
        had, pending again, and return its id. In one statement, so sending the form twice at the
        same time never stores two """
        values = { **values, 'reject_reason': None, 'sent_at': db.func.now() }
        statement = postgresql.insert(InstitutionRequest).values(requester_id=user_id, **values)
        return db.session.scalar(statement.on_conflict_do_update(
            index_elements=[InstitutionRequest.requester_id], set_=values)
            .returning(InstitutionRequest.id))

    def is_rejected(self) -> bool:
        """ Return whether an administrator rejected it, and the professor did not send it again """
        return self.reject_reason is not None

    def version(self) -> str:
        """ Return the text that tells the request from the ones that the professor sends later """
        return self.sent_at.isoformat()

    def sent_date(self) -> str:
        """ Return the date when the professor sent it, in the language of the page """
        return format_date(local_date(self.sent_at), 'medium')

    def full_name(self) -> str:
        """ Return the name of the institution with its acronym, as AcademicUnit.full_name() """
        return f'{self.name} ({self.acronym})' if self.acronym else self.name

    def type_name(self) -> str:
        """ Return the name of the type of the institution """
        return str(INSTITUTION_TYPES.get(self.institution_type, ''))

    def values(self) -> dict:
        """ Return what the institution starts with, for the new unit and the activity log. Neither
        the message nor the reason: they may tell personal data """
        return { 'name': self.name, 'acronym': self.acronym,
            'institution_type': self.institution_type, 'website': self.website }

def may_request() -> bool:
    """ Return whether the logged user may ask for an institution: the professors, but the
    administrators, who add institutions without asking anybody """
    return has_role('professor') and not is_admin()

def request_view() -> dict:
    """ Return what the list of institutions shows of the requests to the logged user: the pending
    ones to the administrators, and to a professor theirs, if any """
    allowed = may_request()
    return { 'may_request': allowed,
        'own_request': InstitutionRequest.of_user(User.logged_id()) if allowed else None,
        'requests': InstitutionRequest.pending() if is_admin() else [] }
