""" A course that several repos have (#176), of a professor or of several ones: the same course for
its students, whose sections never share their code, and a version for each repo, which the
professors and administrators choose in the URL (?repo=<id>). See "A course in several
repositories" in design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from test_chosen_version import OTHER_STATEMENT, OTHER_TEST, SOLUTION, age_runs, grade, notice
from test_course_views import choices
from test_courses import SECTION
from test_repeated_courses import enroll, enrolled_sections
from courses.course_section import CourseSection, section_code
from courses.repo_course import RepoCourse
from db import db

app = conftest.app
COURSE_URL, PROBLEM_URL = '/course/CI0112', '/problem/CI0112/sum'
FIRST, SECOND = 'Write the sum of two numbers', 'The last statement'
DRAFT = { 'intro/echo/info.json': json.dumps({ 'status': 'draft' }) }

@pytest.fixture(name='other')
def fixture_other(make_user) -> support.TestUser:
    """ Another professor, whose repo has the course too """
    return make_user('amy', fullname='Amy Mora', roles=('professor',))

@pytest.fixture(name='other_repo')
def fixture_other_repo(course_repo, other, make_repo) -> support.CourseRepoBuilder:
    """ The repo of the other professor, added after course_repo, with the same course: another
    statement and another test of sum, and echo is a draft """
    assert course_repo
    return make_repo(other, { **support.SAMPLE_FILES, **OTHER_STATEMENT, **OTHER_TEST, **DRAFT },
        'amys')

@pytest.fixture(name='second_repo')
def fixture_second_repo(course_repo, professor, make_repo) -> support.CourseRepoBuilder:
    """ Another repo of the professor of course_repo, with the course as in other_repo """
    assert course_repo
    return make_repo(professor, { **support.SAMPLE_FILES, **OTHER_STATEMENT, **OTHER_TEST,
        **DRAFT }, 'second')

def statement(client, url: str = PROBLEM_URL) -> str:
    """ Return which statement the page of the problem shows, FIRST or SECOND """
    text = client.get(url).text
    shown = [statement for statement in (FIRST, SECOND) if statement in text]
    assert len(shown) == 1, url
    return shown[0]

def labels(client, url: str) -> list:
    """ Return the texts of the buttons that choose a version in the page of the URL """
    return [label for label, *_ in choices(client.get(url))]

def cards(client, name: str) -> list:
    """ Return the repo and the URL of the Enter link of each card of a list of the home page """
    text = support.course_lists(client.get('/'))[name]
    found = []
    for card in re.findall(r'<article class="?course_item"?>.*?</article>', text, re.DOTALL):
        repo = re.search(r'<li class="?course_repo"?>Repository <code>([^<]*)', card)
        link = re.search(r'<a class="enter[^"]*" href="?([^" >]*)', card)
        found.append((repo and repo[1], html.unescape(link[1])))
    return found

# Professors ---------------------------------------------------------------------------------------

def test_each_professor_sees_their_repo(client, professor, other, course_repo, other_repo):
    """ Each professor sees the course as their repo has it, with a single button for it, whatever
    the repo of the URL is, and never the one of the other professor """
    support.add_section(app, repo_id=course_repo.repo_id, number=1)
    support.add_section(app, repo_id=other_repo.repo_id, number=2)
    for user, builder, shown, number in ((professor, course_repo, FIRST, '001'),
            (other, other_repo, SECOND, '002')):
        client.login(user)
        for query in ('', f'?repo={course_repo.repo_id}', f'?repo={other_repo.repo_id}', '?repo=x',
                '?repo=99999999999999999999'):
            assert statement(client, PROBLEM_URL + query) == shown, query
        assert labels(client, COURSE_URL) == ['Course', number]
        assert cards(client, 'prepared_courses') == [(builder.path.rpartition('/')[2],
            f'{COURSE_URL}?repo={builder.repo_id}')]
        client.logout()

def test_one_professor_with_two_repos(client, professor, course_repo, second_repo):
    """ The professor of two repos with the course sees the last one that they added, and chooses
    each one with a button, which the links of the course keep """
    client.login(professor)
    first, second = (f'?repo={builder.repo_id}' for builder in (course_repo, second_repo))
    assert statement(client) == SECOND
    assert (statement(client, PROBLEM_URL + first), statement(client, PROBLEM_URL + second)) == (
        FIRST, SECOND)
    assert choices(client.get(COURSE_URL)) == [('second', COURSE_URL + second, True),
        ('courses', COURSE_URL + first, False)]
    page = client.get(COURSE_URL + first)
    assert choices(page) == [('second', COURSE_URL + second, False),
        ('courses', COURSE_URL + first, True)]
    assert f'{PROBLEM_URL}{first}' in page.text
    assert f'{COURSE_URL}{first}' in client.get(PROBLEM_URL + first).text
    assert cards(client, 'prepared_courses') == [('second', COURSE_URL + second),
        ('courses', COURSE_URL + first)]

def test_notice_and_grade_of_another_repo(client, professor, course_repo, second_repo, backend):
    """ The page of a problem tells the repo that the professor chose, and that what they solve
    there does not change their grade when their usual one judges it in another way """
    assert backend and second_repo
    client.login(professor)
    chosen = f'{PROBLEM_URL}?repo={course_repo.repo_id}'
    text, link = notice(client, chosen)
    assert text.startswith('You see the last version of the course in the repository courses.')
    assert link == PROBLEM_URL
    assert notice(client, f'{PROBLEM_URL}?repo={second_repo.repo_id}') == ('', None)
    for url, expected in ((chosen, None), (PROBLEM_URL, 100)):
        age_runs()
        response = client.post_json(url, { 'action': 'run', 'language': 'C', 'files': SOLUTION })
        assert response.status_code == 200, response.text
        assert grade(professor) == expected, url

def test_administrators_see_every_repo(client, admin, course_repo, other_repo):
    """ The administrators choose the last pull of any repo, named with its owner """
    support.add_section(app, repo_id=course_repo.repo_id, number=1)
    client.login(admin)
    assert labels(client, COURSE_URL) == ['amy/amys', 'prof/courses', '001']
    assert statement(client) == SECOND
    assert statement(client, f'{PROBLEM_URL}?repo={course_repo.repo_id}') == FIRST
    assert statement(client, f'{PROBLEM_URL}?repo={other_repo.repo_id}') == SECOND

def test_images_of_each_repo(client, professor, other, course_repo, other_repo):
    """ The files of a statement and of a card are the ones of the repo that the professor sees, and
    the commit of a repo that they do not see gives theirs """
    image = 'intro/picture/img/a.png'
    course_repo.commit({ image: 'first image' })
    other_repo.commit({ image: 'other image' })
    url = '/problem/CI0112/picture/files/img/a.png'
    for user, data in ((professor, b'first image'), (other, b'other image')):
        client.login(user)
        for builder in (course_repo, other_repo):
            assert client.get(f'{url}?commit={builder.head()}').data == data
        client.logout()

def test_choose_the_repo_of_a_section(client, professor, other, course_repo, second_repo, # pylint: disable=too-many-arguments,too-many-positional-arguments
        other_repo):
    """ The professor of a section chooses which repo of theirs it shows, never the one of another
    professor """
    support.add_section(app, repo_id=course_repo.repo_id)
    client.login(professor)
    course_ids = { }
    with app.app_context():
        for builder in (course_repo, second_repo, other_repo):
            course_ids[builder] = db.session.scalar(
                db.select(RepoCourse.id).filter_by(repo_id=builder.repo_id))
    def shown() -> tuple:
        """ Return the repo and the commit that the section shows """
        with app.app_context():
            section = db.session.get(CourseSection, 1)
            return section.course.repo_id, section.commit
    for builder, status, expected in ((second_repo, 302, second_repo),
            (other_repo, 200, second_repo), (course_repo, 302, course_repo)):
        response = client.post('/section/1', data={ **SECTION, 'course_id': course_ids[builder] })
        assert response.status_code == status
        assert shown() == (expected.repo_id, expected.head())
    client.logout()
    client.login(other)
    assert client.post('/section/1', data={ **SECTION,
        'course_id': course_ids[other_repo] }).status_code == 403

def test_sections_of_two_repos_never_share_their_code(client, professor, course_repo, make_repo):
    """ The work of the students is kept by the name of the course and the code of their section,
    so a section never takes a repo that names the course as another one with its number """
    renamed = json.loads(support.SAMPLE_FILES['vygoj.json'])
    renamed['progra1']['name'] = 'CI-0112'
    other = make_repo(professor, { **support.SAMPLE_FILES, 'vygoj.json': json.dumps(renamed) },
        'renamed')
    una = support.add_unit(app, 'Universidad Nacional')
    support.add_section(app, repo_id=course_repo.repo_id)
    support.add_section(app, 'CI-0112', institution_id=una)
    client.login(professor)
    with app.app_context():
        course_id = db.session.scalar(db.select(RepoCourse.id).filter_by(repo_id=other.repo_id))
    page = html.unescape(client.post('/section/1', data={ **SECTION,
        'course_id': course_id }).text)
    assert 'This repository names the course CI-0112, which has another section' in page
    with app.app_context():
        rows = db.session.scalars(db.select(CourseSection).order_by(CourseSection.id)).all()
        assert [(section_code(row), row.course.repo_id, row.course_name) for row in rows] == [
            ('2026b00001', course_repo.repo_id, 'CI0112'), ('2026b00001', other.repo_id, 'CI-0112')]

def test_sections_keep_the_name_of_their_course(course_repo, other_repo):
    """ A section takes the name of its course with it, which its code is unique in """
    support.add_section(app, repo_id=course_repo.repo_id, number=1)
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        section.course = RepoCourse.named('CI0112')[0]
        db.session.commit()
        assert (section.course.repo_id, section.course_name) == (other_repo.repo_id, 'CI0112')
        assert CourseSection(assessment_scheme_id=1).course_name is None

# Students -----------------------------------------------------------------------------------------

def test_students_see_the_repo_of_their_section(client, student, course_repo, other_repo):
    """ A student sees the version of their section, whatever repo has it and whatever the URL
    says, without the drafts of its repo nor buttons """
    support.add_section(app, repo_id=course_repo.repo_id, number=1)
    support.enroll(app, student, support.add_section(app, repo_id=other_repo.repo_id, number=2))
    client.login(student)
    for query in ('', f'?repo={course_repo.repo_id}', '?section=1'):
        assert statement(client, PROBLEM_URL + query) == SECOND, query
        assert client.get(f'/problem/CI0112/echo{query}').status_code == 404
    assert labels(client, COURSE_URL) == []
    assert cards(client, 'enrolled_courses') == [(None, COURSE_URL)]

def test_students_take_the_course_once(client, student, course_repo, other_repo):
    """ The sections of two repos are of the same course: a student does not take two of the same
    term, nor sees the other one among the available ones, and may repeat the course later in
    another repo """
    today = datetime.date.today()
    term = { 'self_enroll': True, 'start_date': today - datetime.timedelta(days=9),
        'end_date': today + datetime.timedelta(days=90) }
    first = support.add_section(app, repo_id=course_repo.repo_id, number=1, **term)
    same = support.add_section(app, repo_id=other_repo.repo_id, number=2, **term)
    client.login(student)
    assert support.course_lists(client.get('/'))['free_courses'].count('/enroll') == 2
    enroll(client, first)
    enroll(client, same)
    assert enrolled_sections(student) == [first]
    assert '/enroll' not in support.course_lists(client.get('/'))['free_courses']
    with app.app_context():
        section = db.session.get(CourseSection, first)
        section.start_date, section.end_date = (today - datetime.timedelta(days=200),
            today - datetime.timedelta(days=100))
        db.session.commit()
    enroll(client, same)
    assert enrolled_sections(student) == [first, same]
    assert statement(client) == SECOND

def test_sections_of_two_repos_at_once(client, student, course_repo, other_repo):
    """ A student takes at once an indefinite section of a repo and the one of the term of another
    one, in a single card, and chooses which one they see """
    for builder, fields in ((course_repo, support.OPEN_SECTION),
            (other_repo, support.TERM_SECTION)):
        support.enroll(app, student, support.add_section(app, repo_id=builder.repo_id, **fields))
    client.login(student)
    assert statement(client) == SECOND
    assert len(cards(client, 'enrolled_courses')) == 1
    client.post('/section/1/enter')
    assert statement(client) == FIRST

def test_owner_of_a_repo_who_is_a_student(client, other, course_repo, other_repo):
    """ Who has the course in a repo of theirs and takes a section of another one sees it as its
    student, until they choose their repo, whose solutions are of no section """
    section_id = support.add_section(app, repo_id=course_repo.repo_id, number=1)
    support.enroll(app, other, section_id)
    client.login(other)
    own = f'?repo={other_repo.repo_id}'
    assert statement(client) == FIRST
    assert client.get(PROBLEM_URL).text.count('2026b00001') > 0
    page = client.get(PROBLEM_URL + own)
    assert SECOND in page.text and '2026b00001' not in page.text
    assert f'{PROBLEM_URL}{own}' in client.get(COURSE_URL + own).text
    assert '?repo=' not in client.get(COURSE_URL).text
    assert statement(client, f'{PROBLEM_URL}?repo={course_repo.repo_id}') == FIRST
    assert cards(client, 'prepared_courses') == [('amys', COURSE_URL + own)]
    assert cards(client, 'enrolled_courses') == [(None, COURSE_URL)]
