""" The search of the user who heads an academic unit, while somebody who manages the unit writes
their name or email in its form (static/js/admin/head-search.js). Heads are registered users, so a
person without account logs in first. Only administrators find any user by their name: the list of
users is not for the heads of the units. The professors of a unit are found in the same way
(units/professor_controller.py). See "Search of the heads" in design/readme.adoc """
import flask

from admin import with_role
from data_table import fold, fold_sql
from db import db
from forms import clean_line
from units.academic_unit import HEAD_ROLE
from units.unit_access import UnitAccess
from users import MAX_USERNAME_LENGTH, User

# Fewest characters that find users, the same as in head-search.js. Fewer ones would find almost all
MIN_SEARCH_LENGTH = 2
# Most words of a search, and most users that it finds
MAX_WORDS = 6
MAX_HEADS = 10

def is_usual_head():
    """ Return the SQL condition of the users who usually head the units: the professors and the
    staff, who already head another one """
    return db.or_(with_role('professor'), with_role(HEAD_ROLE))

def has_email(text: str):
    """ Return the SQL condition of the user of that whole email, without regard to case """
    return db.func.lower(User.email) == text.lower()

def has_words(text: str):
    """ Return the SQL condition of the users with all the words of the text in their full name,
    username, or email, without regard to case nor accents """
    columns = [fold_sql(column) for column in (User.fullname, User.username, User.email)]
    return db.and_(*(db.or_(*(column.contains(word, autoescape=True) for column in columns))
        for word in fold(text).split()[:MAX_WORDS]))

def find_head(text: str, access: UnitAccess) -> User | None:
    """ Return the active user of the given username, or else of the given email, or None. Who is
    not an administrator finds only the usual heads by their username """
    active = db.select(User).where(User.status == 'active')
    by_username = active.where(User.username == text)
    if not access.is_admin:
        by_username = by_username.where(is_usual_head())
    return (db.session.scalar(by_username)
        or db.session.scalar(active.where(has_email(text))))

def search_heads(text: str, access: UnitAccess) -> list:
    """ Return the active users with all the words of the text in their full name, username, or
    email, without regard to case nor accents: first the one with that username or email, then the
    usual heads, and then the others, by their full names. Who is not an administrator finds the
    others only by their whole email. At most MAX_HEADS + 1, so the last one tells that there are
    more """
    found = has_words(text)
    if not access.is_admin:
        found = db.or_(db.and_(found, is_usual_head()), has_email(text))
    rank = db.case((db.or_(User.username == text, has_email(text)), 0), (is_usual_head(), 1),
        else_=2)
    return db.session.scalars(db.select(User).where(User.status == 'active', found)
        .order_by(rank, db.func.lower(User.fullname), User.id).limit(MAX_HEADS + 1)).all()

def head_text(user: User, access: UnitAccess) -> str:
    """ Return the text of the head field that finds the user (find_head()) """
    is_usual = 'professor' in user.roles or HEAD_ROLE in user.roles
    return user.username if access.is_admin or is_usual else user.email

def search_text() -> str:
    """ Return the text that the URL looks for (?q=...), empty if it is too short """
    text = clean_line(flask.request.args.get('q', ''))[:MAX_USERNAME_LENGTH]
    return text if len(text) >= MIN_SEARCH_LENGTH else ''

def found_users(access: UnitAccess) -> tuple:
    """ Return the users that the text of the URL (?q=...) finds, at most MAX_HEADS, and whether
    there are others """
    text = search_text()
    users = search_heads(text, access) if text else []
    return users[:MAX_HEADS], len(users) > MAX_HEADS

def user_view(user: User, access: UnitAccess) -> dict:
    """ Return a user that a search found, as {head, fullname, email}, where head is the text of
    the field for that user """
    return { 'head': head_text(user, access), 'fullname': user.fullname, 'email': user.email or '' }

def answer_users(users: list, more: bool):
    """ Answer the users of a search (user_view()) as JSON: {users, more}, where more tells whether
    there are others """
    response = flask.jsonify(more=more, users=users)
    # Personal data that the browser must not keep
    response.headers['Cache-Control'] = 'no-store'
    return response

class HeadController:
    """ Answers the searches of the head field of the form of a unit """

    @staticmethod
    def find_heads():
        """ Answer the users that the text of the URL finds (found_users(), answer_users()) """
        access = UnitAccess()
        users, more = found_users(access)
        return answer_users([user_view(user, access) for user in users], more)
