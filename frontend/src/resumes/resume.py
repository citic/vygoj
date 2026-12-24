""" The résumé of a user (#241), in the database: what they wrote in the Résumé tab of their
preferences (resumes/resume_form.py), in a column of JSON, since it is always read and stored
whole. The courses that the user took and taught are not in it: VygOJ adds them each time that it
shows the résumé (resumes/course_records.py). See "Résumés" in design/readme.adoc """
import datetime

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
# Year of the end of an entry that goes on, and of the dates that an entry does not have, when they
# are sorted
PRESENT_YEAR = 10000

def now() -> datetime.datetime:
    """ Return the current time in UTC """
    return datetime.datetime.now(datetime.timezone.utc)

class Resume(db.Model):
    """ The résumé of a user, who has one at most """
    __tablename__ = 'resumes'
    # Deleting the user deletes their résumé
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        primary_key=True, autoincrement=False)
    # What the user wrote, as FIELDS
    content = db.Column(postgresql.JSONB, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)

    @staticmethod
    def content_of(user_id: int) -> dict:
        """ Return what the user wrote in their résumé, or an empty dictionary without one """
        return db.session.scalar(db.select(Resume.content).filter_by(user_id=user_id)) or {}

    @staticmethod
    def store(user_id: int, content: dict):
        """ Replace the content of the résumé of the user, in the transaction of the request. It is
        one statement, so two requests at once never add two """
        values = { 'content': content, 'updated_at': now() }
        db.session.execute(postgresql.insert(Resume).values(user_id=user_id, **values)
            .on_conflict_do_update(index_elements=[Resume.user_id], set_=values))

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
