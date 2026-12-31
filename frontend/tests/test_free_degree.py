""" The free courses of the academic units (#253): the degree that every unit has for them, stored
with its first study plan and deleted with the last one, its code, which comes from the one of the
unit, who sees it, and its plans, with levels instead of terms, and without slots nor emphases. See
"Free courses" in design/readme.adoc """
import html
import io
import json
import re

import pytest

import conftest
import support
from courses.section_calendar import today
from db import db
from degrees.degree import Degree, StudyPlan
from degrees.unit_degree import unit_degree_code
from units.academic_unit import MAX_ACRONYM_LENGTH, AcademicUnit

app = conftest.app

TITLE = 'Open courses of Escuela de Computación'
FREE = { 'code': '420799', 'level': 'free', 'title': TITLE }
PLAN = { 'code': '42079901', 'title': '', 'start_year': '2026', 'start_term': '' }
# A series of two courses, and another one by itself
COURSES = [('PY-1', 'Introducción a Python', 0, 1), ('PY-2', 'Python avanzado', 0, 2),
    ('OCI', 'Olimpiada', 0, None)]

@pytest.fixture(name='school')
def fixture_school(units) -> int:
    """ The id of ECCI, whose code is 4207 """
    with app.app_context():
        AcademicUnit.find(units['ECCI']).code = '4207'
        db.session.commit()
    return units['ECCI']

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='plan_id')
def fixture_plan_id(school) -> int:
    """ A study plan in force of the free courses of the school, whose id is 1, with courses """
    support.add_degree(app, school, plans=[{ 'code': '42079901', 'start_year': 2020 }], **FREE)
    support.add_plan_courses(app, 1, COURSES)
    support.set_requisites(app, 1, { 'PY-2': ('PY-1', '') })
    return 1

def plans_url(unit_id: int) -> str:
    """ Return the URL that adds a plan to the free courses of the unit """
    return f'/admin/units/{unit_id}/free-plans/new'

def stored() -> dict:
    """ Return the degrees of the database with the codes of their plans, as {(code, level):
    [code]} """
    with app.app_context():
        return { (degree.code, degree.level): sorted(plan.code for plan in degree.plans)
            for degree in db.session.scalars(db.select(Degree)) }

def suggested(page: str, unit_id: int) -> dict:
    """ Return what the button that adds a plan to the free courses of the unit suggests """
    button = re.search(f'data-url="?{plans_url(unit_id)}"? data-values=\'([^\']*)\'', page)
    return json.loads(html.unescape(button[1]))

def plain_text(page: str) -> str:
    """ Return the texts of the page, without its tags """
    return ' '.join(html.unescape(re.sub('<[^>]*>', '', page)).split())

# Degree -------------------------------------------------------------------------------------------

def test_degree_before_its_plans(client, admin, school, units):
    """ Who manages a unit sees the degree of its free courses, the last one, without buttons that
    change it, and nothing stores it. The others do not see it """
    support.add_degree(app, school, level='doctorate', code='1')
    url = f'/unit/{school}'
    assert '420799' not in client.get(url).text
    client.login(admin)
    page = client.get(url).text
    assert '420799 Open courses Open courses' in plain_text(page)
    assert page.index('degree_1') < page.index('degree_free')
    with app.app_context():
        year = today().year
    assert suggested(page, school) == { 'code': '42079901', 'start_year': year }
    row = page[page.index('degree_free'):page.index('</tr>', page.index('degree_free'))]
    assert row.count('open_form') == 1 and 'delete_form' not in row
    assert stored() == { ('1', 'doctorate'): [] }
    # Any unit has it, also an institution
    assert 'UCR99' in client.get(f'/unit/{units["UCR"]}').text

def test_first_and_last_plan(manager, school, log_events):
    """ The first plan stores the degree, with a code and a title in the language of the user, and
    the last one deletes it, both logged """
    response = manager.post(plans_url(school), data=PLAN)
    assert response.status_code == 200 and 'degree_free' not in response.text
    assert stored() == { ('420799', 'free'): ['42079901'] }
    assert suggested(response.text, school)['code'] == '42079902'
    assert manager.post(plans_url(school), data={ **PLAN, 'code': '42079902' }).status_code == 200
    assert stored() == { ('420799', 'free'): ['42079901', '42079902'] }
    assert manager.post('/admin/plans/1/delete').status_code == 302
    assert stored() == { ('420799', 'free'): ['42079902'] }
    assert manager.post('/admin/plans/2/delete').status_code == 302
    assert not stored()
    assert 'degree_free' in manager.get(f'/unit/{school}').text
    plans = [{ 'plan_id': number, 'degree_id': 1, **PLAN, 'code': f'4207990{number}',
        'start_year': 2026 } for number in (1, 2)]
    degree = { 'degree_id': 1, 'unit_id': school, **FREE }
    assert [event['data'] for event in log_events('degree', 'study_plan')] == [
        { 'action': 'add', **degree }, *({ 'action': 'add', **plan } for plan in plans),
        *({ 'action': 'delete', **plan, 'courses': 0 } for plan in plans),
        { 'action': 'delete', **degree }]

def test_refused_plan_stores_nothing(manager, school, log_events):
    """ A plan with errors stores neither itself nor the degree """
    for fields in ({ 'code': '' }, { 'start_year': '1' }, { 'start_year': '', 'start_term': 'I' }):
        assert manager.post(plans_url(school), data={ **PLAN, **fields }).status_code == 400
    assert not stored() and not log_events('degree', 'study_plan')

def test_code_of_another_degree(manager, school, units):
    """ The degree is not stored while another one of the institution has its code """
    support.add_degree(app, units['EF'], code='420799')
    response = manager.post(plans_url(school), data=PLAN)
    assert response.status_code == 400 and '420799' in response.json['errors']['code']
    assert stored() == { ('420799', 'bachelor'): [] }
    manager.post('/admin/degrees/1', data={ 'code': '1', 'title': 'Física', 'level': 'bachelor' })
    assert manager.post(plans_url(school), data=PLAN).status_code == 200

def test_edit_degree(manager, school, plan_id):
    """ Its code and title change, but it goes on being the one of the free courses, and no other
    degree becomes it """
    assert plan_id == 1
    response = manager.post('/admin/degrees/1', data={ 'code': 'L', 'level': 'master',
        'title': 'Cursos' })
    assert response.status_code == 200 and suggested(response.text, school)['code'] == 'L01'
    assert stored() == { ('L', 'free'): ['42079901'] }
    data = { 'code': '2', 'title': 'Other', 'level': 'free' }
    response = manager.post(f'/admin/units/{school}/degrees/new', data=data)
    assert response.status_code == 400 and list(response.json['errors']) == ['level']
    support.add_degree(app, school, code='3')
    assert manager.post('/admin/degrees/2', data=data).status_code == 400

@pytest.mark.parametrize('title, shown', [(TITLE, 'Open courses'),
    ('Cursos libres de Escuela de Computación', 'Open courses'), ('Talleres', 'Talleres'),
    ('Talleres de Escuela de Computación', 'Talleres de Escuela de Computación')])
def test_title_in_the_page_of_the_unit(client, admin, school, title, shown):
    """ The page of the unit does not repeat its name in the title of its free courses, whatever the
    language of who added them, but in the form that changes it. Another title shows as it is """
    support.add_degree(app, school, plans=[{ 'code': '42079901', 'start_year': 2020 }],
        **{ **FREE, 'title': title })
    client.login(admin)
    page = client.get(f'/unit/{school}').text
    assert f'420799 {shown} Open courses' in plain_text(page)
    assert f'Plan 42079901 {shown} ' in plain_text(page)
    assert f'Delete 420799 {shown} and its study plan?' in html.unescape(page)
    assert json.dumps({ 'code': '420799', 'title': title }) in html.unescape(page)

@pytest.mark.parametrize('fields, code', [({ 'code': '4207', 'acronym': 'ECCI' }, '420799'),
    ({ 'acronym': 'ECCI' }, 'ECCI99'), ({}, 'U5'), ({ 'code': 'x' * 12 }, f'{"x" * 12}99'),
    ({ 'acronym': 'A' * MAX_ACRONYM_LENGTH }, f'{"A" * 12}99')])
def test_code(fields, code):
    """ The code is the one of the unit, or else its acronym, or else its id, and leaves room for
    the ones of its plans """
    assert unit_degree_code(AcademicUnit(id=5, **fields), 'free') == (code if fields else 'U599')

def test_who_adds_plans(client, make_user, units, school):
    """ Only who manages the unit adds plans to its free courses """
    director = make_user('director')
    with app.app_context():
        AcademicUnit.find(school).head_id = director.id
        db.session.commit()
    client.login(make_user('prof2', roles=('professor',)))
    assert client.post(plans_url(school), data=PLAN).status_code == 403
    client.login(director)
    assert client.post(plans_url(units['EIE']), data=PLAN).status_code == 403
    assert client.post(plans_url(999), data=PLAN).status_code == 404
    assert not stored()
    assert client.post(plans_url(school), data=PLAN).status_code == 200

# Study plans --------------------------------------------------------------------------------------

def test_levels(client, admin, school, plan_id):
    """ The courses are in levels, or without one, and nobody sees credits that they do not have,
    nor emphases. A new course has no credits unless its unit writes them """
    url = f'/unit/{school}?plan={plan_id}'
    for user in (None, admin):
        if user:
            client.login(user)
        page = client.get(url).text
        texts = plain_text(page)
        assert all(text in texts for text in ('420799 Open courses', 'Level I PY-1',
            'Level II PY-2', 'Without a level OCI',
            'The levels are for the courses that follow others'))
        assert not any(text in page for text in ('Term I', 'Electives', 'OPT-', 'emphasis_choice'))
        assert 'Escuela de Computación: 0' not in texts and '0 credits' not in page
    values = [json.loads(html.unescape(text)) for text in re.findall(
        r"/courses/new\"? data-values='([^']*)'", page)]
    assert [(value['term'], value['credits']) for value in values] == [(1, 0), (2, 0), (3, 0),
        (0, 0)]

def test_credits(client, school, plan_id):
    """ The free courses may have credits, which show then """
    with app.app_context():
        StudyPlan.find(plan_id).courses[0].credits = 3
        db.session.commit()
    texts = plain_text(client.get(f'/unit/{school}?plan={plan_id}').text)
    assert '3 credits Escuela de Computación: 3' in texts and '0 credits' not in texts
    # The course and its level tell them, but not the other ones
    assert texts.count('3 credits') == 2 and 'PY-1 3 Introducción a Python' in texts

def test_courses(manager, school, plan_id, log_events):
    """ A course goes to a level, or without one, with its requisites. A plan of free courses has
    neither slots nor emphases """
    course = { 'code': 'PY-3', 'name': 'IA con Python', 'unit_id': str(school), 'credits': '0',
        'term': '3', 'requisites': 'PY-2' }
    url = f'/admin/plans/{plan_id}/courses/new'
    response = manager.post(url, data=course)
    assert response.status_code == 200 and 'Level III' in response.text
    response = manager.post(url, data={ **course, 'code': 'OPT-' })
    assert response.status_code == 400 and 'hyphen' in response.json['errors']['code']
    assert manager.post(f'/admin/plans/{plan_id}/emphases/new', data={ 'name': 'A' }) \
        .status_code == 404
    assert len(log_events('plan_course', 'plan_emphasis')) == 1

def test_import(manager, plan_id):
    """ A file has the levels in the column of the terms, and no emphases """
    with app.app_context():
        db.session.add(StudyPlan(id=9, degree_id=1, code='42079902'))
        db.session.commit()
    def send(text: str):
        return manager.post('/admin/plans/9/import', data={ 'courses': (io.BytesIO(text.encode()),
            'courses.csv') })
    page = send('code,name,credits,term,emphases\nPY-9,Otro,0,1,Web\n').text
    assert 'this plan has no emphases' in page
    text = 'code,name,credits,term\nPY-9,Otro,0,II\nPY-1,,0,\n'
    page = send(text)
    assert support.cells(page, 'term') == ['Level II', 'Without a level']
    assert manager.post('/admin/plans/9/import', data={ 'text': text, 'confirm': '1' }) \
        .status_code == 302
    with app.app_context():
        assert sorted(item.code for item in StudyPlan.find(9).courses) == ['PY-1', 'PY-9']
        assert len(StudyPlan.find(plan_id).courses) == len(COURSES)

def test_offers_of_the_plan(manager, school, plan_id):
    """ The offers of the plan tell the levels of its courses """
    offer_id = support.add_offer(app, plan_id)
    page = manager.get(f'/unit/{school}?offer={offer_id}')
    assert [text.partition(' · ')[0] for text in support.cells(page, 'term')] == ['Level I',
        'Level II', 'Without a level']

# Code of the unit ---------------------------------------------------------------------------------

def test_code_of_the_unit(manager, school, units, log_events):
    """ A unit has an optional code, which no other one of its institution has, without regard to
    case """
    def send(unit_id: int, code: str):
        with app.app_context():
            unit = AcademicUnit.find(unit_id)
            data = { 'name': unit.name, 'acronym': unit.acronym, 'parent_id': unit.parent_id or '',
                'code': code, 'institution_type': unit.institution_type or '' }
        return manager.post(f'/unit/{unit_id}', data=data)
    assert send(units['EF'], ' 42a ').status_code == 302
    assert log_events('academic_unit')[-1]['data']['changes'] == { 'code': [None, '42a'] }
    page = send(units['EIE'], '42A')
    assert page.status_code == 200 and 'is the one of Escuela de Física (EF)' in \
        html.unescape(page.text)
    assert send(school, 'x' * 13).status_code == 200
    # Its own one, and the one of a unit of another institution
    assert send(units['EF'], '42A').status_code == 302
    assert send(units['UNA'], '42A').status_code == 302
    assert send(units['EF'], '').status_code == 302
    with app.app_context():
        assert [AcademicUnit.find(units[name]).code for name in ('ECCI', 'EF', 'UNA')] == ['4207',
            None, '42A']
