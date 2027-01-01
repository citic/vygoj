""" The permission of who coordinates a course to see the grades of the sections that others teach
(#255): the institution enables it, who names the coordinator gives it, the page with the grades
has neither the emails of the students nor links to their work, it ends with the coordination and
with the section, each visit is logged, and the professors and students of the section know it. See
"Grades for who coordinates a course" in design/readme.adoc """
import datetime
import html

import pytest

import conftest
import support
from test_concept_map import commit_concepts
from test_courses import section_progress, selected_tab
from test_pages import check_page
from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
from db import db
from offers.teaching_team import TeachingTeam
from units.academic_unit import AcademicUnit
from users import Progress, User

app = conftest.app
CODE = f'{support.NEXT_YEAR}a00001'
GRADES = '/section/1/grades'
# What the notices for the professors and for the students of a section have in common
NOTICE = ', who coordinates the course, also sees the grades'
STUDENT_NOTICE = ', who coordinates the course.'
BOX = 'Sees the grades of the sections that others teach'
EMAIL = 'sam@student.example.org'

@pytest.fixture(name='people')
def fixture_people(make_user, professor, course_repo) -> dict:
    """ The sections of support.add_team_sections(), 1 of ann, and 2 and 3 of bob, whose course
    prof coordinates, with the repo of prof, whose problem sum cites concepts. The section 1 has a
    student, whose username is their email, with 80 in the problem sum. dean heads the school, and
    rector the institution """
    commit_concepts(course_repo)
    names = { 'ann': 'professor', 'bob': 'professor', 'dean': 'staff', 'rector': 'staff' }
    people = { 'prof': professor, 'student': make_user(EMAIL, fullname='Sam Student'),
        **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=(role,))
            for name, role in names.items() } }
    support.add_team_sections(app, professor, people['ann'], people['bob'])
    support.enroll(app, people['student'], 1)
    with app.app_context():
        db.session.add(Progress(user_id=people['student'].id, course='CI0112', section_code=CODE,
            evaluation='sum', grade=80))
        for unit_id, name in ((1, 'rector'), (2, 'dean')):
            db.session.get(AcademicUnit, unit_id).head_id = people[name].id
        course = db.session.get(RepoCourse, 1)
        for section in db.session.scalars(db.select(CourseSection)).all():
            section.course, section.commit, section.configured = course, course.commit, True
        db.session.commit()
    return people

def permit(institution: bool = True, team: bool = True):
    """ Make the institution allow the permission, and give it to the coordinator """
    with app.app_context():
        db.session.get(AcademicUnit, 1).coordinators_see_grades = institution
        db.session.scalar(db.select(TeachingTeam)).sees_grades = team
        db.session.commit()

def permission() -> tuple:
    """ Return the username of the coordinator and whether they have the permission """
    with app.app_context():
        team = db.session.scalar(db.select(TeachingTeam))
        return team.coordinator and team.coordinator.username, team.sees_grades

def name_coordinator(client, user, **fields):
    """ Send the form that names the coordinator of CI-0112 in the offer """
    course_id = support.institution_course_id(app, 'CI-0112')
    return client.post(f'/admin/offers/1/courses/{course_id}/coordinator',
        data={ 'coordinator_id': str(user.id), **fields })

def text_of(response) -> str:
    """ Return the page with its characters as the user reads them """
    return html.unescape(response.text)

# Grades -------------------------------------------------------------------------------------------

def test_grades_of_a_section(client, people, log_events):
    """ The coordinator with the permission asks for the grades of a section that they do not teach.
    The page has the names and the grades of its students, but not their usernames, which may be
    their emails, nor their ids, and each visit is logged, but not the ones of the settings """
    permit()
    client.login(people['prof'])
    page = check_page(client, '/section/1')
    assert f'href="{GRADES}"' in page.text or f'href={GRADES}' in page.text
    assert 'data-progress' not in page.text and 'Sam Student' not in text_of(page)
    assert log_events('grades_view') == []
    page = check_page(client, GRADES)
    assert selected_tab(page) == 'exercises'
    assert section_progress(page)['students'] == [{ 'username': 'Sam Student', 'fullname': '',
        'grades': { 'sum': 80 } }]
    concepts = section_progress(page, 'concepts')
    assert concepts['students'] == [{ 'username': 'Sam Student', 'fullname': '', 'grades': {} }]
    # The repo is theirs, so they see the contents
    assert concepts['materials']['sum']['url'].startswith('/problem/CI0112/sum')
    for hidden in (EMAIL, 'students_tab', f'/student/{people["student"].id}', 'id="assistants"',
            'id=assistants'):
        assert hidden not in text_of(page), hidden
    # They assess nothing, so the table does not get the token of the page
    assert 'data-csrf-token' not in page.text[page.text.index('data-kind'):]
    assert page.headers['Cache-Control'] == 'no-store'
    events = log_events('grades_view')
    assert [(event['course'], event['section_code'], event['data']) for event in events] == [
        ('CI0112', CODE, { 'section_id': 1, 'team_code': f'UCR-CI0112-{support.NEXT_YEAR}a' })]

def test_grades_without_names_nor_contents(client, people):
    """ A student without a name has a number, since their username may be their email, and a
    coordinator who does not see the contents of the course gets no links to them """
    permit()
    with app.app_context():
        db.session.get(User, people['student'].id).fullname = ''
        db.session.scalar(db.select(TeachingTeam)).coordinator_id = people['bob'].id
        db.session.commit()
    # bob sees the contents of the course only in the sections that they teach, 2 and 3
    client.login(people['bob'])
    page = check_page(client, GRADES)
    assert section_progress(page)['students'][0]['username'] == 'Student 1'
    assert EMAIL not in text_of(page)
    assert section_progress(page, 'concepts')['materials']['sum'] == { 'number': '1.1',
        'title': 'Sum of two numbers', 'draft': False }

@pytest.mark.parametrize(('institution', 'team'), [(False, False), (True, False), (False, True)])
def test_without_permission(client, people, log_events, institution, team):
    """ The coordinator sees no grades unless both the institution and the unit let them: the page
    of the grades goes to the one of the section, which does not link it """
    permit(institution, team)
    client.login(people['prof'])
    response = client.get(GRADES)
    assert (response.status_code, response.headers['Location']) == (302, '/section/1')
    assert GRADES not in client.get('/section/1').text
    client.login(people['ann'])
    assert NOTICE not in text_of(client.get('/section/1'))
    assert log_events('grades_view') == []

def test_archived_section(client, people):
    """ The permission ends when the section is archived, and goes on in the others """
    permit()
    with app.app_context():
        db.session.get(CourseSection, 1).archive_date = datetime.date(2020, 1, 1)
        db.session.commit()
    client.login(people['prof'])
    assert client.get(GRADES).status_code == 302
    assert client.get('/section/2/grades').status_code == 200
    client.login(people['ann'])
    assert NOTICE not in text_of(client.get('/section/1'))

def test_who_opens_the_grades(client, people, admin):
    """ The professors of the section go to its page, which has them. Nobody else opens the ones of
    the coordinator: neither the other professors, the student, who heads the units, nor an
    administrator. The permission opens no other page with data of the students """
    permit()
    client.login(people['ann'])
    assert client.get(GRADES).headers['Location'] == '/section/1'
    for user in ('bob', 'student', 'dean', 'rector'):
        client.login(people[user])
        assert client.get(GRADES).status_code == 403, user
    client.login(admin)
    assert client.get(GRADES).status_code == 403
    client.login(people['prof'])
    student = people['student'].id
    for url in (f'/section/1/student/{student}', f'/section/1/student/{student}/problem/sum',
            '/section/1/signatures', f'/user/{student}'):
        assert client.get(url).status_code == 403, url
    for url in (f'/section/1/student/{student}/concept/loop/new', '/section/1/students'):
        assert client.post(url).status_code in (403, 404), url

def test_notices(client, people):
    """ The professors and the students of a section read who else sees the grades, but not the ones
    of a section that the coordinator teaches """
    permit()
    client.login(people['ann'])
    with app.app_context():
        name = db.session.get(User, people['prof'].id).fullname
    pages = [('ann', '/section/1', NOTICE), ('student', '/course/CI0112', STUDENT_NOTICE)]
    for user, url, notice in pages:
        client.login(people[user])
        assert f'{name}{notice}' in text_of(check_page(client, url)), user
    support.add_team(app, 'CI-0112', people['ann'])
    for user, url, notice in pages:
        client.login(people[user])
        assert notice not in text_of(client.get(url)), user

# Permission ---------------------------------------------------------------------------------------

def test_give_the_permission(client, people, log_events):
    """ Who names the coordinator gives and takes the permission, which another coordinator does
    not take without the box, nor nobody """
    permit(team=False)
    client.login(people['dean'])
    assert BOX in client.get('/unit/2?offer=1').text
    steps = [({ 'sees_grades': 'y' }, 'prof', True), ({}, 'prof', False),
        ({ 'sees_grades': 'y' }, 'ann', True), ({}, 'bob', False),
        ({ 'sees_grades': 'y' }, 'bob', True),
        ({ 'sees_grades': 'y', 'remove_coordinator': 'y' }, None, False)]
    for fields, name, sees in steps:
        user = people[name or 'bob']
        assert name_coordinator(client, user, **fields).status_code == 200
        assert permission() == (name, sees), fields
    changes = [event['data']['changes'] for event in log_events('teaching_team')]
    assert changes[0] == { 'sees_grades': [False, True] }
    assert changes[2] == { 'coordinator_user_id': [people['prof'].id, people['ann'].id],
        'sees_grades': [False, True] }
    assert changes[-1] == { 'coordinator_user_id': [people['bob'].id, None],
        'sees_grades': [True, False] }

def test_institution_without_the_permission(client, people):
    """ Without the permission of the institution, the form of the coordinator has no box, and a
    request cannot give it. The coordinator keeps the one that they had, for when the institution
    allows it again, but another one does not take it """
    permit(institution=False, team=False)
    client.login(people['dean'])
    assert BOX not in client.get('/unit/2?offer=1').text
    assert name_coordinator(client, people['prof'], sees_grades='y').status_code == 200
    assert permission() == ('prof', False)
    permit(institution=False)
    assert name_coordinator(client, people['prof']).status_code == 200
    assert permission() == ('prof', True)
    assert name_coordinator(client, people['ann'], sees_grades='y').status_code == 200
    assert permission() == ('ann', False)

def test_institution_allows_it(client, people, admin, log_events):
    """ The head of the institution and the administrators let its coordinators see grades, in its
    form, which the ones of the units inside it do not have """
    form = { 'name': 'Universidad de Costa Rica', 'acronym': 'UCR', 'institution_type': 'public',
        'head': 'rector', 'campus_code': '' }
    for user, value in (('rector', True), (None, False)):
        client.login(people[user] if user else admin)
        assert 'coordinators_see_grades' in client.get('/unit/1').text
        fields = { 'coordinators_see_grades': 'y' } if value else {}
        assert client.post('/unit/1', data={ **form, **fields }).status_code == 302
        with app.app_context():
            assert db.session.get(AcademicUnit, 1).coordinators_see_grades is value
    assert [event['data']['changes']['coordinators_see_grades']
        for event in log_events('academic_unit')] == [[False, True], [True, False]]
    assert 'coordinators_see_grades' not in client.get('/unit/2').text
    response = client.post('/unit/2', data={ 'name': 'Escuela de Computación',
        'parent_id': '1', 'campus_code': '', 'coordinators_see_grades': 'y' })
    assert response.status_code == 302
    with app.app_context():
        assert not db.session.get(AcademicUnit, 2).coordinators_see_grades

def test_copy_without_the_permission(client, people):
    """ The copy of an offer to another term takes the coordinator, but not their permission """
    permit()
    client.login(people['dean'])
    response = client.post('/admin/offers/1/copy', data={ 'year': str(support.NEXT_YEAR),
        'term': 'II', 'start_date': f'{support.NEXT_YEAR}-08-10', 'duration': 'semester',
        'weeks': '16' })
    assert response.status_code == 200, response.text
    with app.app_context():
        teams = db.session.scalars(db.select(TeachingTeam).order_by(TeachingTeam.id)).all()
        assert [(team.term, team.coordinator_id, team.sees_grades) for team in teams] == [
            ('I', people['prof'].id, True), ('II', people['prof'].id, False)]
