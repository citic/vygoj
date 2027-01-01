""" Administration: the users page (search, sort, and pages in the server), the form of a user,
suspending, activating, and deleting users with their data, the import of users from CSV and TSV
files, and the forms of the single sign-on providers. See "Users" and "Single sign-on" in
design/readme.adoc """
import datetime
import io
import os
import re

import pytest

import conftest
import support
from admin import MAX_IMPORT_ROWS
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import RepoCourse
from db import db
from reports import StartCheck
from repos.professor_repo import ProfessorRepo
from runs import Run
from sso_provider import SsoProvider, UserIdentity
from users import Progress, User

app = conftest.app

def users_page(client, **params) -> list:
    """ Return the usernames of the rows of the users page with the given parameters """
    response = client.get('/admin/users', query_string=params)
    assert response.status_code == 200
    return support.cells(response, 'username')

def get_user(username: str) -> User | None:
    """ Return the user of the database, detached from its session, or None """
    with app.app_context():
        user = db.session.scalar(db.select(User).filter_by(username=username))
        db.session.expunge_all()
        return user

@pytest.fixture(name='users')
def fixture_users(client, admin, make_user):
    """ Some users of every role, and the administrator logged in """
    make_user('ana.mora', fullname='José Ana Mora', email='ana@example.com')
    make_user('bob', roles=('professor',), fullname='Bob Li', email='bob@example.com')
    make_user('carl', roles=('student', 'assistant'), status='suspended')
    make_user('dora_x', roles=('staff',), fullname='Dora 100%')
    client.login(admin)
    return client

# Users page ---------------------------------------------------------------------------------------

def test_users_page_lists_the_newest_first(users):
    """ Users are the newest first by default """
    assert users_page(users) == ['dora_x', 'carl', 'bob', 'ana.mora', 'root']

@pytest.mark.parametrize('query, usernames', [
    ('ana', ['ana.mora']), ('JOSE', ['ana.mora']), ('jose mora', ['ana.mora']),
    ('role:professor', ['bob']), ('rol:prof', ['bob']), ('roles:admin', ['root']),
    ('role:staff', ['dora_x']), ('roles:administrative', ['dora_x']),
    ('status:suspended', ['carl']), ('status:susp', ['carl']), ('#:3', ['bob']),
    ('#:x', []), ('#:99999999999', []), ('email:example.com', ['bob', 'ana.mora']),
    ('100%', ['dora_x']), ('_x', ['dora_x']), ('%', ['dora_x']), ("' OR 1=1 --", []),
    ('unknown:ana', []), ('username:', ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
    ('a ' * 50, ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
])
def test_users_page_search(users, query, usernames):
    """ Words search every column, ignoring case and accents, and column:value filters search
    one column, by its key or the start of its header. Wildcards of SQL are literal """
    assert users_page(users, q=query) == usernames

def test_users_page_search_in_spanish(users, admin):
    """ Columns and roles may be written as the interface shows them """
    with app.app_context():
        db.session.execute(db.update(User).filter_by(username='root').values(language='es'))
        db.session.commit()
    users.login(admin)
    with users.session_transaction(base_url=support.BASE_URL) as session:
        session['user'] = { **session['user'], 'language': 'es' }
    assert users_page(users, q='rol:docente') == ['bob']
    assert users_page(users, q='estado:suspendido') == ['carl']

@pytest.mark.parametrize('params, usernames', [
    ({ 'sort': 'username' }, ['ana.mora', 'bob', 'carl', 'dora_x', 'root']),
    ({ 'sort': '-username' }, ['root', 'dora_x', 'carl', 'bob', 'ana.mora']),
    ({ 'sort': 'roles' }, ['ana.mora', 'carl', 'bob', 'dora_x', 'root']),
    ({ 'sort': 'password_hash' }, ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
    ({ 'sort': 'sso' }, ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
    ({ 'pin': 'status', 'sort': 'username' }, ['ana.mora', 'bob', 'dora_x', 'root', 'carl']),
    ({ 'pin': '-status,username' }, ['carl', 'ana.mora', 'bob', 'dora_x', 'root']),
    ({ 'size': '2' }, ['dora_x', 'carl']),
    ({ 'size': '2', 'page': '3' }, ['root']),
    ({ 'size': '2', 'page': '99' }, ['root']),
    ({ 'size': '2', 'page': '-1' }, ['dora_x', 'carl']),
    ({ 'size': '0' }, ['dora_x']),
    ({ 'size': '100000' }, ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
    ({ 'size': 'x', 'page': 'y' }, ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
    ({ 'size': '9' * 30 }, ['dora_x', 'carl', 'bob', 'ana.mora', 'root']),
])
def test_users_page_sort_and_pages(users, params, usernames):
    """ Columns sort the users, pinned columns sort them first, and pages and sizes out of range
    are kept in range. Unknown or unsorted columns are ignored """
    assert users_page(users, **params) == usernames

@pytest.fixture(name='measured')
def fixture_measured(users):
    """ The users with some repos measured: ana.mora beyond the limit of a student repo, bob
    below the one of a professor repo with his student repo and two professor repos, one of them
    not measured, and carl with an empty student repo """
    with app.app_context():
        sizes = { 'ana.mora': 150 * 2**20, 'bob': 2**20, 'carl': 0 }
        for username, size in sizes.items():
            db.session.execute(db.update(User).filter_by(username=username)
                .values(student_repo_size=size))
        bob = db.session.scalar(db.select(User).filter_by(username='bob'))
        db.session.add_all([ProfessorRepo(user_id=bob.id, url='git@github.com:bob/a.git',
            folder='a', repo_size=600 * 2**20), ProfessorRepo(user_id=bob.id,
            url='git@github.com:bob/b.git', folder='b')])
        db.session.commit()
    return users

def disk_cells(response) -> dict:
    """ Return the bytes, color step, tooltip, and width of the bar (percent) of the disk of each
    user of the page, as {username: (bytes, level, title, bar)}, or None for users never
    measured. The page is minified, so values may have no quotes """
    rows = re.findall(r'<td class="?username"?>([^<]*)</td>.*?<td class="?disk"?([^>]*)>(.*?)</td>',
        response.text, re.DOTALL)
    cells = {}
    for username, attributes, content in rows:
        size = re.search(r'<data value="?(\d+)', content)
        cells[username] = size and (int(size[1]),
            int(re.search(r'data-level="?(\d+)', attributes)[1]),
            re.search(r'title="([^"]*)"', attributes)[1],
            int(re.search(r'<rect width="?(\d+)', content)[1]))
    return cells

def test_users_page_shows_the_disk(measured):
    """ Each user shows the bytes of their student repo and professor repos, with a color step,
    and a bar as long as their percent of the limit of their role, up to 100, with the percent in
    the tooltip. Users never measured show a dash """
    response = measured.get('/admin/users')
    assert support.cells(response, 'disk') == ['—', '0 Bytes', '601.0 MiB', '150.0 MiB', '—']
    assert disk_cells(response) == {
        'dora_x': None, 'carl': (0, 0, '0% of 100.0 MiB', 0),
        'bob': (601 * 2**20, 5, '59% of 1.0 GiB', 59),
        'ana.mora': (150 * 2**20, 10, '150% of 100.0 MiB', 100), 'root': None }

@pytest.mark.parametrize('params, usernames', [
    ({ 'sort': '-disk' }, ['bob', 'ana.mora', 'dora_x', 'carl', 'root']),
    ({ 'sort': 'disk' }, ['dora_x', 'carl', 'root', 'ana.mora', 'bob']),
    ({ 'q': 'disk:601' }, []),
])
def test_users_page_sorts_by_disk(measured, params, usernames):
    """ The disk sorts the users, the ones never measured as empty, but it is not searched """
    assert users_page(measured, **params) == usernames

FULL_REPOS = 'Student repositories at 90% or more of their 100.0 MiB: {}, {} of them full.'

def test_disk_warnings(measured, backend, monkeypatch):
    """ The users page warns the administrators about the student repos near full or full, with a
    link to the users sorted by their disk, and about a low disk of the data folder, and tells its
    free space. The header counts them in the reports """
    page = measured.get('/admin/users').text
    assert FULL_REPOS.format(1, 1) in page and '/admin/users?sort=-disk' in page
    assert 'The disk of the data folder has' in page
    check_backends(backend)
    assert header_reports(measured) == ('error', 1)
    with app.app_context():
        db.session.execute(db.update(User).filter_by(username='carl')
            .values(student_repo_size=95 * 2**20))
        db.session.commit()
    assert FULL_REPOS.format(2, 1) in measured.get('/admin/users').text
    monkeypatch.setitem(app.config, 'DATA_FOLDER_MIN_FREE', 2 ** 62)
    assert 'less than DATA_FOLDER_MIN_FREE' in measured.get('/admin/users').text
    assert header_reports(measured) == ('error', 2)

def test_no_disk_warnings(users):
    """ Without student repos near full, nor a low disk, the users page only tells the free
    space """
    page = users.get('/admin/users').text
    assert 'disk_warnings' in page and 'Student repositories at' not in page

def test_users_page_search_while_typing_is_not_a_visit(users, log_events):
    """ Searches of the scripts of the page are not logged as visits """
    users.get('/admin/users', query_string={ 'q': 'a' }, headers={ 'Sec-Fetch-Dest': 'empty' })
    users.get('/admin/users')
    assert len(log_events('visit')) == 1

# Reports ------------------------------------------------------------------------------------------

def check_backends(backend: support.FakeBackend, **limits):
    """ Check the fake backends with the given changes of their limits, as make does before the
    servers start """
    backend.limits = limits
    with app.app_context():
        StartCheck.save(StartCheck.run())

def header_reports(client) -> tuple:
    """ Return the severity of the reports in the site settings of the header, and the number of
    their badge, 0 without one. Minified pages omit the quotes of some attributes """
    tile = re.search(r'<a href="?/admin/reports"? data-severity="?(\w+).*?</a>',
        client.get('/').text)
    badge = re.search(r'<span class="?badge"?[^>]*>(\d+)</span>', tile[0])
    return tile[1], int(badge[1]) if badge else 0

def test_reports_page(users, backend, monkeypatch):
    """ The Reports page shows the check of the frontend and its backends of the last start. Its
    link in the header takes the color of the worst report, and a badge with how many there are, as
    the button of its menu: a warning before the first check, none when the backends have the
    limits of config.py, and an error when one accepts less """
    assert header_reports(users) == ('warning', 1)
    assert ('The frontend and its backends were not checked'
        in users.get('/admin/reports').text)
    check_backends(backend)
    assert header_reports(users) == ('ok', 0)
    page = users.get('/admin/reports').text
    assert 'No abnormal stop was found before this start.' in page
    assert 'The backend has the same limits as config.py.' in page
    assert 'backend.invalid:9090' in page and 'disk_warnings' in page
    check_backends(backend, MAX_SOLUTION_TESTS=64)
    assert header_reports(users) == ('warning', 1)
    check_backends(backend, MAX_PROBLEM_SIZE=1024, MAX_RUN_DURATION=None)
    assert header_reports(users) == ('error', 2)
    assert 'aria-label="Site settings, 2 reports"' in users.get('/').text
    page = users.get('/admin/reports').text
    assert ('MAX_PROBLEM_SIZE of config.py is 16777216, but the backend accepts 1024 '
        '(MAX_PROBLEM_SIZE of its config.py)') in page
    assert 'The backend reported an invalid MAX_RUN_DURATION.' in page
    # A stopped backend, without the wait for the ones that start
    monkeypatch.setattr('reports.OFFLINE_WAIT', 0)
    backend.down.add(app.config['BACKENDS'][0])
    check_backends(backend)
    assert 'The backend did not answer its status.' in users.get('/admin/reports').text

def test_check_waits_for_the_backends_that_start(backend, monkeypatch):
    """ The check asks again the backends that did not answer, since they may start at the same
    time as the frontend: one that answers a second later is online, without reports """
    uri = app.config['BACKENDS'][0]
    backend.down.add(uri)
    monkeypatch.setattr('reports.time.sleep', lambda seconds: backend.down.discard(uri))
    check_backends(backend)
    with app.app_context():
        assert [(checked['online'], checked['reports']) for checked in
            StartCheck.load()['backends']] == [(True, [])]

def test_abnormal_stop_is_reported(users, backend, data_folder, log_events):
    """ A frontend that did not stop in order left the marker of its start: the next start reports
    it as a warning in the Frontend section, with the last event of the activity log, where the
    administrators look for the cause, and logs it in its start event. The report remains until
    the next start """
    check_backends(backend)
    users.get('/admin/reports')
    last = log_events()[-1]
    (data_folder / 'running.json').write_text('{"time": "2026-12-04 08:00:00.000"}')
    check_backends(backend)
    assert not (data_folder / 'running.json').exists()
    assert header_reports(users) == ('warning', 1)
    page = users.get('/admin/reports').text
    section = re.search(r'<details id="?frontend_reports.*?</details>', page, re.DOTALL)[0]
    assert 'did not stop in order after its start on 2026-12-04 08:00:00.000 UTC' in section
    assert f'{last["event"]} on {last["time"]} UTC, with guid {last["guid"]}' in section
    with app.app_context():
        StartCheck.log_start(StartCheck.load())
    assert log_events('start')[-1]['data']['abnormal_stop'] is True
    assert header_reports(users) == ('warning', 1)
    check_backends(backend)
    assert header_reports(users) == ('ok', 0)

def test_local_origins_without_debug_are_reported(users, backend, monkeypatch):
    """ REPO_LOCAL_ORIGINS, only for development, is an error of the start when the frontend runs
    without FLASK_DEBUG, e.g. in production, where local origins are off. In development, with
    FLASK_DEBUG (make), it is not reported """
    monkeypatch.setitem(app.config, 'REPO_LOCAL_ORIGINS', ['/home/user/dev'])
    monkeypatch.delenv('FLASK_DEBUG', raising=False)
    check_backends(backend)
    assert header_reports(users) == ('error', 1)
    section = re.search(r'<details id="?frontend_reports.*?</details>',
        users.get('/admin/reports').text, re.DOTALL)[0]
    assert 'REPO_LOCAL_ORIGINS of config.py has folders, but the frontend runs without' in section
    monkeypatch.setenv('FLASK_DEBUG', '1')
    check_backends(backend)
    assert header_reports(users) == ('ok', 0)

def test_start_is_logged_with_the_limits(backend, log_events):
    """ The check logs the start of the frontend with the limits of config.py and the ones that
    each backend reported, so the log keeps how the administrators changed them """
    check_backends(backend, MAX_SOLUTION_TESTS=64, MAX_RUN_DURATION='10')
    with app.app_context():
        StartCheck.log_start(StartCheck.load())
    start = log_events('start')[0]['data']
    assert set(start) == { 'version', 'commit', 'abnormal_stop', 'limits', 'backends' }
    assert start['abnormal_stop'] is False
    assert start['limits']['MAX_SOLUTION_TESTS'] == app.config['MAX_SOLUTION_TESTS']
    assert start['limits']['ABS_MAX_RUN_DURATION'] == app.config['ABS_MAX_RUN_DURATION']
    [checked] = start['backends']
    assert (checked['uri'], checked['online']) == (app.config['BACKENDS'][0], True)
    assert checked['limits']['MAX_SOLUTION_TESTS'] == 64
    assert 'MAX_RUN_DURATION' not in checked['limits']

def test_reports_of_the_disk(measured, backend):
    """ The disk counts in the Reports tile: a full student repo is an error, though the backends
    have the limits of config.py, and a repo near full a warning """
    check_backends(backend)
    assert header_reports(measured) == ('error', 1)
    assert 'Student repositories at 90% or more' in measured.get('/admin/reports').text
    with app.app_context():
        db.session.execute(db.update(User).filter_by(username='ana.mora')
            .values(student_repo_size=95 * 2**20))
        db.session.commit()
    assert header_reports(measured) == ('warning', 1)

def test_reports_are_for_administrators(client, make_user):
    """ Other users get neither the Reports page nor its link in the menus of the header """
    for role in ('student', 'professor', 'staff'):
        client.login(make_user(f'user_{role}', roles=(role,)))
        assert client.get('/admin/reports').status_code == 403
        assert '/admin/reports' not in client.get('/').text

# Form of a user -----------------------------------------------------------------------------------

def edit(client, user_id: int, **fields):
    """ Send the form of the user with the given fields """
    data = { 'fullname': 'Name', 'email': '', 'status': 'active', 'save': 'Save', **fields }
    return client.post(f'/admin/users/{user_id}', data=data)

def test_edit_user(users, log_events):
    """ The administrator changes the full name, email (stored in lowercase), and roles of a user,
    and the changes are logged """
    bob = get_user('bob')
    assert users.get(f'/admin/users/{bob.id}').status_code == 200
    response = edit(users, bob.id, fullname='  Robert Li ', email='Robert@Example.COM',
        roles=['professor', 'admin', 'nothing'])
    assert response.status_code == 200
    response = edit(users, bob.id, fullname='  Robert Li ', email='Robert@Example.COM',
        roles=['professor', 'admin'])
    assert response.status_code == 302
    bob = get_user('bob')
    assert (bob.fullname, bob.email, bob.roles) == ('Robert Li', 'robert@example.com',
        ['professor', 'admin'])
    assert log_events('user_update')[0]['data'] == { 'username': 'bob', 'changes': {
        'fullname': ['Bob Li', 'Robert Li'], 'email': ['bob@example.com', 'robert@example.com'],
        'roles': [['professor'], ['professor', 'admin']] } }

@pytest.mark.parametrize('fields', [{ 'email': 'ANA@example.com' }, { 'email': 'not an email' },
    { 'fullname': '' }, { 'fullname': 'x' * 129 }, { 'email': 'a@b.c' + 'x' * 128 },
    { 'status': 'banned' }])
def test_invalid_user_forms(users, fields):
    """ Emails of other users (in any case), invalid emails, empty names, long values, and unknown
    statuses change nothing """
    bob = get_user('bob')
    assert edit(users, bob.id, roles=['professor'], **fields).status_code == 200
    assert get_user('bob').email == 'bob@example.com' and get_user('bob').fullname == 'Bob Li'

def test_users_without_roles_are_students(users):
    """ A user without roles is a student """
    bob = get_user('bob')
    edit(users, bob.id, fullname='Bob Li')
    assert get_user('bob').roles == ['student']

def test_staff_head_units(users, make_user):
    """ The form of a user shows the units that they head, and neither gives nor takes the staff
    role, which comes from them, whatever a request sends """
    bob = get_user('bob')
    edit(users, bob.id, fullname='Bob Li', roles=['professor', 'staff'])
    assert get_user('bob').roles == ['professor']
    head = make_user('eva', roles=('professor',))
    institution_id = support.add_unit(app, 'Universidad Nacional', acronym='UNA')
    unit_id = support.add_unit(app, 'Informática', institution_id, head=head)
    page = users.get(f'/admin/users/{head.id}').text
    assert f'/unit/{unit_id}' in page and 'Universidad Nacional › Informática' in page
    edit(users, head.id, fullname='Eva', roles=['student'])
    assert get_user('eva').roles == ['student', 'staff']

@pytest.mark.parametrize('status, event', [('suspended', 'user_suspend'),
    ('deleted', 'user_delete')])
def test_status_in_the_form(users, log_events, status, event):
    """ Choosing a status in the form has the effect of the buttons of the table """
    bob = get_user('bob')
    assert edit(users, bob.id, fullname='Bob Li', status=status).status_code == 302
    assert log_events(event)[0]['data'] == { 'username': 'bob' }
    assert get_user('bob') is None if status == 'deleted' else get_user('bob').status == status

def test_administrators_keep_their_role_and_status(users, admin):
    """ The logged administrator cannot remove their own administrator role, nor change their
    status, nor suspend or delete themselves """
    assert edit(users, admin.id, fullname='Root', roles=['student']).status_code == 302
    assert get_user('root').roles == ['student', 'admin']
    for status in ('suspended', 'deleted'):
        assert edit(users, admin.id, fullname='Root', status=status).status_code == 200
    for action in ('suspend', 'activate', 'delete'):
        assert users.post(f'/admin/users/{admin.id}/{action}').status_code == 403
    assert get_user('root').status == 'active'

def test_suspend_and_activate(users, log_events):
    """ Suspended users cannot log in until activated, and the action keeps the search """
    bob = get_user('bob')
    response = users.post(f'/admin/users/{bob.id}/suspend?q=bo&sort=username&evil=1')
    assert response.status_code == 302
    assert response.headers['Location'] == '/admin/users?q=bo&sort=username'
    assert get_user('bob').status == 'suspended'
    users.post(f'/admin/users/{bob.id}/activate')
    assert get_user('bob').status == 'active'
    assert [event['event'] for event in log_events('user_suspend', 'user_activate')] == [
        'user_suspend', 'user_activate']

def test_other_administrators_can_be_suspended(users, make_user):
    """ Administrators may suspend and delete other administrators """
    other = make_user('other_admin', roles=('admin',))
    assert users.post(f'/admin/users/{other.id}/suspend').status_code == 302
    assert users.post(f'/admin/users/{other.id}/delete').status_code == 302

def test_delete_user_deletes_their_data(client, admin, student, course_repo, data_folder):
    """ Deleting a user deletes their data in cascade and their folder, but not their log. The
    professor takes their repos, courses, sections, and the enrollments in them """
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    with app.app_context():
        db.session.add_all([Progress(user_id=student.id, course='CI0112',
            section_code='2026b00001', evaluation='sum', grade=100), Run(user_id=student.id,
            course='CI0112', section_code='2026b00001', problem='sum', code_hash='x',
            started=datetime.datetime.now(datetime.timezone.utc)),
            UserIdentity(user_id=student.id, provider='ucr', issuer='https://sso', subject='1')])
        db.session.commit()
    client.login(student)
    client.get('/')
    client.login(admin)
    assert client.post(f'/admin/users/{student.id}/delete').status_code == 302
    assert get_user('ann') is None and not os.path.exists(data_folder / 'user' / 'ann')
    for model in (Progress, Run, UserIdentity, Enrollment):
        assert support.count(app, model) == 0, model
    assert support.count(app, CourseSection) == 1
    assert client.post(f'/admin/users/{course_repo.professor.id}/delete').status_code == 302
    for model in (ProfessorRepo, RepoCourse):
        assert support.count(app, model) == 0, model
    # The unit keeps the section for another professor
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection)).one()
        assert (section.course, section.commit, section.professor_ids) == (None, None, [])
    assert not os.path.exists(course_repo.path)
    log_events = conftest.read_events
    assert len(log_events('user_delete')) == 2 and log_events('visit')[0]['user'] == 'ann'

def test_deleted_numbers_are_not_given_again(users, make_user):
    """ The number of a deleted user is never given to another user """
    dora = get_user('dora_x')
    users.post(f'/admin/users/{dora.id}/delete')
    assert make_user('eve').id == dora.id + 1

# Import of users ----------------------------------------------------------------------------------

def import_file(client, text, name: str = 'users.csv'):
    """ Send the file of users (a text, or bytes) and return the response """
    data = text if isinstance(text, bytes) else text.encode('utf-8')
    return client.post('/admin/users/import', data={ 'users': (io.BytesIO(data), name) },
        content_type='multipart/form-data')

def report(response) -> list:
    """ Return the report of an import as (username, result) """
    assert response.status_code == 200
    return list(zip(support.cells(response, 'name'), support.cells(response, 'result')))

def test_import_users(users, log_events):
    """ Valid rows add users, others are rejected with their reason, and existing usernames are
    skipped, so a file can be imported again """
    response = import_file(users, '﻿username,email,fullname,password,role,status,language,font\n'
        'eva,Eva@Example.com,Eva Paz,a password,professor,active,es,inter\n'
        'fer,fer@example.com,,,,,,\n'
        'bob,other@example.com,,,,,,\n'
        'gil,not-an-email,,,,,,\n'
        'hal,ana@example.com,,,,,,\n'
        'ivy,fer@example.com,,,,,,\n'
        'jon,jon@example.com,,,admin,,,\n'
        'kim,kim@example.com,,,,banned,,\n'
        ',empty@example.com,,,,,,\n')
    assert report(response) == [('eva', 'Imported'), ('fer', 'Imported'),
        ('bob', 'Already exists'), ('gil', 'Rejected: it needs a username and a valid email'),
        ('hal', 'Rejected: the email belongs to the user ana.mora'),
        ('ivy', 'Rejected: the username or the email is repeated in the file'),
        ('jon', 'Rejected: invalid role'), ('kim', 'Rejected: invalid status'),
        ('', 'Rejected: it needs a username and a valid email')]
    eva = get_user('eva')
    assert (eva.email, eva.fullname, eva.roles, eva.language, eva.font) == ('eva@example.com',
        'Eva Paz', ['professor'], 'es', 'inter')
    assert eva.password_hash and 'a password' not in eva.password_hash
    fer = get_user('fer')
    assert (fer.fullname, fer.roles, fer.password_hash) == ('fer', ['student'], None)
    assert [event['user'] for event in log_events('user_create')] == ['eva', 'fer']
    assert report(import_file(users, 'username,email\neva,eva@example.com\n')) == [
        ('eva', 'Already exists')]

@pytest.mark.parametrize('separator', ['\t', ';'])
def test_import_tsv_and_semicolons(users, separator):
    """ Columns may be separated by tabs or semicolons too """
    text = separator.join(['email', 'username']) + '\n' + separator.join(['l@x.org', 'lu']) + '\n'
    assert report(import_file(users, text, 'users.tsv')) == [('lu', 'Imported')]

@pytest.mark.parametrize('content', [b'', b'username\nann\n', b'name,email\na,a@b.c\n',
    b'username,email,roles\na,a@b.c,admin\n', 'username,email\nñ,ñ@b.c\n'.encode('latin-1'),
    b'\x00\x01\x02', b'username,email\n' + b'a,a@b.c\n' * 2**17])
def test_invalid_import_files(users, content):
    """ Empty files, files without the required columns or with unknown ones, files that are not
    UTF-8, and files larger than 1 MiB add nobody """
    response = import_file(users, content)
    assert response.status_code == 200
    assert 'The file must be a CSV or TSV file' in response.text
    assert support.count(app, User) == 5

def test_import_too_many_users(users):
    """ A file with more than 200 users adds none of them """
    rows = ''.join(f'u{number},u{number}@example.com\n' for number in range(MAX_IMPORT_ROWS + 1))
    response = import_file(users, 'username,email\n' + rows)
    assert 'The file must be a CSV or TSV file' in response.text
    assert support.count(app, User) == 5

def test_imported_users_log_in(client, admin):
    """ Imported users log in with their password """
    client.login(admin)
    import_file(client, 'username,email,password\nmia,mia@example.com,her password\n')
    client.logout()
    client.post('/user', data={ 'email': 'mia', 'password': 'her password', 'login': 'Login' })
    with client.session_transaction(base_url=support.BASE_URL) as session:
        assert session['user']['email'] == 'mia'

# Single sign-on providers -------------------------------------------------------------------------

PROVIDER = { 'alias': 'ucr', 'name': 'Universidad de Costa Rica', 'status': 'active',
    'discovery_url': 'https://sso.example.com/realms/ucr', 'client_id': 'vygoj',
    'scopes': 'openid  profile email', 'email_claim': 'email', 'professor_claim': 'groups',
    'professor_values': ' teachers, ,staff ', 'institution_id': '1', 'save': 'Save' }

@pytest.fixture(name='institution_id')
def fixture_institution_id(database) -> int:
    """ The institution of PROVIDER, with an email domain """
    assert database
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    support.set_domains(app, institution_id, 'ucr.ac.cr')
    return institution_id

@pytest.mark.usefixtures('institution_id')
def test_add_provider(users, log_events):
    """ A new provider is stored with its discovery URL, and its page shows its callback URL """
    response = users.post('/admin/sso/new', data=PROVIDER)
    assert response.status_code == 302 and response.headers['Location'] == '/admin/sso/ucr'
    with app.app_context():
        provider = SsoProvider.find('ucr')
        assert provider.discovery_url == ('https://sso.example.com/realms/ucr/.well-known/'
            'openid-configuration')
        assert (provider.scopes, provider.professor_values) == ('openid profile email',
            'teachers, staff')
    page = users.get('/admin/sso/ucr')
    assert 'https://localhost/login/sso/ucr/callback' in page.text
    assert '<code>ucr.ac.cr</code>' in page.text
    assert log_events('sso_provider')[0]['data'] == { 'action': 'add', 'provider': 'ucr',
        'status': 'active', 'institution_id': 1 }
    assert users.post('/admin/sso/new', data=PROVIDER).status_code == 200
    assert support.count(app, SsoProvider) == 1

@pytest.mark.parametrize('fields', [{ 'alias': 'UCR' }, { 'alias': '-ucr' },
    { 'alias': 'a' * 33 }, { 'discovery_url': 'http://sso.example.com' },
    { 'discovery_url': 'ftp://sso.example.com' }, { 'discovery_url': 'https://' },
    { 'scopes': 'profile email' }, { 'scopes': 'openid <script>' },
    { 'email_claim': 'a b' }, { 'professor_claim': '1abc' }, { 'name': '' },
    { 'status': 'enabled' }, { 'client_id': '' }, { 'institution_id': '0' },
    { 'institution_id': '' }, { 'institution_id': '2' }, { 'institution_id': '99' }])
@pytest.mark.usefixtures('institution_id')
def test_invalid_providers(users, fields):
    """ Aliases, URLs that are not HTTPS, scopes without openid, claims, and statuses are
    checked. Its institution exists, and it is not a unit inside another one """
    support.add_unit(app, 'Facultad de Ingeniería', 1)
    assert users.post('/admin/sso/new', data={ **PROVIDER, **fields }).status_code == 200
    assert support.count(app, SsoProvider) == 0

def test_provider_needs_an_institution(users):
    """ Without institutions the page asks for one instead of showing the form """
    page = users.get('/admin/sso/new').text
    assert '/admin/institutions/new' in page and 'name="alias"' not in page
    assert users.post('/admin/sso/new', data=PROVIDER).status_code == 200
    assert support.count(app, SsoProvider) == 0

def test_provider_needs_domains(users, institution_id):
    """ A provider works only if its institution has email domains. The form tells where to write
    them """
    support.set_domains(app, institution_id)
    page = users.post('/admin/sso/new', data=PROVIDER)
    assert page.status_code == 200 and 'Write the email domains of Universidad' in page.text
    response = users.post('/admin/sso/new', data={ **PROVIDER, 'status': 'disabled' })
    assert response.status_code == 302
    assert f'/unit/{institution_id}#settings' in users.get('/admin/sso/ucr').text

@pytest.mark.usefixtures('institution_id')
def test_local_providers_may_use_http(users):
    """ A provider in this computer (e.g. a Keycloak for tests) may use plain HTTP """
    response = users.post('/admin/sso/new', data={ **PROVIDER,
        'discovery_url': 'http://localhost:8180/realms/test' })
    assert response.status_code == 302

@pytest.mark.usefixtures('institution_id')
def test_edit_and_delete_provider(users, log_events):
    """ The alias of a provider never changes, and deleting it keeps the identities of its
    users """
    users.post('/admin/sso/new', data=PROVIDER)
    with app.app_context():
        db.session.add(UserIdentity(user_id=1, provider='ucr', issuer='https://sso', subject='1'))
        db.session.commit()
    response = users.post('/admin/sso/ucr', data={ **PROVIDER, 'alias': 'other', 'name': 'UCR' })
    assert response.status_code == 302
    with app.app_context():
        assert SsoProvider.find('ucr').name == 'UCR' and SsoProvider.find('other') is None
    assert users.post('/admin/sso/ucr/delete').status_code == 302
    assert users.post('/admin/sso/ucr/delete').status_code == 404
    assert support.count(app, SsoProvider) == 0 and support.count(app, UserIdentity) == 1
    assert [event['data']['action'] for event in log_events('sso_provider')] == ['add',
        'update', 'delete']
