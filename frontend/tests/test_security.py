""" Security controls of the frontend for every route: headers of the responses, HTTPS, the session
cookie, the data that the pages keep in the browser, the CSRF token of every POST request, the
pages of each role, the files of course repos that are served, the size of requests, and
identifiers out of range. See "Security" in design/readme.adoc """
import base64
import json
import re

import pytest
from werkzeug.routing import IntegerConverter, PathConverter

import conftest
import support

# Values of the variables of each route, to request every route of the frontend
ROUTE_VALUES = { 'name': 'CI0112', 'course': 'CI0112', 'course_name': 'CI0112', 'problem': 'sum',
    'problem_name': 'sum', 'page': 'cursors', 'page_name': 'cursors', 'filename': 'img/a.png',
    'commit': '0' * 40, 'kind': 'solutions', 'alias': 'ucr', 'language': 'es', 'concept': 'output',
    'level': 'service' }

def route_url(rule) -> str:
    """ Return a URL of the rule of a route, with sample values of its variables """
    values = {}
    for name, converter in rule._converters.items(): # pylint: disable=protected-access
        if isinstance(converter, IntegerConverter):
            values[name] = 1
        elif isinstance(converter, PathConverter):
            values[name] = 'img/a.png'
        else:
            values[name] = ROUTE_VALUES[name]
    return rule.build(values, append_unknown=False)[1]

def routes(method: str) -> list:
    """ Return the URLs of the routes of the frontend that accept the method, but static files """
    return sorted(route_url(rule) for rule in conftest.app.url_map.iter_rules()
        if method in rule.methods and rule.endpoint != 'static')

# Headers ------------------------------------------------------------------------------------------

def test_security_headers(client):
    """ Pages carry the CSP and the other headers of security """
    response = client.get('/')
    assert response.status_code == 200
    headers = response.headers
    csp = dict(part.strip().split(' ', 1) for part in
        headers['Content-Security-Policy'].split(';') if part.strip())
    assert 'unsafe-inline' not in csp['script-src'] and 'unsafe-eval' not in csp['script-src']
    assert csp['object-src'] == "'none'" and csp['frame-src'] == "'none'"
    assert csp['base-uri'] == "'self'" and csp['form-action'] == "'self'"
    assert csp['frame-ancestors'] == "'self'" and csp['media-src'] == (
        "'self' https://*.media.invalid")
    assert csp['img-src'] == "'self' data: https://*.media.invalid"
    # The editor connects to the language servers, and the footer asks for their status
    assert 'ws://langserv.invalid:7070' in csp['connect-src']
    assert 'http://langserv.invalid:7070' in csp['connect-src']
    assert 'max-age' in headers['Strict-Transport-Security']
    assert headers['Referrer-Policy'] == 'strict-origin'
    assert 'camera=()' in headers['Permissions-Policy']
    assert headers['X-Content-Type-Options'] == 'nosniff'
    assert headers['Cross-Origin-Opener-Policy'] == 'same-origin'
    assert headers['Cross-Origin-Embedder-Policy'] == 'credentialless'
    assert headers['Cross-Origin-Resource-Policy'] == 'same-site'

def test_http_goes_to_https(client):
    """ Talisman redirects HTTP to HTTPS """
    response = client.get('/', base_url='http://localhost')
    assert response.status_code in (301, 302)
    assert response.headers['Location'].startswith('https://')

def test_session_cookie(client, student):
    """ The session cookie is Secure, HttpOnly, and SameSite=Lax """
    response = client.post('/user', data={ 'email': student.username,
        'password': student.password, 'login': 'Login' })
    assert response.status_code == 302
    cookie = next(value for name, value in response.headers.items()
        if name == 'Set-Cookie' and value.startswith('session='))
    assert '; Secure' in cookie and '; HttpOnly' in cookie and 'SameSite=Lax' in cookie

# Data in the browser ------------------------------------------------------------------------------

def storage_owner(client) -> str | None:
    """ Return the owner of the data in the browser that the home page tells, or None if it tells
    none, and check that the page checks it before any other script then. Pages are minified, so
    attributes may lack quotes """
    page = client.get('/').text
    owner = re.search(r'<html [^>]*data-storage-owner="?([0-9a-f]+)', page)
    script = re.search(r'<head>\s*<meta charset="?utf-8"?>\s*<script src="?/js/storage-owner.js"?>',
        page)
    assert bool(owner) == bool(script)
    return owner and owner[1]

def test_owner_of_the_data_in_the_browser(client, make_user):
    """ The pages of a logged user tell the owner of the data that they keep in the browser, the
    same in each session of the user, another for another user, and none for visitors. It is not
    the username """
    assert storage_owner(client) is None
    ann, bob = make_user('ann'), make_user('bob')
    client.login(ann)
    owner = storage_owner(client)
    assert owner and 'ann' not in owner
    client.logout()
    client.login(bob)
    assert storage_owner(client) not in (None, owner)
    client.logout()
    client.login(ann)
    assert storage_owner(client) == owner

def draft_key(client) -> bytes:
    """ Return the key of the drafts of the problem page of sum, and check that the browser does
    not keep the page """
    response = client.get('/problem/CI0112/sum')
    assert response.status_code == 200 and response.headers['Cache-Control'] == 'no-store'
    return base64.b64decode(re.search(r'data-draft-key="?([A-Za-z0-9+/=]+)', response.text)[1])

def test_keys_of_the_drafts(client, admin, course_repo):
    """ The problem page has the AES-256 key of the drafts of the logged user, the same in each
    session of the user, and another for another user """
    client.login(course_repo.professor)
    key = draft_key(client)
    assert len(key) == 32
    client.logout()
    client.login(admin)
    assert draft_key(client) != key
    client.logout()
    client.login(course_repo.professor)
    assert draft_key(client) == key

def test_logout_deletes_the_data_in_the_browser(client, student):
    """ The logout asks the browser to delete the data that the pages keep in it, and other
    responses do not """
    client.login(student)
    assert 'Clear-Site-Data' not in client.get('/').headers
    response = client.post('/logout')
    assert response.status_code == 302 and response.headers['Clear-Site-Data'] == '"storage"'

# CSRF ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize('url', routes('POST'))
def test_post_requires_the_csrf_token(client, admin, url):
    """ Every POST request without the CSRF token of the session is rejected before its route
    runs, also for an administrator: forms go back to the user page with a message, and scripts
    get a JSON error """
    client.login(admin)
    response = client.post(url, data={ 'action': 'run' }, csrf=False)
    assert response.status_code == 302 and response.headers['Location'].endswith('/user')
    assert any('session expired' in message for _, message in client.flashes())
    response = client.post(url, data=json.dumps({ 'action': 'run' }),
        content_type='application/json', csrf=False)
    assert response.status_code == 400 and 'session expired' in response.get_json()['error']

def test_csrf_token_of_another_session_is_rejected(client, student):
    """ A token of another session, or a request without a Referer of the site over HTTPS, is
    rejected """
    other = conftest.app.test_client()
    token = other.csrf_token()
    client.login(student)
    response = client.post('/logout', headers={ 'X-CSRFToken': token })
    assert response.status_code == 302 and response.headers['Location'].endswith('/user')
    response = client.post('/logout', headers={ 'Referer': 'https://evil.com/' })
    assert response.headers['Location'].endswith('/user')
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert session.get('user'), 'The user was logged out by a forged request'

def test_logout_is_not_a_get(client, student):
    """ Logging out changes the session, so it is never a GET (the route of static files answers
    it) """
    client.login(student)
    assert client.get('/logout').status_code in (404, 405)
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert session.get('user')
    response = client.post('/logout')
    assert response.status_code == 302
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert 'user' not in session

# Roles --------------------------------------------------------------------------------------------

ADMIN_PAGES = ['/admin/users', '/admin/users/1', '/admin/sso/new', '/admin/sso/ucr',
    '/admin/log', '/admin/submissions', '/admin/institutions/new', '/admin/units/1/new',
    '/admin/units/heads', '/admin/units/1/professors', '/admin/institution-requests/1']
ADMIN_ACTIONS = ['/admin/users/import', '/admin/users/1', '/admin/users/1/suspend',
    '/admin/users/1/activate', '/admin/users/1/delete', '/admin/sso/new', '/admin/sso/ucr',
    '/admin/sso/ucr/delete', '/admin/institutions/new', '/unit/1', '/admin/units/1/new',
    '/admin/units/1/delete', '/admin/institutions/1/calendar', '/admin/institutions/import',
    '/admin/institutions/1/import', '/admin/units/1/professors/new', '/admin/unit-professors/1',
    '/admin/unit-professors/1/delete', '/admin/institution-requests/1/accept',
    '/admin/institution-requests/1/reject']

@pytest.mark.parametrize('role', [None, 'student', 'professor', 'staff', 'assistant'])
def test_admin_routes_need_an_administrator(client, make_user, role, log_events):
    """ Pages and actions of administrators answer 403 to everybody else, and change nothing. The
    ones of the academic units are also for their heads (test_unit_access.py), but not for the
    users who head none, with a unit without head """
    support.add_unit(conftest.app, 'Universidad de Costa Rica')
    if role:
        client.login(make_user('someone', roles=(role,)))
    for url in ADMIN_PAGES:
        assert client.get(url).status_code == 403, url
    for url in ADMIN_ACTIONS:
        assert client.post(url, data={ 'fullname': 'Hacker', 'roles': 'admin' }).status_code \
            == 403, url
    assert not log_events('user_update', 'user_delete', 'user_suspend', 'log_download',
        'academic_unit', 'unit_professor')

def test_professor_routes(client, student):
    """ Professor repos are only for professors, and the routes of the repos of users need a
    logged user """
    assert client.get('/user/repo').status_code == 401
    assert client.post_json('/user/repo/professor', { 'url': 'git@github.com:a/b.git' }) \
        .status_code == 401
    client.login(student)
    assert client.post_json('/user/repo/professor', { 'url': 'git@github.com:a/b.git' }) \
        .status_code == 403
    assert client.post_json('/user/repo/professor/1', { 'url': 'git@github.com:a/b.git' }) \
        .status_code == 403

def test_sections_of_other_professors(client, make_user, course_repo, log_events):
    """ A professor sees neither the course nor the sections of another professor, nor changes them
    """
    assert course_repo
    client.login(make_user('other', roles=('professor',)))
    section_id = support.add_section(client.application)
    assert client.get(f'/section/{section_id}').status_code == 403
    for action in ('', '/update', '/archive', '/delete'):
        assert client.post(f'/section/{section_id}{action}').status_code == 403, action
    assert client.get('/course/CI0112').status_code == 404
    assert client.get('/problem/CI0112/sum').status_code == 404
    assert not log_events('section_edit') and not log_events('section_delete')

# Identifiers out of the range of the integer columns of PostgreSQL. Routes take them as <int:...>
TOO_LARGE_IDS = ['2147483648', '99999999999999999999', '0']

@pytest.mark.parametrize('number', TOO_LARGE_IDS)
@pytest.mark.parametrize('action', ['', '/update', '/enroll'])
def test_sections_out_of_range(client, professor, number, action):
    """ Sections with identifiers larger than the column are not found, as any missing row """
    client.login(professor)
    method = client.post if action else client.get
    assert method(f'/section/{number}{action}').status_code == 404

@pytest.mark.parametrize('number', TOO_LARGE_IDS)
def test_professor_repos_out_of_range(client, professor, number):
    """ Professor repos with identifiers larger than the column are not found """
    client.login(professor)
    assert client.post_json(f'/user/repo/professor/{number}',
        { 'url': 'git@github.com:a/b.git' }).status_code == 404

@pytest.mark.parametrize('number', TOO_LARGE_IDS)
def test_users_out_of_range(client, admin, number):
    """ Users with identifiers larger than the column are not found (User.find() checks them) """
    client.login(admin)
    assert client.get(f'/admin/users/{number}').status_code == 404
    assert client.post(f'/admin/users/{number}/suspend').status_code == 404

@pytest.mark.parametrize('number', TOO_LARGE_IDS)
def test_academic_units_out_of_range(client, admin, number):
    """ Academic units, and their professors, with identifiers larger than the column are not
    found """
    client.login(admin)
    for url in (f'/institutions/{number}', f'/unit/{number}',
            f'/admin/units/{number}/new', f'/admin/units/{number}/professors'):
        assert client.get(url).status_code == 404, url
    assert client.post(f'/admin/units/{number}/delete').status_code == 404
    for url in (f'/admin/units/{number}/professors/new', f'/admin/unit-professors/{number}',
            f'/admin/unit-professors/{number}/delete'):
        assert client.post(url).status_code == 404, url
    assert client.post(f'/admin/institutions/{number}/calendar').status_code == 404

@pytest.mark.parametrize('number', TOO_LARGE_IDS)
def test_degrees_out_of_range(client, admin, number):
    """ Degrees, study plans, and their courses and students with identifiers larger than the column
    are not found """
    client.login(admin)
    for url in (f'/admin/units/{number}/degrees/new', f'/admin/degrees/{number}',
            f'/admin/degrees/{number}/delete', f'/admin/degrees/{number}/plans/new',
            f'/admin/plans/{number}', f'/admin/plans/{number}/delete',
            f'/admin/plans/{number}/copy', f'/admin/plans/{number}/import',
            f'/admin/plans/{number}/courses/new', f'/admin/plan-courses/{number}',
            f'/admin/plan-courses/{number}/move', f'/admin/plan-courses/{number}/delete',
            f'/admin/plans/{number}/emphases/new', f'/admin/plan-emphases/{number}',
            f'/admin/plan-emphases/{number}/delete', f'/admin/plans/{number}/students/import',
            f'/admin/plan-students/{number}', f'/admin/plan-students/{number}/delete'):
        assert client.post(url).status_code == 404, url

# Files of course repos ----------------------------------------------------------------------------

@pytest.fixture(name='enrolled')
def fixture_enrolled(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def test_problem_files_are_images_and_videos(enrolled):
    """ Only images, videos, and subtitles of the folder of the problem are served, with a strict
    CSP. Test cases, solutions, and configuration files never are """
    response = enrolled.get('/problem/CI0112/picture/files/img/a.png')
    assert response.status_code == 200 and response.mimetype == 'image/png'
    csp = response.headers['Content-Security-Policy']
    assert "default-src 'none'" in csp and 'sandbox' in csp
    for path in ('tests/input001.txt', 'tests/output001.txt', 'vygoj.json', 'problem.md',
            'solutions/solution.c', 'initial/solution.c', '../sum/tests/input001.txt',
            '../../vygoj.json', '/etc/passwd', 'img/missing.png', '%2e%2e/sum/vygoj.json'):
        for problem in ('sum', 'picture'):
            url = f'/problem/CI0112/{problem}/files/{path}'
            assert enrolled.get(url).status_code == 404, url

def test_problem_files_never_follow_links(enrolled, course_repo, tmp_path):
    """ A symbolic link committed to a repo is never served, whether it points out of the repo,
    to another problem of the course, or to a file of the same problem """
    secret = tmp_path / 'secret.png'
    secret.write_bytes(b'secret')
    course_repo.commit({}, links={ 'intro/picture/img/out.png': str(secret),
        'intro/picture/img/course.svg': '../../../img/course.svg',
        'intro/picture/img/b.png': 'a.png' })
    for name in ('out.png', 'course.svg', 'b.png'):
        assert enrolled.get(f'/problem/CI0112/picture/files/img/{name}').status_code == 404, name
    assert enrolled.get('/course/CI0112/files/intro/picture/img/b.png').status_code == 404

def test_files_are_read_from_git_into_memory(enrolled, course_repo, monkeypatch):
    """ Files are served with the id of their object as ETag, so browsers ask for them again only
    if they changed, and with ranges, so students can jump to any second of a video. Files larger
    than MAX_MEDIA_FILE_SIZE are not served """
    url = '/problem/CI0112/picture/files/img/a.png'
    response = enrolled.get(url)
    etag = response.headers['ETag']
    assert response.status_code == 200 and response.data == b'\xc2\x89PNG fake image'
    assert etag.strip('"') == support.git(course_repo.path, 'rev-parse',
        'main:intro/picture/img/a.png')
    assert enrolled.get(url, headers={ 'If-None-Match': etag }).status_code == 304
    response = enrolled.get(url, headers={ 'Range': 'bytes=2-4' })
    assert response.status_code == 206 and response.data == b'PNG'
    monkeypatch.setitem(conftest.app.config, 'MAX_MEDIA_FILE_SIZE', 10)
    assert enrolled.get(url).status_code == 404

def test_course_files_are_images(enrolled):
    """ Only images of the course repo are served, with a strict CSP """
    response = enrolled.get('/course/CI0112/files/img/course.svg')
    assert response.status_code == 200 and response.mimetype == 'image/svg+xml'
    assert 'sandbox' in response.headers['Content-Security-Policy']
    for path in ('vygoj.json', 'intro/sum/tests/input001.txt', 'intro/sum/solutions/solution.c',
            '../../ssh/id_ed25519', '../courses/vygoj.json',
            'intro/picture/img/../../sum/vygoj.json'):
        assert enrolled.get(f'/course/CI0112/files/{path}').status_code == 404, path

def test_files_of_courses_that_the_user_cannot_see(client, student, course_repo):
    """ Users who cannot see a course, also visitors, do not get its files """
    assert course_repo
    assert client.get('/course/CI0112/files/img/course.svg').status_code == 404
    client.login(student)
    assert client.get('/course/CI0112/files/img/course.svg').status_code == 404
    assert client.get('/problem/CI0112/picture/files/img/a.png').status_code == 404

# Requests -----------------------------------------------------------------------------------------

def test_large_requests_are_rejected(client, student):
    """ Bodies larger than MAX_CONTENT_LENGTH (3 MiB) are rejected before they are read (#177) """
    client.login(student)
    response = client.post_json('/problem/CI0112/sum', { 'action': 'run',
        'files': { 'solution.c': 'x' * 3 * 2**20 } })
    assert response.status_code == 413

@pytest.mark.parametrize('url', ['/course/..', '/course/CI0112%2F..', '/course/' + 'x' * 5000,
    '/problem/../sum', '/problem/CI0112/%00', '/course/%E2%80%AE', '/translations/..%2F..%2Fx.json',
    '/login/sso/..', '/login/sso/UCR', '/admin/sso/..'])
def test_strange_names_in_urls(client, admin, url):
    """ Names in URLs that are not valid are not found, and never become paths """
    client.login(admin)
    response = client.get(url)
    assert response.status_code in (200, 404), response.status_code
    if response.status_code == 200 and url.startswith('/translations'):
        assert response.get_json() == {}

def test_errors_have_no_details(client):
    """ The page of a missing route is the not found page of the site, without details """
    response = client.get('/missing/page')
    assert response.status_code == 404
    assert b'Traceback' not in response.data and b'site-packages' not in response.data
