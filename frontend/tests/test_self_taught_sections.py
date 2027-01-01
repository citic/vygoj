""" The sections of the free courses without a professor, whose students learn by themselves (#253):
how they start, who coordinates their course, who configures them with their password without seeing
their students, and what the pages tell about them. See "Sections without a professor" in
design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection
from db import db
from users import Progress

app = conftest.app

# The settings that the coordinator saves
FORM = { 'duration': 'indefinite', 'start_date': '2026-01-01', 'modality': 'self_paced',
    'self_enroll': 'y', 'password': '', 'cost': '0', 'currency': 'USD', 'course_id': '1',
    'share_period': 'y', 'save': 'Save' }
SECTION = { 'virtuality': 'virtual', 'in_team': 'y' }

@pytest.fixture(name='people')
def fixture_people(units, make_user, professor, course_repo) -> dict:
    """ ECCI has a permanent offer of its free courses, with CI-0112, which prof coordinates, who
    has a repo with it, and PY-1, which nobody does. Return prof, ann, another professor, and a
    student """
    assert course_repo
    support.add_degree(app, units['ECCI'], code='420799', level='free', title='Free',
        plans=[{ 'code': '42079901', 'start_year': 2020 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, None),
        ('PY-1', 'Python', 0, None)])
    support.add_offer(app, 1, year=0, term='', duration='indefinite')
    support.add_team(app, 'CI-0112', professor, year=0, term='', kind='free')
    return { 'prof': professor, 'ann': make_user('ann', fullname='Ann Mora',
        roles=('professor',)), 'student': make_user('student', fullname='Sam Student') }

@pytest.fixture(name='manager')
def fixture_manager(client, admin, people):
    """ The administrator logged in, who manages the unit """
    assert people
    client.login(admin)
    return client

@pytest.fixture(name='coordinator')
def fixture_coordinator(client, people):
    """ The coordinator logged in, with the section 1 of their course, without a professor """
    support.add_offered_section(app, 1, 'CI-0112', number=999)
    client.login(people['prof'])
    return client

def add_section(client, code: str, number: int, *professors):
    """ Add a section to the offer with the form of the unit """
    course_id = support.institution_course_id(app, code)
    return client.post(f'/admin/offers/1/courses/{course_id}/sections/new', data={ **SECTION,
        'number': str(number), 'professor_ids': [professor.id for professor in professors] })

def stored(*names) -> list:
    """ Return the values of the given names of the sections (support.section_values()) """
    return support.section_values(app, *names)

def weights() -> list:
    """ Return the weights of the exercises and concepts of the scheme of each section """
    with app.app_context():
        return [tuple(component.weight for component in section.assessment_scheme.components)
            for section in db.session.scalars(db.select(CourseSection).order_by(CourseSection.id))]

def text(response) -> str:
    """ Return the texts of the page, without elements """
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]*>', ' ', response.text)))

# Offer of the unit --------------------------------------------------------------------------------

def test_first_modality(manager, people):
    """ A free section starts self-paced without a professor, and regular with one, also when the
    unit changes them, but not once somebody configured it, or another one of its team """
    ann = people['ann']
    add_section(manager, 'PY-1', 999)
    add_section(manager, 'PY-1', 998, ann)
    assert stored('modality') == ['self_paced', 'regular']
    for section_id, number, ids in ((1, '999', [ann.id]), (2, '998', [])):
        response = manager.post(f'/admin/offers/1/sections/{section_id}', data={ **SECTION,
            'number': number, 'professor_ids': ids })
        assert response.status_code == 200
    assert stored('modality') == ['regular', 'self_paced']
    with app.app_context():
        for section in db.session.scalars(db.select(CourseSection)):
            section.modality, section.configured = 'adaptive', section.id == 1
        db.session.commit()
    # The professors of a configured section are removed after a question
    manager.post('/admin/offers/1/sections/1', data={ **SECTION, 'number': '999', 'remove': '1' })
    assert stored('modality') == ['adaptive', 'adaptive']
    # Nobody coordinates the course, so the other section starts again alone
    manager.post('/admin/offers/1/sections/2', data={ **SECTION, 'number': '998',
        'professor_ids': [ann.id] })
    assert stored('modality', 'professor_ids') == [('adaptive', []), ('regular', [ann.id])]

def test_import_and_copy(manager, people):
    """ The sections of a file and of the copy of an offer start in the same way """
    support.add_offered_section(app, 1, 'PY-1', number=1, modality='self_paced')
    page = manager.post('/admin/offers/1/import', data={ 'confirm': '1', 'text':
        'code,number,professors\nPY-1,1,Ann Mora\nPY-1,2,\nPY-1,3,Ann Mora\n' })
    assert page.status_code == 302
    assert stored('number', 'modality') == [(1, 'regular'), (2, 'self_paced'), (3, 'regular')]
    data = { 'year': '2027', 'term': 'I', 'duration': 'monthly' }
    assert manager.post('/admin/offers/1/copy', data=data).status_code == 200
    assert stored('modality')[3:] == ['regular', 'self_paced', 'regular']
    assert people and stored('kind') == ['free'] * 6

def test_sections_that_nobody_configures(manager, people, units):
    """ The offer tells who manages the unit which courses have sections without a professor and
    nobody who coordinates them. The others see that the section has none """
    url = f'/unit/{units["ECCI"]}?offer=1'
    warning = 'Nobody can configure the sections without a professor of PY-1, and'
    response = add_section(manager, 'CI-0112', 999)
    assert 'Nobody can configure' not in text(response)
    response = add_section(manager, 'PY-1', 999)
    assert warning in text(response) and support.cells(response, 'section_professors') \
        == ['Without a professor'] * 2
    assert warning in text(manager.get(url))
    manager.login(people['student'])
    page = manager.get(url)
    assert 'Without a professor' in page.text and 'Nobody can configure' not in page.text
    support.add_team(app, 'PY-1', people['ann'], year=0, term='', kind='free')
    manager.login(people['prof'])
    assert 'Nobody can configure' not in manager.get(url).text

# Coordinator --------------------------------------------------------------------------------------

def test_configure(coordinator, people, log_events):
    """ Who coordinates the course configures the section with its repo, whose exercises are all
    the grade, since nobody assesses its concepts, and students enroll in it by themselves """
    page = coordinator.get('/section/1')
    assert 'Without a professor' in text(page) and 'Professors:' not in text(page)
    assert coordinator.post('/section/1', data=FORM).status_code == 302
    assert stored('configured', 'modality', 'year', 'weeks') == [(True, 'self_paced', 0, None)]
    assert weights() == [(100, 0)]
    assert log_events('section_edit')[0]['data']['team_code'] == 'UCR-CI0112-0000x-free'
    assert support.cells(coordinator.get('/'), 'professors') == ['Without a professor']
    coordinator.login(people['student'])
    assert coordinator.post('/section/1/enroll').status_code == 302
    with app.app_context():
        db.session.add(Progress(user_id=people['student'].id, course='CI0112',
            section_code='0000x00999', evaluation='sum', grade=100))
        db.session.commit()
    page = coordinator.get('/course/CI0112')
    assert page.status_code == 200 and 'Exercises (100%)' in text(page)

def test_students_are_not_shown(coordinator, people):
    """ The coordinator sees neither the students of the section nor their grades """
    coordinator.post('/section/1', data=FORM)
    support.enroll(app, people['student'], 1)
    page = coordinator.get('/section/1')
    assert page.status_code == 200
    for hidden in ('Sam Student', 'students_tab', 'exercises_tab', 'id="assistants"'):
        assert hidden not in page.text, hidden
    student = people['student'].id
    for url in (f'/section/1/student/{student}', '/section/1/signatures',
            f'/section/1/student/{student}/problem/sum'):
        assert coordinator.get(url).status_code == 403, url
    assert coordinator.post('/section/1/students').status_code in (403, 404)

def test_password(coordinator, people, log_events):
    """ The coordinator sees and chooses the password of a section without a professor, which no
    log has. Once the unit assigns one, only they see it """
    assert coordinator.post('/section/1', data={ **FORM, 'password': 'secret' }).status_code == 302
    assert stored('password') == ['secret']
    page = coordinator.get('/section/1')
    assert 'secret' in page.text and page.headers['Cache-Control'] == 'no-store'
    assert 'secret' not in str(log_events('section_edit'))
    with app.app_context():
        CourseSection.find(1).professor_ids = [people['ann'].id]
        db.session.commit()
    page = coordinator.get('/section/1')
    assert 'secret' not in page.text and 'name="password"' not in page.text
    assert coordinator.post('/section/1', data={ **FORM, 'password': 'x' }).status_code == 302
    assert stored('password') == ['secret']
    coordinator.login(people['ann'])
    assert 'secret' in coordinator.get('/section/1').text

def test_nobody_adds_the_students(coordinator, people):
    """ The students of a section without a professor only enroll by themselves, unless another
    section of its team has one, who adds theirs """
    manual = { **FORM, 'self_enroll': None, 'manual_enroll': 'y' }
    manual = { name: value for name, value in manual.items() if value is not None }
    response = coordinator.post('/section/1', data=manual)
    assert response.status_code == 200 and 'nobody adds the students' in text(response)
    assert stored('configured') == [False]
    support.add_offered_section(app, 1, 'CI-0112', [people['ann']], number=998)
    assert 'they only enroll by themselves' in text(coordinator.get('/section/1'))
    assert coordinator.post('/section/1', data=manual).status_code == 302
    assert stored('manual_enroll', 'self_enroll') == [(True, False)] * 2

def test_assessment_of_a_mixed_team(coordinator, people):
    """ The sections of a team with and without a professor start with other weights, and the
    Assessment tab tells which ones only get a grade from the exercises """
    support.add_offered_section(app, 1, 'CI-0112', [people['ann']], number=998)
    assert coordinator.post('/section/1', data=FORM).status_code == 302
    assert weights() == [(100, 0), (40, 60)]
    note = 'Section 999 has no professor, so nobody assesses its concepts'
    for section_id in (1, 2):
        assert note in text(coordinator.get(f'/section/{section_id}'))
    coordinator.login(people['ann'])
    page = coordinator.get('/section/2')
    assert page.status_code == 200 and note not in text(page)

def test_new_section_of_a_configured_team(coordinator, people, admin):
    """ A section that the unit adds later takes the settings and repo of its team, and its own
    weights while the coordinator does not apply an assessment to all of them """
    assert coordinator.post('/section/1', data={ **FORM, 'modality': 'adaptive' }).status_code \
        == 302
    coordinator.login(admin)
    assert add_section(coordinator, 'CI-0112', 998, people['ann']).status_code == 200
    assert add_section(coordinator, 'CI-0112', 997).status_code == 200
    assert stored('modality', 'course_id') == [('adaptive', 1)] * 3
    assert weights() == [(100, 0), (40, 60), (100, 0)]

def test_regular_sections(manager, people, units):
    """ The sections of the degrees without a professor wait for one: they start regular, with the
    weights of their course, and have no password, since the study plans tell who enrolls """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, 1)])
    support.add_offer(app, 2, start_date=datetime.date(2027, 3, 8), weeks=16)
    support.add_team(app, 'CI-0112', people['prof'], year=2027)
    course_id = support.institution_course_id(app, 'CI-0112')
    response = manager.post(f'/admin/offers/2/courses/{course_id}/sections/new',
        data={ **SECTION, 'number': '1' })
    assert support.cells(response, 'section_professors') == ['To be assigned']
    assert stored('modality') == ['regular']
    manager.login(people['prof'])
    data = { **FORM, 'duration': 'semester', 'weeks': '16', 'start_date': '2027-03-08',
        'modality': 'regular', 'password': 'secret', 'self_enroll': '', 'manual_enroll': 'y' }
    del data['self_enroll']
    assert manager.post('/section/1', data=data).status_code == 302
    assert stored('password', 'manual_enroll') == [(None, True)] and weights() == [(40, 60)]
    assert 'has no professor' not in text(manager.get('/section/1'))
