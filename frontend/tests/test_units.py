""" Functions of the frontend that need no database nor requests: the sanitizer of statements, the
configuration files of course repos, URLs, names, and folders of users and repos, codes of
sections, and the cells of the activity log """
import json
import math
import os
import socket
import threading
import time

import pytest
import requests
import urllib3

import conftest
import support
import vyg
import backends
from admin import DiskUsage
from backends import Backends
from config_file import MAX_SIZE, ConfigError, parse
from content.document import renumber_headings, take_title
from content.material_cache import MaterialCache
from content.material_folder import material_path
from courses.course_section import NO_SECTION_CODE, CourseSection, section_code
from courses.material_points import (earned_points, grade_level, normal_points, total_points,
    weighted_progress)
from courses.section_progress import graded_contents
from courses.repo_course import parse_courses
from data_table import Column, fold, join_keys
from db import is_id
from problems.problem_config import ProblemConfig
from problems.problem_controller import (ProblemController, choose_lang_server, counted_tests,
    described_solution, excerpt_sizes, lang_server_http_url, solution_test_credit)
from problems.problem_loader import ProblemLoader, memory_size
from problems.problem_version import problem_location
from repos.git_repo import check_ssh_url, folder_size, user_folder
from repos.git_tree import GitTree
from repos.professor_repo import folder_of
from repos.student_repo import check_tests, commit_message, yaml_of_tests
from reports import BACKEND_LIMITS, MAX_REPORT_BYTES, StartCheck, report_severity, report_text
from runs import Run
from sanitize import sanitize_html
from sso import claim, discovery_url, full_name
from users import (client_translations, font_url, password_stamp, safe_next_url,
    sorted_roles)
import activity_log

@pytest.fixture(name='context', autouse=True)
def fixture_context():
    """ Every test runs in a request context of the frontend, as the functions in the server """
    with conftest.app.test_request_context(base_url='https://localhost'):
        yield

# Users --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('url', ['/', '/problem/CI0112/hello', '/course/CI0112#sum',
    '/user?next=/', '/%2F%2Fexample.com'])
def test_safe_next_url_accepts_paths_of_the_site(url):
    """ Pages of this site are accepted as the page after the login """
    assert safe_next_url(url) == url

@pytest.mark.parametrize('url', [None, '', 42, 'https://example.com', 'http://example.com/',
    '//example.com', '///example.com', '/\\example.com', '\\\\example.com', '/\t/example.com',
    '/\n/example.com', '/\x7f', 'javascript:alert(1)', 'https:example.com', 'example.com',
    '/' + 'a' * 512])
def test_safe_next_url_rejects_other_sites(url):
    """ Other sites, URLs that browsers read as other sites, and long URLs are rejected (open
    redirect) """
    assert safe_next_url(url) is None

def test_password_stamp():
    """ The fingerprint of a password hash changes with the hash, and never has the hash """
    stamp = password_stamp('scrypt:32768:8:1$salt$hash')
    assert stamp == password_stamp('scrypt:32768:8:1$salt$hash')
    assert stamp != password_stamp('scrypt:32768:8:1$salt$other')
    assert 'hash' not in stamp and len(stamp) == 16
    assert password_stamp(None) == password_stamp('')

def test_sorted_roles():
    """ Roles go from the lowest to the highest, without unknown ones """
    assert sorted_roles({'admin', 'student', 'hacker', 'professor'}) == [
        'student', 'professor', 'admin']

def test_font_url():
    """ Fonts of the system need no stylesheet, and unknown fonts get the default one """
    assert font_url('system') is None
    assert 'Inter' in font_url('inter')
    assert font_url('unknown') == font_url('anaheim')

@pytest.mark.parametrize('language', ['en', 'xx', '../es', '..', '', 'es/../es'])
def test_client_translations_of_unknown_languages_are_empty(language):
    """ English and unknown languages have no translations, and a language never becomes a path
    out of the folder of translations """
    assert client_translations(language) == {}

def test_client_translations_of_spanish():
    """ Spanish has the translations of the texts of the scripts """
    translations = client_translations('es')
    assert translations and all(isinstance(text, str) for text in translations.values())

def test_role_letters():
    """ The log writes the roles of a user as letters, from the lowest to the highest """
    assert activity_log.role_letters(['admin', 'professor']) == 'PR'
    assert activity_log.role_letters(['student', 'assistant', 'professor', 'director', 'admin']) \
        == 'SAPDR'
    assert activity_log.role_letters([]) == '-'
    assert activity_log.role_letters(['hacker']) == '-'

# Backends -----------------------------------------------------------------------------------------

def fake_statuses(monkeypatch, status, uris: int = 2) -> list:
    """ Make the given number of backends answer the status, or raise it if it is an exception.
    Return the list of the URIs that were asked for their status """
    asked = []
    def get(uri: str, timeout, stream: bool):
        assert timeout and stream
        asked.append(uri)
        if isinstance(status, Exception):
            raise status
        return support.fake_response(200, json.dumps(status))
    monkeypatch.setattr(backends.requests, 'get', get)
    monkeypatch.setitem(conftest.app.config, 'BACKENDS',
        [f'http://backend{number}.invalid:9090' for number in range(uris)])
    return asked

@pytest.mark.parametrize('status, slots', [
    ({ 'status': 'online', 'jobs': 3, 'slots': 8 }, 8), ({ 'slots': 1024 }, 1024),
    ({ 'slots': 0 }, 0), ({ 'slots': 1025 }, 0), ({ 'slots': -1 }, 0), ({ 'slots': True }, 0),
    ({ 'slots': '8' }, 0), ({ 'slots': 8.5 }, 0), ({}, 0), ([8], 0), ('x' * 2**16, 0),
    (requests.exceptions.ConnectionError('refused'), 0),
])
def test_backends_capacity(monkeypatch, status, slots: int):
    """ The capacity of the judge is the sum of the slots that the backends tell in their status,
    which must be integers from 0 to 1024. A backend that does not answer, or answers something
    else or too large, has none """
    asked = fake_statuses(monkeypatch, status)
    assert Backends.capacity() == 2 * slots and len(asked) == 2

def test_backends_status_is_kept_a_minute(monkeypatch):
    """ Each worker asks each backend for its status at most once a minute, also when it did not
    answer """
    asked = fake_statuses(monkeypatch, requests.exceptions.ConnectTimeout('timed out'), uris=1)
    assert Backends.capacity() == Backends.capacity() == 0 and len(asked) == 1
    asked = fake_statuses(monkeypatch, { 'slots': 4 }, uris=1)
    assert Backends.capacity() == 0 and not asked
    uri = conftest.app.config['BACKENDS'][0]
    backends._known_slots[uri] = (time.monotonic() - 61, 0) # pylint: disable=protected-access
    assert Backends.capacity() == 4 and len(asked) == 1

def test_backends_run_order(monkeypatch):
    """ Each run tries every backend once, in a random order, and the ones that did not answer
    in the last minute at the end. A backend that answers a run is not tried last anymore """
    fake_statuses(monkeypatch, {}, uris=5)
    uris = conftest.app.config['BACKENDS']
    orders = { tuple(Backends.run_order()) for _ in range(50) }
    assert all(sorted(order) == uris for order in orders) and len(orders) > 1
    Backends.mark_down(uris[1])
    Backends.mark_down(uris[3])
    orders = { tuple(Backends.run_order()) for _ in range(50) }
    assert all(sorted(order[-2:]) == [uris[1], uris[3]] for order in orders) and len(orders) > 1
    Backends.mark_up(uris[3])
    assert all(Backends.run_order()[-1] == uris[1] for _ in range(20))
    assert Backends.known_slots(uris[3]) is None
    backends._known_slots[uris[1]] = (time.monotonic() - 61, 0) # pylint: disable=protected-access
    assert Backends.known_slots(uris[1]) is None
    assert { Backends.run_order()[-1] for _ in range(50) } == set(uris)

def test_backends_never_reached():
    """ Only the errors of connecting tell that a run did not reach a backend, so it can go to
    another one: a refused connection or a timeout while connecting. A connection that broke after
    sending the run, or a backend that did not answer, may have the run in progress """
    with socket.socket() as closed:
        closed.bind(('127.0.0.1', 0))
        port = closed.getsockname()[1]
    with pytest.raises(requests.ConnectionError) as refused:
        requests.post(f'http://127.0.0.1:{port}/run', data=b'{}', timeout=(2, 2))
    assert Backends.never_reached(refused.value)
    assert Backends.never_reached(requests.ConnectTimeout(urllib3.exceptions.MaxRetryError(None,
        'http://backend.invalid/run', urllib3.exceptions.ConnectTimeoutError(None, 'timed out'))))
    assert Backends.never_reached(support.refused_connection('http://backend.invalid/run'))
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen()
        server.settimeout(5)
        def drop():
            connection = server.accept()[0]
            with connection:
                connection.recv(2**16)
        thread = threading.Thread(target=drop, daemon=True)
        thread.start()
        with pytest.raises(requests.ConnectionError) as dropped:
            requests.post(f'http://127.0.0.1:{server.getsockname()[1]}/run', data=b'{}',
                timeout=(2, 2))
        thread.join(5)
    assert not Backends.never_reached(dropped.value)
    assert not Backends.never_reached(requests.ReadTimeout('timed out'))
    assert not Backends.never_reached(requests.ConnectionError())

# Reports ------------------------------------------------------------------------------------------

def backend_limits(**changes) -> dict:
    """ Return the limits of the status of a backend: the ones of config.py, with the changes,
    where None removes a limit """
    limits = { limit: conftest.app.config[setting] for setting, limit in BACKEND_LIMITS.items() }
    limits.update(changes)
    return { name: value for name, value in limits.items() if value is not None }

def test_backend_check_compares_the_limits():
    """ A backend that accepts less than a setting of config.py rejects or cuts the runs that the
    frontend accepts: an error. One that accepts more is a warning, and the same values, also of
    another numeric type, give no report. The ranges of the frontend are compared with the limits
    of the backend that bound them """
    assert not StartCheck.compare({ 'limits': backend_limits(MAX_RUN_DURATION=10.0) })
    reports = StartCheck.compare({ 'limits': backend_limits(MAX_PROBLEM_SIZE=2**20,
        MAX_SOLUTION_TESTS=64, MAX_TOTAL_DURATION=120) })
    assert reports == [
        { 'code': 'backend_smaller', 'setting': 'MAX_PROBLEM_SIZE', 'value': 16 * 2**20,
            'limit': 'MAX_PROBLEM_SIZE', 'backend_value': 2**20 },
        { 'code': 'backend_larger', 'setting': 'MAX_SOLUTION_TESTS', 'value': 32,
            'limit': 'MAX_SOLUTION_TESTS', 'backend_value': 64 },
        { 'code': 'backend_larger', 'setting': 'ABS_MAX_TOTAL_DURATION', 'value': 60,
            'limit': 'MAX_TOTAL_DURATION', 'backend_value': 120 },
    ]
    assert [report_severity(report) for report in reports] == ['error', 'warning', 'warning']
    assert report_text(reports[0]) == ('MAX_PROBLEM_SIZE of config.py is 16777216, but the '
        'backend accepts 1048576 (MAX_PROBLEM_SIZE of its config.py), so it rejects or cuts the '
        'runs beyond it. Use the same value in both.')

@pytest.mark.parametrize('status, reports', [
    (None, [{ 'code': 'offline' }]),
    ({ 'status': 'online', 'slots': 8 }, [{ 'code': 'no_limits' }]),
    ({ 'limits': [64] }, [{ 'code': 'no_limits' }]),
    ({ 'limits': 'MAX_PROBLEM_TESTS' }, [{ 'code': 'no_limits' }]),
])
def test_backend_check_without_limits(status, reports: list):
    """ A backend that did not answer, or that did not report its limits, e.g. an old version, is
    an error """
    assert StartCheck.compare(status) == reports
    assert all(report_severity(report) == 'error' for report in reports)

@pytest.mark.parametrize('value', [None, True, '64', -1, math.inf, math.nan, [64], 10**400])
def test_backend_check_invalid_limit(value):
    """ The status of a backend is untrusted: a missing limit, or one that is not a finite number
    from 0, is an error """
    assert StartCheck.compare({ 'limits': backend_limits(MAX_PROBLEM_TESTS=value) }) == [
        { 'code': 'invalid_limit', 'limit': 'MAX_PROBLEM_TESTS' }]

def test_start_check_is_kept_until_the_next_start(data_folder):
    """ The check of the start of the frontend is kept in its data folder, and read by the pages
    until the next start. Its lines for the standard error are in English, also in a request in
    another language. Without its file, the frontend and the backends were not checked """
    missing = StartCheck.load()
    assert missing['reports'] == [{ 'code': 'not_checked' }] and missing['backends'] == []
    assert missing['frontend'] == { 'reports': [] }
    assert StartCheck.severity(missing) == 'warning'
    check = { 'time': '2026-12-04T10:00:00-06:00', 'reports': [], 'frontend': { 'reports': [] },
        'backends': [
        { 'uri': 'http://10.0.0.4:9090', 'online': True, 'version': '0.3.0',
            'commit': 'abc1234 2026-12-01', 'limits': { 'MAX_RUN_DURATION': 10 }, 'reports': [] },
        { 'uri': 'http://10.0.0.5:9090', 'online': False, 'version': '', 'commit': '',
            'limits': {}, 'reports': [{ 'code': 'offline' }] }] }
    StartCheck.save(check)
    assert (data_folder / 'reports' / 'start.json').is_file()
    assert StartCheck.load() == check and StartCheck.severity(check) == 'error'
    check['backends'][1]['reports'] = []
    StartCheck.save(check)
    assert StartCheck.severity(StartCheck.load()) == 'ok'
    check['backends'][0]['reports'] = [{ 'code': 'backend_larger', 'setting': 'MAX_SOLUTION_TESTS',
        'value': 32, 'limit': 'MAX_SOLUTION_TESTS', 'backend_value': 64 }, { 'code': 'offline' }]
    check['frontend']['reports'] = [{ 'code': 'abnormal_stop', 'time': '2026-12-03 08:00:00.000',
        'last_time': '2026-12-03 09:15:00.250', 'last_event': 'run_new', 'last_guid': 'abc-123' }]
    StartCheck.save(check)
    assert StartCheck.load() == check and StartCheck.severities(check) == [
        'warning', 'warning', 'error']
    with conftest.app.test_request_context(headers={ 'Accept-Language': 'es' }):
        assert StartCheck.lines(check) == [
            'warning: frontend: The frontend did not stop in order after its start on 2026-12-03 '
            '08:00:00.000 UTC: it was killed, it ran out of memory, or its computer stopped, and '
            'the runs in progress were lost. The last event of the activity log is run_new on '
            '2026-12-03 09:15:00.250 UTC, with guid abc-123. The log of the server may tell the '
            'cause: journalctl -u vygoj-frontend, or data/error.log in the folder of the frontend '
            'if it ran with make server.',
            'warning: backend http://10.0.0.4:9090: MAX_SOLUTION_TESTS of config.py is 32, and the '
            'backend accepts 64 (MAX_SOLUTION_TESTS of its config.py). Use the same value in both.',
            'error: backend http://10.0.0.4:9090: The backend did not answer its status.']
        assert report_text({ 'code': 'offline' }) != 'The backend did not answer its status.'

# A valid start, with the fields before the backends
VALID_START = b'"time": "", "reports": [], "frontend": {"reports": []}'

@pytest.mark.parametrize('content', [
    b'{', b'[]', b'{"time": 1, "reports": [], "frontend": {"reports": []}, "backends": []}',
    b'{"time": "", "reports": [{"code": "unknown"}], "frontend": {"reports": []},'
        b' "backends": []}',
    b'{"time": "", "reports": [], "backends": []}',
    b'{"time": "", "reports": [], "frontend": {"reports": [{"code": "abnormal_stop",'
        b' "last_guid": 1}]}, "backends": []}',
    b'{' + VALID_START + b', "backends": [{"uri": "u", "online": 1, "version": "",'
        b' "commit": "", "limits": {}, "reports": []}]}',
    b'{' + VALID_START + b', "backends": [{"uri": "u", "online": true, "version": "",'
        b' "commit": "", "limits": {"MAX_RUN_DURATION": "10"}, "reports": []}]}',
    b'{"time": "", "reports": [{"code": "invalid_limit", "limit": 5}],'
        b' "frontend": {"reports": []}, "backends": []}',
    b'{"time": "", "reports": [{"code": "backend_larger", "value": true}],'
        b' "frontend": {"reports": []}, "backends": []}',
    b'{' + VALID_START + b', "backends": []' + b' ' * MAX_REPORT_BYTES + b'}',
], ids=['unfinished', 'array', 'time', 'code', 'no frontend', 'frontend', 'online', 'limits',
    'limit', 'value', 'too large'])
def test_invalid_start_check(data_folder, content: bytes):
    """ A file of the check that is not valid, e.g. edited by hand, is an error of the check,
    without reports of the frontend nor backends """
    (data_folder / 'reports').mkdir(parents=True)
    (data_folder / 'reports' / 'start.json').write_bytes(b'{' + VALID_START + b', "backends": []}')
    assert StartCheck.load()['reports'] == []
    (data_folder / 'reports' / 'start.json').write_bytes(content)
    check = StartCheck.load()
    assert check['reports'] == [{ 'code': 'invalid_report' }] and check['backends'] == []
    assert check['frontend'] == { 'reports': [] } and StartCheck.severity(check) == 'error'

# Sanitizer ----------------------------------------------------------------------------------------

FILES_URL = '/problem/CI0112/sum/files/'

def test_sanitize_removes_scripts_and_handlers():
    """ Scripts, styles, event handlers, and javascript: URLs of statements are removed """
    html = sanitize_html('<p onclick="alert(1)" onmouseover="x()">Hi</p><script>alert(2)</script>'
        '<style>body{display:none}</style><a href="javascript:alert(3)">link</a>'
        '<img src="data:image/png;base64,AAAA" alt="x"><svg><script>alert(4)</script></svg>'
        '<form action="https://evil.com"><input name="password"></form>'
        '<object data="x.swf"></object><embed src="x.swf">', FILES_URL)
    for text in ('onclick', 'onmouseover', 'alert', 'display:none', 'javascript:', 'data:',
            '<svg', '<form', '<input', '<object', '<embed'):
        assert text not in html
    assert 'Hi' in html and 'link' in html

def test_sanitize_removes_frames_and_videos_of_other_sites():
    """ Frames and videos of other sites are removed; videos of the folder show their controls,
    without autoplay """
    html = sanitize_html('<iframe src="https://www.youtube.com/embed/x"></iframe>'
        '<video src="https://example.com/v.mp4"></video>'
        '<video src="media/demo.mp4" autoplay><track src="media/demo.vtt"></video>', FILES_URL)
    assert 'iframe' not in html and 'example.com' not in html and 'autoplay' not in html
    assert f'src="{FILES_URL}media/demo.mp4"' in html
    assert 'controls' in html and 'preload="metadata"' in html

def test_sanitize_rewrites_urls_and_ids():
    """ Relative URLs go to the files route, ids get a prefix so they cannot replace the elements
    of the page, and URLs of other sites without scheme are removed """
    html = sanitize_html('<h2 id="run_button">T</h2><a href="#run_button">go</a>'
        '<img src="img/a.png" alt="a"><img src="../other/b.png" alt="b">'
        '<a href="/course/CI0112">course</a><a href="//evil.com/x">evil</a>'
        '<a href="https://example.com">ok</a>', FILES_URL)
    assert 'id="content_run_button"' in html and 'href="#content_run_button"' in html
    assert f'src="{FILES_URL}img/a.png"' in html
    assert 'src="/problem/CI0112/sum/other/b.png"' in html
    assert 'href="/course/CI0112"' in html
    assert 'evil.com' not in html
    assert 'href="https://example.com"' in html

def test_sanitize_filters_css():
    """ Only harmless CSS properties are kept, so statements cannot cover the page """
    html = sanitize_html('<p style="position: fixed; top: 0; color: red">x</p>', FILES_URL)
    assert 'position' not in html and 'top' not in html and 'color' in html

def test_sanitize_empty():
    """ An empty statement stays empty """
    assert sanitize_html('', FILES_URL) == ''
    assert sanitize_html(None, FILES_URL) == ''

# Configuration files ------------------------------------------------------------------------------

def test_parse_json_and_yaml():
    """ Configuration files are JSON or YAML objects with JSON values only """
    assert parse('{"a": 1}', 'vygoj.json') == { 'a': 1 }
    data = parse('date: 2026-11-30\nnumber: 004\ntime: 1:30\nreal: 1.5\nint: 12\n', 'info.yaml')
    assert data == { 'date': '2026-11-30', 'number': '004', 'time': '1:30', 'real': 1.5,
        'int': 12 }

@pytest.mark.parametrize('text, filename, code', [
    ('a: &x [1]\nb: *x\n', 'vygoj.yaml', 'invalid_file'),
    ('a: !!python/object:os.system {}\n', 'vygoj.yaml', 'invalid_file'),
    ('a: !!binary aGVsbG8=\n', 'vygoj.yaml', 'invalid_file'),
    ('a: !!set {x}\n', 'vygoj.yaml', 'invalid_file'),
    ('[1, 2]', 'vygoj.json', 'not_object'),
    ('- 1\n', 'vygoj.yaml', 'not_object'),
    ('{"a": ', 'vygoj.json', 'invalid_file'),
    ('[' * 100000 + ']' * 100000, 'vygoj.json', 'invalid_file'),
    ('{"a":' * 100000 + '1' + '}' * 100000, 'vygoj.json', 'invalid_file'),
    ('{"contents":[' * 33 + '1' + ']}' * 33, 'vygoj.json', 'invalid_file'),
    ('a: ' + '[' * 100000, 'vygoj.yaml', 'invalid_file'),
    ('a: ' + '[' * 64 + ']' * 64, 'vygoj.yaml', 'invalid_file'),
])
def test_parse_rejects_unsafe_or_invalid_files(text, filename, code):
    """ YAML aliases (billion laughs), tags of Python and of other types, values that are not
    objects, invalid syntax, and nesting deeper than vyg.MAX_JSON_DEPTH (e.g. a tree of contents
    of 33 levels) are rejected with the code of their message """
    with pytest.raises(ConfigError) as error:
        parse(text, filename)
    assert error.value.code == code

def test_config_file_read_limits(tmp_path):
    """ Configuration files too big or not UTF-8 are not read, and a folder that is a symbolic
    link has none, even if it points to a folder of the repo """
    repo = str(tmp_path / 'repo')
    tree = GitTree(repo, support.commit_files(repo, {
        'big/vygoj.json': '{"a": "' + 'x' * MAX_SIZE + '"}',
        'latin/vygoj.json': '{"title": "Canción"}'.encode('latin-1'),
        'secret/vygoj.json': '{"title": "secret"}' }, links={ 'link': 'secret' }))
    codes = {}
    for folder in ('big', 'latin'):
        with pytest.raises(ConfigError) as error:
            ProblemConfig(tree).load(folder)
        codes[folder] = error.value.code
    assert codes == { 'big': 'too_big', 'latin': 'invalid_file' }
    assert ProblemConfig(tree).load('link') is None
    assert ProblemConfig(tree).load('secret') == { 'title': 'secret' }

def test_config_file_ignores_symbolic_links(tmp_path):
    """ A configuration file that is a symbolic link is not a configuration file """
    repo = str(tmp_path / 'repo')
    commit = support.commit_files(repo, { 'other.json': '{"title": "Other"}' },
        links={ 'vygoj.json': 'other.json' })
    assert ProblemConfig(GitTree(repo, commit)).load('') is None

def test_problem_config_skips_invalid_values():
    """ Values of the wrong type are skipped with a warning, and the others are used """
    config = ProblemConfig(None)
    config.filename = 'vygoj.json'
    fields = config.interpret({ 'title': 'Sum', 'max_duration': 'long', 'min_duration': math.nan,
        'name': 'other', 'tools': ['helgrind', 'lint'], 'languages': ['c', 'rust'],
        'notes': ['ignored'], 'tests': { 'default': { 'points': 2 },
        '004': { 'hidden': True, 'points': 10**7 }, 'x': {}, '5': 'not an object' } })
    assert fields == { 'title': 'Sum', 'tools': 'helgrind lint' }
    assert config.languages == ['C']
    assert config.test_fields('4') == { 'points': 2, 'hidden': True }
    codes = sorted(code for code, _ in config.warnings)
    assert codes == ['fixed_field', 'invalid_field', 'invalid_field', 'invalid_test',
        'invalid_test_field', 'invalid_test_key', 'unknown_languages']

def test_problem_config_list_of_tests():
    """ A list of complete test cases replaces the files of the tests folder """
    config = ProblemConfig(None)
    fields = config.interpret({ 'tests': [{ 'stdin': '1', 'stdout': '1', 'points': 3,
        'notes': 'ignored' }, 'not an object'] })
    assert fields == { 'tests': [{ 'stdin': '1', 'stdout': '1', 'points': 3 }] }

def test_problem_config_information():
    """ The information of a problem and of its test cases is checked as the fields of the judge
    (#206): lists of up to 32 texts of up to 120 characters that are not blank, dates that exist,
    times as hours, minutes, and seconds, the three difficulties, and descriptions of up to 500
    characters """
    config = ProblemConfig(None)
    valid = { 'authors': ['Ada Lovelace', 'x' * 120], 'concepts': ['loops'] * 32,
        'creation_date': '2024-02-29', 'recommended_time': '1h 30m 0s',
        'average_time': '9999h 5m 59s' }
    fields = config.interpret({ **valid, 'tests': { 'default': { 'difficulty': 'hard',
        'description': 'd' * 500 } } })
    assert fields == valid and not config.warnings
    assert config.test_fields('1') == { 'difficulty': 'hard', 'description': 'd' * 500 }
    config = ProblemConfig(None)
    fields = config.interpret({ 'authors': 'Ada Lovelace', 'concepts': ['loops'] * 33,
        'creation_date': '2026-02-31', 'recommended_time': '90 minutes',
        'average_time': '10000h 0m 0s', 'tests': { 'default': { 'difficulty': 'trivial',
        'description': 'd' * 501 } } })
    assert not fields and not config.test_fields('1')
    assert [params['field'] for _, params in config.warnings] == ['authors', 'concepts',
        'creation_date', 'recommended_time', 'average_time', 'difficulty', 'description']
    for authors in (['x' * 121], ['  '], [3]):
        config = ProblemConfig(None)
        assert not config.interpret({ 'authors': authors }) and len(config.warnings) == 1

# Courses and sections -----------------------------------------------------------------------------

def course(contents=None, **fields) -> dict:
    """ Return the entry of a course in the configuration file of a repo """
    return { 'type': 'course', 'name': 'CI0112', 'contents': contents or [], **fields }

def test_parse_courses_skips_invalid_courses():
    """ A course with an invalid tree of materials or name is skipped, without the others """
    courses, invalid = parse_courses({
        'good': course([{ 'type': 'problem', 'folder': 'sum' }]),
        'repeated': course(),
        'bad_name': course(name='CI 0112/../x'),
        'no_name': { 'type': 'course', 'contents': [] },
        'bad_type': course([{ 'type': 'video', 'folder': 'v' }], name='CI0113'),
        'duplicated': course([{ 'type': 'problem', 'folder': 'a' },
            { 'type': 'problem', 'folder': 'a' }], name='CI0114'),
        'not_object': 'text',
        'contents_not_list': course(42, name='CI0115'),
    }, '/repo')
    assert list(courses) == ['CI0112']
    assert invalid == 7

def test_section_code():
    """ The code of a section has its year, term, campus code, and number """
    section = CourseSection(year=2026, term='II', campus_code=11, number=2)
    assert section_code(section) == '2026b11002'
    assert section_code(CourseSection(year=0, term='', campus_code=0, number=1)) == '0000x00001'
    assert NO_SECTION_CODE == '0000x00000'
    assert CourseSection(year=2026, term='I', number=5).period() == '2026-I'

@pytest.mark.parametrize('value, valid', [(1, True), (2**31 - 1, True), (2**31, False),
    (10**20, False), (0, False), (-1, False), (True, False), ('1', False), (None, False),
    (1.0, False)])
def test_ids_of_rows(value, valid):
    """ Ids out of the range of the integer columns, or that are not integers, are not ids
    (#178) """
    assert is_id(value) is valid

# Data tables --------------------------------------------------------------------------------------

def test_fold_ignores_case_and_accents():
    """ Searches ignore case and accents """
    assert fold('ÁRBOL Niño Çedilla') == 'arbol nino cedilla'

def test_column_names():
    """ Columns are named by the start of their key or header, without spaces """
    column = Column('fullname', 'Full name')
    assert column.is_named('full') and column.is_named('fullname') and not column.is_named('x')
    assert join_keys([('roles', True), ('id', False)]) == '-roles,id'

@pytest.mark.parametrize('size, roles, percent, level', [
    (0, ['student'], 0, 0), (99, ['student'], 10, 0), (100, ['student'], 10, 1),
    (999, ['student', 'admin'], 100, 9), (1000, ['student'], 100, 10),
    (5000, ['director'], 500, 10), (5000, ['student', 'professor'], 50, 5),
    (25000, ['professor'], 250, 10),
])
def test_disk_usage(monkeypatch, size, roles, percent, level):
    """ The disk of a user is a part of the size limit of a professor repo for professors, and
    of a student repo for the rest. Its color has 10 steps, the last one at the limit or beyond """
    monkeypatch.setitem(conftest.app.config, 'STUDENT_REPO_MAX_SIZE', 1000)
    monkeypatch.setitem(conftest.app.config, 'PROFESSOR_REPO_MAX_SIZE', 10000)
    usage = DiskUsage(size, roles)
    assert (usage.size, usage.percent, usage.level) == (size, percent, level)

# Repos and folders --------------------------------------------------------------------------------

@pytest.mark.parametrize('username, folder', [('ann', 'ann'), ('a/b', 'a%2Fb'),
    ('..', '%2E.'), ('.hidden', '%2Ehidden'), ('ana@ucr.ac.cr', 'ana@ucr.ac.cr'),
    ('a b', 'a%20b'), ('ñ', '%C3%B1')])
def test_user_folder(username, folder):
    """ The folder of a user is always one folder inside DATA_FOLDER/user """
    path = user_folder(username)
    assert os.path.basename(path) == folder
    assert os.path.dirname(path) == os.path.join(conftest.app.config['DATA_FOLDER'], 'user')

def test_user_folder_needs_a_username():
    """ An empty username has no folder """
    with pytest.raises(ValueError):
        user_folder('')

def test_folder_size(tmp_path):
    """ The size of a folder adds the bytes of the files of its subfolders, also deep ones.
    Symbolic links are neither followed nor counted, also when the folder is one, and a folder
    that does not exist is empty """
    repo, outside = tmp_path / 'repo', tmp_path / 'outside'
    support.write_files(str(repo), { 'HEAD': 'abc', 'objects/12/3456': bytes(1000),
        'deep/' * 100 + 'file': 'de' })
    support.write_files(str(outside), { 'big': bytes(5000) })
    os.symlink(outside, repo / 'folder_link')
    os.symlink(outside / 'big', repo / 'file_link')
    os.symlink(repo, tmp_path / 'link')
    assert folder_size(str(repo)) == 1005
    assert folder_size(str(tmp_path / 'link')) == 0
    assert folder_size(str(tmp_path / 'missing')) == 0
    assert folder_size(str(outside / 'big')) == 0

HOSTS = ['github.com', 'gitlab.com']

@pytest.mark.parametrize('url', ['git@github.com:ann/repo.git', 'ssh://git@github.com/ann/repo',
    'ssh://git@GitLab.com:22/ann/repo.git', '  git@github.com:ann/repo  '])
def test_check_ssh_url_accepts_hosts(url):
    """ SSH URLs of the allowed hosts are accepted """
    assert check_ssh_url(url, HOSTS) == url.strip()

@pytest.mark.parametrize('url', ['', None, 'https://github.com/ann/repo.git',
    'git@evil.com:ann/repo.git', '/home/ann/repo', 'file:///etc', 'ext::sh -c id',
    '-oProxyCommand=id@github.com:a/b', 'git@-github.com:a/b', 'git@github.com:-a/b',
    'git@github.com:a/../../b', 'ssh://git@github.com/a b', 'git@github.com:a;id',
    'git@github.com:a/' + 'b' * 300, 'git@github.com.evil.com:a/b'])
def test_check_ssh_url_rejects_others(url):
    """ Other protocols, hosts, options of ssh, and paths are rejected """
    with pytest.raises(ValueError):
        check_ssh_url(url, HOSTS)

def test_folder_of_professor_repos():
    """ The clone of a repo takes the last part of its URL, unless it is a folder of the user """
    assert folder_of('git@github.com:ann/courses.git') == 'courses'
    assert folder_of('ssh://git@github.com/ann/pexercises/') == 'pexercises'
    for url in ('git@github.com:ann/student_repo.git', 'git@github.com:ann/ssh',
            'git@github.com:ann/jobs.git', 'git@github.com:ann/cache', 'git@github.com:a/.git'):
        with pytest.raises(ValueError):
            folder_of(url)

# Files of commits of repos ------------------------------------------------------------------------

@pytest.mark.parametrize('folder, expected', [('sum', 'intro/sum'), ('./sum/', 'intro/sum'),
    ('', 'intro'), ('..', ''), ('../..', None), ('/etc', None), (42, None)])
def test_material_path(folder, expected):
    """ The folder of a material joins the folders of the materials that contain it, inside the
    repo of its course """
    courses, _ = parse_courses({ 'c': course([{ 'type': 'section', 'name': 'intro',
        'folder': 'intro', 'contents': [{ 'type': 'problem', 'name': 'p', 'folder': folder }] }])
        }, '/repo')
    assert material_path(courses['CI0112'].find_symbol('p')) == expected

@pytest.mark.parametrize('sizes, each, total, expected', [
    ([], 10, 100, []),
    ([5, 50, 3], 10, 100, [5, 10, 3]),
    ([5, 50, 30], 100, 40, [5, 18, 17]),
    ([50, 50, 50], 100, 30, [10, 10, 10]),
    ([0, 7], 100, 5, [0, 5]),
])
def test_excerpt_sizes(sizes:list, each:int, total:int, expected:list):
    """ The page shows the smaller files of the test cases whole, and the larger ones get equal
    parts of the rest, up to each bytes per file and total together """
    assert excerpt_sizes(sizes, each, total) == expected

def test_check_tests_of_users():
    """ Test cases of users are a list of up to MAX_SOLUTION_TESTS objects of texts of up to
    MAX_SOLUTION_FILE_SIZE bytes in UTF-8, whose arguments split as a shell would """
    assert check_tests([{ 'stdin': '1', 'other': 'x' }]) == [{ 'args': '', 'stdin': '1',
        'stdout': '', 'stderr': '' }]
    assert check_tests([{ 'stderr': 'oops\n' }]) == [{ 'args': '', 'stdin': '', 'stdout': '',
        'stderr': 'oops\n' }]
    assert check_tests([]) == []
    assert check_tests([{}] * 32) == [{ 'args': '', 'stdin': '', 'stdout': '', 'stderr': '' }] * 32
    assert check_tests([{}] * 33) is None
    assert check_tests({ 'stdin': '1' }) is None
    assert check_tests(['text']) is None
    assert check_tests([{ 'stdin': 1 }]) is None
    assert check_tests([{ 'stdout': '\ud800' }]) is None
    assert check_tests([{ 'args': 'a' * (16 * 1024 + 1) }]) is None
    assert check_tests([{ 'stdin': 'ñ' * (8 * 1024 + 1) }]) is None
    assert check_tests([{ 'stdout': 'ñ' * 8 * 1024 }]) is not None
    assert check_tests([{ 'stderr': 'ñ' * 8 * 1024 }]) is not None
    assert check_tests([{ 'stderr': 'ñ' * (8 * 1024 + 1) }]) is None
    assert check_tests([{ 'stderr': ['x'] }]) is None
    assert check_tests([{ 'args': '"a b" c' }]) is not None
    assert check_tests([{ 'args': '"a b c' }]) is None

def test_descriptions_of_the_test_cases_of_users():
    """ A test case of a user keeps its description, what it checks, as a line of up to
    MAX_DESCRIPTION_LENGTH characters with its spaces collapsed, only when it has one; an invalid
    description is dropped, not its test case (#212) """
    parts = { 'args': '', 'stdin': '1', 'stdout': '', 'stderr': '' }
    assert check_tests([{ 'stdin': '1', 'description': ' Small\n  numbers ' }]) == [{ **parts,
        'description': 'Small numbers' }]
    assert check_tests([{ 'stdin': '1', 'description': ' \n ' }]) == [parts]
    assert check_tests([{ 'stdin': '1', 'description': 'ñ' * 500 }]) == [{ **parts,
        'description': 'ñ' * 500 }]
    for invalid in ('x' * 501, ['x'], 5, None):
        assert check_tests([{ 'stdin': '1', 'description': invalid }]) == [parts]

def test_file_of_the_test_cases_of_users():
    """ The info.yaml of the test cases of a user has their texts of several lines as literal
    blocks, without the empty fields, and reads back as the same test cases, also with the
    characters that a block would change, which are escaped """
    tests = [{ 'args': '', 'stdin': '5 6\n', 'stdout': '11\n', 'stderr': '',
        'description': 'Sums to eleven' },
        { 'args': '"a b" c', 'stdin': '  indented\nx', 'stdout': 'trailing \nspace\n',
            'stderr': 'a\n\n\n' },
        { 'args': 'yes', 'stdin': '1', 'stdout': 'tab\there\n',
            'stderr': 'nel\x85line\u2028sep\u2029p\r\n' },
        { 'args': '', 'stdin': '\n', 'stdout': '😀 ñ\n', 'stderr': '\ufeffbom\n',
            'description': '- dash: colon # hash' },
        { 'args': '', 'stdin': 'null', 'stdout': '', 'stderr': '' }]
    text = yaml_of_tests(tests)
    assert text.startswith('tests:\n- stdin: |\n    5 6\n  stdout: |\n    11\n')
    assert '😀 ñ' in text
    assert parse(text, 'info.yaml') == { 'tests': [{ field: value
        for field, value in test.items() if value } for test in tests] }
    assert check_tests(parse(text, 'info.yaml')['tests']) == tests

def test_commit_message_sanitizes_section_names():
    """ Names of sections in commit messages cannot break their line """
    course_object = vyg.Course(course([{ 'type': 'section', 'folder': 'unit\none/../x',
        'contents': [{ 'type': 'problem', 'folder': 'sum' }] }]), '/repo')
    problem = course_object.find_symbol('sum')
    assert commit_message(problem, '2026b11002') == 'CI0112/2026b11002/unit_one_.._x/sum: run'

@pytest.mark.parametrize('folder', [None, '', 'jhc', 'jhc/../x', '../jhc/repo', 'jhc//p',
    '.jhc/repo/p', 'jhc/.repo/p', 'jhc/repo/\0', 'a/' * 300])
def test_problem_location_rejects_invalid_folders(folder):
    """ Folders of problems read from the log are checked before they become paths """
    assert problem_location(folder) is None

def test_problem_location_of_bare_clones(data_folder):
    """ A problem folder of the log is in a bare clone of a professor repo, never in a student
    repo, which is bare too, nor in other folders """
    user = data_folder / 'user' / 'jhc'
    user.mkdir(parents=True)
    for name in ('repo', 'student_repo'):
        support.git(str(user), 'init', '--quiet', '--bare', name)
    support.git(str(user), 'init', '--quiet', 'work')
    assert problem_location('jhc/repo/intro/sum') == (str(user / 'repo'), 'intro/sum')
    for folder in ('jhc/student_repo/x', 'jhc/work/x', 'jhc/missing/x'):
        assert problem_location(folder) is None, folder

# Single sign-on -----------------------------------------------------------------------------------

def test_full_name():
    """ Names in uppercase or lowercase get title case, names in mixed case are kept """
    assert full_name({ 'name': 'ALVARO DE LA OSSA' }, 'a@b.c') == 'Alvaro De La Ossa'
    assert full_name({ 'name': 'maría-josé o\'neil' }, 'a@b.c') == 'María-José O\'Neil'
    assert full_name({ 'name': 'Ann McDonald' }, 'a@b.c') == 'Ann McDonald'
    assert full_name({ 'given_name': 'Ann', 'family_name': 'Li' }, 'a@b.c') == 'Ann Li'
    assert full_name({ 'name': '  ' }, 'a@b.c') == 'a@b.c'
    assert full_name({ 'name': 42 }, 'a@b.c') == 'a@b.c'
    assert len(full_name({ 'name': 'x' * 500 }, 'a@b.c')) == 128

def test_claims():
    """ Claims are found by name or by a path of names """
    claims = { 'email': 'a@b.c', 'realm_access': { 'roles': ['teacher'] } }
    assert claim(claims, 'email') == 'a@b.c'
    assert claim(claims, 'realm_access.roles') == ['teacher']
    assert claim(claims, 'email.x') is None and claim(claims, 'missing') is None

def test_discovery_url():
    """ Issuer URLs get the path of the discovery document """
    expected = 'https://sso.example.com/realms/x/.well-known/openid-configuration'
    assert discovery_url('https://sso.example.com/realms/x/') == expected
    assert discovery_url(expected) == expected

# Problems -----------------------------------------------------------------------------------------

def result(*statuses) -> str:
    """ Return the JSON of an ExecutionResult with test cases of the given statuses """
    return json.dumps({ 'results': [{ 'status': status } for status in statuses] })

def grade(result_json: str, points: list, tests: list = None, **fields) -> float:
    """ Return the grade of the result of a run with the test cases of the user (tests) in a
    problem whose test cases have the given points, and the given fields """
    problem = vyg.Problem({ 'tests': [{ 'stdin': f'{index}\n', 'points': value }
        for index, value in enumerate(points)], **fields }, None)
    return ProblemController.grade(result_json, problem, tests)

def test_grade_weighs_the_points_of_the_test_cases():
    """ The grade is the percentage of the points of the test cases of the problem that the passed
    ones earned, and the test cases of the user after them do not count """
    assert grade(result('passed', 'wrong'), [1, 1]) == 50
    assert grade(result('passed', 'wrong'), [1, 3]) == 25
    assert grade(result('wrong', 'passed'), [1, 3]) == 75
    assert grade(result('passed', 'passed', 'wrong'), [2, 2]) == 100
    assert grade(result('passed', 'wrong', 'wrong'), [1, 1, 1]) == (
        pytest.approx(100 / 3))
    assert grade(result('passed', 'wrong'), [0.5, 1.5]) == 25
    # A test case without a result, e.g. not run before the time limit, did not pass
    assert grade(result('passed'), [1, 1]) == 50
    assert grade('{"status": "compiler_error"}', [1, 1, 1]) == 0
    # A test case without status passed, as the readers of vyg take it (#184)
    assert grade('{"results": [{}, {"status": "wrong"}]}', [1, 1]) == 50
    with pytest.raises(ValueError):
        grade('[]', [1])
    with pytest.raises(ValueError):
        grade('not json', [1])

def test_grade_without_points():
    """ A problem whose points do not sum more than 0 gets 0, and negative points never take the
    grade out of the range from 0 to 100 """
    assert grade(result('passed'), []) == 0
    assert grade(result('passed', 'passed'), [0, 0]) == 0
    assert grade(result('passed', 'passed'), [-2, 1]) == 0
    assert grade(result('passed', 'wrong'), [-1, 3]) == 0
    assert grade(result('wrong', 'passed'), [-1, 3]) == 100

def mine(*inputs: str, stdout: str = '1\n') -> list:
    """ Return test cases of a user with the given inputs and expected output """
    return [{ 'args': '', 'stdin': stdin, 'stdout': stdout } for stdin in inputs]

@pytest.mark.parametrize('statuses, expected', [
    ([], 80), (['passed'], 90), (['passed'] * 2, 100), (['passed'] * 5, 100),
    (['wrong'], 80), (['passed', 'wrong'], 90), (['wrong'] + ['passed'] * 4, 90),
    (['wrong', 'passed', 'wrong', 'passed', 'passed'], 80), (['wrong'] * 3 + ['passed'] * 2, 80),
])
def test_grade_with_required_test_cases_of_the_user(statuses, expected):
    """ A problem of 8 test cases of 10 points that requires 2 test cases of the user of 10 points
    each: passing the ones of the problem earns 80%, each test case of the user that passes earns
    10 points up to 2 of them, and each one that fails takes off the points of one, down to
    none """
    tests = mine(*(f'{index} mine' for index in range(len(statuses))))
    assert grade(result(*['passed'] * 8, *statuses), [10] * 8, tests, min_solution_tests=2,
        solution_test_points=10) == pytest.approx(expected)
    # Without required test cases, the ones of the user never take points off
    assert grade(result(*['passed'] * 8, *statuses), [10] * 8, tests) == 100

def test_test_cases_of_the_user_that_count():
    """ The test cases of the user that count for the required ones have an expected output or
    error, and an input different from the visible test cases of the problem, which the user could
    copy, and from the ones before them that count. The ones that do not count never take points
    off """
    problem = vyg.Problem({ 'tests': [{ 'args': '-n  5', 'stdin': '1 2\n', 'points': 1 },
        { 'stdin': 'secret\n', 'hidden': True, 'points': 1 }], 'min_solution_tests': 3,
        'solution_test_points': 1 }, None)
    tests = [
        { 'args': ' -n 5', 'stdin': '1 2  \r\n\n', 'stdout': '3\n' },
        { 'args': '', 'stdin': 'secret', 'stdout': 'x\n' },
        { 'args': '', 'stdin': '7\n', 'stdout': '' },
        { 'args': '', 'stdin': 'secret\n\n', 'stdout': 'y\n' },
        { 'args': '', 'stdin': '8\n', 'stdout': '8\n' },
        { 'args': '', 'stdin': '9\n', 'stdout': '', 'stderr': 'error\n' },
    ]
    assert counted_tests(problem, tests) == [1, 4, 5]
    results = [{ 'status': 'wrong' }, {}, { 'status': 'runtime_error' }, { 'status': 'wrong' }, {},
        {}]
    assert solution_test_credit(problem, tests, results) == 3
    # A test case without a result failed
    assert solution_test_credit(problem, tests, results[:2]) == 1
    problem.min_solution_tests = 0
    assert solution_test_credit(problem, tests, results) == 0

LIMIT = conftest.app.config['MAX_SOLUTION_TESTS']

@pytest.mark.parametrize('fields, default, has_tests, expected, codes', [
    ({}, {}, True, (0, LIMIT, 1), []),
    ({ 'min_solution_tests': 2, 'max_solution_tests': 5 }, { 'points': 10 }, True, (2, 5, 10), []),
    ({ 'min_solution_tests': 2, 'solution_test_points': 2.5 }, { 'points': 10 }, True,
        (2, LIMIT, 2.5), []),
    ({ 'min_solution_tests': 2 }, { 'points': -1 }, True, (2, LIMIT, 1), []),
    ({ 'max_solution_tests': LIMIT + 1 }, {}, True, (0, LIMIT, 1), ['too_many_solution_tests']),
    ({ 'min_solution_tests': 6, 'max_solution_tests': 5 }, {}, True, (5, 5, 1),
        ['required_solution_tests']),
    ({ 'min_solution_tests': 2 }, {}, False, (0, LIMIT, 1), ['solution_tests_without_tests']),
    # 0 compares none of the test cases of users, so none is required
    ({ 'max_solution_tests': 0 }, {}, True, (0, 0, 1), []),
    ({ 'min_solution_tests': 2, 'max_solution_tests': 0 }, {}, True, (0, 0, 1),
        ['required_solution_tests']),
    # The catalog of the course may set them without checks, and invalid ones take their default
    ({ 'min_solution_tests': '2', 'max_solution_tests': -1, 'solution_test_points': [1] }, {}, True,
        (0, LIMIT, 1), []),
    ({ 'max_solution_tests': False }, {}, True, (0, LIMIT, 1), []),
])
def test_choose_solution_tests(fields, default, has_tests, expected, codes):
    """ A problem takes up to MAX_SOLUTION_TESTS test cases of each user, or compares none of them
    (0), requires no more than it takes, and only if it has test cases, and each required one has
    the points of its default test case, if more than 0, or else 1. Values that cannot be used get
    a warning """
    config = ProblemConfig(None)
    config.filename = 'info.yaml'
    if default:
        config.test_settings['default'] = default
    problem = vyg.Problem(fields, None)
    with conftest.app.app_context():
        ProblemLoader.choose_solution_tests(problem, config, has_tests)
    assert (problem.min_solution_tests, problem.max_solution_tests,
        problem.solution_test_points) == expected
    assert [code for code, _ in config.warnings] == codes

def test_problem_config_of_solution_test_cases():
    """ The fields of the test cases of the users are integers from 0, and points more than 0.
    A problem keeps a most of 0 from its configuration file, which compares none of them, and
    reads a missing one as the limit of the judge (None). The file replaces the values of the
    problem with its own, also with 0, and keeps the ones that it does not set """
    config = ProblemConfig(None)
    assert config.interpret({ 'min_solution_tests': 2, 'max_solution_tests': 5,
        'solution_test_points': 0.5 }) == { 'min_solution_tests': 2, 'max_solution_tests': 5,
        'solution_test_points': 0.5 }
    assert not config.interpret({ 'min_solution_tests': -1, 'max_solution_tests': -1,
        'solution_test_points': 0 })
    assert [params['kind'] for _, params in config.warnings] == ['count', 'count',
        'positive_points']
    problem = vyg.Problem({ 'max_solution_tests': 5, 'min_threads': 2 }, None)
    problem.merge(config.interpret({ 'max_solution_tests': 0, 'min_threads': 0 }))
    assert (problem.max_solution_tests, problem.min_threads) == (0, 0)
    problem.merge({})
    assert problem.max_solution_tests == 0
    assert vyg.Problem({}, None).max_solution_tests is None

def test_weighted_progress():
    """ The progress is the percentage of the points of the problems that their grades earned:
    problems without a grade count as 0, and problems whose points are not more than 0 weigh
    nothing """
    points = { 'sum': 3, 'echo': 0, 'picture': 1, 'penalty': -2 }
    assert weighted_progress({}, points) == 0
    assert weighted_progress({ 'sum': 100 }, points) == 75
    assert weighted_progress({ 'picture': 100 }, points) == 25
    assert weighted_progress({ 'sum': 50, 'picture': 100, 'echo': 100, 'penalty': 100 },
        points) == 62.5
    assert weighted_progress({ 'echo': 100 }, { 'echo': 0 }) is None
    assert weighted_progress({}, {}) is None

@pytest.mark.parametrize('value, level', [(0, 'failed'), (57.49, 'failed'), (57.5, 'borderline'),
    (67.49, 'borderline'), (67.5, 'passed'), (99.99, 'passed'), (100, 'complete'),
    (100.5, 'complete')])
def test_grade_levels(value, level):
    """ Grades take the color of their level: failed below 57.5, borderline below 67.5, passed
    below 100, and complete from 100, also when a grade near 100 shows 100 rounded """
    assert grade_level(value) == level

def test_graded_contents_of_a_section():
    """ The progress of a section has the problems and pages with points, and the units with some
    of them, numbered as the course page, without the disabled items, which take no numbers """
    problem = { 'type': 'problem' }
    units = parse_courses({ 'c': { 'type': 'course', 'name': 'CI0001', 'contents': [
        { 'type': '_problem', 'folder': 'hidden' },
        { 'type': 'section', 'name': 'one', 'title': 'One', 'contents': [
            { **problem, 'folder': 'a', 'title': 'A' }, { 'type': 'page', 'file': 'notes.adoc' },
            { 'type': 'section', 'name': 'deep', 'contents': [{ **problem, 'folder': 'b' }] }] },
        { 'type': 'section', 'name': 'empty', 'contents': [{ **problem, 'folder': 'c' }] },
    ] } }, '')[0]['CI0001'].contents
    contents = graded_contents(units, { 'a': 2, 'notes': 0, 'b': 1.5, 'c': 0 })
    assert [(row['number'], row['title'], row['type'], row['level'], row.get('points'))
        for row in contents] == [('1', 'One', 'section', 3, None), ('1.1', 'A', 'problem', 4, 2),
        ('1.3', 'deep', 'section', 4, None), ('1.3.1', 'b', 'problem', 5, 1.5)]

def test_points_as_the_course_page_shows_them():
    """ Points are integers when they are one, with two decimals at most, and the total of a
    course sums the problems that weigh something """
    assert normal_points(3.0) == 3 and isinstance(normal_points(3.0), int)
    assert normal_points(2.5) == 2.5
    assert normal_points(0.1 + 0.2) == 0.3
    assert total_points({ 'sum': 3, 'echo': 0, 'picture': 1.5, 'penalty': -2 }) == 4.5

def test_earned_points():
    """ The earned points are the grades of the problems that weigh something times their points,
    the same proportion of the total as the progress """
    points = { 'sum': 3, 'echo': 0, 'picture': 1, 'penalty': -2 }
    assert earned_points({}, points) == 0
    assert earned_points({ 'sum': 50, 'echo': 100, 'penalty': 100 }, points) == 1.5
    assert earned_points({ 'sum': 100, 'picture': 100 }, points) == 4
    assert earned_points({ 'sum': 100 / 3 }, points) == 1

def test_language_servers():
    """ Each user always gets the same language server, and its HTTP address """
    assert lang_server_http_url('wss://vygoj.ucr.ac.cr/langserv/1/') == \
        'https://vygoj.ucr.ac.cr/langserv/1/'
    assert lang_server_http_url('ws://localhost:7070') == 'http://localhost:7070'
    conftest.app.config['LANG_SERVERS'] = ['ws://a', 'ws://b', 'ws://c']
    try:
        servers = { choose_lang_server(f'user{number}') for number in range(30) }
        assert servers == { 'ws://a', 'ws://b', 'ws://c' }
        assert choose_lang_server('ann') == choose_lang_server('ann')
    finally:
        conftest.app.config['LANG_SERVERS'] = conftest.SETTINGS['LANG_SERVERS']

def test_headings_of_statements():
    """ The first heading is the title, and the others follow the levels of the page """
    title, content = take_title('<h1>Title &amp; more</h1><h1>A</h1><h4>B</h4><h6>C</h6>')
    assert title == 'Title & more'
    assert renumber_headings(content) == '<h3>A</h3><h4>B</h4><h5>C</h5>'
    assert take_title('<p>Text</p><h1>Section</h1>') == ('', '<p>Text</p><h1>Section</h1>')

def test_cache_of_loaded_materials(monkeypatch):
    """ A worker keeps the loaded materials up to MAX_LOADED_MATERIALS_SIZE bytes together, and
    drops the least recently used ones first, but always keeps the newest one """
    monkeypatch.setattr(MaterialCache, 'loaded', type(MaterialCache.loaded)())
    monkeypatch.setattr(MaterialCache, 'size', 0)
    problems = [vyg.Problem({ 'name': f'p{number}' }, None) for number in range(4)]
    copies = [vyg.Problem({ 'name': f'p{number}', 'statement': 'x' * 1000,
        'tests': [{ 'stdin': 'ñ' * 100, 'stdout': '😀' }] }, None) for number in range(3)]
    size = memory_size(copies[0])
    assert size > 1000 + 100 + 4
    monkeypatch.setitem(conftest.app.config, 'MAX_LOADED_MATERIALS_SIZE', 2 * size)
    MaterialCache.put(problems[0], copies[0], size)
    MaterialCache.put(problems[1], copies[1], size)
    assert MaterialCache.get(problems[0]) is copies[0]
    MaterialCache.put(problems[2], copies[2], size)
    assert MaterialCache.get(problems[1]) is None and MaterialCache.size == 2 * size
    assert MaterialCache.get(problems[0]) is copies[0]
    assert MaterialCache.get(problems[2]) is copies[2]
    larger = vyg.Problem({ 'statement': 'x' * 3 * size }, None)
    MaterialCache.put(problems[3], larger, memory_size(larger))
    assert list(MaterialCache.loaded) == [problems[3]] and MaterialCache.size == memory_size(larger)

def test_submission_hash_of_texts_beyond_ascii():
    """ Submissions are hashed in UTF-8, also with the lone surrogates of a course repo """
    solution = { 'language': 'C', 'files': { 'solution.c': 'int main() {}' } }
    assert (Run.submission_hash({ 'tests': [{ 'stdin': 'ñ' }] }, solution)
        != Run.submission_hash({ 'tests': [{ 'stdin': 'n' }] }, solution))
    assert len(Run.submission_hash({ 'tests': [{ 'stdin': '\ud800' }] }, solution)) == 64

def test_submission_hash_of_the_test_cases_of_the_student():
    """ The test cases and the input of the student change the submission, and the order of its
    files too """
    problem = { 'tests': [{ 'stdin': '1' }] }
    solution = { 'language': 'C', 'files': { 'a.c': '', 'b.h': '' } }
    hashes = { Run.submission_hash(problem, solution),
        Run.submission_hash(problem, { **solution, 'tests': [{ 'stdin': '1' }] }),
        Run.submission_hash(problem, { **solution, 'stdin': '1' }),
        Run.submission_hash(problem, { **solution, 'files': { 'b.h': '', 'a.c': '' } }) }
    assert len(hashes) == 4

def test_descriptions_change_the_submission():
    """ The descriptions of the test cases of the student change the hash of the submission, so a
    run that changes only them is saved, but without descriptions the hash is the one of the
    solution sent to the backend (#212) """
    solution = { 'language': 'C', 'files': { 'a.c': '' }, 'tests': [{ 'stdin': '1' }, {}] }
    assert described_solution(solution, None) == solution
    assert described_solution(solution, [{ 'stdin': '1' }, { 'description': '' }]) == solution
    assert described_solution(solution, [{ 'stdin': '1' }, { 'description': 'Empty' }]) == {
        **solution, 'descriptions': ['', 'Empty'] }

# Activity log -------------------------------------------------------------------------------------

@pytest.mark.parametrize('value, cell', [('=1+1', "'=1+1"), ('+1', "'+1"), ('-1', "'-1"),
    ('@SUM(A1)', "'@SUM(A1)"), ('-', '-'), ('a\tb\nc\rd', 'a b c d'), ('x' * 300, 'x' * 256)])
def test_cells_of_the_log(value, cell):
    """ Cells cannot add rows or columns, nor run as formulas in spreadsheets, and are short """
    assert vyg.TsvLog.format_cell(value, 'user') == cell
