""" The sessions of the users: a row per login in a browser (UserSession, user_sessions table),
whose guid the session cookie keeps. Users see their sessions in their preferences, end the ones of
other browsers, e.g. one forgotten open in a computer lab, which the server rejects at their next
request (refresh_session() of users.py), and trust the computer of theirs: its session lasts
TRUSTED_SESSION_DAYS without use, also after the browser closes, and the others end after
SESSION_IDLE_MINUTES without activity. See "Sessions" in design/readme.adoc """
import datetime
import secrets

import flask
from flask import current_app as app
from flask_babel import gettext

from activity_log import log_event
from db import db, execute_apart, is_id
from settings import SettingsError

# Sessions of a user: a new login ends the least recently used ones beyond it, so logins do not
# fill the table
MAX_SESSIONS_PER_USER = 16
# Time between two updates of the last activity of a session, so requests do not write it each time
ACTIVITY_RESOLUTION = datetime.timedelta(minutes=1)
# Characters of the user agent of a browser that are kept, which tell its browser and system
MAX_USER_AGENT_LENGTH = 256
# Endpoints that the pages ask for by themselves, which are not activity of the user: the status of
# the backends, which every page asks for every minute, would keep a forgotten session active
PASSIVE_ENDPOINTS = ('get_status',)
# Longest time between two signals of the activity of the user in a page (session-activity.js),
# which is also at most a third of SESSION_IDLE_MINUTES
MAX_ACTIVITY_INTERVAL = datetime.timedelta(minutes=5)
# Settings of config.py with the duration of the sessions, integers greater than 0
SESSION_SETTINGS = ('SESSION_IDLE_MINUTES', 'TRUSTED_SESSION_DAYS')
# Browsers and systems by a text of their user agent, in the order they are looked for: Edge and
# Opera also write Chrome, Chrome also writes Safari, and Android also writes Linux. iPads write
# Macintosh, as Safari of macOS
BROWSERS = (('Edg/', 'Edge'), ('OPR/', 'Opera'), ('Firefox/', 'Firefox'), ('FxiOS/', 'Firefox'),
    ('CriOS/', 'Chrome'), ('Chrome/', 'Chrome'), ('Safari/', 'Safari'))
SYSTEMS = (('Windows', 'Windows'), ('Android', 'Android'), ('iPhone', 'iOS'), ('CrOS', 'ChromeOS'),
    ('Macintosh', 'macOS'), ('Linux', 'Linux'))

def now() -> datetime.datetime:
    """ Return the current time with time zone, as stored in the database """
    return datetime.datetime.now(datetime.timezone.utc)

def check_config(config: dict):
    """ Raise SettingsError if a duration of the sessions in config.py is not valid """
    for name in SESSION_SETTINGS:
        value = config[name]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise SettingsError(f'{name} in config.py must be an integer greater than 0')

def idle_limit() -> datetime.timedelta:
    """ Return the time without activity after which a session that is not trusted ends """
    return datetime.timedelta(minutes=app.config['SESSION_IDLE_MINUTES'])

def trusted_limit() -> datetime.timedelta:
    """ Return the time without use after which a trusted session ends, which its cookie lasts """
    return datetime.timedelta(days=app.config['TRUSTED_SESSION_DAYS'])

def activity_interval() -> int:
    """ Return the seconds between two signals of the activity of the user in a page """
    return int(min(MAX_ACTIVITY_INTERVAL, idle_limit() / 3).total_seconds())

def expired_condition(time: datetime.datetime):
    """ Return the condition of the sessions that ended at the time for lack of activity """
    return db.or_(
        db.and_(db.not_(UserSession.trusted), UserSession.last_active < time - idle_limit()),
        db.and_(UserSession.trusted, UserSession.last_active < time - trusted_limit()))

class UserSession(db.Model):
    """ A session of a user in a browser, from their login until they log out, another session of
    theirs ends it, or the server ends it (e.g. the user was suspended) """
    __tablename__ = 'user_sessions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False,
        index=True)
    # Random identifier of the session, which its cookie keeps. Cookies are signed, so it cannot be
    # forged, and a cookie of an ended session finds no row
    session_guid = db.Column(db.String(32), nullable=False, unique=True)
    # When the user logged in, and the last request of the user (not of the pages by themselves,
    # PASSIVE_ENDPOINTS), written at most every ACTIVITY_RESOLUTION
    created = db.Column(db.DateTime(timezone=True), nullable=False)
    last_active = db.Column(db.DateTime(timezone=True), nullable=False)
    # Network address and user agent of the browser at the login, so the user recognizes it
    address = db.Column(db.String(64), nullable=False)
    user_agent = db.Column(db.String(MAX_USER_AGENT_LENGTH), nullable=False)
    # True if the user trusts the computer of the session (a personal device): it lasts
    # TRUSTED_SESSION_DAYS without use instead of SESSION_IDLE_MINUTES without activity
    trusted = db.Column(db.Boolean, nullable=False, default=False)

    @staticmethod
    def start(user_id: int) -> str:
        """ Store a new session of the user in this browser, not trusted, and return its guid.
        The sessions of the user that ended for lack of activity, and the least recently used
        ones beyond MAX_SESSIONS_PER_USER, are deleted """
        time = now()
        db.session.execute(db.delete(UserSession).filter(UserSession.user_id == user_id,
            expired_condition(time)))
        kept = (db.select(UserSession.id).filter_by(user_id=user_id)
            .order_by(UserSession.last_active.desc()).limit(MAX_SESSIONS_PER_USER - 1))
        db.session.execute(db.delete(UserSession).filter(UserSession.user_id == user_id,
            UserSession.id.not_in(kept)))
        guid = secrets.token_hex(16)
        db.session.add(UserSession(user_id=user_id, session_guid=guid, created=time,
            last_active=time, address=str(flask.request.remote_addr or '')[:64],
            user_agent=flask.request.headers.get('User-Agent', '')[:MAX_USER_AGENT_LENGTH],
            trusted=False))
        db.session.commit()
        return guid

    @staticmethod
    def current() -> 'UserSession | None':
        """ Return the session of this request, or None if its cookie has none or it ended """
        guid = flask.session.get('session_guid')
        if not isinstance(guid, str):
            return None
        return db.session.scalar(db.select(UserSession).filter_by(session_guid=guid))

    @staticmethod
    def end_current():
        """ Delete the session of this request, if any, in a transaction of its own """
        guid = flask.session.get('session_guid')
        if isinstance(guid, str):
            execute_apart(db.delete(UserSession).filter_by(session_guid=guid))

    @staticmethod
    def of_user(user_id: int) -> list:
        """ Return the sessions of the user that did not end for lack of activity, the most
        recently used first """
        return db.session.scalars(db.select(UserSession).filter_by(user_id=user_id)
            .filter(db.not_(expired_condition(now())))
            .order_by(UserSession.last_active.desc(), UserSession.id.desc())).all()

    def expired(self) -> bool:
        """ True if the session ended for lack of activity: SESSION_IDLE_MINUTES without
        activity, or TRUSTED_SESSION_DAYS without use if it is trusted """
        return now() - self.last_active > (trusted_limit() if self.trusted else idle_limit())

    def expiry_message(self) -> str:
        """ Return the message for the user whose session ended for lack of activity """
        if self.trusted:
            return gettext('Your session ended after %(days)d days without use. Log in again.',
                days=app.config['TRUSTED_SESSION_DAYS'])
        return gettext('Your session ended after %(minutes)d minutes without activity. Log in '
            'again.', minutes=app.config['SESSION_IDLE_MINUTES'])

    def touch(self):
        """ Write the time of this request as the last activity of the session, unless the page
        asked by itself, or the last one is recent. It is written apart from the changes of the
        request, which may be half done """
        time = now()
        if (flask.request.endpoint not in PASSIVE_ENDPOINTS
                and time - self.last_active >= ACTIVITY_RESOLUTION):
            execute_apart(db.update(UserSession).filter_by(id=self.id).values(last_active=time))

    @staticmethod
    def utc(time: datetime.datetime) -> datetime.datetime:
        """ Return the time in UTC, as the preferences show it without scripts """
        return time.astimezone(datetime.timezone.utc)

    def device(self) -> str:
        """ Return the browser and system of the session, e.g. Firefox on Windows """
        agent = self.user_agent
        browser = next((name for text, name in BROWSERS if text in agent), None)
        system = next((name for text, name in SYSTEMS if text in agent), None)
        if browser and system:
            return gettext('%(browser)s on %(system)s', browser=browser, system=system)
        return browser or system or gettext('Unknown browser')

class SessionController:
    """ The routes of the sessions in the preferences of the user (main.py): trust the computer of
    this one, or end one of their other sessions, or all of them, which end at their next request;
    and the signal of the activity of the user in a page """

    @staticmethod
    def trust():
        """ Trust the computer of this session or not, as the checkbox of the form says. The
        cookie of a trusted session lasts TRUSTED_SESSION_DAYS, also after the browser closes
        (PERMANENT_SESSION_LIFETIME of main.py), and the others end with the browser """
        current = UserSession.current()
        if current:
            trusted = bool(flask.request.form.get('trusted'))
            execute_apart(db.update(UserSession).filter_by(id=current.id).values(trusted=trusted))
            flask.session.permanent = trusted
            log_event('session_trust', { 'trusted': trusted })
            flask.flash(gettext('This computer will stay logged in.') if trusted else gettext(
                'This computer will log out after %(minutes)d minutes without activity.',
                minutes=app.config['SESSION_IDLE_MINUTES']), 'success')
        return flask.redirect(flask.url_for('user'))

    @staticmethod
    def active():
        """ A page tells that the user is active in it (session-activity.js): the request already
        wrote the activity of the session (refresh_session()), or ended it, which the page shows """
        if not flask.session.get('user'):
            return flask.jsonify({ 'error': gettext('Your session ended.') }), 401
        return '', 204

    @staticmethod
    def end(session_id: int):
        """ End the given session of the logged user, if it is not this one (which logs out) """
        current = UserSession.current()
        if current and is_id(session_id) and session_id != current.id:
            SessionController.end_sessions(current, UserSession.id == session_id,
                gettext('The session ended. Its browser will have to log in again.'))
        return flask.redirect(flask.url_for('user'))

    @staticmethod
    def end_others():
        """ End every session of the logged user but this one """
        current = UserSession.current()
        if current:
            SessionController.end_sessions(current, UserSession.id != current.id,
                gettext('The other sessions ended. Their browsers will have to log in again.'))
        return flask.redirect(flask.url_for('user'))

    @staticmethod
    def end_sessions(current: UserSession, condition, message: str):
        """ Delete the sessions of the user of the current one that meet the condition, log their
        ids, and tell the user the message """
        ended = db.session.scalars(db.delete(UserSession)
            .filter(UserSession.user_id == current.user_id, condition)
            .returning(UserSession.id)).all()
        db.session.commit()
        if ended:
            log_event('session_end', { 'sessions': sorted(ended) })
            flask.flash(message, 'success')
