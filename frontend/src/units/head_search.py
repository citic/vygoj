""" The search of the user who heads an academic unit, while the administrator writes their name or
email in the form of the unit (static/js/admin/head-search.js). Heads are registered users, so a
person without account logs in first. See "Academic units" in design/readme.adoc """
import flask

from admin import with_role
from data_table import fold, fold_sql
from db import db
from forms import clean_line
from units.academic_unit import HEAD_ROLE
from users import MAX_USERNAME_LENGTH, User, require_admin

# Fewest characters that find users, the same as in head-search.js. Fewer ones would find almost all
MIN_SEARCH_LENGTH = 2
# Most words of a search, and most users that it finds
MAX_WORDS = 6
MAX_HEADS = 10

def find_head(text: str) -> User | None:
    """ Return the active user of the given username, or else of the given email, or None """
    active = db.select(User).where(User.status == 'active')
    return (db.session.scalar(active.filter_by(username=text))
        or db.session.scalar(active.where(db.func.lower(User.email) == text.lower())))

def search_heads(text: str) -> list:
    """ Return the active users with all the words of the text in their full name, username, or
    email, without regard to case nor accents: first the one with that username or email, then the
    professors and the staff, who are the usual heads, and then the others, by their full names. At
    most MAX_HEADS + 1, so the last one tells that there are more """
    words = fold(text).split()[:MAX_WORDS]
    columns = [fold_sql(column) for column in (User.fullname, User.username, User.email)]
    found = (db.or_(*(column.contains(word, autoescape=True) for column in columns))
        for word in words)
    is_exact = db.or_(User.username == text, db.func.lower(User.email) == text.lower())
    rank = db.case((is_exact, 0), (db.or_(with_role('professor'), with_role(HEAD_ROLE)), 1),
        else_=2)
    return db.session.scalars(db.select(User).where(User.status == 'active', *found)
        .order_by(rank, db.func.lower(User.fullname), User.id).limit(MAX_HEADS + 1)).all()

class HeadController:
    """ Answers the searches of the head field of the form of a unit """

    @staticmethod
    def find_heads():
        """ Answer the users that the text of the URL (?q=...) finds, as JSON: {users: [{username,
        fullname, email}], more}, where more tells whether there are others """
        require_admin()
        text = clean_line(flask.request.args.get('q', ''))[:MAX_USERNAME_LENGTH]
        users = search_heads(text) if len(text) >= MIN_SEARCH_LENGTH else []
        response = flask.jsonify(more=len(users) > MAX_HEADS, users=[{ 'username': user.username,
            'fullname': user.fullname, 'email': user.email or '' } for user in users[:MAX_HEADS]])
        # Personal data that the browser must not keep
        response.headers['Cache-Control'] = 'no-store'
        return response
