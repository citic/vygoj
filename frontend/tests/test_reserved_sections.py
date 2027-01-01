""" The sections of the offers that are reserved for the students of some careers (#260), usually
because their units pay for them: who enrolls in them and who sees why they cannot, the search of
the careers in the form of a section, what the form stores, who may do it, the copy of an offer, and
the import of its sections. See "Reserved sections" in design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from test_free_degree import plain_text
from test_pages import check_page
from test_section_import import confirm, send
from courses.course_section import CourseSection, Enrollment
from db import db
from degrees.degree import Degree
from units.academic_unit import AcademicUnit
from users import User

app = conftest.app
TODAY = datetime.date.today()
DAY = datetime.timedelta(days=1)
# The columns of a file with the reservations
HEADER = 'code\tnumber\treserved\n'
FORM = { 'number': '1', 'virtuality': 'in_person', 'schedule': '', 'room': '', 'in_team': 'y' }
# The ids of the degrees, whose study plans have the same ones
SERVICE, ELECTRICAL, CIVIL, HISTORY = 1, 2, 3, 4

@pytest.fixture(name='school')
def fixture_school(units, make_user) -> dict:
    """ ECCI teaches the service course CI-0202 for two careers of EF, which are the only ones that
    have it. The published offer 1 of its service courses has two sections of it, and the second
    one is reserved for the first career. Return ann, a student of it, ben, one of the other
    career, and dean, who heads ECCI """
    support.add_degree(app, units['ECCI'], code='98', level='service', title='Servicio',
        plans=[{ 'code': '9801', 'start_year': 2017 }])
    for code, title in (('EL', 'Ingeniería Eléctrica'), ('IC', 'Ingeniería Civil'),
            ('HI', 'Historia')):
        support.add_degree(app, units['EF'], code=code, title=title,
            plans=[{ 'code': f'{code}01', 'start_year': 2017 }])
    support.add_plan_courses(app, 1, [('CI-0202', 'Informática', 4, 1)])
    for plan_id in (ELECTRICAL, CIVIL):
        support.add_plan_courses(app, plan_id,
            [('CI-0202', 'Informática', 4, 1, units['ECCI'])])
    support.add_plan_courses(app, HISTORY, [('HI-0101', 'Historia', 4, 1)])
    support.add_offer(app, 1, year=TODAY.year, term='I')
    for number in (1, 2):
        support.add_offered_section(app, 1, 'CI-0202', number=number, start_date=TODAY - DAY,
            end_date=TODAY + 60 * DAY)
    people = { name: make_user(name) for name in ('ann', 'ben', 'dean') }
    support.add_plan_student(app, ELECTRICAL, 'B1', 'Ann', user=people['ann'])
    support.add_plan_student(app, CIVIL, 'B2', 'Ben', user=people['ben'])
    with app.app_context():
        db.session.execute(db.update(CourseSection).values(configured=True))
        AcademicUnit.find(units['ECCI']).head_id = people['dean'].id
        db.session.commit()
    reserve(2, ELECTRICAL)
    return { **people, 'units': units }

@pytest.fixture(name='manager')
def fixture_manager(client, school):
    """ The head of ECCI logged in """
    client.login(school['dean'])
    return client

def reserve(section_id: int, *degree_ids):
    """ Reserve the section for the degrees of the given ids """
    with app.app_context():
        db.session.get(CourseSection, section_id).reserved_degrees = \
            [db.session.get(Degree, degree_id) for degree_id in degree_ids]
        db.session.commit()

def reserved() -> dict:
    """ Return the ids of the degrees that each section is reserved for """
    with app.app_context():
        return { section.id: [degree.id for degree in section.reserved_degrees] for section in
            db.session.scalars(db.select(CourseSection).order_by(CourseSection.id)) }

def search_url(text: str, offer_id: int = 1) -> str:
    """ Return the URL that finds the careers of CI-0202 with the text """
    course_id = support.institution_course_id(app, 'CI-0202')
    return f'/admin/offers/{offer_id}/degrees?course={course_id}&q={text}'

def rows(client) -> dict:
    """ Return the rows of the available sections of the home page, as {id: (whether Enroll is
    enabled, text)} """
    available = support.course_lists(check_page(client, '/'))['available_courses']
    return { int(re.search(r'/section/(\d+)/enroll', row)[1]):
        (not re.search(r'<button[^>]* disabled', row), plain_text(row))
        for row in re.split('<tr', available) if '/enroll' in row }

# Enrollment ---------------------------------------------------------------------------------------

def test_students_of_the_career(client, school):
    """ The students of the career that a section is reserved for enroll in it, or in the ones that
    are for everybody """
    client.login(school['ann'])
    found = rows(client)
    assert [is_enabled for is_enabled, _ in found.values()] == [True, True]
    assert 'Reserved for Ingeniería Eléctrica' in found[2][1]
    assert client.post('/section/2/enroll').location.endswith('/#enrolled_courses')
    with app.app_context():
        assert Enrollment.exists(db.session.get(CourseSection, 2), school['ann'].id)

def test_students_of_other_careers(client, school, log_events):
    """ The other students see the section, with the reason why they cannot enroll, which the server
    also checks """
    client.login(school['ben'])
    found = rows(client)
    assert (found[1][0], found[2][0]) == (True, False)
    response = client.post('/section/2/enroll', follow_redirects=True)
    assert 'Section 002 of CI0202 is reserved for Ingeniería Eléctrica.' in \
        plain_text(response.text)
    assert log_events('course_enroll_failed')[-1]['data'] == { 'section_id': 2,
        'obstacle': 'reserved' }
    reserve(2, ELECTRICAL, CIVIL)
    assert rows(client)[2][0]
    assert client.post('/section/2/enroll').location.endswith('/#enrolled_courses')

def test_professors_add_any_student(client, school, professor):
    """ The professor of a reserved section adds any student with their list """
    with app.app_context():
        section = db.session.get(CourseSection, 2)
        section.professor_ids, section.manual_enroll = [professor.id], True
        db.session.get(User, school['ben'].id).email = 'ben@example.com'
        db.session.commit()
    client.login(professor)
    assert 'reserved for Ingeniería Eléctrica: only its students enroll' in \
        plain_text(client.get('/section/2').text)
    client.post('/section/2/students', data={ 'emails': 'ben@example.com' })
    with app.app_context():
        assert Enrollment.exists(db.session.get(CourseSection, 2), school['ben'].id)

def test_everybody_sees_the_reservation(client, school):
    """ The reservation is public, as the offer """
    page = plain_text(client.get(f'/unit/{school["units"]["ECCI"]}?offer=1').text)
    assert 'Reserved for Ingeniería Eléctrica' in page

# Form of a section --------------------------------------------------------------------------------

@pytest.mark.parametrize('text, found', [('ing', [ELECTRICAL, CIVIL]), ('electrica', [ELECTRICAL]),
    ('ing civ', [CIVIL]), ('EL', [ELECTRICAL]), ('ic', [CIVIL, ELECTRICAL]), ('historia', []),
    ('zz', [])])
def test_search(manager, text, found):
    """ The field finds the careers that have the course by their names or codes, without regard to
    case nor accents, first the one with the code, and no other one """
    response = manager.get(search_url(text))
    assert [degree['id'] for degree in response.json['degrees']] == found
    assert response.json['more'] is False
    for degree in response.json['degrees']:
        assert degree.keys() == { 'id', 'name', 'place' }

def test_who_searches(client, school):
    """ Only who changes the offer finds the careers, of a course of it """
    for name, status in ((None, 403), ('ann', 403), ('dean', 200)):
        if name:
            client.login(school[name])
        assert client.get(search_url('ing')).status_code == status, name
    assert client.get('/admin/offers/1/degrees?course=9999&q=ing').status_code == 404
    assert client.get('/admin/offers/9/degrees?course=1&q=ing').status_code == 404

def test_store(manager, school, log_events):
    """ The form stores the careers, and takes them away. Its button has the ones of the section """
    url = '/admin/offers/1/sections/1'
    response = manager.post(url, data={ **FORM, 'degree_ids': [ELECTRICAL, CIVIL] })
    assert response.status_code == 200, response.text
    assert reserved() == { 1: [ELECTRICAL, CIVIL], 2: [ELECTRICAL] }
    assert log_events('offered_section')[-1]['data']['changes']['reserved_degree_ids'] == \
        [[], [ELECTRICAL, CIVIL]]
    page = manager.get(f'/unit/{school["units"]["ECCI"]}?offer=1').text
    shown = [json.loads(html.unescape(text))
        for text in re.findall(r"data-degrees='([^']*)'", page)]
    assert ['EL Ingeniería Eléctrica', 'IC Ingeniería Civil'] in \
        [[degree['name'] for degree in degrees] for degrees in shown]
    assert manager.post(url, data=FORM).status_code == 200
    assert reserved() == { 1: [], 2: [ELECTRICAL] }

@pytest.mark.parametrize('degree_ids', [[HISTORY], [SERVICE], [9999], [CIVIL, CIVIL],
    list(range(1, 12))])
def test_degrees_that_are_not_stored(manager, degree_ids):
    """ A section is reserved only for the careers that have its course, once each """
    response = manager.post('/admin/offers/1/sections/1', data={ **FORM, 'degree_ids': degree_ids })
    assert response.status_code == 400 and list(response.json['errors']) == ['degree_ids']
    assert reserved()[1] == []

def test_career_that_leaves_the_course(manager):
    """ A career that no longer has the course stays in the section, but does not come back """
    with app.app_context():
        db.session.execute(db.text(f'DELETE FROM plan_courses WHERE plan_id = {ELECTRICAL}'))
        db.session.commit()
    data = { **FORM, 'number': '2', 'degree_ids': [ELECTRICAL] }
    assert manager.post('/admin/offers/1/sections/2', data=data).status_code == 200
    assert manager.post('/admin/offers/1/sections/2', data={ **data, 'degree_ids': [] }) \
        .status_code == 200
    assert manager.post('/admin/offers/1/sections/2', data=data).status_code == 400

def test_complementary_sections_are_not_reserved(manager, school):
    """ The sections of no career have neither the field nor reservations """
    plan_id = support.add_degree(app, school['units']['ECCI'], code='97', level='complementary',
        title='x', plans=[{ 'code': '01', 'start_year': 2017 }]) and 5
    support.add_plan_courses(app, plan_id, [('CO-1', 'Oratoria', 0, 1)])
    offer_id = support.add_offer(app, plan_id, year=TODAY.year, term='I')
    support.add_offered_section(app, offer_id, 'CO-1', number=999)
    page = manager.get(f'/unit/{school["units"]["ECCI"]}?offer={offer_id}').text
    assert 'offered_section_form' in page and 'degrees_field' not in page
    response = manager.post(f'/admin/offers/{offer_id}/sections/3', data={ **FORM,
        'number': '999', 'degree_ids': [ELECTRICAL] })
    assert response.status_code == 400 and reserved()[3] == []

def test_deleted_degree(school):
    """ The reservations go away with their degree """
    assert school
    with app.app_context():
        db.session.execute(db.text('DELETE FROM plan_students'))
        db.session.delete(db.session.get(Degree, ELECTRICAL))
        db.session.commit()
    assert reserved() == { 1: [], 2: [] }

# Copy and import ----------------------------------------------------------------------------------

def test_copy(manager):
    """ The copy of an offer keeps the reservations """
    response = manager.post('/admin/offers/1/copy', data={ 'year': str(TODAY.year + 1), 'term': 'I',
        'duration': 'semester', 'weeks': '16', 'start_date': '' })
    assert response.status_code == 200, response.text
    assert list(reserved().values()) == [[], [ELECTRICAL], [], [ELECTRICAL]]

def test_import(manager):
    """ The file tells the careers by their codes. An empty cell changes nothing """
    page = send(manager, HEADER + 'CI-0202\t1\tic; EL\nCI-0202\t2\t\nCI-0202\t3\tEL\n')
    assert support.cells(page, 'reserved') == ['Ingeniería Eléctrica, Ingeniería Civil',
        'Ingeniería Eléctrica', 'Ingeniería Eléctrica']
    confirm(manager, page)
    assert reserved() == { 1: [ELECTRICAL, CIVIL], 2: [ELECTRICAL], 3: [ELECTRICAL] }

@pytest.mark.parametrize('text, error', [
    ('HI', 'no degree with the course in its study plan has these codes: HI'),
    ('EL; XX; YY', 'has these codes: XX, YY'),
    ('; '.join(f'X{number}' for number in range(11)), 'reserved for at most 10 degrees')])
def test_import_of_unknown_careers(manager, text, error):
    """ A code that is not of a career with the course rejects the file, since the section would be
    for everybody """
    page = send(manager, f'{HEADER}CI-0202\t1\t{text}\nCI-0202\t3\tEL\n')
    assert error in html.unescape(page.text) and 'file has errors' in page.text
    assert reserved() == { 1: [], 2: [ELECTRICAL] }

def test_import_without_reservations(manager):
    """ The page of the file has no column for them if no section has any """
    reserve(2)
    page = send(manager, 'code\tnumber\nCI-0202\t1\n')
    assert page.status_code == 200 and 'Reserved for' not in page.text
