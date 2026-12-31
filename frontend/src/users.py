""" Manages application users, their preferences, and courses' progress """
import datetime
import hashlib
import os
import re
import urllib.parse

import flask
import flask_wtf
from babel.messages.mofile import read_mo
from flask_babel import gettext, lazy_gettext
from sqlalchemy.dialects import postgresql
from flask_wtf.file import FileField
import wtforms
from wtforms import validators
from werkzeug.security import check_password_hash, generate_password_hash

from db import db, execute_apart, is_id
from activity_log import ROLE_LETTERS, log_event
from avatars import AVATAR_SIZES, delete_avatar, make_avatar, send_avatar, store_avatar
from forms import choices
from pictures import GUID_PATTERN, MAX_PICTURE_BYTES, MAX_PICTURE_SIDE, PictureError
from repos.git_repo import GitError
from repos.student_repo import StudentRepo
from user_sessions import UserSession

# Fonts the user may choose for the site: key stored in the database, label shown in the
# preferences, and the family query of Google Fonts that loads it (None for fonts of the system).
# site.css gives the CSS font family of each key
FONTS = {
    'anaheim': ('Anaheim', 'Anaheim:wght@400..800'),
    'system': ('System UI', None),
    'atkinson': ('Atkinson Hyperlegible', 'Atkinson+Hyperlegible+Next:wght@400..800'),
    'inter': ('Inter', 'Inter:wght@400..800'),
    'lexend': ('Lexend', 'Lexend:wght@400..800'),
    'source_serif': ('Source Serif', 'Source+Serif+4:wght@400..800'),
}
DEFAULT_FONT = 'anaheim'

# Languages of the interface: code stored in the database and name shown in the preferences, in
# its own language, so users find theirs. Each one but English needs its translations/ folder
LANGUAGES = {
    'en': 'English',
    'es': 'Español',
}
DEFAULT_LANGUAGE = 'en'
# Folder with the translations of the interface, a subfolder for each language but English
TRANSLATIONS_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'translations')

def select_language() -> str:
    """ Return the language of the interface for this request: the one chosen by the logged in
    user, or else the one that the browser prefers among LANGUAGES, or else English """
    user = flask.session.get('user')
    language = user.get('language') if user else None
    if language in LANGUAGES:
        return language
    return flask.request.accept_languages.best_match(LANGUAGES) or DEFAULT_LANGUAGE

def client_translations(language: str) -> dict:
    """ Return the translations of the interface to the given language as {text: translation},
    for the texts written by JavaScript. English and unknown languages have none. The language is
    checked against LANGUAGES before building the path of its file. Texts with plural forms
    (ngettext) have a list of ids and translations: they are left out, because the _() of
    static/js/i18n.js has no plurals """
    path = os.path.join(TRANSLATIONS_FOLDER, language, 'LC_MESSAGES', 'messages.mo')
    if language not in LANGUAGES or not os.path.isfile(path):
        return {}
    with open(path, 'rb') as file:
        return {message.id: message.string for message in read_mo(file)
            if isinstance(message.id, str) and message.id and message.string}

def has_role(role: str) -> bool:
    """ True if the logged user has the given role (a key of ROLES), among others """
    user = flask.session.get('user')
    return bool(user) and role in user.get('roles', ())

def is_admin() -> bool:
    """ True if the logged user is an administrator """
    return has_role('admin')

def require_admin():
    """ Stop the request if the logged user is not an administrator """
    if not is_admin():
        flask.abort(403)

def require_login():
    """ Send a visitor without session to the login page, which brings them back to this page
    after logging in (e.g. a student who opens the link of a problem). Every page is redirected,
    also of courses that do not exist, so visitors do not learn which ones exist; once logged in,
    the users who may not see the page get 404 """
    if not flask.session.get('user'):
        flask.flash(gettext('Log in to open this page.'), 'info')
        flask.abort(flask.redirect(flask.url_for('user', next=flask.request.path)))

def font_url(font: str) -> str | None:
    """ Return the URL of the Google Fonts stylesheet that loads the given font, or None if the
    font comes with the system. Unknown fonts get the default one """
    query = FONTS.get(font, FONTS[DEFAULT_FONT])[1]
    return f'https://fonts.googleapis.com/css2?family={query}&display=swap' if query else None

# Longest username, the size of its column. Emails of single sign-on users are usernames too
MAX_USERNAME_LENGTH = 128
# Longest full name, the size of its column
MAX_FULLNAME_LENGTH = 128
# Emails need a local part and a domain, without spaces
EMAIL_PATTERN = r'[^@\s]+@[^@\s]+\.[^@\s]+$'

# Roles of the users and their names in the interface, from the lowest to the highest. A user has
# one or more, e.g. a member of the staff who is also an administrator and a student of a course.
# The administrative staff are the users who head an academic unit, whatever the title of their
# position, and nobody else (update_staff() of units/academic_unit.py). The role only tells it in
# the pages: what they may do depends on the units that they head (units/unit_access.py), never on
# the role.
# Who heads a unit also names its professors, who get their role (units/professor_controller.py).
# TODO(EliuAV): the staff assign them courses too, administrators do not
ROLES = {
    'student': lazy_gettext('Student'),
    'assistant': lazy_gettext('Assistant'),
    'professor': lazy_gettext('Professor'),
    'staff': lazy_gettext('Administrative staff'),
    'admin': lazy_gettext('Administrator'),
}
# The activity log writes each role as a letter, so a new role needs one there too. A RuntimeError,
# not an assert, which python -O would remove
if list(ROLE_LETTERS) != list(ROLES):
    raise RuntimeError('activity_log.ROLE_LETTERS must have the roles of ROLES in their order')

def sorted_roles(roles) -> list:
    """ Return the known roles among the given ones, from the lowest to the highest (ROLES) """
    return [role for role in ROLES if role in roles]

def title_name(name: str) -> str:
    """ Return the full name in title case if it is written entirely in uppercase or in lowercase,
    as some institutions do (ALVARO DE LA OSSA). Names in mixed case are kept, since they were
    probably written by hand. title() also capitalizes after hyphens and apostrophes (María-José
    O'Neil). Some systems leave the letters that are not of English in lowercase (ACUñA) """
    is_upper = name.isupper() or re.search('[A-Z]', name) and not re.search('[a-z]', name)
    return name.title() if is_upper or name.islower() else name

# States of a user: suspended users cannot log in, but their data is kept until they are active
USER_STATUSES = {
    'active': lazy_gettext('Active'),
    'suspended': lazy_gettext('Suspended'),
}

class User(db.Model):
    """ Users are database models with personal data, credentials, and course progress """
    # SQLAlchemy uses the class name for the table, we prefer overriding it to add plural
    __tablename__ = 'users'
    # Users are identified using incremental integer numbers, assigned by the database sequence,
    # which never gives the number of a deleted user again
    id = db.Column(db.Integer, primary_key=True)
    # Username must be unique. Users created by single sign-on (sso.py) get their email
    username = db.Column(db.String(MAX_USERNAME_LENGTH), unique=True, nullable=False)
    # Password hash as first authentication method, never the plain password. None for users who
    # only log in with single sign-on, so their password logins always fail
    password_hash = db.Column(db.String(256))
    # Email must be valid, and a number sent to it is second authentication method
    email = db.Column(db.String(128), unique=True)
    # Full name including last name(s)
    fullname = db.Column(db.String(MAX_FULLNAME_LENGTH), nullable=False)
    # Roles: keys of ROLES, from the lowest to the highest (sorted_roles())
    roles = db.Column(db.ARRAY(db.String(16)), nullable=False, default=lambda: ['student'])
    # One of USER_STATUSES. Administrators suspend and activate users in /admin/users
    status = db.Column(db.String(16), nullable=False, default='active')
    # Color scheme: 'default' follows the operating system, 'light' or 'dark' force one
    color_scheme = db.Column(db.String(8), nullable=False, default='default')
    # Font of the site, one of the keys of FONTS
    font = db.Column(db.String(16), nullable=False, default=DEFAULT_FONT)
    # Language of the interface: 'default' follows the browser, or one of the keys of LANGUAGES
    language = db.Column(db.String(8), nullable=False, default='default')
    # Bytes of the student repo, measured after the answer of each run that commits to it, which
    # the next run checks against STUDENT_REPO_MAX_SIZE (repos/disk_space.py), and administrators
    # see in the users page with the ones of the professor repos (ProfessorRepo.repo_size). None
    # until the first run of the user
    student_repo_size = db.Column(db.BigInteger)
    # The avatar of the user, their photo, a new guid each time that they change it, which names its
    # files and its URL (avatars.py), or None if they have none
    avatar_guid = db.Column(db.String(32), unique=True)
    # Access all grades this user got in evaluations
    # backref adds a reference to this user in the Progress model. The database deletes the
    # progress of a deleted user (ON DELETE CASCADE), so SQLAlchemy does not load it to delete it
    progress = db.relationship('Progress', backref='role', passive_deletes=True)

    def __repr__(self):
        """ Readable string representation for debugging/testing """
        return f'<User {self.username}>'

    def has_public_name(self) -> bool:
        """ Return whether the pages of the academic units show the name of the professor to
        everybody: neither the suspended accounts, nor who has no full name, since a username is not
        public """
        return self.status == 'active' and bool(self.fullname)

    @staticmethod
    def public_name_condition():
        """ Return the SQL condition of the users with a public name (has_public_name()) """
        return db.and_(User.status == 'active', User.fullname != '')

    def has_professor_page(self) -> bool:
        """ Return whether every logged user sees the page of the user, a professor
        (profiles/user_access.py) """
        return self.status == 'active' and 'professor' in self.roles

    @staticmethod
    def logged_id() -> int | None:
        """ Return the id of the logged user, or None if nobody is logged in """
        user = flask.session.get('user')
        if not user:
            return None
        return db.session.scalar(db.select(User.id).filter_by(username=user.get('email')))

    @staticmethod
    def find(user_id: int) -> 'User | None':
        """ Return the user of the given id, or None. Ids out of the range of the column are None,
        instead of an error of the database """
        if not is_id(user_id):
            return None
        return db.session.get(User, user_id)

    @staticmethod
    def store_student_repo_size(username: str, size: int):
        """ Store the bytes of the student repo of the user, in a transaction of its own, so it
        never commits the changes of the request """
        execute_apart(db.update(User).filter_by(username=username)
            .values(student_repo_size=size))

    @staticmethod
    def set_avatar(username: str, files: dict | None) -> tuple:
        """ Replace the avatar of the user with the one of the given files (make_avatar()), or
        remove it (None), in the transaction of the request. Return its guid (None if removed) and
        the one of the avatar that they had, whose files the caller deletes after the commit
        (delete_avatar()), so the database never names files that do not exist. The row stays
        locked until then, so two requests at once do not leave the files of one of them behind.
        Raise OSError if the files cannot be written """
        old_guid = db.session.scalar(db.select(User.avatar_guid).filter_by(username=username)
            .with_for_update())
        avatar_guid = store_avatar(username, files) if files else None
        db.session.execute(db.update(User).filter_by(username=username)
            .values(avatar_guid=avatar_guid))
        return avatar_guid, old_guid

    @staticmethod
    def get_avatar(avatar_guid: str, size: str):
        """ Send the avatar of the guid in the given size (a key of AVATAR_SIZES) to a logged
        user. Visitors get 404, as for an avatar that does not exist """
        username = None
        if (flask.session.get('user') and size in AVATAR_SIZES
                and GUID_PATTERN.fullmatch(avatar_guid)):
            username = db.session.scalar(
                db.select(User.username).filter_by(avatar_guid=avatar_guid))
        if not username:
            flask.abort(404)
        return send_avatar(username, avatar_guid, size)

class Progress(db.Model):
    """ The progress is the grade that a user got in each evaluation (a problem or a page) of a
    course, in their section of the course """
    # SQLAlchemy uses the class name for the table, we override it for lowercase
    __tablename__ = 'progress'
    # A user has one grade per evaluation in each section, which store() replaces in one statement,
    # so two requests at the same time (e.g. answers from two tabs) never store two. Its index finds
    # the grades of a user in a course too
    __table_args__ = (db.UniqueConstraint('user_id', 'course', 'section_code', 'evaluation',
        name='progress_evaluation_key'),)
    # Progress are identified using incremental integer numbers
    id = db.Column(db.Integer, primary_key=True)
    # The user id number who made a progress (got a grade). Deleting the user deletes it
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # Name of the course where user got this grade, as in vygoj.json, e.g. 'CI0112', and the code
    # of the section of the user (NO_SECTION_CODE outside a section), so a student who repeats the
    # course in another section starts again, as their answers and the branches of their student
    # repo
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    # The name of the evaluation solved
    evaluation = db.Column(db.String(64), nullable=False)
    # The grade obtained: the percentage of the points of the problem that its last run earned,
    # from 0 to 100 (ProblemController.grade())
    grade = db.Column(db.Float(), nullable=False)

    @staticmethod
    def store(course: str, section_code: str, evaluation: str, grade: float):
        """ Save the last grade the logged user got in an evaluation of the course in the section
        of the given code, replacing the previous one, and commit it. The judge calls it through
        store_grade() of courses/course_grade.py, which also keeps the history of the grade """
        user = flask.session.get('user')
        user_id = user and db.session.scalar(
            db.select(User.id).filter_by(username=user['email']))
        if not user_id:
            return
        statement = postgresql.insert(Progress).values(user_id=user_id, course=course,
            section_code=section_code, evaluation=evaluation, grade=grade)
        db.session.execute(statement.on_conflict_do_update(constraint='progress_evaluation_key',
            set_={ 'grade': statement.excluded.grade }))
        db.session.commit()

    @staticmethod
    def load(course: str, section_code: str) -> dict:
        """ Return the grades of the logged user in the given course, in the section of the given
        code, as {evaluation: grade}, with two decimals, which the progress weighs by the weights
        of each problem """
        user = flask.session.get('user')
        if not user:
            return {}
        rows = db.session.execute(db.select(Progress.evaluation, Progress.grade).join(User)
            .filter(User.username == user['email'], Progress.course == course,
                Progress.section_code == section_code))
        return {evaluation: round(grade, 2) for evaluation, grade in rows}

    @staticmethod
    def load_grade(course: str, section_code: str, evaluation: str,
            user_id: int = None) -> float | None:
        """ Return the grade of the logged user, or of the user of the given id (a student whom
        their professor reviews), in an evaluation of the given course, in the section of the
        given code, with two decimals, as load() does, or None if they have none, which the
        problem page shows """
        user_id = user_id or User.logged_id()
        if not user_id:
            return None
        grade = db.session.scalar(db.select(Progress.grade).filter(Progress.user_id == user_id,
            Progress.course == course, Progress.section_code == section_code,
            Progress.evaluation == evaluation))
        return round(grade, 2) if grade is not None else None

    @staticmethod
    def of_users(course: str, section_code: str, user_ids: list) -> dict:
        """ Return the grades of the given users in the given course, in the section of the given
        code, as {user id: {evaluation: grade}}, with two decimals, as load() does. Users without
        grades are not in it. The professor of a section sees them (section_progress.py) """
        if not user_ids:
            return {}
        rows = db.session.execute(db.select(Progress.user_id, Progress.evaluation, Progress.grade)
            .filter(Progress.course == course, Progress.section_code == section_code,
                Progress.user_id.in_(user_ids)))
        grades = {}
        for user_id, evaluation, grade in rows:
            grades.setdefault(user_id, {})[evaluation] = round(grade, 2)
        return grades

# Failed logins are counted during this time. When a limit is reached, logins are rejected until
# the oldest failures are older than this
LOGIN_WINDOW = datetime.timedelta(minutes=15)
# Failed logins allowed in the window for a user from the same address. It stops a student from
# guessing the password of a classmate
MAX_FAILURES_PER_USER = 5
# Failed logins allowed in the window from the same address, for any users. It stops robots that
# try many users. It is larger because a whole laboratory may share the same public address
MAX_FAILURES_PER_ADDRESS = 30

class LoginAttempt(db.Model):
    """ A failed login, kept for a while to limit password guessing. Counts are stored in the
    database, so all the gunicorn workers share them, and they survive restarts """
    __tablename__ = 'login_attempts'
    # Attempts are identified using incremental integer numbers
    id = db.Column(db.Integer, primary_key=True)
    # Username typed, even if no user has it, so the limit does not reveal which users exist
    username = db.Column(db.String(128), nullable=False, index=True)
    # Network address of the client. Behind a reverse proxy, see TRUSTED_PROXIES in config.py
    address = db.Column(db.String(64), nullable=False, index=True)
    # When the attempt failed
    time = db.Column(db.DateTime(timezone=True), nullable=False, index=True)

    @staticmethod
    def is_blocked(username: str, address: str) -> bool:
        """ True if the given user from the given address cannot try to log in for a while. The
        limit is not per username alone, otherwise anybody could lock the account of a classmate
        by typing wrong passwords before an exam """
        recent = (db.select(db.func.count()).select_from(LoginAttempt)
            .filter(LoginAttempt.time > LoginAttempt.now() - LOGIN_WINDOW,
                LoginAttempt.address == address))
        if db.session.scalar(recent) >= MAX_FAILURES_PER_ADDRESS:
            return True
        failures = db.session.scalar(recent.filter(LoginAttempt.username == username))
        return failures >= MAX_FAILURES_PER_USER

    @staticmethod
    def record_failure(username: str, address: str):
        """ Remember a failed login of the given user from the given address """
        now = LoginAttempt.now()
        # Forget the attempts out of the window, so the table does not grow forever
        db.session.execute(db.delete(LoginAttempt).filter(LoginAttempt.time <= now - LOGIN_WINDOW))
        db.session.add(LoginAttempt(username=username, address=address, time=now))
        db.session.commit()

    @staticmethod
    def clear(username: str, address: str):
        """ Forget the failed logins of the given user from the given address, after a success """
        db.session.execute(db.delete(LoginAttempt).filter(LoginAttempt.username == username,
            LoginAttempt.address == address))
        db.session.commit()

    @staticmethod
    def now() -> datetime.datetime:
        """ Current time with time zone, as stored in the database """
        return datetime.datetime.now(datetime.timezone.utc)

logged_users = set()

# Maximum length of the passwords. Hashing is slow on purpose, so huge passwords would let a client
# keep the server busy
MAX_PASSWORD_LENGTH = 256
# Minimum length of the new passwords that users choose in their preferences. Administrators can do
# everything, so their passwords must not be easy to guess, also the ones of manage.py
MIN_PASSWORD_LENGTH = 8
MIN_ADMIN_PASSWORD_LENGTH = 12

# Hash of a password nobody has. Login checks it when the user does not exist, so the response
# takes the same time for existing and missing users, and timing does not reveal the usernames
_MISSING_USER_HASH = generate_password_hash('this user does not exist')

# Color schemes of the site that users choose, with their names: default follows the operating
# system, and light or dark force one
COLOR_SCHEMES = {
    'default': lazy_gettext('Default'),
    'light': lazy_gettext('Light mode'),
    'dark': lazy_gettext('Dark mode'),
}

# Longest URL accepted in the next parameter of the login page
MAX_NEXT_URL_LENGTH = 512

def safe_next_url(url):
    """ Return the given URL if it is a page of this site where to go after logging in, or None.
    The URL comes from the query string of the login page (/user?next=/problem/C/p), so anybody
    could write a link to the login page of VygOJ that redirects to a fake site after logging in
    (open redirect). Only paths of this site are accepted, such as /problem/CI0112/hello """
    if not isinstance(url, str) or len(url) > MAX_NEXT_URL_LENGTH:
        return None
    # Browsers read //host and /\host as other sites, and they remove tabs and new lines from
    # URLs, so /<tab>/host becomes //host. Control characters are rejected for that reason
    if (not url.startswith('/') or url.startswith('//') or '\\' in url
            or any(ord(char) < 32 or ord(char) == 127 for char in url)):
        return None
    parts = urllib.parse.urlsplit(url)
    return url if not parts.scheme and not parts.netloc else None

def end_session(clear_browser: bool = True):
    """ End the session of this request (UserSession), remove the logged user and the rest of the
    session (e.g. its CSRF token), and ask the browser to delete the data that the pages of the
    user keep in it (localStorage), with the Clear-Site-Data header of the response (set_headers()
    of main.py), so the next user of the browser never gets it. A browser without the header keeps
    it, but the pages of another user delete it before they read it (static/js/storage-owner.js).
    A session that ended for lack of activity keeps it (not clear_browser), so the user who logs
    in again finds the code that they typed """
    UserSession.end_current()
    # Also the permanence of the cookie of a trusted session
    flask.session.clear()
    flask.g.clear_site_data = clear_browser

def log_out():
    """ Remove the logged user and the rest of the session (end_session()) """
    log_event('logout')
    end_session()
    flask.flash(gettext('User logged out'), 'warning')
    return flask.redirect(flask.url_for('get_index'))

def save_color_scheme():
    """ The logged user chose a color scheme in the menu of the header, which applies it at once and
    saves it here, apart from the other preferences (header.js) """
    user = flask.session.get('user')
    if not user:
        return flask.jsonify({ 'error': gettext('Your session ended.') }), 401
    color_scheme = flask.request.form.get('color_scheme')
    if color_scheme not in COLOR_SCHEMES:
        flask.abort(400)
    if color_scheme != user.get('color_scheme'):
        db.session.execute(db.update(User).filter_by(username=user['email'])
            .values(color_scheme=color_scheme))
        db.session.commit()
        flask.session['user'] = { **user, 'color_scheme': color_scheme }
        log_event('preferences', { 'color_scheme': color_scheme })
    return '', 204

def suspended_message() -> str:
    """ Return the message for suspended users who try to log in, or who were logged in when an
    administrator suspended them, in the language of the request """
    return gettext('Your account is suspended. Ask the administrator.')

def password_stamp(password_hash: str | None) -> str:
    """ Return a short fingerprint of the password hash of a user, which the session keeps to end
    when the password changes. Sessions are signed, but not encrypted, so they have a fingerprint
    of the hash, never the hash """
    return hashlib.sha256((password_hash or '').encode()).hexdigest()[:16]

def refresh_session():
    """ Log out the logged user if an administrator suspended or deleted them after they logged in,
    if their password changed in another session, if another session of theirs ended this one, or
    if it ended for lack of activity (UserSession.expired()), and take the changes of their full
    name, roles, avatar, and color scheme, which the header changes in any page. Every request
    checks the user and the session in the database, and writes the activity of the session
    (UserSession.touch()) """
    user = flask.session.get('user')
    # Static files do not need the user, and they are most of the requests
    if not user or flask.request.endpoint in (None, 'static'):
        return
    db_user = db.session.scalar(db.select(User).filter_by(username=user.get('email')))
    if not db_user or db_user.status != 'active':
        log_event('logout', { 'reason': 'suspended' if db_user else 'deleted' })
        end_session()
        logged_users.discard(user.get('email'))
        flask.flash(suspended_message() if db_user else gettext('Your account was deleted.'),
            'error')
        return
    # E.g. a session forgotten open in a computer lab, after the user changed the password at home
    if user.get('password_stamp') != password_stamp(db_user.password_hash):
        log_event('logout', { 'reason': 'password changed' })
        end_session()
        flask.flash(gettext('Your password changed. Log in with the new one.'), 'warning')
        return
    # E.g. a session forgotten open in a computer lab, which the user ended from their laptop
    user_session = UserSession.current()
    if not user_session or user_session.user_id != db_user.id:
        log_event('logout', { 'reason': 'ended' })
        end_session()
        flask.flash(gettext('This session was ended from another one. Log in again.'), 'warning')
        return
    # The data of the pages stays encrypted in the browser, for this user (browser_storage.py)
    if user_session.expired():
        log_event('logout', { 'reason': 'idle' })
        end_session(clear_browser=False)
        flask.flash(user_session.expiry_message(), 'warning')
        return
    user_session.touch()
    current = { name: getattr(db_user, name) for name in ('fullname', 'roles', 'avatar_guid',
        'color_scheme') }
    if any(user.get(name) != value for name, value in current.items()):
        user.update(current)
        flask.session['user'] = user

class UserForm(flask_wtf.FlaskForm):
    """ If no user is logged in, show the login form, otherwise the preferences form """
    # Email field is is the user identification. The validators list are triggered when user
    # clicks the submit button. If a validator fails, the submit action is cancelled allowing user
    # fix data. DataRequired validator ensures the field is not submitted empty.
    # StringField renders <input type=text> element
    # The 'User name' is the field lab
    #username = wtforms.StringField('User name', validators=[validators.DataRequired()])
    # Usernames have from 1 character, as administrators create them, to the size of their column
    email = wtforms.StringField(lazy_gettext('Username/Email'),
        validators=[validators.Length(1, MAX_USERNAME_LENGTH)])
    # Password is required to login or to change password
    password = wtforms.PasswordField(lazy_gettext('Password'),
        validators=[validators.Length(max=MAX_PASSWORD_LENGTH)])
    # Used only when user wants to change password
    new_password = wtforms.PasswordField(lazy_gettext('New password'),
        validators=[validators.Length(max=MAX_PASSWORD_LENGTH)])
    # Asked to make user be sure the new password is well typed
    confirm_password = wtforms.PasswordField(lazy_gettext('Confirm new password'),
        validators=[validators.EqualTo('new_password',
            message=lazy_gettext('Passwords must match'))])
    # Full name of the user, needed to professors know their students and vice versa. The limit
    # is the size of its database column
    fullname = wtforms.StringField(lazy_gettext('Full name'),
        validators=[validators.Length(max=128)])
    # The photo of the user, so professors recognize their students (avatars.py), and the box that
    # removes the one that they have. A new photo wins over the box
    avatar = FileField(lazy_gettext('Choose a photo'))
    remove_avatar = wtforms.BooleanField(lazy_gettext('Remove my photo'))
    # Color scheme preference (COLOR_SCHEMES)
    color_scheme = wtforms.RadioField(lazy_gettext('Color scheme'),
        choices=choices(COLOR_SCHEMES.items()), default='default')
    # Font of the site. RadioField rejects values that are not in the choices
    font = wtforms.RadioField(lazy_gettext('Font'),
        choices=choices((key, label) for key, (label, _) in FONTS.items()), default=DEFAULT_FONT)
    # Language of the interface: default follows the browser, the others force one
    language = wtforms.RadioField(lazy_gettext('Language'),
        choices=choices([('default', lazy_gettext('Default')), *LANGUAGES.items()]),
        default='default')
    # The user trusts the computer of this session (a personal device), so it stays logged in
    # (user_sessions.py). It belongs to the session, not to the user
    trusted = wtforms.BooleanField(lazy_gettext('I trust this computer (it is my personal device)'))
    # Save button. SubmitField renders <input type=submit> element
    update = wtforms.SubmitField(lazy_gettext('Save'), id='confirm_button')
    # Login button, enabled when user is not logged in
    login = wtforms.SubmitField(lazy_gettext('Login'), id='login_button', name='login')
    # Logout button, when user is logged in
    logout = wtforms.SubmitField(lazy_gettext('Logout'), id='reject_button', name='action')
    # Delete account button, if it is allowed
    delete_account = wtforms.SubmitField(lazy_gettext('Delete account'), id='delete_button',
        name='action')

    @staticmethod
    def show_form(providers: list, resume_tab, after_login):
        """ Show the login or preferences form to the user. The login form offers the given
        single sign-on providers too, and the page of the preferences has a tab with the résumé of
        the user, whose data the given function returns (ResumeController.tab()). After a login,
        the other function gives the user what others prepared for them (after_login() of
        login_tasks.py). The modules of both import this one """
        user = flask.session.get('user')
        # Page to go after logging in, e.g. the problem where the student wanted to run code. The
        # login form has no action, so it posts to this URL and keeps the next parameter
        next_url = safe_next_url(flask.request.args.get('next'))
        current = UserSession.current() if user else None
        # Fill the form with the data of the logged in user, if any, and of their session
        form = UserForm(data=UserForm.stored_values(user, current))
        if not user:
            # User is not logged in, the password field is required to login. The list of
            # validators is shared by every form, so it is replaced instead of extended: otherwise
            # one visit to the login page makes the password required in the preferences too. It is
            # replaced before validating the form, and WTForms sets the flags of a field (which
            # give the required attribute of the input) when the form is created, so it is set too.
            # InputRequired rejects only an empty field, as the browser does: a password of spaces
            # is a password
            form.password.validators = [*form.password.validators, validators.InputRequired()]
            form.password.flags.required = True
        # If user accepted the dialog
        if form.validate_on_submit():
            if form.logout.data:
                return log_out()
            # If user was logged in, update preferences, otherwise try to log in
            if not user:
                return UserForm.log_in(form, next_url, after_login)
            # Invalid preferences show the form again with their errors
            if UserForm.update_preferences(form, user):
                return flask.redirect(flask.url_for('user'))
        if user:
            # User is logged in, and wants to change preferences, update some labels
            form.password.label.text = gettext('Current password')
            # Browsers never fill a file field, so the photo of a form with errors is lost
            if form.avatar.data and not form.avatar.errors:
                form.avatar.errors = [gettext('Choose the photo again: it was not saved, because '
                    'the form has errors')]
        # Show the versatile form
        return UserForm.show_page(form, providers=providers, next_url=next_url,
            resume=resume_tab() if user else None)

    @staticmethod
    def stored_values(user: dict | None, current: UserSession | None) -> dict | None:
        """ Return the stored values of the preferences of the logged user, if any, and of the
        current session, for the fields of the form """
        return { **user, 'trusted': current.trusted } if user and current else user

    @staticmethod
    def show_page(form: 'UserForm', **fields):
        """ Show the page with the login form, or with the preferences of the logged user, with the
        other fields of its template """
        user = flask.session.get('user')
        current = UserSession.current() if user else None
        return flask.render_template('user.html', it={
            'title': gettext('User preferences') if user else gettext('User login'),
            'form': form,
            'user': user,
            'min_password_length': UserForm.min_password_length(user),
            # The sessions of the user in their browsers, and the one of this request
            'sessions': UserSession.of_user(current.user_id) if current else [],
            'current_session': current,
            **fields,
        })

    @staticmethod
    def show_preferences(resume: dict):
        """ Show the page of the preferences with the stored ones, and the given data of the Résumé
        tab, whose form was sent instead of theirs """
        form = UserForm(formdata=None,
            data=UserForm.stored_values(flask.session['user'], UserSession.current()))
        form.password.label.text = gettext('Current password')
        return UserForm.show_page(form, resume=resume)

    @staticmethod
    def update_preferences(form: 'UserForm', user: dict) -> bool:
        """ Save the preferences, the full name, the photo, and the new password chosen in the form
        for the logged in user, and the trust of the computer of their session. Return False, with
        the errors in the fields of the form, if they are not valid. The username identifies the
        user, so it is not changed """
        fullname = (form.fullname.data or '').strip()
        if not fullname:
            form.fullname.errors.append(gettext('Type your full name'))
        # Users who logged in with single sign-on change their password in their provider
        new_password = '' if user.get('sso') else form.new_password.data
        if new_password:
            UserForm.check_password_change(form, user)
        avatar_files = UserForm.read_avatar(form)
        if any(field.errors for field in (form.fullname, form.password, form.new_password,
                form.avatar)):
            return False
        # Save the chosen color scheme, font, and language in the database and in the session
        preferences = {
            'color_scheme': form.color_scheme.data,
            'font': form.font.data,
            'language': form.language.data,
        }
        values = { **preferences, 'fullname': fullname }
        # The log has the full name before and after, as the changes of administrators
        # (user_update), and tells that the password changed, never the password nor its hash
        trusted = bool(form.trusted.data)
        data = { **preferences, 'trusted': trusted }
        if fullname != user.get('fullname'):
            data['fullname'] = [user.get('fullname'), fullname]
        if new_password:
            values['password_hash'] = generate_password_hash(new_password)
            data['password'] = True
        old_avatar = None
        if avatar_files or form.remove_avatar.data:
            try:
                values['avatar_guid'], old_avatar = User.set_avatar(user['email'], avatar_files)
            except OSError:
                db.session.rollback()
                flask.current_app.logger.exception('could not store the avatar of %s',
                    user['email'])
                form.avatar.errors.append(gettext('The photo could not be saved. Try again later.'))
                return False
            # The log tells that the photo changed, never the photo nor its guid
            if avatar_files or old_avatar:
                data['avatar'] = 'changed' if avatar_files else 'removed'
        db.session.execute(db.update(User).filter_by(username=user['email']).values(**values))
        UserSession.trust_current(trusted)
        db.session.commit()
        delete_avatar(user['email'], old_avatar)
        if new_password:
            # This session stays open, the other sessions of the user end at their next request
            user['password_stamp'] = password_stamp(values['password_hash'])
        user.update(preferences, fullname=fullname,
            avatar_guid=values.get('avatar_guid', user.get('avatar_guid')))
        flask.session['user'] = user
        log_event('preferences', data)
        flask.flash(gettext('Preferences updated successfully.'), 'success')
        return True

    @staticmethod
    def read_avatar(form: 'UserForm') -> dict | None:
        """ Return the files of the avatar made from the picture chosen in the form (make_avatar()),
        or None without picture, or with an error in its field if it is not valid """
        if not form.avatar.data:
            return None
        try:
            # A larger picture is not read whole
            return make_avatar(form.avatar.data.read(MAX_PICTURE_BYTES + 1))
        except PictureError as error:
            form.avatar.errors.append(gettext('The photo is too big: up to 1 MiB and %(side)d '
                'pixels per side', side=MAX_PICTURE_SIDE) if str(error) == 'too_big'
                else gettext('The photo is not a valid JPEG, PNG, WebP, or AVIF picture'))
            return None

    @staticmethod
    def min_password_length(user: dict | None) -> int:
        """ Return the minimum length of a new password of the given user of the session """
        if user and 'admin' in user['roles']:
            return MIN_ADMIN_PASSWORD_LENGTH
        return MIN_PASSWORD_LENGTH

    @staticmethod
    def check_password_change(form: 'UserForm', user: dict):
        """ Add errors to the password fields of the form if the current password is not the
        one of the user of the session, or the new one is too short. Wrong current passwords count
        and are logged as failed logins, so they cannot be guessed here either """
        username = user['email']
        address = (flask.request.remote_addr or '')[:64]
        if LoginAttempt.is_blocked(username, address):
            log_event('login_blocked', { 'reason': 'preferences' })
            form.password.errors.append(gettext('Too many failed logins. Wait %(minutes)d minutes '
                'and try again.', minutes=LOGIN_WINDOW.seconds // 60))
        else:
            db_user = db.session.scalar(db.select(User).filter_by(username=username))
            password_hash = (db_user.password_hash if db_user and db_user.password_hash
                else _MISSING_USER_HASH)
            if check_password_hash(password_hash, form.password.data or ''):
                LoginAttempt.clear(username, address)
            else:
                LoginAttempt.record_failure(username, address)
                log_event('login_failed', { 'reason': 'preferences' })
                form.password.errors.append(gettext('Wrong password'))
        if len(form.new_password.data) < UserForm.min_password_length(user):
            form.new_password.errors.append(gettext('The new password is too short'))

    @staticmethod
    def log_in(form: 'UserForm', next_url: str, after_login):
        """ Log in the user typed in the form if the password matches, give them what others
        prepared for them with the given function, and go to next_url """
        name = form.email.data
        address = (flask.request.remote_addr or '')[:64]
        # Do not even check the password while blocked, so guessing gives no information
        if LoginAttempt.is_blocked(name, address):
            log_event('login_blocked', user=name, role=None)
            flask.flash(gettext('Too many failed logins. Wait %(minutes)d minutes and try again.',
                minutes=LOGIN_WINDOW.seconds // 60), 'error')
            return flask.redirect(flask.url_for('user', next=next_url))
        # Find the user in the database and compare the typed password with its hash
        db_user = db.session.scalar(db.select(User).filter_by(username=name))
        password_hash = (db_user.password_hash if db_user and db_user.password_hash
            else _MISSING_USER_HASH)
        password_ok = check_password_hash(password_hash, form.password.data or '')
        if not db_user or not password_ok:
            LoginAttempt.record_failure(name, address)
            log_event('login_failed', user=name, role=None)
            flask.flash(gettext('Invalid user or password'), 'error')
            return flask.redirect(flask.url_for('user', next=next_url))
        LoginAttempt.clear(name, address)
        # Checked after the password, so only the owner of the account learns that it is suspended
        if db_user.status != 'active':
            log_event('login_failed', { 'reason': 'suspended' }, user=name, role=db_user.roles)
            flask.flash(suspended_message(), 'error')
            return flask.redirect(flask.url_for('user', next=next_url))
        response = start_session(db_user, next_url)
        after_login(db_user)
        return response

def start_session(db_user: User, next_url: str | None, provider: str = None):
    """ Log in the given user, authenticated by password or by the single sign-on provider of
    the given key, and go to next_url """
    # A new session for the logged user, so nothing stored before the login (such as a CSRF
    # token that an attacker could have planted) is kept
    flask.session.clear()
    flask.session['user'] = {
        'email': db_user.username,
        'fullname': db_user.fullname,
        'roles': db_user.roles,
        'color_scheme': db_user.color_scheme,
        'font': db_user.font,
        'language': db_user.language,
        'avatar_guid': db_user.avatar_guid,
        'password_stamp': password_stamp(db_user.password_hash),
    }
    if provider:
        # The preferences hide the password of users who logged in with single sign-on
        flask.session['user']['sso'] = provider
    flask.session['session_guid'] = UserSession.start(db_user.id)
    logged_users.add(db_user.username)
    # The student repo keeps the history of the solutions of the user. Without it the user still
    # logs in, and the first run creates it
    try:
        StudentRepo(db_user.username).create()
    except (GitError, OSError, ValueError):
        flask.current_app.logger.exception('could not create the student repo of user %s',
            db_user.username)
    flask.flash(gettext('Logged in successfully.'), 'success')
    log_event('login', { 'provider': provider } if provider else None)
    return flask.redirect(next_url or flask.url_for('get_index'))
