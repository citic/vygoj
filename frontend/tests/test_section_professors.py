""" The professors of a section (#176): all of them manage it with the same permissions, whoever
owns the repo of its course, and nobody else does. The ones who do not own the repo only see the
course in the versions of the sections that they teach, without its last pull nor its drafts, and
only what is of the students of those sections. See "Professors of a section" in design/readme.adoc.
What the units do with the professors is in test_assigned_sections.py """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from test_chosen_version import OTHER_STATEMENT, OTHER_TEST, SEES, grade, notice, run_in
from test_course_views import choices, view_name
from test_courses import SECTION, apply_assessment
from test_page_questions import commit_page, needs_asciidoctor
from test_page_surveys import SURVEY, SURVEY_URL, answer_survey, results_html
from test_section_students import add as add_students
from courses.course_section import CourseSection, Enrollment
from courses.section_assistant import SectionAssistant
from db import db
from users import User

app = conftest.app
COURSE_URL, PROBLEM_URL = '/course/CI0112', '/problem/CI0112/sum'
OLD, LAST = 'Write the sum of two numbers', 'The last statement'
# The last pull: another statement of sum, and echo is a draft
LAST_PULL = { **OTHER_STATEMENT, 'intro/echo/info.json': json.dumps({ 'status': 'draft' }) }

@pytest.fixture(name='people')
def fixture_people(professor, student, make_user, course_repo) -> dict:
    """ prof, who owns the repo of the course, ann and bob, two professors without repos, and the
    students eva and leo. The section 1 is of ann, 2 of prof and ann, and 3 of prof, whose ids are
    their numbers. The three show the first commit, and the repo has another one """
    people = { 'prof': professor, 'eva': student, 'leo': make_user('leo'),
        **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
            for name in ('amy', 'bob') } }
    for number, names in ((1, ('amy',)), (2, ('prof', 'amy')), (3, ('prof',))):
        assert support.add_section(app, number=number, start_date=datetime.date(2026, 1, number),
            manual_enroll=True, professor_ids=[people[name].id for name in names]) == number
    course_repo.commit(LAST_PULL)
    return people

def section(section_id: int) -> CourseSection:
    """ Return the section of the database, inside an application context """
    return db.session.get(CourseSection, section_id)

def update(client, section_id: int):
    """ Show the last version of the course in the section """
    return client.post(f'/section/{section_id}/update', data={ 'confirm': '1' },
        follow_redirects=True)

def labels(client, url: str) -> list:
    """ Return the texts of the buttons that choose a section in the page of the URL """
    return [label for label, *_ in choices(client.get(url))]

# Who manages a section ----------------------------------------------------------------------------

def test_who_manages_each_section(client, people):
    """ Only the professors of a section open its page and send its forms, not the owner of the
    repo of the course if they are not one of them """
    for user_id in (people['eva'].id, people['leo'].id):
        with app.app_context():
            Enrollment.add(section(1), user_id)
    student = f'/student/{people["eva"].id}'
    for name, own in (('prof', { 2, 3 }), ('amy', { 1, 2 }), ('bob', set()), ('eva', set())):
        client.login(people[name])
        for section_id in (1, 2, 3):
            url, allowed = f'/section/{section_id}', section_id in own
            assert (client.get(url).status_code == 200) == allowed, (name, section_id)
            assert (client.get(f'{url}/delete').status_code == 200) == allowed
            for path in ('', '/assessment', '/assessment/use', '/update', '/deadline',
                    '/students', '/assistant', '/archive'):
                status = client.post(f'{url}{path}', data={ 'cancel': '1' }).status_code
                assert (status != 403) == allowed, (name, section_id, path, status)
        status = client.get(f'/section/1{student}').status_code
        assert (status == 200) == (1 in own), name
        client.logout()

def test_any_professor_changes_the_section(client, people, log_events):
    """ The professors of a section change its settings and its version, whoever owns the repo, and
    the page tells them who the others are """
    client.login(people['amy'])
    page = client.get('/section/2').text
    assert 'all of them with the same permissions: Prof, Amy Mora.' in page
    assert 'the same permissions' not in client.get('/section/1').text
    assert client.post('/section/2', data={ **SECTION, 'number': '2',
        'campus_code': '' }).status_code == 302
    text = html.unescape(update(client, 2).text)
    assert 'Section 002 of CI0112 updated.' in text
    # The drafts are only for the owner of the repo
    assert 'draft' not in text
    assert OLD not in client.get(f'{PROBLEM_URL}?section=2').text
    assert client.get('/problem/CI0112/echo?section=2').status_code == 404
    with app.app_context():
        assert section(2).end_date == datetime.date(2026, 11, 28)
        assert section(2).commit == section(2).course.commit != section(1).commit
        assert section(2).professor_ids == [people['prof'].id, people['amy'].id]
    assert log_events('section_update')[0]['user'] == 'amy'
    client.login(people['prof'])
    assert 'a problem that is a draft' in update(client, 3).text

def test_professor_who_offers_a_course(client, people):
    """ Who offers a course is the professor of its new sections, and only its owner offers it """
    client.login(people['prof'])
    data = { **SECTION, 'number': '7 8', 'save': 'Offer' }
    assert client.post(f'{COURSE_URL}/section/new', data=data).status_code == 302
    with app.app_context():
        assert [section(section_id).professor_ids for section_id in (4, 5)] \
            == [[people['prof'].id]] * 2
    client.login(people['amy'])
    assert client.get(f'{COURSE_URL}/section/new').status_code == 403

def test_who_is_not_a_professor_anymore(client, people):
    """ Who loses the role loses the sections, though they stay among their professors """
    with app.app_context():
        db.session.get(User, people['amy'].id).roles = ['student']
        db.session.commit()
    people['amy'].roles = ['student']
    client.login(people['amy'])
    assert client.get('/section/1').status_code == 403
    assert client.get(f'{COURSE_URL}?section=1').status_code == 404

def test_professors_are_not_students_nor_assistants(client, people):
    """ No professor of a section is added to its students nor to its assistants """
    with app.app_context():
        for name in ('prof', 'amy'):
            db.session.get(User, people[name].id).email = f'{name}@example.com'
        db.session.commit()
    client.login(people['prof'])
    text = add_students(client, 2, 'prof@example.com\namy@example.com').text
    assert text.count('they are a professor of the section') == 2
    client.post('/section/2/assistant', data={ 'user': 'amy' })
    assert 'Amy Mora is a professor of the section.' in client.get('/section/2').text
    with app.app_context():
        assert not SectionAssistant.of_section(2) and not CourseSection.student_counts([section(2)])

def test_names_of_the_professors(client, people):
    """ The signature sheets and the copies of the assistants have the names of the professors, in
    their order """
    client.login(people['amy'])
    client.post('/section/2/assistant', data={ 'user': 'leo' })
    with app.app_context():
        assert SectionAssistant.of_section(2)[0].professor_names == 'Prof, Amy Mora'
    sheet = client.get('/section/2/signatures').text
    assert re.search(r'<p class="?professor"?>Section 002 • Prof, Amy Mora', sheet)
    client.login(people['leo'])
    assert 'Taught by: Prof, Amy Mora' in client.get('/user/resume').text

# Which version they see ---------------------------------------------------------------------------

def test_sections_to_choose(client, people, admin):
    """ The owner of the repo and administrators choose the course or any of its sections. The other
    professors, only the ones that they teach, and at first the current one """
    for user in (people['prof'], admin):
        client.login(user)
        assert labels(client, COURSE_URL) == ['Course', '001', '002', '003']
        assert view_name(client.get(COURSE_URL)) == 'Course'
    client.login(people['amy'])
    for query, number in (('', '002'), ('?section=1', '001'), ('?section=3', '002'),
            ('?section=99', '002')):
        response = client.get(f'{COURSE_URL}{query}')
        assert [(label, chosen) for label, _, chosen in choices(response)] \
            == [('001', number == '001'), ('002', number == '002')], query
        assert view_name(response) == f'Student view • Section {number}'
        assert '/section/3' not in response.text
    assert labels(client, '/section/1') == ['001', '002']
    client.login(people['prof'])
    # The owner sees the version of any section, but opens the page of their own ones
    assert labels(client, '/section/2') == ['Course', '002', '003']
    assert 'Switch to the professor view' not in client.get(f'{COURSE_URL}?section=1').text
    assert 'Switch to the professor view' in client.get(f'{COURSE_URL}?section=2').text
    client.login(people['bob'])
    assert client.get(COURSE_URL).status_code == 404

def test_last_pull_is_only_for_the_owner(client, people, course_repo):
    """ Who does not own the repo gets the version of their sections in every request, whatever the
    URL says """
    course_repo.commit({ 'intro/picture/img/a.png': 'last image' })
    image = '/problem/CI0112/picture/files/img/a.png'
    queries = ('', '?section=1', '?section=3', f'?commit={course_repo.head()}')
    client.login(people['amy'])
    for query in queries:
        assert OLD in client.get(f'{PROBLEM_URL}{query}').text
        assert client.get(f'{image}{query}').data == b'\xc2\x89PNG fake image'
    # The section of another professor shows the last pull, whose commit does not open its files
    with app.app_context():
        section(3).commit = section(3).course.commit
        db.session.commit()
    for query in queries:
        assert OLD in client.get(f'{PROBLEM_URL}{query}').text
        assert client.get(f'{image}{query}').data == b'\xc2\x89PNG fake image'
    client.login(people['prof'])
    assert LAST in client.get(PROBLEM_URL).text
    assert client.get(image).data == b'last image'

def test_drafts_are_only_for_the_owner(client, people):
    """ The professors who do not own the repo do not see the drafts of the version of their
    sections, as their students """
    for name in ('prof', 'amy'):
        client.login(people[name])
        update(client, 2)
        page = client.get(f'{COURSE_URL}?section=2').text
        assert ('/problem/CI0112/echo' in page) == (name == 'prof')
        status = 200 if name == 'prof' else 404
        assert client.get('/problem/CI0112/echo?section=2').status_code == status
        page = client.get(f'{PROBLEM_URL}?section=2').text
        assert ('/problem/CI0112/echo' in page) == (name == 'prof')

def test_professor_who_was_a_student(client, people):
    """ Who took the course before sees it as a professor since they teach it """
    support.enroll(app, people['amy'], 3)
    client.login(people['amy'])
    assert view_name(client.get(COURSE_URL)) == 'Student view • Section 002'
    assert client.get('/section/3').status_code == 403

def test_hidden_course(client, people, course_repo):
    """ The professors go on seeing their sections once the repo does not have the course """
    course_repo.commit({ 'vygoj.json': '{}' })
    for name, sections in (('amy', ['001', '002']), ('prof', ['001', '002', '003'])):
        client.login(people[name])
        assert labels(client, COURSE_URL) == sections
        assert client.get('/section/2').status_code == 200

def test_work_in_another_version(client, people, backend):
    """ The solutions of a professor who does not own the repo are the ones of the version that they
    see without choosing, the one of their current section, which the page of another one names """
    assert backend
    client.login(people['amy'])
    assert notice(client, f'{PROBLEM_URL}?section=1') == (
        f'{SEES} The section shows an earlier version of the course.', None)
    run_in(client, 1)
    assert grade(people['amy']) is not None
    update(client, 1)
    text, url = notice(client, f'{PROBLEM_URL}?section=1')
    assert (text, url) == (SEES, PROBLEM_URL)
    assert 'Open the version of section 002' in client.get(f'{PROBLEM_URL}?section=1').text

def test_version_that_judges_in_another_way(client, people, course_repo, backend):
    """ The runs in a section whose version judges the problem in another way than the one of the
    current section do not change the grade of the professor """
    assert backend
    course_repo.commit(OTHER_TEST)
    client.login(people['amy'])
    update(client, 1)
    text, _ = notice(client, f'{PROBLEM_URL}?section=1')
    assert 'The version of section 002 judges this problem in another way' in text
    run_in(client, 1)
    assert grade(people['amy']) is None
    # The owner compares it with the last pull, which the section shows
    client.login(people['prof'])
    assert notice(client, f'{PROBLEM_URL}?section=1') == (SEES, None)

# What they see of the students --------------------------------------------------------------------

@needs_asciidoctor
def test_surveys_of_their_sections(client, people, course_repo):
    """ Each professor sees the results of the surveys in the sections that they teach """
    commit_page(course_repo, 'survey', SURVEY)
    for section_id, student, teacher in ((1, 'eva', 'amy'), (3, 'leo', 'prof')):
        client.login(people[teacher])
        update(client, section_id)
        support.enroll(app, people[student], section_id)
        client.login(people[student])
        answer_survey(client, 'pace', { 'pace': 'Right' })
    names = { name: people[name].fullname for name in ('eva', 'leo') }
    for teacher, seen, unseen, url in (('amy', 'eva', 'leo', f'{SURVEY_URL}?section=1'),
            ('prof', 'leo', 'eva', SURVEY_URL)):
        client.login(people[teacher])
        results = results_html(client.get(url).text)[0]
        assert re.search(r'<code>pace</code>: 1 answer<', results), teacher
        assert names[seen] in results and names[unseen] not in results

def test_pages_of_their_students(client, people):
    """ A professor opens the pages of the students of their sections, not the ones of the other
    sections of the course, also if it is in their repo """
    support.enroll(app, people['eva'], 1)
    support.enroll(app, people['leo'], 3)
    for name, student, status in (('amy', 'eva', 200), ('amy', 'leo', 403), ('prof', 'eva', 403),
            ('prof', 'leo', 200)):
        client.login(people[name])
        assert client.get(f'/user/{people[student].id}').status_code == status, (name, student)

# Home page, schemes, and unit ---------------------------------------------------------------------

def test_home_page(client, people, course_repo):
    """ The home page has the sections of each professor. Only the owner of the repo offers more,
    and sees the card of the last pull """
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': {
        **support.SAMPLE_CATALOG['progra1'], 'title': 'The last title' } }) })
    for name, numbers, title, offers in (('amy', ['001', '002'], 'Programming I', False),
            ('prof', ['002', '003'], 'The last title', True)):
        client.login(people[name])
        page = support.course_lists(client.get('/'))['taught_courses']
        assert re.findall(r'aria-label="Edit section (\d+)"', page) == numbers
        assert title in page and ('/section/new' in page) == offers
    client.login(people['bob'])
    assert 'You do not teach any section yet' in client.get('/').text

def test_schemes_of_their_sections(client, people):
    """ The owner of the repo chooses the schemes with a name of its courses. The others, only the
    ones of the sections that they teach """
    client.login(people['prof'])
    assert apply_assessment(client, 3, name='Of prof').status_code == 302
    client.login(people['amy'])
    assert apply_assessment(client, 1, name='Of ann').status_code == 302
    with app.app_context():
        ids = { number: section(number).assessment_scheme_id for number in (1, 3) }
    for name, seen in (('amy', ['Of ann']), ('prof', ['Of ann', 'Of prof'])):
        client.login(people[name])
        page = client.get('/section/2').text
        assert [scheme for scheme in ('Of ann', 'Of prof') if scheme in page] == seen, name
    client.login(people['amy'])
    assert client.post('/section/2/assessment/use', data={ 'scheme_id': ids[3] }).status_code == 400
    assert client.post('/section/2/assessment/use', data={ 'scheme_id': ids[1] }).status_code == 302

@pytest.mark.usefixtures('people')
def test_sections_of_a_unit(client, admin):
    """ The list of the sections of a unit has every professor of each one, and finds and sorts them
    by their names """
    unit_id = support.add_unit(app, 'Universidad de Costa Rica')
    with app.app_context():
        for number in (1, 2, 3):
            section(number).institution_id = unit_id
        db.session.commit()
    client.login(admin)
    url = f'/admin/units/{unit_id}/sections'
    for query, expected in (('?sort=number', ['Amy Mora', 'Prof, Amy Mora', 'Prof']),
            ('?sort=professor', ['Amy Mora', 'Prof', 'Prof, Amy Mora']),
            ('?q=professor:mora&sort=number', ['Amy Mora', 'Prof, Amy Mora'])):
        assert support.cells(client.get(f'{url}{query}'), 'professor') == expected, query
