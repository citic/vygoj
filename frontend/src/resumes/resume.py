""" The résumé of a user (#241), in the database: what they wrote in the Résumé tab of their
preferences (resumes/resume_form.py), in a column of JSON, since it is always read and stored
whole. The courses that the user took and taught are not in it: VygOJ adds them each time that it
shows the résumé (resumes/course_records.py). See "Résumés" in design/readme.adoc """
import datetime
import re
import secrets

from sqlalchemy.dialects import postgresql

from db import db

# Fields of the content of a résumé, in the order of its pages, without the empty ones:
#   phones, emails, websites, publications: lists of texts
#   address, summary, others: texts, whose lines are paragraphs
#   education: list of {title, institution, details}, with the dates of an entry
#   experience: list of {role, organization, details}, with the dates of an entry
# An entry has its dates as start_year, start_month, end_year, and end_month, integers, without the
# ones that the user did not write. One with a start and without an end goes on
FIELDS = ('phones', 'emails', 'websites', 'address', 'summary', 'education', 'experience',
    'publications', 'others')
# What the public page of a résumé shows only if its user wants, besides the rest: the columns of
# their boxes. The address and the phones go together (the emails and websites are always shown)
SHOWN_COLUMNS = ('shows_avatar', 'shows_contact', 'shows_record')
# The fields of the content that shows_contact shows
CONTACT_FIELDS = ('phones', 'address')
# The guid of the public link of a résumé, as new_guid() makes it
GUID_PATTERN = re.compile(r'[0-9a-f]{32}')
# Year of the end of an entry that goes on, and of the dates that an entry does not have, when they
# are sorted
PRESENT_YEAR = 10000

def now() -> datetime.datetime:
    """ Return the current time in UTC """
    return datetime.datetime.now(datetime.timezone.utc)

def new_guid() -> str:
    """ Return a random guid for the public link of a résumé: 128 bits, which nobody guesses """
    return secrets.token_hex(16)

class Resume(db.Model):
    """ The résumé of a user, who has one at most """
    __tablename__ = 'resumes'
    # Deleting the user deletes their résumé
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        primary_key=True, autoincrement=False)
    # What the user wrote, as FIELDS
    content = db.Column(postgresql.JSONB, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    # The guid of the public link of the résumé, which anyone who has it opens without a session, or
    # None without link. A new link has a new guid, so the old one stops working
    public_guid = db.Column(db.String(32), unique=True)
    # What the public page shows, besides the rest: the photo, the phones and address, and the
    # academic record. The two last ones only if the user marks their boxes
    shows_avatar = db.Column(db.Boolean, nullable=False, default=True)
    shows_contact = db.Column(db.Boolean, nullable=False, default=False)
    shows_record = db.Column(db.Boolean, nullable=False, default=False)
    # Whether an administrator hid the public page, whatever its link
    hidden = db.Column(db.Boolean, nullable=False, default=False)

    @staticmethod
    def of_user(user_id: int) -> 'Resume':
        """ Return the résumé of the user, or an empty one with the defaults, not stored """
        return db.session.get(Resume, user_id) or Resume(user_id=user_id, content={},
            shows_avatar=True, shows_contact=False, shows_record=False, hidden=False)

    @staticmethod
    def of_guid(public_guid: str) -> 'Resume | None':
        """ Return the résumé of the public link of the guid, if any """
        if not GUID_PATTERN.fullmatch(public_guid):
            return None
        return db.session.scalar(db.select(Resume).filter_by(public_guid=public_guid))

    def has_page(self) -> bool:
        """ Return whether the résumé has a public page, or had one that an administrator hid """
        return self.public_guid is not None or self.hidden

    def public_content(self) -> dict:
        """ Return the content of the résumé for its public page, without the fields that the user
        does not show there """
        return { name: value for name, value in self.content.items()
            if self.shows_contact or name not in CONTACT_FIELDS }

    @staticmethod
    def store(user_id: int, content: dict):
        """ Replace the content of the résumé of the user, in the transaction of the request. It is
        one statement, so two requests at once never add two """
        values = { 'content': content, 'updated_at': now() }
        Resume.upsert(user_id, values, values)

    @staticmethod
    def store_link(user_id: int, **columns):
        """ Replace the given columns of the public link of the user, in the transaction of the
        request, also before they write their résumé """
        Resume.upsert(user_id, { 'content': {}, **columns }, columns)

    @staticmethod
    def upsert(user_id: int, new: dict, changed: dict):
        """ Add the résumé of the user with the new columns, or change the changed ones of the one
        that they have """
        db.session.execute(postgresql.insert(Resume).values(user_id=user_id, **new)
            .on_conflict_do_update(index_elements=[Resume.user_id], set_=changed))

def changed_fields(old: dict, new: dict) -> list:
    """ Return the names of the fields of the content of a résumé that changed, for the activity
    log, which never has their values """
    return [name for name in FIELDS if old.get(name) != new.get(name)]

def entry_order(entry: dict) -> tuple:
    """ Return the key that sorts the entries of a résumé with dates, the newest first: the ones
    that go on, and then by their end and their start. The ones without dates go last """
    start = (entry.get('start_year', 0), entry.get('start_month', 0))
    end = (entry.get('end_year', PRESENT_YEAR if entry.get('start_year') else 0),
        entry.get('end_month', 0))
    return tuple(-part for part in (*end, *start))
