""" Courses of professor repos and their sections: the courses found in the repos, the lists of the
home page, who enters a course and in which version, the form of the sections, their update to the
last pull, and the enrollment of students. See "Professor repositories and courses" and
"Sections" in design/readme.adoc """
import datetime
import json
import os

import pytest

import conftest
import support
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import RepoCourse
from db import db
from repos.git_repo import folder_size
from repos.professor_repo import ProfessorRepo
from users import LoginAttempt

app = conftest.app
TODAY = datetime.date.today()

def sections() -> list:
    """ Return the sections of the database, by id, detached from its session """
    with app.app_context():
        rows = db.session.scalars(db.select(CourseSection).order_by(CourseSection.id)).all()
        db.session.expunge_all()
        return rows

def repo_course(name: str = support.SAMPLE_COURSE) -> RepoCourse | None:
    """ Return the course of the database, detached from its session """
    with app.app_context():
        course = db.session.scalar(db.select(RepoCourse).filter_by(name=name))
        db.session.expunge_all()
        return course

def change_title(builder, title: str) -> str:
    """ Commit a new title of the problem sum in the sample course, and return the commit """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'][0]['title'] = title
    return builder.commit({ 'vygoj.json': json.dumps(catalog) })

# Courses of the repos -----------------------------------------------------------------------------

def test_repo_courses(course_repo):
    """ The courses of the configuration file of a repo are prepared, with the commit of the
    pull """
    course = repo_course()
    assert course.commit == course_repo.head() and not course.hidden

def test_course_names_are_unique_in_the_judge(course_repo, make_user, make_repo):
    """ A course whose name another repo has already is skipped """
    other = make_repo(make_user('other', roles=('professor',)))
    assert other.sync() == ['CI0112']
    assert repo_course().repo_id == course_repo.repo_id

def test_courses_removed_from_their_repo(course_repo, client, professor):
    """ A course that the configuration file does not have anymore is deleted, or hidden while it
    has sections, until a pull finds it again """
    support.add_section(app)
    course_repo.commit({ 'vygoj.json': '{}' })
    assert repo_course().hidden
    client.login(professor)
    lists = support.course_lists(client.get('/'))
    assert 'CI0112' not in lists['prepared_courses'] and 'CI0112' in lists['taught_courses']
    assert client.get('/course/CI0112/section/new').status_code == 404
    course_repo.commit({ 'vygoj.json': support.SAMPLE_FILES['vygoj.json'] })
    assert not repo_course().hidden
    with app.app_context():
        db.session.execute(db.delete(CourseSection))
        db.session.commit()
    course_repo.commit({ 'vygoj.json': '{}' })
    assert repo_course() is None

def test_invalid_catalog_keeps_the_others(make_repo, professor):
    """ Invalid courses of a configuration file are skipped without the others """
    catalog = { 'good': { 'type': 'course', 'name': 'CI0113', 'contents': [] },
        'bad': { 'type': 'course', 'name': '../../etc', 'contents': [] } }
    make_repo(professor, { 'vygoj.json': json.dumps(catalog) })
    assert repo_course('CI0113') and support.count(app, RepoCourse) == 1

# Home page ----------------------------------------------------------------------------------------

def test_home_page_of_each_user(client, professor, student, course_repo):
    """ The professor sees their prepared course, and students the open sections """
    assert course_repo
    client.login(professor)
    lists = support.course_lists(client.get('/'))
    assert 'CI0112' in lists['prepared_courses'] and '/course/CI0112/section/new' in lists[
        'prepared_courses']
    client.login(student)
    lists = support.course_lists(client.get('/'))
    assert not lists['prepared_courses'] and not lists['taught_courses']
    assert 'CI0112' not in lists['available_courses']
    section_id = support.add_section(app)
    lists = support.course_lists(client.get('/'))
    assert f'/section/{section_id}/enroll' in lists['available_courses']
    support.enroll(app, student, section_id)
    lists = support.course_lists(client.get('/'))
    assert 'CI0112' in lists['enrolled_courses'] and 'CI0112' not in lists['available_courses']
    client.login(professor)
    lists = support.course_lists(client.get('/'))
    assert f'/section/{section_id}' in lists['taught_courses']

@pytest.mark.parametrize('fields, listed', [({}, True), ({ 'self_enroll': False }, False),
    ({ 'end_date': TODAY - datetime.timedelta(days=1) }, False), ({ 'end_date': TODAY }, True),
    ({ 'archive_date': TODAY }, False),
    ({ 'start_date': TODAY + datetime.timedelta(days=7) }, True)])
def test_available_sections(client, student, course_repo, fields, listed):
    """ Sections are available while they have self-enrollment and their end and archive dates
    have not passed, also before their start date """
    assert course_repo
    section_id = support.add_section(app, **fields)
    client.login(student)
    page = support.course_lists(client.get('/'))['available_courses']
    assert (f'/section/{section_id}/enroll' in page) == listed

def test_visitors_home_page(client, course_repo):
    """ Visitors see no lists of courses """
    assert course_repo
    support.add_section(app)
    response = client.get('/')
    assert response.status_code == 200 and 'CI0112' not in response.text

# Who enters a course ------------------------------------------------------------------------------

@pytest.mark.parametrize('user', [('owner', False, True), ('admin', False, True),
    ('student', True, True), ('student', False, False), ('professor', False, False),
    ('visitor', False, False)], ids=lambda user: f'{user[0]}-{"enrolled" if user[1] else "not"}')
def test_who_enters_a_course(client, make_user, course_repo, user):
    """ Only the professor of a course, its students, and administrators enter it and its
    problems; other users get 404, as for a course that does not exist, and visitors go to the
    login first. Users who see the card of an open section get the images of the course. user is
    (role, enrolled, visible) """
    role, enrolled, visible = user
    section_id = support.add_section(app)
    if role == 'owner':
        client.login(course_repo.professor)
    elif role != 'visitor':
        someone = make_user('someone', roles=(role,))
        if enrolled:
            support.enroll(app, someone, section_id)
        client.login(someone)
    for url in ('/course/CI0112', '/problem/CI0112/sum'):
        response = client.get(url)
        if role == 'visitor':
            assert response.headers['Location'] == f'/user?next={url}', url
        else:
            assert response.status_code == (200 if visible else 404), url
    assert client.get('/course/CI0112/files/img/course.svg').status_code == (
        404 if role == 'visitor' else 200)
    assert client.get('/course/CI9999').status_code == (302 if role == 'visitor' else 404)

def test_students_see_the_version_of_their_section(client, professor, student, course_repo,
        data_folder):
    """ Students see the commit of their section until the professor updates it, and the
    professor sees the last pull """
    section_id = support.add_section(app)
    old_commit = course_repo.head()
    support.enroll(app, student, section_id)
    change_title(course_repo, 'Sum version 2')
    client.login(student)
    page = client.get('/course/CI0112').text
    assert 'Sum of two numbers' in page and 'Sum version 2' not in page
    snapshots = data_folder / 'user' / 'prof' / 'snapshots' / 'courses'
    assert os.listdir(snapshots) == [old_commit]
    client.login(professor)
    assert 'Sum version 2' in client.get('/course/CI0112').text
    response = client.post(f'/section/{section_id}/update')
    assert response.status_code == 302
    assert sections()[0].commit == course_repo.head()
    client.login(student)
    assert 'Sum version 2' in client.get('/course/CI0112').text
    assert os.listdir(snapshots) == [course_repo.head()]

def test_every_student_sees_the_problems_of_the_course(client, make_user, course_repo):
    """ Students see every problem of their course as a link, also the ones named as the
    students of an old experiment (e01 to e99), who saw some problems of a first section of 4 as
    texts without link, and so did the next students of their section in the same worker """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'].append({ 'type': 'problem', 'folder': 'twice' })
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), 'intro/twice/problem.md': '# Twice\n' })
    section_id = support.add_section(app)
    for username in ('e01', 'e02', 'ann'):
        user = make_user(username)
        support.enroll(app, user, section_id)
        client.login(user)
        page = client.get('/course/CI0112').text
        for problem in ('sum', 'echo', 'picture', 'twice'):
            # The HTML is minified, without the quotes of the attributes
            link = f'/problem/CI0112/{problem}'
            assert f'href={link}>' in page or f'href="{link}"' in page, (username, problem)

def test_update_section(client, professor, course_repo, log_events):
    """ Updating a section that shows the last pull changes nothing, and a hidden course cannot
    be updated """
    section_id = support.add_section(app)
    client.login(professor)
    client.post(f'/section/{section_id}/update')
    assert ('info', 'Section 001 of CI0112 already shows the last version.') in client.flashes()
    old_commit = course_repo.head()
    new_commit = change_title(course_repo, 'New')
    client.post(f'/section/{section_id}/update')
    assert log_events('section_update')[0]['data'] == { 'section_id': section_id,
        'commit': [old_commit, new_commit] }
    course_repo.commit({ 'vygoj.json': '{}' })
    client.post(f'/section/{section_id}/update')
    assert ('error', 'The repository of CI0112 does not have the course anymore.') in \
        client.flashes()

def test_snapshot_shared_by_sections(client, professor, course_repo, data_folder):
    """ The snapshot of a commit stays while a section shows it """
    first = support.add_section(app, number=1)
    support.add_section(app, number=2)
    client.login(professor)
    client.get('/')
    old_commit = course_repo.head()
    change_title(course_repo, 'New')
    snapshots = data_folder / 'user' / 'prof' / 'snapshots' / 'courses'
    client.post(f'/section/{first}/update')
    assert sorted(os.listdir(snapshots)) == sorted([old_commit, course_repo.head()])

def test_snapshots_store_the_size_of_the_repo(client, professor, course_repo, data_folder):
    """ Adding or removing a snapshot stores the size of the clone with its snapshots """
    def stored_size() -> int | None:
        with app.app_context():
            return db.session.get(ProfessorRepo, course_repo.repo_id).repo_size
    def measured_size() -> int:
        return folder_size(course_repo.path) + folder_size(str(snapshots))
    snapshots = data_folder / 'user' / 'prof' / 'snapshots' / 'courses'
    section_id = support.add_section(app)
    assert stored_size() is None
    client.login(professor)
    client.get('/')
    one = stored_size()
    assert one == measured_size() > folder_size(course_repo.path)
    change_title(course_repo, 'New')
    client.post(f'/section/{section_id}/update')
    assert len(os.listdir(snapshots)) == 1 and stored_size() == measured_size()
    change_title(course_repo, 'Newer')
    support.add_section(app, number=2)
    client.get('/')
    assert len(os.listdir(snapshots)) == 2 and stored_size() == measured_size() > one

# Form of the sections -----------------------------------------------------------------------------

SECTION = { 'duration': 'semester', 'weeks': '16', 'year': '2026', 'term': 'II',
    'start_date': '2026-08-10', 'end_date': '2026-11-28', 'archive_date': '2027-03-01',
    'institution': ' Universidad de Costa Rica ', 'campus': 'Sede Rodrigo Facio',
    'campus_code': '11', 'number': '1', 'modality': 'regular', 'self_enroll': 'y',
    'new_password': '', 'cost': '0', 'currency': 'USD', 'save': 'Save' }

def offer(client, **fields):
    """ Send the form of a new section of the sample course """
    return client.post('/course/CI0112/section/new', data={ **SECTION, **fields })

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def test_offer_sections(teaching, course_repo, log_events, data_folder):
    """ The professor offers the course in several sections at once, which show the commit of
    the last pull, with a snapshot """
    assert teaching.get('/course/CI0112/section/new').status_code == 200
    response = offer(teaching, number=' 1 3  005 ', new_password='secret')
    assert response.status_code == 302
    rows = sections()
    assert [section.number for section in rows] == [1, 3, 5]
    assert all(section.commit == course_repo.head() and section.institution ==
        'Universidad de Costa Rica' and section.password_hash for section in rows)
    events = log_events('section_create')
    assert [event['data']['section_code'] for event in events] == ['2026b11001', '2026b11003',
        '2026b11005']
    assert events[0]['data']['password'] is True and 'secret' not in str(log_events())
    assert (data_folder / 'user' / 'prof' / 'snapshots' / 'courses' / course_repo.head()).is_dir()

@pytest.mark.parametrize('fields', [{ 'weeks': '' }, { 'weeks': '61' }, { 'weeks': 'x' },
    { 'year': '1999' }, { 'year': '2101' }, { 'term': 'IV' }, { 'duration': 'forever' },
    { 'end_date': '2026-08-01' }, { 'archive_date': '2026-11-01' }, { 'start_date': '2026-02-30' },
    { 'self_enroll': '' }, { 'number': '0' }, { 'number': '1000' }, { 'number': '1 1' },
    { 'number': 'abc' }, { 'number': '' }, { 'number': ' '.join(map(str, range(1, 22))) },
    { 'campus_code': '100' }, { 'campus_code': 'ab' }, { 'campus_code': '-1' },
    { 'cost': '-1' }, { 'cost': '10000000000' }, { 'cost': 'free' }, { 'currency': 'BTC' },
    { 'modality': 'online' }, { 'institution': 'x' * 129 }, { 'campus': 'x' * 65 },
    { 'new_password': 'x' * 257 }])
def test_invalid_sections(teaching, fields):
    """ Every field is checked in the server, and an invalid form offers no section """
    response = offer(teaching, **fields)
    assert response.status_code == 200
    assert sections() == []

def test_indefinite_sections_have_no_weeks(teaching):
    """ An indefinite section has no weeks nor year """
    assert offer(teaching, duration='indefinite', weeks='', year='', term='',
        campus_code='').status_code == 302
    section = sections()[0]
    assert (section.weeks, section.year, section.campus_code) == (None, 0, 0)

def test_numbers_taken(teaching):
    """ Two sections of a course never share their code, and the error names the numbers """
    offer(teaching, number='1 2')
    response = offer(teaching, number='2 3 1')
    assert response.status_code == 200 and '001 002' in response.text
    assert offer(teaching, number='1', term='I').status_code == 302
    assert len(sections()) == 3

def test_too_many_sections(teaching, monkeypatch):
    """ A course has at most MAX_SECTIONS_PER_COURSE sections """
    monkeypatch.setattr('courses.section_controller.MAX_SECTIONS_PER_COURSE', 3)
    offer(teaching, number='1 2')
    response = offer(teaching, number='3 4')
    assert response.status_code == 302
    assert ('error', 'The course CI0112 has too many sections.') in teaching.flashes()
    assert len(sections()) == 2

def test_edit_section(teaching, log_events):
    """ The professor edits a section, and the changes are logged """
    offer(teaching)
    section_id = sections()[0].id
    page = teaching.get(f'/section/{section_id}')
    assert page.status_code == 200 and '2026b11001' in page.text
    response = teaching.post(f'/section/{section_id}', data={ **SECTION, 'weeks': '18',
        'number': '7', 'new_password': 'secret' })
    assert response.status_code == 302
    section = sections()[0]
    assert (section.weeks, section.number) == (18, 7) and section.password_hash
    assert log_events('section_edit')[0]['data']['changes'] == { 'weeks': [16, 18],
        'number': [1, 7], 'password': [False, True] }
    teaching.post(f'/section/{section_id}', data={ **SECTION, 'remove_password': 'y' })
    assert sections()[0].password_hash is None

def test_sections_with_students_keep_their_code(teaching, student):
    """ While a section has students, its year, term, campus code, and number never change,
    whatever the request sends """
    offer(teaching)
    section_id = sections()[0].id
    support.enroll(app, student, section_id)
    response = teaching.post(f'/section/{section_id}', data={ **SECTION, 'year': '2030',
        'term': 'I', 'campus_code': '22', 'number': '9', 'weeks': '12' })
    assert response.status_code == 302
    section = sections()[0]
    assert (section.year, section.term, section.campus_code, section.number, section.weeks) == (
        2026, 'II', 11, 1, 12)

@pytest.mark.parametrize('fields', [{ 'number': 'abc' }, { 'campus_code': 'ab' },
    { 'number': '1 2' }, { 'number': '' }, { 'year': 'abc' }, { 'year': '1999' },
    { 'term': 'IV' }, { 'number': 'abc', 'campus_code': 'x', 'year': '-', 'term': 'X' }])
def test_locked_fields_that_are_not_valid(teaching, student, fields):
    """ A section with students takes the values of its locked fields from itself, whatever a
    request sends, also invalid ones, and saves its other fields (#179) """
    offer(teaching)
    section_id = sections()[0].id
    support.enroll(app, student, section_id)
    response = teaching.post(f'/section/{section_id}', data={ **SECTION, **fields,
        'weeks': '14' })
    assert response.status_code == 302
    section = sections()[0]
    assert (section.year, section.term, section.campus_code, section.number, section.weeks) == (
        2026, 'II', 11, 1, 14)

def test_hidden_courses_cannot_be_offered(teaching, course_repo):
    """ A course that its repo does not have anymore is not offered again """
    support.add_section(app)
    course_repo.commit({ 'vygoj.json': '{}' })
    assert offer(teaching, number='2').status_code == 404

# Enrollment ---------------------------------------------------------------------------------------

def enroll(client, section_id: int, password: str = None):
    """ Send the enrollment in the section """
    data = { 'password': password } if password is not None else {}
    return client.post(f'/section/{section_id}/enroll', data=data)

def enrollments() -> list:
    """ Return the (user_id, section_id) of the enrollments """
    with app.app_context():
        return db.session.execute(db.select(Enrollment.user_id, Enrollment.section_id)).all()

@pytest.fixture(name='studying')
def fixture_studying(client, student, course_repo):
    """ The student, logged in """
    assert course_repo
    client.login(student)
    return client

def test_enroll(studying, student, log_events):
    """ A student enrolls in an open section, and sees the course """
    section_id = support.add_section(app)
    assert enroll(studying, section_id).status_code == 302
    assert enrollments() == [(student.id, section_id)]
    assert log_events('course_enroll')[0]['data'] == { 'section_id': section_id }
    assert studying.get('/course/CI0112').status_code == 200

def test_enroll_with_password(studying, student, log_events):
    """ Sections with a password need it, and wrong passwords are limited as logins """
    with app.app_context():
        section = CourseSection(course_id=repo_course().id, duration='semester', weeks=16,
            year=2026, term='II', number=1, modality='regular', currency='USD',
            commit=repo_course().commit)
        section.set_password('the password')
        db.session.add(section)
        db.session.commit()
        section_id = section.id
    enroll(studying, section_id)
    enroll(studying, section_id, 'wrong')
    enroll(studying, section_id, 'x' * 100000)
    assert enrollments() == []
    assert len(log_events('course_enroll_failed')) == 3
    enroll(studying, section_id, 'the password')
    assert enrollments() == [(student.id, section_id)]
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(LoginAttempt)) == 0

def test_enroll_limits(studying, student, log_events):
    """ After 5 wrong passwords, the right one is rejected too for a while """
    with app.app_context():
        section = CourseSection(course_id=repo_course().id, duration='semester', weeks=16,
            year=2026, number=1, modality='regular', currency='USD', commit=repo_course().commit)
        section.set_password('the password')
        db.session.add(section)
        db.session.commit()
        section_id = section.id
    for _ in range(5):
        enroll(studying, section_id, 'wrong')
    enroll(studying, section_id, 'the password')
    assert enrollments() == []
    assert log_events('course_enroll_failed')[-1]['data'] == { 'section_id': section_id,
        'blocked': True }
    # The failures do not block the logins of the user
    with app.app_context():
        assert not LoginAttempt.is_blocked(student.username, '127.0.0.1')

def test_enroll_before_the_start_date(studying):
    """ Users enroll from the start date of the section """
    section_id = support.add_section(app, start_date=TODAY + datetime.timedelta(days=1))
    enroll(studying, section_id)
    assert enrollments() == []
    assert any('opens on' in message for _, message in studying.flashes())

@pytest.mark.parametrize('fields', [{ 'self_enroll': False, 'manual_enroll': True },
    { 'end_date': TODAY - datetime.timedelta(days=1) }, { 'archive_date': TODAY }])
def test_closed_sections(studying, fields):
    """ Closed sections do not exist for enrollments """
    section_id = support.add_section(app, **fields)
    assert enroll(studying, section_id).status_code == 404
    assert enroll(studying, 999).status_code == 404
    assert enrollments() == []

def test_one_section_per_course(studying, student):
    """ A student enrolls in only one section of each course """
    first = support.add_section(app, number=1)
    second = support.add_section(app, number=2)
    enroll(studying, first)
    enroll(studying, second)
    enroll(studying, first)
    assert enrollments() == [(student.id, first)]

def test_visitors_do_not_enroll(client, course_repo):
    """ Visitors must log in to enroll """
    assert course_repo
    section_id = support.add_section(app)
    assert enroll(client, section_id).status_code == 401
