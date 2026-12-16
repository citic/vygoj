""" Users: login and logout, the limits of failed logins, suspended and deleted users, sessions
that end when their user changes, the sessions of each user in their browsers, which they end
from their preferences, the preferences with the change of the password, and the language of the
interface. See "Users", "Login attempts", "Sessions", and "Administrators" in design/readme.adoc """
import datetime
import html
import os
import re

import pytest

import conftest
import support
from db import db
from settings import SettingsError
from user_sessions import (ACTIVITY_RESOLUTION, MAX_SESSIONS_PER_USER, UserSession,
    activity_interval, check_config)
from users import LOGIN_WINDOW, MAX_FAILURES_PER_ADDRESS, MAX_FAILURES_PER_USER, LoginAttempt, User

def log_in(client, username: str, password: str, next_url: str = None, address: str = None):
    """ Send the login form, from the given network address, and return the response """
    url = '/user' if next_url is None else f'/user?next={next_url}'
    environ = { 'environ_base': { 'REMOTE_ADDR': address } } if address else {}
    return client.post(url, data={ 'email': username, 'password': password, 'login': 'Login' },
        **environ)

def session_user(client) -> dict | None:
    """ Return the user of the session of the client, or None """
    with client.session_transaction(base_url=support.BASE_URL) as session:
        return session.get('user')

def db_user(username: str) -> User:
    """ Return the user of the database, detached from its session """
    with conftest.app.app_context():
        user = db.session.scalar(db.select(User).filter_by(username=username))
        db.session.expunge_all()
        return user

def set_user(username: str, **values):
    """ Change the columns of the user in the database, as another request or process would """
    with conftest.app.app_context():
        db.session.execute(db.update(User).filter_by(username=username).values(**values))
        db.session.commit()

def add_failures(username: str, address: str, count: int, age: datetime.timedelta = None):
    """ Store failed logins of the user from the address, as old as age """
    with conftest.app.app_context():
        time = LoginAttempt.now() - (age or datetime.timedelta())
        db.session.add_all(LoginAttempt(username=username, address=address, time=time)
            for _ in range(count))
        db.session.commit()

# Login --------------------------------------------------------------------------------------------

def test_login_and_logout(client, student, log_events, data_folder):
    """ A login starts the session of the user, makes their student repo, and is logged """
    response = log_in(client, student.username, student.password)
    assert response.status_code == 302 and response.headers['Location'] == '/'
    assert session_user(client)['email'] == student.username
    assert os.path.isfile(data_folder / 'user' / 'ann' / 'student_repo' / 'HEAD')
    response = client.post('/logout')
    assert response.status_code == 302 and session_user(client) is None
    events = log_events('login', 'logout')
    assert [(event['event'], event['user']) for event in events] == [('login', 'ann'),
        ('logout', 'ann')]
    assert student.password not in str(log_events())

def test_login_is_not_a_visit(client, student, log_events):
    """ Opening the login page is a visit, and sending it is a login, not another visit (#184) """
    client.get('/user')
    log_in(client, student.username, student.password)
    client.get('/')
    preferences(client, student, fullname='Ann Li')
    assert [(event['event'], event['path']) for event in log_events()] == [('visit', '/user'),
        ('login', '/user'), ('visit', '/'), ('preferences', '/user')]

def header_user(response) -> tuple:
    """ Return the title and the caption of the user link of the header of the page, unescaped,
    the title None if it has none """
    match = re.search(r'<a class="?icon_control"?([^>]*)>.*?<span class="?caption"?>(.*?)</span>',
        response.text, re.DOTALL)
    assert match, 'the header has no user link'
    title = re.search(r'\stitle="([^"]*)"', match[1])
    return html.unescape(title[1]) if title else None, html.unescape(match[2]).strip()

def test_header_shows_the_full_name_of_the_user(client, make_user):
    """ The header shows the full name of the user, and its title their roles, from the lowest to
    the highest, and their username """
    user = make_user('ann@example.com', roles=('admin', 'student'), fullname='Ann Li O\'Neil')
    client.login(user)
    assert header_user(client.get('/')) == ('Student, Administrator · ann@example.com',
        'Ann Li O\'Neil')

def test_header_shows_the_username_of_a_user_without_name(client, make_user):
    """ A user without full name, or without roles, is shown by their username as a student """
    user = make_user('bob', roles=(), fullname='')
    client.login(user)
    assert header_user(client.get('/')) == ('Student · bob', 'bob')

def test_header_of_visitors(client):
    """ Visitors see the link to log in, without title """
    assert header_user(client.get('/user')) == (None, 'Login')

@pytest.mark.parametrize('next_url, location', [('/problem/CI0112/sum', '/problem/CI0112/sum'),
    ('https://evil.com', '/'), ('//evil.com', '/'), ('/\\evil.com', '/')])
def test_login_goes_to_the_next_page_of_the_site(client, student, next_url, location):
    """ After the login, the user goes to the next page only if it is a page of the site """
    response = log_in(client, student.username, student.password, next_url)
    assert response.headers['Location'] == location

def test_login_starts_a_new_session(client, student):
    """ Nothing of the session before the login is kept, e.g. a planted CSRF token """
    with client.session_transaction(base_url=support.BASE_URL) as session:
        session['planted'] = 'value'
    log_in(client, student.username, student.password)
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert 'planted' not in session

@pytest.mark.parametrize('username, password', [('ann', 'wrong password'),
    ('nobody', 'a good password'), ('ANN', 'a good password'), ('ann', ''),
    ('ann', 'a good password ')])
def test_failed_logins(client, student, log_events, username, password):
    """ A wrong user or password gets the same message, and is counted and logged with the typed
    username """
    assert student
    response = log_in(client, username, password)
    assert response.status_code in (200, 302)
    assert session_user(client) is None
    if password:
        assert response.status_code == 302
        assert ('error', 'Invalid user or password') in client.flashes()
        events = log_events('login_failed')
        assert [event['user'] for event in events] == [username] and not events[0]['role']

def test_user_without_password_cannot_log_in_with_one(client, make_user):
    """ Users of single sign-on have no password, so password logins always fail """
    make_user('sso', password=None)
    log_in(client, 'sso', '')
    log_in(client, 'sso', 'None')
    assert session_user(client) is None

def test_long_usernames_and_passwords(client, student):
    """ Usernames longer than their column and huge passwords are rejected by the form """
    assert student
    response = log_in(client, 'x' * 129, 'password')
    assert response.status_code == 200 and session_user(client) is None
    response = log_in(client, 'ann', 'x' * 100000)
    assert response.status_code == 200 and session_user(client) is None

# Visitors -----------------------------------------------------------------------------------------

@pytest.mark.parametrize('url', ['/course/CI0112', '/course/NOPE', '/problem/CI0112/sum',
    '/problem/NOPE/none', '/course/CI0112/section/new', '/section/1', '/section/999'])
def test_visitors_go_to_the_login(client, course_repo, url):
    """ A visitor who opens a page of a course goes to the login, which brings them back to it,
    whether the course exists or not, so visitors do not learn which courses exist (#184) """
    assert course_repo
    response = client.get(url)
    assert response.status_code == 302 and response.headers['Location'] == f'/user?next={url}'
    assert ('info', 'Log in to open this page.') in client.flashes()

def test_visitors_come_back_after_the_login(client, student, course_repo, log_events):
    """ After the login, the visitor gets the page that they opened, or 404 if they may not see
    it. Redirected visitors are not logged as visits of the page """
    assert course_repo
    support.enroll(conftest.app, student, support.add_section(conftest.app))
    location = client.get('/problem/CI0112/sum').headers['Location']
    response = log_in(client, student.username, student.password,
        location.partition('next=')[2])
    assert response.headers['Location'] == '/problem/CI0112/sum'
    assert client.get('/problem/CI0112/sum').status_code == 200
    assert client.get('/course/NOPE').status_code == 404
    assert [event['path'] for event in log_events('visit')] == ['/problem/CI0112/sum',
        '/course/NOPE']

def test_visitors_get_no_files_nor_data(client, course_repo):
    """ Files, versions, and actions of a course are not pages, so visitors get errors, not the
    login """
    assert course_repo
    assert client.get('/course/CI0112/files/img/course.svg').status_code == 404
    assert client.get('/problem/CI0112/picture/files/img/a.png').status_code == 404
    assert client.get('/problem/CI0112/sum/tests').status_code == 401
    assert client.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': { 'solution.c': 'x' } }).status_code == 401

# Limits of logins ---------------------------------------------------------------------------------

def test_limit_of_failures_per_user(client, student, make_user, log_events):
    """ After 5 failed logins of a user from an address, logins of that user from that address are
    rejected without checking the password; other users and addresses are not blocked """
    make_user('bob')
    for _ in range(MAX_FAILURES_PER_USER):
        log_in(client, student.username, 'wrong password')
    log_in(client, student.username, student.password)
    assert session_user(client) is None
    assert ('error', 'Too many failed logins. Wait 15 minutes and try again.') in client.flashes()
    assert len(log_events('login_blocked')) == 1
    log_in(client, 'bob', 'a good password')
    assert session_user(client)['email'] == 'bob'
    client.logout()
    log_in(client, student.username, student.password, address='10.0.0.2')
    assert session_user(client)['email'] == student.username

def test_limit_of_failures_per_address(client, student):
    """ After 30 failed logins from an address, for any users, every login from it is
    rejected """
    add_failures('someone', '127.0.0.1', MAX_FAILURES_PER_ADDRESS)
    log_in(client, student.username, student.password)
    assert session_user(client) is None
    log_in(client, student.username, student.password, address='10.0.0.3')
    assert session_user(client) is not None

def test_old_failures_do_not_count(client, student):
    """ Failures older than the window of 15 minutes do not count """
    add_failures(student.username, '127.0.0.1', MAX_FAILURES_PER_ADDRESS,
        LOGIN_WINDOW + datetime.timedelta(seconds=5))
    log_in(client, student.username, student.password)
    assert session_user(client) is not None

def test_successful_login_forgets_failures(client, student):
    """ A login forgets the failures of its user from its address """
    add_failures(student.username, '127.0.0.1', MAX_FAILURES_PER_USER - 1)
    log_in(client, student.username, student.password)
    with conftest.app.app_context():
        assert not LoginAttempt.is_blocked(student.username, '127.0.0.1')
        assert db.session.scalar(db.select(db.func.count()).select_from(LoginAttempt)) == 0

# Suspended and deleted users ----------------------------------------------------------------------

def test_suspended_users_cannot_log_in(client, student, log_events):
    """ A suspended user is told so only after a right password """
    set_user(student.username, status='suspended')
    log_in(client, student.username, 'wrong password')
    assert ('error', 'Invalid user or password') in client.flashes()
    log_in(client, student.username, student.password)
    assert session_user(client) is None
    assert ('error', 'Your account is suspended. Ask the administrator.') in client.flashes()
    assert log_events('login_failed')[-1]['data'] == { 'reason': 'suspended' }

@pytest.mark.parametrize('change, reason, message', [
    ({ 'status': 'suspended' }, 'suspended', 'Your account is suspended. Ask the administrator.'),
    (None, 'deleted', 'Your account was deleted.'),
    ({ 'password_hash': 'scrypt:32768:8:1$other$hash' }, 'password changed',
        'Your password changed. Log in with the new one.'),
])
def test_sessions_end_when_their_user_changes(client, student, change, reason, message):
    """ The session of a user that an administrator suspended or deleted, or whose password
    changed in another session, ends at its next request, which deletes the data of the pages in
    the browser """
    client.login(student)
    assert client.get('/').status_code == 200
    if change:
        set_user(student.username, **change)
    else:
        with conftest.app.app_context():
            db.session.execute(db.delete(User).filter_by(username=student.username))
            db.session.commit()
    response = client.get('/')
    assert response.status_code == 200 and session_user(client) is None
    assert message in response.text and response.headers['Clear-Site-Data'] == '"storage"'
    assert conftest.read_events('logout')[-1]['data'] == { 'reason': reason }

def test_sessions_take_the_new_roles(client, student):
    """ Roles and full name changed by an administrator take effect at the next request """
    client.login(student)
    set_user(student.username, roles=['student', 'professor'], fullname='Ann Li')
    client.get('/')
    user = session_user(client)
    assert user['roles'] == ['student', 'professor'] and user['fullname'] == 'Ann Li'

# Sessions -----------------------------------------------------------------------------------------

# User agents of browsers and the name of their device in the list of sessions
USER_AGENTS = {
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Safari/537.36': 'Chrome on Windows',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0': 'Edge on Windows',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) '
        'Version/18.1 Safari/605.1.15': 'Safari on macOS',
    'Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0':
        'Firefox on Linux',
    'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Mobile Safari/537.36': 'Chrome on Android',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like '
        'Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1': 'Chrome on iOS',
    'curl/8.7.1': 'Unknown browser',
}

def sessions_of(username: str) -> list:
    """ Return the sessions of the user in the database, detached, the most recently used first """
    with conftest.app.app_context():
        user_id = db.session.scalar(db.select(User.id).filter_by(username=username))
        sessions = UserSession.of_user(user_id)
        db.session.expunge_all()
        return sessions

def age_session(session_id: int, age: datetime.timedelta):
    """ Make the last activity of the session as old as age """
    with conftest.app.app_context():
        db.session.execute(db.update(UserSession).filter_by(id=session_id)
            .values(last_active=LoginAttempt.now() - age))
        db.session.commit()

def test_logins_start_sessions(client, student, log_events):
    """ A login stores a session of the user with the browser and address of the request, which
    the logout ends """
    agent = next(iter(USER_AGENTS))
    client.environ_base['HTTP_USER_AGENT'] = agent
    log_in(client, student.username, student.password)
    sessions = sessions_of(student.username)
    assert len(sessions) == 1 and sessions[0].user_agent == agent
    assert sessions[0].address == '127.0.0.1' and sessions[0].created == sessions[0].last_active
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert session['session_guid'] == sessions[0].session_guid
    client.post('/logout')
    assert not sessions_of(student.username)
    assert [event['event'] for event in log_events('login', 'logout')] == ['login', 'logout']

@pytest.mark.parametrize('agent, device', USER_AGENTS.items())
def test_devices_of_sessions(agent, device):
    """ The list of sessions names the browser and system of each one by its user agent """
    with conftest.app.test_request_context():
        assert UserSession(user_agent=agent).device() == device

def test_preferences_list_the_sessions(client, student):
    """ The preferences list the sessions of the user, this one marked, and a button to end each
    other one and all of them """
    other = conftest.app.test_client()
    other_id = other.login(student)
    this_id = client.login(student)
    page = client.get('/user').text
    assert page.count('<tr aria-current') == 1 and '(this device)' in page
    assert re.search(r'<tr aria-current="?true"?>\s*<th scope="?row"?>Unknown browser\s*'
        r'<small class="?notes"?>\(this device\)', page)
    assert f'/user/session/{other_id}/end' in page and f'/user/session/{this_id}/end' not in page
    assert re.search(r'id="?end_other_sessions"?[^>]*>', page)[0].count('disabled') == 0

def test_ending_another_session(client, student, log_events):
    """ A user ends another session of theirs, which ends at its next request, deletes the data of
    the pages in its browser, and tells why """
    other = conftest.app.test_client()
    other_id = other.login(student)
    client.login(student)
    response = client.post(f'/user/session/{other_id}/end')
    assert response.status_code == 302 and len(sessions_of(student.username)) == 1
    assert log_events('session_end')[0]['data'] == { 'sessions': [other_id] }
    response = other.get('/')
    assert response.status_code == 200 and session_user(other) is None
    assert 'This session was ended from another one' in response.text
    assert response.headers['Clear-Site-Data'] == '"storage"'
    assert log_events('logout')[-1]['data'] == { 'reason': 'ended' }
    assert session_user(client)

def test_ending_the_other_sessions(client, student, make_user):
    """ A user ends all their sessions but this one, and never the ones of other users, nor this
    one, which logs out """
    others = [conftest.app.test_client() for _ in range(2)]
    for other in others:
        other.login(student)
    bob = make_user('bob')
    bob_id = conftest.app.test_client().login(bob)
    this_id = client.login(student)
    client.post(f'/user/session/{bob_id}/end')
    client.post(f'/user/session/{this_id}/end')
    client.post(f'/user/session/{2 ** 40}/end')
    assert len(sessions_of(student.username)) == 3 and len(sessions_of('bob')) == 1
    client.post('/user/session/end-others')
    assert [session.id for session in sessions_of(student.username)] == [this_id]
    assert all(session_user(other) is None for other in others if other.get('/'))
    assert len(sessions_of('bob')) == 1

def test_limit_of_sessions(client, student):
    """ A login ends the least recently used sessions of the user beyond the limit, e.g. of
    browsers closed without logging out """
    first = client.login(student)
    for _ in range(MAX_SESSIONS_PER_USER):
        client.logout()
        log_in(client, student.username, student.password)
    sessions = sessions_of(student.username)
    assert len(sessions) == MAX_SESSIONS_PER_USER and first not in [row.id for row in sessions]

def test_activity_of_sessions(client, student, backend):
    """ The requests of the user write the last activity of their session, at most once per
    ACTIVITY_RESOLUTION, but not the status of the backends that the pages ask for by
    themselves """
    assert backend
    session_id = client.login(student)
    age_session(session_id, ACTIVITY_RESOLUTION * 2)
    before = sessions_of(student.username)[0].last_active
    client.get('/status')
    assert sessions_of(student.username)[0].last_active == before
    client.get('/user')
    after = sessions_of(student.username)[0].last_active
    assert after > before
    client.get('/user')
    assert sessions_of(student.username)[0].last_active == after

def idle_limit() -> datetime.timedelta:
    """ Return the time without activity after which a session that is not trusted ends """
    return datetime.timedelta(minutes=conftest.app.config['SESSION_IDLE_MINUTES'])

def trusted_limit() -> datetime.timedelta:
    """ Return the time without use after which a trusted session ends """
    return datetime.timedelta(days=conftest.app.config['TRUSTED_SESSION_DAYS'])

def session_cookie(response) -> str:
    """ Return the session cookie that the response sets """
    name = conftest.app.config['SESSION_COOKIE_NAME']
    return next(cookie for cookie in response.headers.getlist('Set-Cookie')
        if cookie.startswith(f'{name}='))

def trust_checkbox(client) -> str:
    """ Return the tag of the checkbox of the trust of this computer in the preferences """
    return re.search(r'<input[^>]*id="?trusted"?[^>]*>', client.get('/user').text)[0]

def trust(client, user, trusted: bool):
    """ Save the preferences of the logged user, trusting the computer of the session of the
    client or not, and return the response """
    return preferences(client, user, **({ 'trusted': 'y' } if trusted else {}))

def test_idle_sessions_end(client, student, log_events):
    """ A session that is not trusted ends after SESSION_IDLE_MINUTES without activity, and
    keeps the data of the pages in the browser, so the user who logs in again finds their code """
    session_id = client.login(student)
    age_session(session_id, idle_limit() - ACTIVITY_RESOLUTION)
    assert client.get('/').status_code == 200 and session_user(client)
    age_session(session_id, idle_limit() + ACTIVITY_RESOLUTION)
    response = client.get('/')
    assert response.status_code == 200 and session_user(client) is None
    assert 'Your session ended after 30 minutes without activity' in response.text
    assert 'Clear-Site-Data' not in response.headers
    assert log_events('logout')[-1]['data'] == { 'reason': 'idle' }
    assert not sessions_of(student.username)

def test_trusted_sessions(client, student, log_events):
    """ A user trusts the computer of the session, saved with the preferences: its cookie lasts
    after the browser closes, and the session after SESSION_IDLE_MINUTES without activity, until
    TRUSTED_SESSION_DAYS without use """
    session_id = client.login(student)
    assert 'checked' not in trust_checkbox(client)
    response = trust(client, student, True)
    assert response.status_code == 302 and 'Expires=' in session_cookie(response)
    assert ('success', 'Preferences updated successfully.') in client.flashes()
    assert log_events('preferences')[-1]['data']['trusted'] is True
    assert sessions_of(student.username)[0].trusted
    assert 'checked' in trust_checkbox(client)
    age_session(session_id, idle_limit() * 2)
    response = client.get('/')
    assert session_user(client) and 'Expires=' in session_cookie(response)
    age_session(session_id, trusted_limit() + ACTIVITY_RESOLUTION)
    response = client.get('/')
    assert session_user(client) is None
    assert 'Your session ended after 30 days without use' in response.text
    assert log_events('logout')[-1]['data'] == { 'reason': 'idle' }

def test_untrusted_sessions(client, student, log_events):
    """ A user stops trusting the computer of the session: its cookie ends with the browser, and
    the session after SESSION_IDLE_MINUTES without activity """
    session_id = client.login(student)
    trust(client, student, True)
    response = trust(client, student, False)
    assert response.status_code == 302 and 'Expires=' not in session_cookie(response)
    assert log_events('preferences')[-1]['data']['trusted'] is False
    assert not sessions_of(student.username)[0].trusted
    age_session(session_id, idle_limit() + ACTIVITY_RESOLUTION)
    client.get('/')
    assert session_user(client) is None

def test_logins_are_not_trusted(client, student):
    """ A login after a trusted session in the same browser is not trusted """
    client.login(student)
    trust(client, student, True)
    client.post('/logout')
    response = log_in(client, student.username, student.password)
    assert 'Expires=' not in session_cookie(response)
    assert not sessions_of(student.username)[0].trusted

def test_idle_sessions_are_not_listed(client, student):
    """ The preferences do not list the sessions that ended for lack of activity, and the next
    login of the user deletes them """
    other = conftest.app.test_client()
    other_id = other.login(student)
    client.login(student)
    age_session(other_id, idle_limit() + ACTIVITY_RESOLUTION)
    page = client.get('/user').text
    assert f'/user/session/{other_id}/end' not in page
    assert 'disabled' in re.search(r'id="?end_other_sessions"?[^>]*>', page)[0]
    log_in(conftest.app.test_client(), student.username, student.password)
    with conftest.app.app_context():
        assert not db.session.get(UserSession, other_id)

def test_activity_signal(client, student):
    """ The pages of a logged user tell the server that the user is active in them, which keeps
    the session, and are told when it ended """
    assert client.post('/user/session/active', json={}).status_code == 401
    session_id = client.login(student)
    page = client.get('/').text
    assert re.search(r'id="?session_ended"? data-activity-url="?/user/session/active"? '
        r'data-activity-interval="?300"?', page)
    age_session(session_id, idle_limit() - ACTIVITY_RESOLUTION)
    assert client.post('/user/session/active', json={}).status_code == 204
    assert sessions_of(student.username)[0].last_active > LoginAttempt.now() - ACTIVITY_RESOLUTION
    age_session(session_id, idle_limit() + ACTIVITY_RESOLUTION)
    response = client.post('/user/session/active', json={})
    assert response.status_code == 401 and response.json == { 'error': 'Your session ended.' }

def test_status_does_not_keep_sessions(client, student, backend):
    """ The status of the backends, which the pages ask for by themselves, does not keep a
    session that is not trusted, e.g. a page forgotten open in a computer lab """
    assert backend
    session_id = client.login(student)
    age_session(session_id, idle_limit() - ACTIVITY_RESOLUTION)
    client.get('/status')
    age_session(session_id, idle_limit() + ACTIVITY_RESOLUTION)
    client.get('/status')
    assert session_user(client) is None

@pytest.mark.parametrize('settings', [
    { 'SESSION_IDLE_MINUTES': 0 },
    { 'SESSION_IDLE_MINUTES': True },
    { 'TRUSTED_SESSION_DAYS': 1.5 },
    { 'TRUSTED_SESSION_DAYS': '30' },
])
def test_invalid_durations_of_sessions(settings):
    """ The durations of the sessions are integers greater than 0 """
    with pytest.raises(SettingsError, match=next(iter(settings))):
        check_config({ 'SESSION_IDLE_MINUTES': 30, 'TRUSTED_SESSION_DAYS': 30, **settings })

@pytest.mark.parametrize('minutes, seconds', [(30, 300), (6, 120), (1, 20)])
def test_activity_interval(monkeypatch, minutes, seconds):
    """ The pages tell the activity of the user every 5 minutes, or more often for a short
    SESSION_IDLE_MINUTES, so the session never ends while the user works """
    monkeypatch.setitem(conftest.app.config, 'SESSION_IDLE_MINUTES', minutes)
    with conftest.app.app_context():
        assert activity_interval() == seconds

# Preferences --------------------------------------------------------------------------------------

def preferences(client, user, **fields):
    """ Send the form of the preferences of the logged user with the given changes """
    data = { 'email': user.username, 'fullname': user.fullname, 'color_scheme': 'default',
        'font': 'anaheim', 'language': 'default', 'update': 'Save', **fields }
    return client.post('/user', data=data)

def test_preferences(client, student, log_events):
    """ The preferences are stored and logged, with the full name before and after """
    client.login(student)
    response = preferences(client, student, fullname='  Ann Li  ', color_scheme='dark',
        font='inter', language='es')
    assert response.status_code == 302
    user = db_user(student.username)
    assert (user.fullname, user.color_scheme, user.font, user.language) == ('Ann Li', 'dark',
        'inter', 'es')
    assert session_user(client)['language'] == 'es'
    data = log_events('preferences')[0]['data']
    assert data == { 'color_scheme': 'dark', 'font': 'inter', 'language': 'es',
        'fullname': ['Ann', 'Ann Li'], 'trusted': False }
    assert support.page_language(client.get('/')) == 'es'

@pytest.mark.parametrize('fields', [{ 'fullname': '   ' }, { 'font': 'comic_sans' },
    { 'language': 'fr' }, { 'color_scheme': 'blue' }, { 'fullname': 'x' * 129 }])
def test_invalid_preferences(client, student, fields):
    """ Invalid preferences show the form again, and change nothing, not even the trust of the
    computer of the session """
    client.login(student)
    response = preferences(client, student, trusted='y', **fields)
    assert response.status_code == 200
    user = db_user(student.username)
    assert (user.fullname, user.font, user.language) == ('Ann', 'anaheim', 'default')
    assert not sessions_of(student.username)[0].trusted

def test_password_change(client, student, log_events):
    """ The new password needs the current one. This session goes on, and the other sessions of
    the user end. The log tells that it changed, never the password """
    other = conftest.app.test_client()
    other.login(student)
    client.login(student)
    response = preferences(client, student, password=student.password,
        new_password='a new password', confirm_password='a new password')
    assert response.status_code == 302
    assert db_user(student.username).password_hash != student.password_hash
    assert client.get('/').status_code == 200 and session_user(client)
    other.get('/')
    assert session_user(other) is None
    assert log_events('preferences')[0]['data']['password'] is True
    assert 'a new password' not in str(log_events())
    client.logout()
    log_in(client, student.username, 'a new password')
    assert session_user(client)

@pytest.mark.parametrize('fields, error', [
    ({ 'password': 'wrong', 'new_password': 'a new password',
        'confirm_password': 'a new password' }, 'Wrong password'),
    ({ 'password': 'a good password', 'new_password': 'short', 'confirm_password': 'short' },
        'The new password is too short'),
    ({ 'password': 'a good password', 'new_password': 'a new password',
        'confirm_password': 'another password' }, 'Passwords must match'),
])
def test_invalid_password_changes(client, student, log_events, fields, error):
    """ A wrong current password, a short new one, or a different confirmation change nothing,
    and a wrong current password counts as a failed login """
    client.login(student)
    response = preferences(client, student, **fields)
    assert response.status_code == 200
    assert db_user(student.username).password_hash == student.password_hash
    assert error in response.text
    if error == 'Wrong password':
        assert log_events('login_failed')[0]['data'] == { 'reason': 'preferences' }
        with conftest.app.app_context():
            assert db.session.scalar(db.select(LoginAttempt.username)) == student.username

def test_wrong_current_passwords_are_limited(client, student, log_events):
    """ A session left open does not let anybody guess the password in the preferences """
    add_failures(student.username, '127.0.0.1', MAX_FAILURES_PER_USER)
    client.login(student)
    preferences(client, student, password=student.password, new_password='a new password',
        confirm_password='a new password')
    assert db_user(student.username).password_hash == student.password_hash
    assert log_events('login_blocked')[0]['data'] == { 'reason': 'preferences' }

def test_administrators_need_long_passwords(client, admin):
    """ New passwords of administrators have at least 12 characters """
    client.login(admin)
    response = preferences(client, admin, password=admin.password, new_password='only 11 ch',
        confirm_password='only 11 ch')
    assert response.status_code == 200
    assert db_user(admin.username).password_hash == admin.password_hash

def test_users_of_single_sign_on_keep_their_password(client, make_user):
    """ Users who logged in with a provider change their password there, not here """
    user = make_user('sso', password=None)
    client.login(user)
    with client.session_transaction(base_url=support.BASE_URL) as session:
        session['user'] = { **session['user'], 'sso': 'ucr' }
    response = preferences(client, user, new_password='a new password',
        confirm_password='a new password')
    assert response.status_code == 302
    assert db_user('sso').password_hash is None

# Language -----------------------------------------------------------------------------------------

def test_language_of_visitors_follows_the_browser(client):
    """ Visitors get the language that their browser prefers among the available ones """
    assert support.page_language(client.get('/',
        headers={ 'Accept-Language': 'es-CR,es;q=0.9' })) == 'es'
    assert support.page_language(client.get('/', headers={ 'Accept-Language': 'fr' })) == 'en'
    assert support.page_language(client.get('/')) == 'en'

def test_translations_of_the_scripts(client):
    """ Scripts get the translations of the language of the page """
    response = client.get('/translations/es.json')
    assert response.status_code == 200 and response.get_json()
    assert client.get('/translations/en.json').get_json() == {}
    assert client.get('/translations/xx.json').get_json() == {}
