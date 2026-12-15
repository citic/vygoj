""" Activity log: the events of the requests, cells that clients write, the archives of the log and
of the submissions that administrators download, the last event of the log, the commands of
manage.py, and gunicorn: the stop event, and the marker of the running server, which a start after
a frontend that did not stop in order reports. See "Activity log" in design/readme.adoc """
import datetime
import io
import json
import math
import os
import signal
import socket
import subprocess
import sys
import time
import zipfile

import pytest

import conftest
import support
import vyg
import activity_log
import gunicorn_conf
import manage
from db import db
from limits import Limits
from reports import OFFLINE_WAIT, StartCheck
from server_marker import MAX_MARKER_BYTES, ServerMarker
from users import LoginAttempt, User

app = conftest.app
SOLUTION = { 'solution.c': 'int main() { return 0; }\n' }

def zip_files(response) -> dict:
    """ Return the files of the zip archive of the response, as {name: text} """
    assert response.status_code == 200 and response.mimetype == 'application/zip'
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        return { name: archive.read(name).decode('utf-8') for name in archive.namelist() }

def table(text: str) -> list:
    """ Return the rows of a TSV table as dictionaries """
    lines = text.splitlines()
    columns = lines[0].split('\t')
    return [dict(zip(columns, line.split('\t'))) for line in lines[1:]]

# Events -------------------------------------------------------------------------------------------

def test_visits(client, professor, student, course_repo, log_events):
    """ Visits of pages are logged with their user, roles, path, and material, and the code of
    the section of the user in the course: the one where a student is enrolled, 0000x00000 for
    its professor, and none in a course that the user cannot enter (#95) """
    assert course_repo
    client.get('/')
    client.login(professor)
    client.get('/course/CI0112')
    client.get('/problem/CI0112/sum')
    client.login(student)
    assert client.get('/course/CI0112').status_code == 404
    support.enroll(app, student, support.add_section(app))
    client.get('/problem/CI0112/sum')
    events = log_events('visit')
    assert [(event['user'], event['role'], event['path'], event['course'],
        event['section_code'], event['material'], event['type']) for event in events] == [
        ('', '', '/', '', '', '', ''),
        ('prof', 'P', '/course/CI0112', 'CI0112', '0000x00000', 'CI0112', 'course'),
        ('prof', 'P', '/problem/CI0112/sum', 'CI0112', '0000x00000', 'sum', 'problem'),
        ('ann', 'S', '/course/CI0112', 'CI0112', '', 'CI0112', 'course'),
        ('ann', 'S', '/problem/CI0112/sum', 'CI0112', '2026b00001', 'sum', 'problem')]
    assert all(len(event['guid']) == 16 for event in events)

@pytest.mark.parametrize('username', ['=HYPERLINK("http://evil.com")', 'a\tb', 'a\nfake\tline',
    '+1', '@x', 'x' * 128])
def test_cells_typed_by_clients(client, username, data_folder, log_events):
    """ A username typed in the login cannot add rows or columns to the log, nor run as a formula
    in a spreadsheet """
    assert client.post('/user', data={ 'email': username, 'password': 'x', 'login': 'Login' })
    lines = next((data_folder / 'log').glob('log-*-events.tsv')).read_text().splitlines()
    assert len(lines) == 2, 'Columns and the failed login'
    assert all(len(line.split('\t')) == len(activity_log.COLUMNS) for line in lines)
    assert log_events('login_failed')[0]['user'] == username.replace('\t', ' ').replace(
        '\n', ' ')

def test_unknown_events_are_refused(client):
    """ Only the events of EVENTS are logged, so analysis scripts know them all """
    assert client
    with app.test_request_context():
        with pytest.raises(ValueError):
            activity_log.log_event('hack')
        with pytest.raises(ValueError):
            activity_log.log_event('visit', time='2000-01-01 00:00:00.000')
        with pytest.raises(ValueError):
            activity_log.log_event('visit', password='secret')

# Archives -----------------------------------------------------------------------------------------

@pytest.fixture(name='runs')
def fixture_runs(client, professor, admin, course_repo, backend):
    """ A run of the professor in the sample course, and the administrator logged in """
    assert course_repo and backend
    client.login(professor)
    assert client.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': SOLUTION }).status_code == 200
    client.login(admin)
    return client

def test_log_archive(runs, log_events):
    """ The log archive has the files of the log and the tables of its analysis """
    files = zip_files(runs.get('/admin/log'))
    names = set(files)
    assert { 'analysis/events.tsv', 'analysis/runs.tsv', 'analysis/tests.tsv',
        'analysis/materials.tsv' } <= names
    assert any(name.startswith('log/log-') and name.endswith('-events.tsv') for name in names)
    assert any(name.endswith('-code.txt') for name in names)
    run = table(files['analysis/runs.tsv'])[0]
    assert (run['user'], run['section_code'], run['material'], run['event'], run['language'],
        run['files'], run['status'], run['passed'], run['tests']) == ('prof', '0000x00000',
        'sum', 'run_new', 'C', '1', 'passed', '2', '2')
    event = [row for row in table(files['analysis/events.tsv']) if row['guid'] == run['guid']]
    assert (event[0]['course'], event[0]['section_code']) == ('CI0112', '0000x00000')
    tests = table(files['analysis/tests.tsv'])
    assert [(test['run_guid'], test['test']) for test in tests] == [(run['guid'], '1'),
        (run['guid'], '2')]
    materials = table(files['analysis/materials.tsv'])
    assert [(row['material'], row['parent'], row['depth']) for row in materials] == [
        ('CI0112', '', '0'), ('intro', 'CI0112', '1'), ('sum', 'intro', '2'),
        ('echo', 'intro', '2'), ('picture', 'intro', '2'), ('cursors', 'intro', '2')]
    assert log_events('log_download')[0]['data'] == { 'archive': 'log' }

def test_submissions_archive(runs, course_repo):
    """ The submissions archive has the code of each run with its verdicts, and the statement,
    initial code, and test cases of its problem, never the other files of the problem folder """
    files = zip_files(runs.get('/admin/submissions'))
    index = table(files['submissions.tsv'])
    assert len(index) == 1
    folder, problem = index[0]['folder'], index[0]['problem']
    assert folder.startswith('submissions/prof/CI0112/sum/')
    assert files[f'{folder}/solution.c'] == SOLUTION['solution.c']
    assert 'passed' in files[f'{folder}/result.tsv']
    assert files[f'{problem}/problem.md'] == support.SAMPLE_FILES['intro/sum/problem.md']
    assert files[f'{problem}/tests/input002.txt'] == '20 22\n'
    assert files[f'{problem}/initial/solution.c'] == '// Sum two numbers\n'
    assert not any('solutions/' in name or name.endswith('vygoj.json') for name in files)
    assert index[0]['course_commit'] == course_repo.head()

def test_submissions_keep_the_code_of_older_limits(runs, monkeypatch):
    """ The submissions archive has the code of each run as it arrived: its sizes were checked with
    the limits of config.py of that time, so lower limits later do not leave it out. The
    administrator runs a file larger than the default MAX_SOLUTION_FILE_SIZE """
    large = { 'solution.c': '// ' + 'x' * 20_000 + '\n' }
    monkeypatch.setitem(app.config, 'MAX_SOLUTION_FILE_SIZE', 64 * 1024)
    assert runs.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': large }).status_code == 200
    monkeypatch.setitem(app.config, 'MAX_SOLUTION_FILE_SIZE', 16 * 1024)
    files = zip_files(runs.get('/admin/submissions'))
    codes = [files.get(f'{row["folder"]}/solution.c') for row in table(files['submissions.tsv'])]
    assert codes == [SOLUTION['solution.c'], large['solution.c']]

def test_archives_of_an_empty_log(client, admin):
    """ The archives work before anything was logged """
    client.login(admin)
    assert 'analysis/events.tsv' in zip_files(client.get('/admin/log'))
    assert 'submissions.tsv' in zip_files(client.get('/admin/submissions'))

def test_submissions_of_a_forged_log(runs, data_folder):
    """ The log is read as untrusted data: a forged problem_folder or src never reads files out of
    the data folder """
    log_file = next((data_folder / 'log').glob('log-*-events.tsv'))
    lines = log_file.read_text().splitlines()
    run_line = next(line for line in lines if '\trun_new\t' in line)
    forged = (run_line.replace('prof/courses/intro/sum', '../../../../etc')
        .replace('"start":0', '"start":-100'))
    log_file.write_text('\n'.join([*lines, forged]) + '\n')
    files = zip_files(runs.get('/admin/submissions'))
    assert not any('passwd' in name or 'etc' in name.split('/') for name in files)

# manage.py ----------------------------------------------------------------------------------------

def test_manage_admin(client, monkeypatch, log_events):
    """ make admin creates an administrator with a long password, or resets the password of a
    user, makes it administrator, activates it, and forgets its failed logins """
    passwords = iter(['short', 'short', 'a long password!', 'another one', 'a long password!',
        'a long password!'])
    monkeypatch.setattr('getpass.getpass', lambda prompt: next(passwords))
    monkeypatch.setattr('builtins.input', lambda prompt: 'The Root')
    with app.app_context():
        assert manage.manage_admin('root') == 0
        user = db.session.scalar(db.select(User).filter_by(username='root'))
        assert user.roles == ['admin'] and user.fullname == 'The Root'
        user.status = 'suspended'
        user.roles = ['professor']
        db.session.add(LoginAttempt(username='root', address='127.0.0.1',
            time=LoginAttempt.now()))
        db.session.commit()
    passwords = iter(['another long one', 'another long one'])
    with app.app_context():
        assert manage.manage_admin(' root ') == 0
        user = db.session.scalar(db.select(User).filter_by(username='root'))
        assert user.roles == ['professor', 'admin'] and user.status == 'active'
        assert db.session.scalar(db.select(db.func.count()).select_from(LoginAttempt)) == 0
        assert manage.manage_admin('x' * 129) == 1
    assert [event['event'] for event in log_events('user_create', 'user_admin')] == [
        'user_create', 'user_admin']
    client.post('/user', data={ 'email': 'root', 'password': 'another long one',
        'login': 'Login' })
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert session['user']['roles'] == ['professor', 'admin']

def process_environment(data_folder) -> dict:
    """ Return the environment of a process of the frontend with the database of the tests and the
    data folder of the test """
    config = data_folder.parent / 'config.py'
    conftest.write_config(str(config), { **conftest.SETTINGS, 'DATA_FOLDER': str(data_folder) })
    return { **os.environ, 'VYGOJ_CONFIG': str(config) }

def manage_command(data_folder, *args) -> subprocess.CompletedProcess:
    """ Run manage.py with the database of the tests and the data folder of the test """
    return subprocess.run([sys.executable, 'manage.py', *args], cwd=conftest.SOURCE_FOLDER,
        capture_output=True, text=True, timeout=60, check=False,
        env=process_environment(data_folder))

def test_manage_archives(runs, data_folder, tmp_path):
    """ The archives are written in the command line too """
    assert runs
    for kind in ('log', 'submissions'):
        output = tmp_path / f'{kind}.zip'
        process = manage_command(data_folder, kind, str(output))
        assert process.returncode == 0, process.stderr
        assert zipfile.is_zipfile(output)

def test_manage_check_backends(data_folder, log_events):
    """ make checks the backends before the servers start: their errors and warnings go to the
    standard error, and to the Reports page until the next start, and the servers start anyway.
    The backend of the tests never exists, so it does not answer, though the check waits for it """
    start = time.monotonic()
    process = manage_command(data_folder, 'check-backends')
    assert time.monotonic() - start >= OFFLINE_WAIT
    assert process.returncode == 0, process.stderr
    assert process.stderr.splitlines()[-1] == ('error: backend http://backend.invalid:9090: The '
        'backend did not answer its status.')
    assert 'manage: frontend and 1 backends checked: 1 errors, 0 warnings' in process.stdout
    report = json.loads((data_folder / 'reports' / 'start.json').read_text())
    assert [(backend['uri'], backend['online'], backend['reports']) for backend in
        report['backends']] == [('http://backend.invalid:9090', False, [{ 'code': 'offline' }])]
    start = log_events('start')[0]['data']
    assert start['limits']['MAX_SOLUTION_FILE_SIZE'] == app.config['MAX_SOLUTION_FILE_SIZE']
    assert start['backends'] == [{ 'uri': 'http://backend.invalid:9090', 'online': False,
        'version': '', 'commit': '', 'limits': {} }]

@pytest.mark.parametrize('args', [(), ('unknown',), ('log',), ('log', 'a', 'b'),
    ('repo-job', 'hack', 'ann'), ('repo-job', 'pull', 'ann'), ('repo-job', 'solutions'),
    ('repo-job', 'pull', 'ann', 'x'), ('admin', 'a', 'b'), ('check-backends', 'x')])
def test_manage_usage(database, monkeypatch, capsys, args):
    """ Wrong commands show the usage and fail with exit status 2 """
    assert database
    monkeypatch.setattr('sys.argv', ['manage.py', *args])
    assert manage.main() == 2
    assert 'Usage' in capsys.readouterr().err

def test_last_event_of_the_log(tmp_path):
    """ The last event of the log is the last complete row of the newest month with events: a row
    cut when its server stopped, and a month with only its columns, are skipped. A log without
    events has none """
    log = vyg.TsvLog(str(tmp_path), activity_log.COLUMNS)
    assert log.last_event() is None
    november = datetime.datetime(2026, 11, 30, 23, 59, tzinfo=datetime.timezone.utc)
    log.write({ 'event': 'login', 'user': 'ann' }, november)
    log.write({ 'event': 'run_new', 'user': 'ann', 'data': { 'language': 'C' } }, november)
    with open(tmp_path / 'log-202611-events.tsv', 'a', encoding='utf-8') as file:
        file.write('2026-11-30 23:59:59.000\tcut-guid\tann\ts')
    (tmp_path / 'log-202612-events.tsv').write_text('\t'.join(activity_log.COLUMNS) + '\n')
    last = log.last_event()
    assert (last['event'], last['time'], last['data']) == (
        'run_new', '2026-11-30 23:59:00.000', { 'language': 'C' })
    log.write({ 'event': 'logout', 'user': 'ann', 'guid': 'the-guid' },
        datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc))
    assert log.last_event()['guid'] == 'the-guid'

def test_last_event_reads_the_end_of_a_large_log(tmp_path, monkeypatch):
    """ The last event is found in the end of a large file, whose first line there is a part of a
    row """
    monkeypatch.setattr('vyg.tsv_log.MAX_TAIL_BYTES', 300)
    log = vyg.TsvLog(str(tmp_path), activity_log.COLUMNS)
    for number in range(100):
        log.write({ 'event': 'visit', 'path': f'/page/{number}' })
    assert (tmp_path / os.listdir(tmp_path)[0]).stat().st_size > 3000
    assert log.last_event()['path'] == '/page/99'

def test_marker_of_the_running_server(data_folder):
    """ The marker of a running server is locked while it runs: a check meanwhile does not take
    it. A stop in order removes it, and the next start finds none """
    marker = ServerMarker(str(data_folder))
    assert marker.write('2026-12-04 10:00:00.000')
    assert not ServerMarker(str(data_folder)).write('2026-12-04 10:05:00.000')
    assert ServerMarker(str(data_folder)).take() is None
    assert json.loads((data_folder / 'running.json').read_text()) == {
        'time': '2026-12-04 10:00:00.000' }
    marker.remove()
    marker.remove()
    assert not (data_folder / 'running.json').exists()
    assert ServerMarker(str(data_folder)).take() is None

def test_marker_of_a_server_that_did_not_stop(data_folder):
    """ A marker without its lock is the start of a server that did not stop in order: the check
    takes it once, and keeps the time of the start """
    marker = ServerMarker(str(data_folder))
    assert marker.write('2026-12-04 10:00:00.000')
    # The system releases the lock when the process ends, as when it is killed
    os.close(marker.descriptor)
    assert ServerMarker(str(data_folder)).take() == { 'time': '2026-12-04 10:00:00.000' }
    assert ServerMarker(str(data_folder)).take() is None

@pytest.mark.parametrize('content', [b'', b'{"time": "2026-12', b'[]', b'{"time": 5}',
    b'{"time": ""}' + b' ' * MAX_MARKER_BYTES, b'\xff'])
def test_marker_cut_or_invalid(data_folder, content: bytes):
    """ A marker that was cut, e.g. by a power failure while it was written, or edited by hand,
    still tells that the server did not stop in order, without the time of its start """
    data_folder.mkdir()
    (data_folder / 'running.json').write_bytes(content)
    assert ServerMarker(str(data_folder)).take() == { 'time': '' }
    assert not (data_folder / 'running.json').exists()

def test_previous_stop_reports_the_last_event(data_folder):
    """ A start after a frontend that did not stop in order reports the time of its start, and the
    last event of the activity log, where the administrators look for the cause; without events,
    their cells are not known. A frontend that stopped in order gives no report """
    with app.app_context():
        assert not StartCheck.previous_stop()
        data_folder.mkdir()
        (data_folder / 'running.json').write_text('{"time": "2026-12-04 10:00:00.000"}')
        [report] = StartCheck.previous_stop()
        assert report == { 'code': 'abnormal_stop', 'time': '2026-12-04 10:00:00.000',
            'last_time': '?', 'last_event': '?', 'last_guid': '?' }
        activity_log.log_event('login', { 'source': 'password' }, user='ann')
        activity_log.log_event('logout', user='ann', guid='the-last-guid')
        (data_folder / 'running.json').write_text('{"time": "2026-12-04 11:00:00.000"}')
        [report] = StartCheck.previous_stop()
        assert (report['time'], report['last_event'], report['last_guid']) == (
            '2026-12-04 11:00:00.000', 'logout', 'the-last-guid')
        assert report['last_time'] == list(activity_log.read_events(
            activity_log.log_folder()))[-1]['time']
        assert not StartCheck.previous_stop()

def free_port() -> int:
    """ Return a TCP port of this computer that no process listens to now """
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]

def gunicorn_process(data_folder, **options) -> subprocess.Popen:
    """ Start gunicorn with gunicorn_conf.py, as make server and make service do """
    return subprocess.Popen([sys.executable, '-m', 'gunicorn', '-w', '1', '--bind',
        f'127.0.0.1:{free_port()}', '--config', 'gunicorn_conf.py', 'main:app'],
        cwd=conftest.SOURCE_FOLDER, stderr=subprocess.PIPE, text=True,
        env={ **process_environment(data_folder), 'VYGOJ_VERSION': '0.9.1' }, **options)

def wait_for_marker(data_folder, process: subprocess.Popen, timeout: float):
    """ Wait until gunicorn wrote the marker of the running server, which it writes when it
    listens, or raise TimeoutError """
    deadline = time.monotonic() + timeout
    while not (data_folder / 'running.json').exists():
        if time.monotonic() > deadline or process.poll() is not None:
            raise TimeoutError('gunicorn did not start')
        time.sleep(0.1)

def test_gunicorn_logs_its_stop(data_folder, log_events):
    """ gunicorn reads gunicorn_conf.py, as make server and make service run it: it tells when it
    starts how long a stop waits for the runs in progress, writes the marker of the running server,
    and a stop in order (SIGTERM, as make stop and systemd send) logs the stop event and removes the
    marker, so the next start reports nothing """
    with app.app_context():
        assert gunicorn_conf.graceful_timeout == math.ceil(Limits.max_backend_wait()) + 10
    with gunicorn_process(data_folder) as process:
        try:
            wait_for_marker(data_folder, process, 30)
            with app.app_context():
                assert not StartCheck.previous_stop()
            process.send_signal(signal.SIGTERM)
            errors = process.communicate(timeout=30)[1]
        finally:
            process.kill()
    assert process.returncode == 0, errors
    assert (f'A stop waits up to {gunicorn_conf.graceful_timeout} seconds for the runs in progress'
        in errors)
    [stop] = log_events('stop')
    assert stop['data']['version'] == '0.9.1' and isinstance(stop['data']['uptime'], int)
    assert not (data_folder / 'running.json').exists()

def test_gunicorn_killed_is_reported(data_folder, log_events):
    """ A frontend that is killed (kill -9, out of memory) logs no stop, and its marker remains:
    the next start reports it, with the time when it started """
    with gunicorn_process(data_folder, start_new_session=True) as process:
        try:
            wait_for_marker(data_folder, process, 30)
            started = json.loads((data_folder / 'running.json').read_text())['time']
            # The master and its worker, as the out-of-memory killer or systemd would
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=30)
        finally:
            process.kill()
    with app.app_context():
        # The worker holds the lock of the marker until it ends, a moment after the master
        deadline = time.monotonic() + 10
        while not (reports := StartCheck.previous_stop()) and time.monotonic() < deadline:
            time.sleep(0.1)
    assert [(report['code'], report['time']) for report in reports] == [
        ('abnormal_stop', started)]
    assert not log_events('stop') and not (data_folder / 'running.json').exists()

def test_runs_arrived_at_the_end_of_a_month(runs, monkeypatch, data_folder):
    """ A run is in the files of the month when it arrived, though its result comes later """
    arrived = datetime.datetime(2026, 11, 30, 23, 59, 59, 900000, tzinfo=datetime.timezone.utc)
    monkeypatch.setattr('vyg.TsvLog.now', staticmethod(lambda: arrived))
    assert runs.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': { 'solution.c': '// The run of the administrator' } }).status_code == 200
    lines = (data_folder / 'log' / 'log-202611-events.tsv').read_text()
    assert '\trun_new\t' in lines and (data_folder / 'log' / 'log-202611-code.txt').exists()
