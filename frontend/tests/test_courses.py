""" Courses of professor repos and their sections: the courses found in the repos, the lists of the
home page, who enters a course and in which version, the form of the sections, their update to the
last pull, and the enrollment of students. See "Professor repositories and courses" and
"Sections" in design/readme.adoc """
import datetime
import html
import json
import os
import re
import shutil

import pytest

import conftest
import support
import manage
from courses.course_contents import list_materials
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment
from courses.material_points import find_values, points_of
from courses.repo_course import RepoCourse
from db import db
from content.material_cache import MaterialCache
from problems.problem_loader import ProblemLoader
from repos.git_repo import GitRepo, is_bare_repo
from repos.professor_repo import ProfessorRepo
from users import LoginAttempt, Progress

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

def test_several_repos_have_the_same_course(course_repo, make_user, make_repo):
    """ The repos of two professors may have a course of the same name, each one with its commit,
    and a pull only changes the one of its repo """
    other = make_repo(make_user('other', roles=('professor',)))
    commit = course_repo.head()
    other.commit({ 'intro/readme.md': 'Another version' })
    with app.app_context():
        assert [(course.repo_id, course.commit) for course in RepoCourse.named('CI0112')] == [
            (other.repo_id, other.head()), (course_repo.repo_id, commit)]
        assert RepoCourse.repeated_names(['CI0112', 'CI0113']) == { 'CI0112' }
    other.commit({ 'vygoj.json': '{}' })
    with app.app_context():
        assert [course.repo_id for course in RepoCourse.named('CI0112')] == [course_repo.repo_id]
        assert RepoCourse.repeated_names(['CI0112']) == set()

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
    taught = support.course_lists(client.get('/'))['taught_courses']
    assert re.search(rf'<a class="?open"? href="?/section/{section_id}[" ]', taught)
    assert f'/section/{section_id}#settings' in taught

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
    professor sees the last pull. Both are read from the bare clone, without working trees, and
    the clone keeps the commit of the section with its ref """
    section_id = support.add_section(app)
    old_commit = course_repo.head()
    support.enroll(app, student, section_id)
    change_title(course_repo, 'Sum version 2')
    client.login(student)
    page = client.get('/course/CI0112').text
    assert 'Sum of two numbers' in page and 'Sum version 2' not in page
    assert course_repo.section_commits() == [old_commit]
    client.login(professor)
    assert 'Sum version 2' in client.get('/course/CI0112').text
    response = client.post(f'/section/{section_id}/update')
    assert response.status_code == 302
    assert sections()[0].commit == course_repo.head()
    client.login(student)
    assert 'Sum version 2' in client.get('/course/CI0112').text
    assert course_repo.section_commits() == [course_repo.head()]
    # The clone and its converted pages, without copies of the versions
    assert sorted(os.listdir(data_folder / 'user' / 'prof')) == ['cache', 'courses']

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

def course_points(page) -> str | None:
    """ Return the text of the points of the course in the total row of its contents, the points
    earned of its points, which may be minified, or None if it has none """
    match = re.search(r'id="?course_points"?[^>]*>([^<]*)<', page.text)
    return match[1] or None if match else None

def test_points_of_the_problems(client, professor, course_repo):
    """ The course page shows the points of each problem, the sum of the points of its test
    cases (the two of sum have 1 and 2, echo has none, and picture 1), and their total in the total
    row, counted without loading the problems, as their pages load them """
    client.login(professor)
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '3', '0', '1', '', '0/4']
    assert course_points(page) == '0/4'
    # A test case of its own has priority over the default of the configuration file
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'tests': {
        'default': { 'points': 2.5 }, '002': { 'points': 4 } } }) })
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '6.5', '0', '1', '', '0/7.5']
    assert course_points(page) == '0/7.5'
    points, loaded = counted_points()
    # The page of the course has no questions
    assert points == { **{ problem.name: problem.calculate_total_points()
        for problem in loaded }, 'cursors': 0 }

def counted_points() -> tuple:
    """ Return the points of the materials of the sample course that its page counts, without
    loading its problems, and its problems loaded as their pages load them """
    with app.test_request_context():
        MaterialCache.clear()
        course = CourseController.load_course(repo_course())
        points = points_of(CourseController.material_values(course))
        problems = [problem for _, problem in list_materials(course.contents)
            if problem.type == "problem"]
        assert all(MaterialCache.get(problem) is None for problem in problems)
        return points, [ProblemLoader.load(problem) for problem in problems]

def test_points_are_counted_with_three_git_processes(course_repo, monkeypatch):
    """ The points of the problems of a course are counted with three git processes in all, not
    a few for each problem: one lists their folders, one finds the sizes of their trees, and one
    reads their configuration files (#202) """
    assert course_repo
    commands = []
    def counted(method):
        """ Return the method of GitRepo that keeps the commands that it runs """
        def run(repo, *args, **options):
            commands.append(args)
            return method(repo, *args, **options)
        return run
    monkeypatch.setattr(GitRepo, 'git', counted(GitRepo.git))
    monkeypatch.setattr(GitRepo, 'bounded_git', counted(GitRepo.bounded_git))
    with app.test_request_context():
        MaterialCache.clear()
        course = CourseController.load_course(db.session.scalar(db.select(RepoCourse)
            .filter_by(name=support.SAMPLE_COURSE)))
        problems = [problem for _, problem in list_materials(course.contents)
            if problem.type == "problem"]
        commands.clear()
        assert find_values(course, problems) == { 'sum': (3, 3, False, (), '', False),
            'echo': (0, 0, False, (), '', False), 'picture': (1, 1, False, (), '', False) }
    assert [args[0] for args in commands] == ['ls-tree', 'cat-file', 'cat-file']

def store_grade(user, evaluation: str, grade: float):
    """ Store the grade of the user in an evaluation of the sample course, in its first section """
    with app.app_context():
        db.session.execute(db.delete(Progress).filter_by(user_id=user.id, evaluation=evaluation))
        db.session.add(Progress(user_id=user.id, course='CI0112', section_code='2026b00001',
            evaluation=evaluation, grade=grade))
        db.session.commit()

def card_progress(client) -> tuple:
    """ Return the grade of the card of the enrolled course in the home page, as (value, level,
    text) """
    home = support.course_lists(client.get('/'))['enrolled_courses']
    match = re.search(r'<data value="?([0-9.]+)"? data-grade-level="?(\w+)"?>([0-9]+%)</data>',
        home)
    return match and match.groups()

def test_progress_weighs_the_points_of_the_problems(client, student, course_repo):
    """ The progress in the exercises of a course is the percentage of the points of its problems
    that the grades earned: half of the 3 points of sum are 1.5 of the 4 points of the course
    (38%), and echo, without test cases, weighs nothing. The card of the course and the summary of
    its page show the grade of the student in their section, where the exercises weigh 40% and
    the concepts, which have no assessments, 60%. Before the student attempts something that
    weighs, its 0 is gray (unattempted), and a run of sum that earns nothing makes it a red 0
    (failed) """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    client.login(student)
    assert card_progress(client)[1:] == ('unattempted', '0%')
    store_grade(student, 'echo', 100)
    assert card_progress(client)[1:] == ('unattempted', '0%')
    store_grade(student, 'sum', 0)
    assert card_progress(client)[1:] == ('failed', '0%')
    store_grade(student, 'sum', 50)
    assert card_progress(client) == ('15.0', 'failed', '15%')
    page = client.get('/course/CI0112')
    assert re.search(r'data-material="?sum"? data-points="?3"? data-weight="?3"? '
        r'data-grade="?50.0"?', page.text)
    assert course_points(page) == '1.5/4'
    assert re.search(r'id="?course_grade"? data-grade-level="?failed"?>15%<', page.text)
    assert re.search(r'Exercises \(40%\): <data value="?38"? data-grade-level="?failed"?>38%<',
        page.text)
    assert re.search(r'Concepts \(60%\): <data value="?0"? data-grade-level="?unattempted"?>0%<',
        page.text)

def test_course_without_points(client, professor, course_repo):
    """ A course whose problems have no points does not show its points """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'] = [{ 'type': 'problem', 'folder': 'echo' }]
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    client.login(professor)
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '0', '']
    assert course_points(page) is None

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

def test_commit_kept_while_a_section_shows_it(client, professor, course_repo):
    """ The clone keeps the commit of a section while a section shows it """
    first = support.add_section(app, number=1)
    second = support.add_section(app, number=2)
    client.login(professor)
    old_commit = course_repo.head()
    change_title(course_repo, 'New')
    client.post(f'/section/{first}/update')
    assert course_repo.section_commits() == sorted([old_commit, course_repo.head()])
    client.post(f'/section/{second}/update')
    assert course_repo.section_commits() == [course_repo.head()]

def test_sections_survive_a_push_with_force(client, student, course_repo):
    """ A section shows its commit after a push with force dropped it from the main branch and
    git deleted the objects that nothing refers to, and its problems still load. The commit of
    the last pull before it, which no section showed, is deleted """
    section_id = support.add_section(app)
    section_commit = course_repo.head()
    support.enroll(app, student, section_id)
    dropped = change_title(course_repo, 'Sum version 2')
    # The professor rewrites the history of main, without both commits, and pushes it with force
    support.git(course_repo.work, 'reset', '--quiet', '--hard', 'HEAD~1')
    support.git(course_repo.work, 'commit', '--quiet', '--amend', '-m', 'The new history')
    course_repo.commit({ 'intro/sum/problem.md': '# Sum\n\nThe new history.\n' })
    support.git(course_repo.path, 'reflog', 'expire', '--expire=now', '--all')
    support.git(course_repo.path, 'gc', '--quiet', '--prune=now')
    for commit, kept in ((section_commit, True), (dropped, False)):
        objects = support.git(course_repo.path, 'cat-file', '--batch-check', stdin=commit)
        assert objects.endswith('missing') != kept, commit
    # Another worker, which has not loaded the course yet
    CourseController.all_courses.clear()
    MaterialCache.clear()
    client.login(student)
    assert 'Sum of two numbers' in client.get('/course/CI0112').text
    page = client.get('/problem/CI0112/sum')
    assert page.status_code == 200 and 'Write the sum of two numbers.' in page.text

def bare_repos(monkeypatch, capsys) -> str:
    """ Run manage.py bare-repos, check that it succeeds, and return its output """
    # TODO(jhc): remove with manage.py bare-repos
    monkeypatch.setattr('sys.argv', ['manage.py', 'bare-repos'])
    assert manage.main() == 0
    return capsys.readouterr().out

def test_old_clones_become_bare(client, student, course_repo, monkeypatch, capsys):
    """ manage.py bare-repos converts a clone made before clones were bare, with main in its
    working tree and the commit of its section in a snapshot, into a bare clone that keeps that
    commit with its ref, also after git deletes the objects that nothing refers to, and deletes
    its snapshots. A second run leaves it as it is """
    # TODO(jhc): remove with manage.py bare-repos
    section_id = support.add_section(app)
    section_commit = course_repo.head()
    support.enroll(app, student, section_id)
    # The clone as the old pulls left it, after a push with force that dropped the commit of the
    # section from main: only its snapshot, a working tree of the clone, refers to it
    user_folder = os.path.dirname(course_repo.path)
    shutil.rmtree(course_repo.path)
    support.git(user_folder, 'clone', '--quiet', '--single-branch', '--branch=main',
        course_repo.work, course_repo.path)
    support.git(course_repo.path, 'worktree', 'add', '--quiet', '--detach',
        os.path.join(user_folder, 'snapshots', 'courses', section_commit), section_commit)
    support.write_files(user_folder, { 'snapshots/courses.lock': '' })
    support.write_files(course_repo.work, { 'intro/sum/problem.md': '# Sum\n\nThe new history.\n' })
    support.git(course_repo.work, 'commit', '--quiet', '--all', '--amend', '-m', 'New history')
    support.git(course_repo.path, 'fetch', '--quiet', 'origin',
        '+refs/heads/main:refs/remotes/origin/main')
    support.git(course_repo.path, 'checkout', '--quiet', '--force', '-B', 'main', 'origin/main')
    course_repo.sync()
    assert (f'manage: {course_repo.username}/courses: converted, 1 of 1 commits of sections kept'
        in bare_repos(monkeypatch, capsys))
    assert is_bare_repo(course_repo.path) and os.listdir(user_folder) == ['courses']
    assert support.git(course_repo.path, 'for-each-ref', '--format=%(refname)').split() == [
        'refs/heads/main', f'refs/sections/{section_commit}']
    support.git(course_repo.path, 'reflog', 'expire', '--expire=now', '--all')
    support.git(course_repo.path, 'gc', '--quiet', '--prune=now')
    with app.app_context():
        assert db.session.get(ProfessorRepo, course_repo.repo_id).repo_size > 0
    CourseController.all_courses.clear()
    MaterialCache.clear()
    client.login(student)
    assert 'Write the sum of two numbers.' in client.get('/problem/CI0112/sum').text
    client.login(course_repo.professor)
    assert 'The new history.' in client.get('/problem/CI0112/sum').text
    assert 'courses: already bare' in bare_repos(monkeypatch, capsys)

def test_repos_named_as_old_snapshots(professor, course_repo, make_repo, monkeypatch, capsys):
    """ Since clones are bare, a repo may be named snapshots, the folder of the old snapshots, and
    another one as a folder of its clone (objects): manage.py bare-repos leaves them as they are """
    # TODO(jhc): remove with manage.py bare-repos
    assert course_repo
    snapshots = make_repo(professor, { 'vygoj.json': '{}' }, 'snapshots')
    make_repo(professor, { 'vygoj.json': '{}' }, 'objects')
    assert bare_repos(monkeypatch, capsys).count(': already bare') == 3
    assert is_bare_repo(snapshots.path)
    support.git(snapshots.path, 'fsck', '--no-progress')

# Form of the sections -----------------------------------------------------------------------------

SECTION = { 'duration': 'semester', 'weeks': '16', 'year': '2026', 'term': 'II',
    'start_date': '2026-08-10', 'end_date': '2026-11-28', 'archive_date': '2027-03-01',
    'institution_id': '', 'campus': ' Sede Rodrigo Facio ',
    'campus_code': '11', 'number': '1', 'modality': 'regular', 'self_enroll': 'y',
    'password': '', 'cost': '0', 'currency': 'USD', 'save': 'Save' }

def offer(client, **fields):
    """ Send the form of a new section of the sample course """
    return client.post('/course/CI0112/section/new', data={ **SECTION, **fields })

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def test_offer_sections(teaching, course_repo, log_events):
    """ The professor offers the course in several sections at once, which show the commit of
    the last pull, which the clone keeps """
    assert teaching.get('/course/CI0112/section/new').status_code == 200
    unit_id = support.add_unit(app, 'Universidad de Costa Rica')
    response = offer(teaching, number=' 1 3  005 ', password='secret',
        institution_id=unit_id)
    assert response.status_code == 302
    rows = sections()
    assert [section.number for section in rows] == [1, 3, 5]
    assert all(section.commit == course_repo.head() and section.institution_id == unit_id
        and section.campus == 'Sede Rodrigo Facio' and section.password == 'secret'
        for section in rows)
    events = log_events('section_create')
    assert [event['section_code'] for event in events] == ['2026b11001', '2026b11003',
        '2026b11005']
    assert all('section_code' not in event['data'] for event in events)
    assert events[0]['data']['password'] is True and 'secret' not in str(log_events())
    assert course_repo.section_commits() == [course_repo.head()]

@pytest.mark.parametrize('fields', [{ 'weeks': '' }, { 'weeks': '61' }, { 'weeks': 'x' },
    { 'year': '1999' }, { 'year': '2101' }, { 'term': 'IV' }, { 'duration': 'forever' },
    { 'end_date': '2026-08-01' }, { 'archive_date': '2026-11-01' }, { 'start_date': '2026-02-30' },
    { 'start_date': '0026-08-10' }, { 'start_date': '' },
    { 'end_date': '2126-11-28' }, { 'archive_date': '9999-12-31' },
    { 'self_enroll': '' }, { 'number': '0' }, { 'number': '1000' }, { 'number': '1 1' },
    { 'number': 'abc' }, { 'number': '' }, { 'number': ' '.join(map(str, range(1, 22))) },
    { 'campus_code': '100' }, { 'campus_code': 'ab' }, { 'campus_code': '-1' },
    { 'cost': '-1' }, { 'cost': '10000000000' }, { 'cost': 'free' }, { 'currency': 'BTC' },
    { 'modality': 'online' }, { 'institution_id': '1' },
    { 'institution_id': 'x' }, { 'campus': 'x' * 65 },
    { 'password': 'x' * 257 }, { 'password': 'a\0b' }])
def test_invalid_sections(teaching, fields):
    """ Every field is checked in the server, and an invalid form offers no section """
    response = offer(teaching, **fields)
    assert response.status_code == 200
    assert sections() == []

def test_indefinite_sections_have_no_weeks(teaching):
    """ An indefinite section has no weeks nor year, but it has a start date """
    assert offer(teaching, duration='indefinite', weeks='', year='', term='', end_date='',
        archive_date='', campus_code='').status_code == 302
    section = sections()[0]
    assert (section.weeks, section.year, section.campus_code) == (None, 0, 0)
    assert (section.start_date, section.end_date) == (datetime.date(2026, 8, 10), None)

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
        'number': '7', 'password': 'secret' })
    assert response.status_code == 302
    section = sections()[0]
    assert (section.weeks, section.number, section.password) == (18, 7, 'secret')
    assert log_events('section_edit')[0]['data']['changes'] == { 'weeks': [16, 18],
        'number': [1, 7], 'password': [False, True] }

def test_password_of_a_section(teaching, log_events):
    """ The professor sees the password of a section in its form, in a page that the browser does
    not store, changes it, and removes it by emptying the field. A request without the field keeps
    it. The log tells only whether the section has a password """
    offer(teaching, password='<first> ñ')
    section_id = sections()[0].id
    def send(**fields) -> str | None:
        """ Save the form of the section, and return its password """
        assert teaching.post(f'/section/{section_id}', data=fields).status_code == 302
        return sections()[0].password
    for path in (f'/section/{section_id}', '/course/CI0112/section/new'):
        assert teaching.get(path).headers['Cache-Control'] == 'no-store'
    page = teaching.get(f'/section/{section_id}').text
    assert '<first>' not in page and 'value="<first> ñ"' in html.unescape(page)
    without = { name: value for name, value in SECTION.items() if name != 'password' }
    assert send(**without) == '<first> ñ'
    assert send(**{ **SECTION, 'password': '<first> ñ' }) == '<first> ñ'
    assert not log_events('section_edit')
    assert send(**{ **SECTION, 'password': 'second' }) == 'second'
    assert send(**SECTION) is None
    assert [event['data']['changes'] for event in log_events('section_edit')] == [
        { 'password': [True, True] }, { 'password': [True, False] }]
    assert 'first' not in str(log_events()) and 'second' not in str(log_events())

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

# Assessment scheme of a section ------------------------------------------------------------------

# The form of the assessment scheme of a section of the sample course, with the defaults
ASSESSMENT = { 'components-0-weight': '40', 'components-0-description': '',
    'components-1-weight': '60', 'components-1-description': '', 'lock_minutes': '120',
    'apply': 'Apply' }

def task_row(index: int, name: str, task_count, weight, **fields) -> dict:
    """ Return the fields of a row of a component of tasks in the form of an assessment scheme, at
    the given index of the table """
    values = { 'name': name, 'task_count': task_count, 'weight': weight, 'counted': '',
        'description': '', 'component_id': '', **fields }
    return { f'components-{index}-{field}': str(value) for field, value in values.items() }

def apply_assessment(client, section_id: int, *rows: dict, **fields):
    """ Send the form of the assessment scheme of a section, with the given rows of components of
    tasks (task_row()) and fields """
    data = { **ASSESSMENT, **fields }
    for row in rows:
        data.update(row)
    return client.post(f'/section/{section_id}/assessment', data=data)

def assessment_scheme(section_id: int) -> tuple:
    """ Return the id of the assessment scheme of the section of the given id, the id of the section
    that owns it, the ids of its components, and its values """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        return (scheme.id, scheme.owner_section_id,
            [component.id for component in scheme.components], scheme.values())

def test_assessment_schemes_of_sections(teaching, log_events):
    """ Each section offered at once gets an assessment scheme of its own, with the
    defaults: the exercises weigh 40% and the concepts 60%, since the course has concepts. The
    activity log keeps it """
    assert offer(teaching, number='1 2').status_code == 302
    first, second = [section.id for section in sections()]
    scheme_id, owner_id, components, values = assessment_scheme(first)
    assert [(row['kind'], row['weight']) for row in values['components']] == [
        ('exercises', 40), ('concepts', 60)]
    assert (values['components'][1]['rubric_id'], values['lock_minutes']) == (None, 120)
    other = assessment_scheme(second)
    assert other[0] != scheme_id and (owner_id, other[1]) == (first, second)
    assert not set(other[2]) & set(components)
    assert log_events('section_create')[0]['data']['assessment_scheme'] == values

def test_sections_of_courses_without_concepts(teaching, course_repo):
    """ The exercises of a course without concepts weigh 100%, and its form has neither the rubric
    of the concepts nor the minutes that close their assessments, which stay as they are """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    del catalog['progra1']['concept_map']
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    offer(teaching)
    section_id = sections()[0].id
    values = assessment_scheme(section_id)[3]
    assert [(row['kind'], row['weight']) for row in values['components']] == [
        ('exercises', 100), ('concepts', 0)]
    page = teaching.get(f'/section/{section_id}').text
    assert not re.search(r'name="?(lock_minutes|components-1-breakdown)', page)
    assert 'Rubric of Dynamic assessment' not in page
    assert re.search(r'name="?components-0-weight', page)
    response = teaching.post(f'/section/{section_id}/assessment', data={ 'name': 'Course',
        'components-0-weight': '100', 'components-1-weight': '0' })
    assert response.status_code == 302
    assert assessment_scheme(section_id)[3] == { **values, 'name': 'Course' }

def test_form_of_the_assessment_scheme(teaching):
    """ The Assessment tab of the page of a section has a row per component, with the number of
    the assessment tasks of the course (2 problems with points, and the concepts that weigh), the
    sum of the weights, the rubric of the concepts, the minutes that close their assessments, and
    the template of a new row """
    offer(teaching)
    page = teaching.get(f'/section/{sections()[0].id}').text
    assert re.search(r'data-kind="?exercises"? data-count="?2"?', page)
    assert re.search(r'data-kind="?concepts"? data-count="?3"?', page)
    assert re.search(r'<output class="?weight_total"?[^>]*>100</output>%', page)
    assert re.search(r'name="?components-__index__-name"?', page)
    assert re.search(r'name="?components-1-breakdown', page)
    assert re.search(r'name="?lock_minutes"?[^>]* value="?120', page)

def test_apply_an_assessment_scheme(teaching, log_events):
    """ The professor adds components of tasks to the scheme of a section, which keeps the rows of
    its components while they change, and removes them; the activity log keeps the scheme before
    and after each change, and a change that changes nothing is not logged """
    offer(teaching)
    section_id = sections()[0].id
    scheme_id, _, components, before = assessment_scheme(section_id)
    response = apply_assessment(teaching, section_id, task_row(2, ' Quizzes ', 5, 20, counted=4,
        description='Short quizzes'), **{ 'components-0-weight': '30',
        'components-1-weight': '50', 'components-1-description': 'Oral' })
    assert response.status_code == 302
    assert response.location.endswith(f'/section/{section_id}#assessment')
    assert ('success', 'Assessment of section 001 of CI0112 applied.') in teaching.flashes()
    scheme_id_after, _, ids, values = assessment_scheme(section_id)
    assert scheme_id_after == scheme_id and ids[:2] == components and len(ids) == 3
    assert values['components'][1:] == [
        { 'component_id': components[1], 'kind': 'concepts', 'task_count': None, 'counted': None,
            'name': None, 'description': 'Oral', 'weight': 50, 'breakdown_id': None,
            'rubric_id': None, 'scale_id': None },
        { 'component_id': ids[2], 'kind': 'tasks', 'task_count': 5, 'counted': 4,
            'name': 'Quizzes', 'description': 'Short quizzes', 'weight': 20,
            'breakdown_id': None, 'rubric_id': None, 'scale_id': None }]
    assert log_events('assessment_apply')[0]['data'] == { 'section_id': section_id,
        'before': { 'schemes': [before], 'rubrics': [], 'scales': [] },
        'after': { 'schemes': [values], 'rubrics': [], 'scales': [] } }
    # The row of the component moves below a new one, and keeps its id
    apply_assessment(teaching, section_id, task_row(2, 'Project', 1, 10),
        task_row(3, 'Tests', 5, 10, component_id=ids[2]), **{ 'components-0-weight': '30',
        'components-1-weight': '50' })
    _, moved, values = assessment_scheme(section_id)[1:]
    assert moved[3] == ids[2] and [row['name'] for row in values['components'][2:]] == [
        'Project', 'Tests']
    apply_assessment(teaching, section_id, task_row(2, 'Project', 1, 10, component_id=moved[2]),
        task_row(3, 'Tests', 5, 10, component_id=ids[2]), **{ 'components-0-weight': '30',
        'components-1-weight': '50' })
    assert len(log_events('assessment_apply')) == 2
    apply_assessment(teaching, section_id)
    assert assessment_scheme(section_id)[2:] == ([*components], before)

def test_components_of_other_schemes(teaching):
    """ The id of a component of another scheme makes a new component: a request never takes the
    rows of other schemes """
    offer(teaching, number='1 2')
    first, second = [section.id for section in sections()]
    apply_assessment(teaching, first, task_row(2, 'Quizzes', 5, 20),
        **{ 'components-0-weight': '20' })
    other = assessment_scheme(first)[2][2]
    apply_assessment(teaching, second, task_row(2, 'Quizzes', 5, 20, component_id=other),
        **{ 'components-0-weight': '20' })
    assert other not in assessment_scheme(second)[2]
    assert assessment_scheme(first)[2][2] == other

def test_most_components(teaching):
    """ A request with more than MAX_COMPONENTS rows keeps the first ones """
    offer(teaching)
    section_id = sections()[0].id
    rows = [task_row(index, f'Task {index}', 1, 0) for index in range(2, 11)]
    assert apply_assessment(teaching, section_id, *rows).status_code == 302
    assert len(assessment_scheme(section_id)[2]) == 10

@pytest.mark.parametrize('rows, fields, error', [
    ((), { 'components-1-weight': '50' }, 'The weights of the components must sum 100%.'),
    ((task_row(2, '', 3, 10),), { 'components-0-weight': '30' },
        'Write the name of the component.'),
    ((task_row(2, 'concepts', 3, 10),), { 'components-0-weight': '30' },
        'Another component has this name.'),
    ((task_row(2, 'Quiz', 3, 5), task_row(3, 'QUIZ', 3, 5)), { 'components-0-weight': '30' },
        'Another component has this name.'),
    ((task_row(2, 'Quizzes', '', 10),), { 'components-0-weight': '30' },
        'Write the number of assessment tasks.'),
    ((task_row(2, 'Quizzes', 3, 10, counted=4),), { 'components-0-weight': '30' },
        'Count at most the tasks of the component.'),
    ((task_row(2, 'Quizzes', 0, 10),), { 'components-0-weight': '30' },
        'A component without assessment tasks must weigh nothing.'),
    ((task_row(2, 'Quizzes', 101, 10),), { 'components-0-weight': '30' }, ''),
    ((task_row(2, 'x' * 61, 3, 10),), { 'components-0-weight': '30' }, ''),
    ((), { 'components-0-weight': '' }, ''),
    ((), { 'components-0-weight': '-10', 'components-1-weight': '110' }, ''),
    ((), { 'components-1-description': 'x' * 1001 }, ''),
    ((), { 'lock_minutes': '' }, 'This field is required.'),
    ((), { 'lock_minutes': '1441' }, '')])
def test_errors_of_assessment_schemes(teaching, rows, fields, error):
    """ The weights of the components sum 100%; a component of tasks has a name, which no other
    component has, and a number of tasks, of which it counts at most all, and weighs nothing
    without them; and a course with concepts has the minutes that close their assessments. The
    Assessment tab shows the errors, and the scheme does not change """
    offer(teaching)
    section_id = sections()[0].id
    before = assessment_scheme(section_id)
    response = apply_assessment(teaching, section_id, *rows, **fields)
    assert response.status_code == 200
    assert selected_tab(response) == 'assessment'
    assert html.escape(error) in response.text
    assert re.search(r'class="?field_error', response.text)
    assert assessment_scheme(section_id) == before

def test_only_the_professor_applies_an_assessment_scheme(client, teaching, make_user, student):
    """ Only the professor of a section changes its scheme """
    offer(teaching)
    section_id = sections()[0].id
    before = assessment_scheme(section_id)
    for user in (student, make_user('other', roles=('professor',))):
        client.login(user)
        response = apply_assessment(client, section_id, **{ 'components-0-weight': '100',
            'components-1-weight': '0' })
        assert response.status_code in (403, 404)
    assert assessment_scheme(section_id) == before

# Page of a section --------------------------------------------------------------------------------

def section_progress(response, kind: str = 'exercises') -> dict:
    """ Return the progress of the students of the page of a section that the table of the given
    kind receives: exercises or concepts """
    match = re.search(rf"""data-kind="?{kind}"?[^>]*data-progress=(?:'([^']*)'|"([^"]*)")""",
        response.text)
    assert match, f'the page has no table of the progress in {kind}'
    return json.loads(html.unescape(match[1] or match[2]))

def selected_tab(response) -> str:
    """ Return the id of the panel of the tab that the page of a section selects """
    match = re.search(r'aria-controls="?(\w+)"? aria-selected="?true', response.text)
    return match and match[1]

def test_section_page_shows_the_progress_of_its_students(teaching, make_user, student):
    """ The page of a section shows its students, by full name, with their grades in its section,
    and the units and graded materials of its version of the course, numbered as the course page:
    echo, without test cases, and the page without questions are left out, but keep their
    numbers. Grades of other sections and users who are not enrolled are not shown """
    offer(teaching)
    section_id = sections()[0].id
    other = make_user('zoe', fullname='Albert Zoe')
    make_user('outsider')
    for user in (student, other):
        support.enroll(app, user, section_id)
    with app.app_context():
        db.session.add_all([Progress(user_id=student.id, course='CI0112',
            section_code='2026b11001', evaluation='sum', grade=57.456), Progress(
            user_id=student.id, course='CI0112', section_code='2025b11001', evaluation='picture',
            grade=100)])
        db.session.commit()
    response = teaching.get(f'/section/{section_id}')
    assert response.status_code == 200 and selected_tab(response) == 'exercises'
    progress = section_progress(response)
    assert progress['contents'] == [
        { 'number': '1', 'title': 'Introduction', 'type': 'section', 'level': 3 },
        { 'number': '1.1', 'title': 'Sum of two numbers', 'type': 'problem', 'level': 4,
            'name': 'sum', 'weight': 3 },
        { 'number': '1.3', 'title': 'Picture', 'type': 'problem', 'level': 4, 'name': 'picture',
            'weight': 1 }]
    assert progress['students'] == [
        { 'id': other.id, 'username': 'zoe', 'fullname': 'Albert Zoe', 'grades': {} },
        { 'id': student.id, 'username': 'ann', 'fullname': 'Ann', 'grades': { 'sum': 57.46 } }]

def test_section_page_without_students(teaching):
    """ A section without students has no table of its exercises nor of its students, but says why.
    The one of its concepts tells the contents of the course that cover each one """
    offer(teaching)
    response = teaching.get(f'/section/{sections()[0].id}')
    assert response.text.count('The section has no students yet.') == 3
    assert response.text.count('data-progress') == 1
    assert section_progress(response, 'concepts')['students'] == []

def test_settings_of_the_section_page(teaching):
    """ The form of a section posts to the Settings tab of its page, which the server selects
    again when the form has errors, and the form of its assessment schemes to the Assessment tab,
    both tabs of the page """
    offer(teaching)
    section_id = sections()[0].id
    response = teaching.get(f'/section/{section_id}')
    assert selected_tab(response) == 'exercises'
    assert re.findall(r'role="?tab"? aria-controls="?(\w+)', response.text) == ['exercises',
        'concepts', 'students', 'settings', 'assessment']
    assert re.search(rf'action="?/section/{section_id}#settings', response.text)
    assert re.search(rf'action="?/section/{section_id}/assessment#assessment', response.text)
    response = teaching.post(f'/section/{section_id}', data={ **SECTION, 'weeks': '61' })
    assert response.status_code == 200
    assert selected_tab(response) == 'settings'

def update_form(response) -> str | None:
    """ Return the form of the page of a section that updates it to the last version of its
    course, or None if the page has none """
    match = re.search(r'<form class="?update"?.*?</form>', response.text, re.DOTALL)
    return match and match[0]

def test_update_from_the_section_page(teaching, course_repo):
    """ The page of a section shows its code in the header of the course, instead of its name, and
    its version of the course, with a button that updates it when the repo has a newer one, which
    comes back to the page. Updates from the home page, or with another value of return_to (never
    a URL), go back to the home page """
    offer(teaching)
    section_id = sections()[0].id
    response = teaching.get(f'/section/{section_id}')
    assert 'Code: <code>2026b11001</code>' in response.text
    assert 'Section 001 (2026-II)' not in response.text
    assert update_form(response) is None
    change_title(course_repo, 'New')
    form = update_form(teaching.get(f'/section/{section_id}'))
    assert re.search(rf'action="?/section/{section_id}/update[" >]', form)
    assert re.search(r'name="?return_to"? value="?section', form)
    response = teaching.post(f'/section/{section_id}/update', data={ 'return_to': 'section' })
    assert response.status_code == 302 and response.location.endswith(f'/section/{section_id}')
    assert ('success', 'Section 001 of CI0112 updated.') in teaching.flashes()
    assert sections()[0].commit == course_repo.head()
    assert update_form(teaching.get(f'/section/{section_id}')) is None
    for data in ({}, { 'return_to': 'https://example.com/' }):
        response = teaching.post(f'/section/{section_id}/update', data=data)
        assert response.location.endswith('/#taught_courses'), data

def test_only_the_professor_sees_the_page_of_a_section(client, make_user, student, course_repo):
    """ The page of a section, with the grades of its students, is only for the professor of its
    course: other professors and students get 403, and a section that does not exist 404 """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    assert client.get(f'/section/{section_id}').status_code == 403
    client.login(make_user('other', roles=('professor',)))
    assert client.get(f'/section/{section_id}').status_code == 403
    assert client.get('/section/999').status_code == 404
    client.logout()
    assert client.get(f'/section/{section_id}').status_code == 302

def test_taught_courses_offer_more_sections(teaching, course_repo):
    """ The card of a taught course offers it in more sections, while its repo has it """
    support.add_section(app)
    offer_url = '/course/CI0112/section/new'
    assert offer_url in support.course_lists(teaching.get('/'))['taught_courses']
    course_repo.commit({ 'vygoj.json': '{}' })
    taught = support.course_lists(teaching.get('/'))['taught_courses']
    assert 'CI0112' in taught and offer_url not in taught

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
    """ A student enrolls in an open section, sees the course, and goes back to the list of
    their enrolled courses in the home page """
    section_id = support.add_section(app)
    response = enroll(studying, section_id)
    assert response.status_code == 302 and response.location.endswith('/#enrolled_courses')
    assert enrollments() == [(student.id, section_id)]
    event = log_events('course_enroll')[0]
    assert event['data'] == { 'section_id': section_id } and event['section_code'] == '2026b00001'
    assert studying.get('/course/CI0112').status_code == 200

def test_enroll_with_password(studying, student, log_events):
    """ Sections with a password need it, and wrong passwords are limited as logins. The pages of
    the students never have it """
    section_id = support.add_section(app, password='la contraseña')
    page = html.unescape(studying.get('/').text)
    assert f'/section/{section_id}/enroll' in page and 'la contraseña' not in page
    assert studying.get(f'/section/{section_id}').status_code == 403
    enroll(studying, section_id)
    # A failed enrollment goes back to the list of the available courses
    assert enroll(studying, section_id, 'dueño').location.endswith('/#available_courses')
    enroll(studying, section_id, 'x' * 100000)
    assert enrollments() == []
    assert len(log_events('course_enroll_failed')) == 3
    enroll(studying, section_id, 'la contraseña')
    assert enrollments() == [(student.id, section_id)]
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(LoginAttempt)) == 0

def test_enroll_limits(studying, student, log_events):
    """ After 5 wrong passwords, the right one is rejected too for a while """
    section_id = support.add_section(app, password='the password')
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

def test_one_section_at_once(studying, student):
    """ A student enrolls in only one of the sections of a course that overlap, as the ones without
    dates do. The students who repeat a course are in test_repeated_courses.py """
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
