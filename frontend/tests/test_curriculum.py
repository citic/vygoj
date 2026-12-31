""" The curriculum of the study plans (#246): the courses that the forms add, change, move, and
delete, the ones that the plans of an institution share, the units that teach them, the slots,
which repeat, their requisites, the emphases and the electives, who may change them, the searches of
courses and units, and the events of the log. See "Curriculum of a study plan" in
design/readme.adoc """
import html
import json
import re

import pytest

import conftest
import support
from db import db
from degrees import curriculum_controller
from degrees.curriculum import Curriculum
from degrees.degree import Degree, StudyPlan
from degrees.plan_course import (COPIED_COLUMNS, MAX_TERMS, InstitutionCourse, PlanCourse,
    term_name)
from degrees.plan_emphasis import MAX_EMPHASES, PlanEmphasis
from units.academic_unit import AcademicUnit

app = conftest.app

# As the plan of computing: two terms, a course without credits, and a slot
COURSES = [('EF-', 'Actividad deportiva', 0, 1),
    ('MA-0291', 'Matemática para computación', 4, 1),
    ('CI-0110', 'Introducción a la computación', 4, 1), ('CI-0112', 'Programación I', 4, 2)]
# Taught by the school of the plan, whose id is 3 in the units fixture
COURSE = { 'code': 'CI-0113', 'name': 'Programación II', 'unit_id': '3', 'credits': '4',
    'term': '3' }

@pytest.fixture(name='plan_id')
def fixture_plan_id(units) -> int:
    """ A study plan of a school with courses in two terms, whose id is 1 as the one of its
    degree """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705' }, { 'code': '420706' }])
    support.add_plan_courses(app, 1, COURSES)
    return 1

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='director')
def fixture_director(make_user, units):
    """ The head of the school """
    return make_head(make_user, units['ECCI'], 'director')

def make_head(make_user, unit_id: int, username: str) -> support.TestUser:
    """ Return a new user who heads the unit """
    user = make_user(username)
    with app.app_context():
        AcademicUnit.find(unit_id).head_id = user.id
        db.session.commit()
    return user

def terms(plan_id: int = 1) -> list:
    """ Return the codes of the courses of each term of the plan """
    with app.app_context():
        return [[item.code for item in term.courses]
            for term in Curriculum(StudyPlan.find(plan_id)).terms]

def catalog() -> dict:
    """ Return the names of the courses of the institutions, by their codes """
    with app.app_context():
        return { course.code: course.name
            for course in db.session.scalars(db.select(InstitutionCourse)) }

def item_url(code: str, action: str = '', plan_id: int = 1) -> str:
    """ Return the URL that changes the first course of the plan with the code """
    with app.app_context():
        item = next(item for item in StudyPlan.find(plan_id).courses if item.code == code)
        return f'/admin/plan-courses/{item.id}{action}'

def unit_of(code: str, plan_id: int = 1) -> int:
    """ Return the id of the unit that teaches the course of the plan with the code """
    with app.app_context():
        return next(item.teaching_unit.id for item in StudyPlan.find(plan_id).courses
            if item.code == code)

def fields_with_errors(response) -> list:
    """ Return the names of the fields that a refused form has errors in """
    assert response.status_code == 400
    return sorted(response.json['errors'])

# Courses ------------------------------------------------------------------------------------------

def test_page(manager, units, plan_id):
    """ The page of the unit shows the curriculum of the plan of the URL, with the credits of its
    terms and units, and only of its own plans """
    url = f'/unit/{units["ECCI"]}'
    assert 'plan_grid' not in manager.get(url).text
    page = manager.get(url, query_string={ 'plan': plan_id }).text
    assert re.findall(r'<h4 class="?term_name"?>([^<]*)', page) == ['Term I', 'Term II', 'Term III',
        'Electives']
    assert re.findall(r'class="?term_credits"?>([^<]*)', page) == ['8 credits', '4 credits', '',
        '']
    assert '12 credits' in page and 'Escuela de Computación: 12' in page
    assert 'has no courses yet' in manager.get(url, query_string={ 'plan': 2 }).text
    for name, plan in (('EIE', plan_id), ('ECCI', 99), ('ECCI', 'x'), ('ECCI', 2**40)):
        assert manager.get(f'/unit/{units[name]}',
            query_string={ 'plan': plan }).status_code == 404

def test_add_course(manager, plan_id, log_events):
    """ A course goes at the end of its term, and the institution keeps its code and name """
    response = manager.post(f'/admin/plans/{plan_id}/courses/new', data={ **COURSE, 'term': '1',
        'name': ' Programación  II ' })
    assert response.status_code == 200 and '<html' not in response.text
    assert 'Programación II' in response.text
    assert terms() == [['EF-', 'MA-0291', 'CI-0110', 'CI-0113'], ['CI-0112']]
    assert catalog()['CI-0113'] == 'Programación II' and 'EF-' not in catalog()
    manager.post(f'/admin/plans/{plan_id}/courses/new', data=COURSE)
    assert [event['data'] for event in log_events('plan_course')] == [{ 'action': 'add',
        'plan_course_id': 5, 'plan_id': plan_id, **COURSE, 'unit_id': 3, 'credits': 4,
        'term': 1, 'requisites': '', 'corequisites': '', 'emphases': [] }]

@pytest.mark.parametrize('fields, name', [({ 'code': '' }, 'code'), ({ 'code': 'x' * 17 }, 'code'),
    ({ 'code': 'ci-0112' }, 'code'), ({ 'name': '' }, 'name'), ({ 'name': 'x' * 201 }, 'name'),
    ({ 'code': 'OPT-', 'name': '' }, 'name'), ({ 'credits': '' }, 'credits'),
    ({ 'credits': '-1' }, 'credits'), ({ 'credits': '41' }, 'credits'),
    ({ 'credits': '9' * 5000 }, 'credits'), ({ 'unit_id': '' }, 'unit'),
    ({ 'unit_id': '999' }, 'unit'), ({ 'unit_id': '7' }, 'unit'), ({ 'unit_id': '9' * 20 },
    'unit'), ({ 'unit_id': 'x' }, 'unit_id'), ({ 'code': 'OPT-', 'unit_id': '' }, 'unit'),
    ({ 'term': '-1' }, 'term'),
    ({ 'term': '4' }, 'term'), ({ 'term': 'x' }, 'term'),
    ({ 'emphases': ['1'] }, 'emphases'), ({ 'emphases': ['x'] }, 'emphases')])
def test_invalid_courses(manager, plan_id, log_events, fields, name):
    """ Every field is checked, also when a course changes. A plan has a course once, a course goes
    to the next term at most, and a unit of its institution teaches it (7 is another one) """
    before = terms(), catalog()
    for url in (f'/admin/plans/{plan_id}/courses/new', item_url('CI-0110')):
        assert fields_with_errors(manager.post(url, data={ **COURSE, **fields })) == [name]
    assert (terms(), catalog()) == before and not log_events('plan_course')

def test_slots(manager, plan_id):
    """ A code that ends with a hyphen is a slot, which may be several times in a plan, with other
    names, and becomes a course with another code, and the other way """
    for name in ('Optativo', 'Optativo', 'Repertorio'):
        assert manager.post(f'/admin/plans/{plan_id}/courses/new', data={ **COURSE,
            'code': 'OPT-', 'name': name }).status_code == 200
    assert terms()[2] == ['OPT-'] * 3 and 'OPT-' not in catalog()
    assert manager.post(item_url('OPT-'), data=COURSE).status_code == 200
    assert manager.post(item_url('CI-0112'), data={ **COURSE, 'code': 'RP-', 'term': '2' }) \
        .status_code == 200
    assert terms()[1:] == [['RP-'], ['CI-0113', 'OPT-', 'OPT-']]
    assert 'CI-0112' not in catalog() and 'CI-0113' in catalog()

@pytest.mark.usefixtures('plan_id')
def test_edit_course(manager, log_events):
    """ Only what changed is logged. A course that changes its term goes to its end, and one that
    does not keeps its place """
    values = { 'code': 'MA-0291', 'name': 'Matemática para computación', 'credits': '5',
        'unit_id': '3', 'term': '1' }
    for _ in range(2):
        assert manager.post(item_url('MA-0291'), data=values).status_code == 200
    assert terms()[0] == ['EF-', 'MA-0291', 'CI-0110']
    manager.post(item_url('MA-0291'), data={ **values, 'term': '2' })
    assert terms() == [['EF-', 'CI-0110'], ['CI-0112', 'MA-0291']]
    assert [event['data']['changes'] for event in log_events('plan_course')] == [
        { 'credits': [4, 5] }, { 'term': [1, 2] }]

def test_delete_course(manager, plan_id, log_events):
    """ A course that no plan has leaves the institution too """
    support.add_plan_courses(app, 2, COURSES[:2])
    for code in ('EF-', 'MA-0291', 'CI-0112'):
        assert manager.post(item_url(code, '/delete')).status_code == 200
    assert terms() == [['CI-0110']] and terms(2) == [['EF-', 'MA-0291']]
    assert sorted(catalog()) == ['CI-0110', 'MA-0291']
    assert [event['data']['code'] for event in log_events('plan_course')] == ['EF-', 'MA-0291',
        'CI-0112']
    assert plan_id == log_events('plan_course')[0]['data']['plan_id']

def test_delete_plan(manager, units, plan_id, log_events):
    """ A plan is deleted with its courses, which the confirmation and the log count """
    support.add_plan_courses(app, 2, COURSES[1:2])
    page = manager.get(f'/unit/{units["ECCI"]}').text
    assert 'and its 4 courses?' in page and 'and its course?' in page
    assert manager.post(f'/admin/plans/{plan_id}/delete').status_code == 302
    assert support.count(app, PlanCourse) == 1 and list(catalog()) == ['MA-0291']
    assert manager.post('/admin/degrees/1/delete').status_code == 302
    assert support.count(app, PlanCourse) == 0 and not catalog()
    assert [event['data']['courses'] for event in log_events('study_plan')] == [4, 1]

def test_limits(manager, plan_id, monkeypatch):
    """ A plan has a limit of courses and of terms """
    monkeypatch.setattr(curriculum_controller, 'MAX_PLAN_COURSES', len(COURSES))
    response = manager.post(f'/admin/plans/{plan_id}/courses/new', data=COURSE)
    assert fields_with_errors(response) == ['code']
    support.add_plan_courses(app, 2, [(f'C{number}', 'x', 1, number)
        for number in range(1, MAX_TERMS + 1)])
    monkeypatch.undo()
    for term, status in ((MAX_TERMS, 200), (MAX_TERMS + 1, 400)):
        assert manager.post('/admin/plans/2/courses/new', data={ **COURSE, 'code': f'N{term}',
            'term': term }).status_code == status

def test_texts_are_escaped(manager, plan_id):
    """ The names are texts, never HTML, also in the values for the form """
    response = manager.post(f'/admin/plans/{plan_id}/courses/new', data={ **COURSE,
        'name': '<b>\'"</b>' })
    assert response.status_code == 200 and '<b>' not in response.text

@pytest.mark.usefixtures('database')
def test_term_names():
    """ The terms have Roman numerals """
    plan = StudyPlan(degree=Degree(level='bachelor'))
    with app.test_request_context():
        assert [term_name(number, plan).split()[1] for number in (1, 4, 8, 9, 10, 14, 19, 20)] \
            == ['I', 'IV', 'VIII', 'IX', 'X', 'XIV', 'XIX', 'XX']

# Requisites ---------------------------------------------------------------------------------------

def requisites(code: str) -> tuple:
    """ Return the requisites and corequisites of the course of the plan that the database has """
    with app.app_context():
        return next((item.requisites, item.corequisites) for item in StudyPlan.find(1).courses
            if item.code == code)

def arrows(page: str, code: str) -> tuple:
    """ Return the codes of the courses of the page that the course names as its requisites,
    corequisites, and any of them that the plan has too late """
    boxes = re.findall(r'<li class="?course"? id="?plan_course_(\d+)"?([^>]*)>.*?'
        r'class="?code"?>([^<]*)', page, re.DOTALL)
    codes = { item_id: item_code for item_id, _, item_code in boxes }
    attributes = next(attributes for _, attributes, item_code in boxes if item_code == code)
    def ids(name: str) -> list:
        value = re.search(rf'data-{name}(?:="([^"]*)"|=([^\s>]+))?(?=\s|$)', attributes)
        return ((value[1] or value[2] or '') if value else '').split()
    return tuple([codes[item_id] for item_id in ids(name)]
        for name in ('requisites', 'corequisites', 'late'))

def warnings(page: str) -> list:
    """ Return the requisites to review that the page lists, as texts """
    section = re.search(r'class="?requisite_warnings.*?</section>', page, re.DOTALL)
    items = re.findall(r'<li>(.*?)(?:</li>|(?=<li>)|(?=</ul>))', section[0], re.DOTALL) \
        if section else []
    return [html.unescape(re.sub('<[^>]*>', '', item)).strip() for item in items]

def test_requisites(manager, plan_id, log_events):
    """ The requisites are stored with signs instead of words, with the codes as the plan has them,
    and the page has the ones of the plan for its arrows, and the others as text """
    response = manager.post(f'/admin/plans/{plan_id}/courses/new', data={ **COURSE,
        'requisites': 'ma-0291,ci-0112 o CA-0251 y CI-0110', 'corequisites': '---' })
    assert response.status_code == 200
    stored = 'MA-0291, CI-0112 | CA-0251 & CI-0110'
    assert requisites('CI-0113') == (stored, '')
    assert arrows(response.text, 'CI-0113') == (['MA-0291', 'CI-0112', 'CI-0110'], [], [])
    assert 'MA-0291, CI-0112 or CA-0251 and CI-0110' in response.text
    # The alternative that the plan has is enough
    assert not warnings(response.text)
    manager.post(item_url('CI-0113'), data={ **COURSE, 'requisites': 'CI-0112',
        'corequisites': 'OPT-' })
    assert [event['data'].get('changes', event['data'].get('requisites'))
        for event in log_events('plan_course')] == [stored,
            { 'requisites': [stored, 'CI-0112'], 'corequisites': ['', 'OPT-'] }]

@pytest.mark.parametrize('text', ['CI-0110,,CI-0112', 'CI-0110 or', 'and CI-0110',
    'CI-0110 or, CI-0112', 'CI-0110 CI-0112', 'CI-0110 | | CI-0112', 'x' * 17, 'ci-0113',
    'CI-0110 or CI-0113', ', '.join(['CI-0110'] * 40), 'CI-0110,' * 5000])
def test_invalid_requisites(manager, plan_id, log_events, text):
    """ A text that is not a list of codes, too long, or with the course itself is an error of its
    field """
    for name in ('requisites', 'corequisites'):
        for url in (f'/admin/plans/{plan_id}/courses/new', item_url('CI-0112')):
            assert fields_with_errors(manager.post(url, data={ **COURSE, name: text })) == [name]
    assert not log_events('plan_course') and requisites('CI-0112') == ('', '')

def test_requisites_to_review(manager, units, plan_id):
    """ A requisite that the plan does not have, or not before the course, and a corequisite in a
    later term, are only warnings. Two courses may be corequisites of each other """
    support.set_requisites(app, plan_id, { 'MA-0291': ('CI-0110', 'CI-0112'),
        'EF-': ('', 'CI-0110'), 'CI-0110': ('', 'EF-'), 'CI-0112': ('CI-0110, X-1 | X-2', '') })
    page = manager.get(f'/unit/{units["ECCI"]}', query_string={ 'plan': plan_id }).text
    assert warnings(page) == ['MA-0291: CI-0110 is not in an earlier term, CI-0112 is in a later'
        ' term', 'CI-0112: X-1 is not in the plan, X-2 is not in the plan']
    assert arrows(page, 'MA-0291') == (['CI-0110'], ['CI-0112'], ['CI-0110', 'CI-0112'])
    assert arrows(page, 'CI-0110') == ([], ['EF-'], [])
    assert arrows(page, 'CI-0112') == (['CI-0110'], [], [])
    # A move solves the ones of the terms
    page = manager.post(item_url('MA-0291', '/move'), data={ 'term': 2, 'position': 0 }).text
    assert warnings(page) == ['CI-0112: X-1 is not in the plan, X-2 is not in the plan']

def test_requisites_of_a_renamed_course(manager, plan_id):
    """ The requisites follow the new code of their course, but for the slots that are several
    times, and keep the one of a deleted course """
    support.add_plan_courses(app, plan_id, [('OPT-', 'x', 3, 2), ('OPT-', 'x', 3, 2)])
    support.set_requisites(app, plan_id, { 'CI-0112': ('ci-0110 | X-1, OPT-', 'EF-') })
    values = { **COURSE, 'term': '1' }
    assert manager.post(item_url('CI-0110'), data={ **values, 'code': 'CI-0111' }) \
        .status_code == 200
    assert manager.post(item_url('EF-'), data={ **values, 'code': 'RP-' }).status_code == 200
    assert manager.post(item_url('OPT-'), data={ **values, 'code': 'ELE-', 'term': '2' }) \
        .status_code == 200
    assert requisites('CI-0112') == ('CI-0111 | X-1, OPT-', 'RP-')
    page = manager.post(item_url('CI-0111', '/delete')).text
    assert requisites('CI-0112') == ('CI-0111 | X-1, OPT-', 'RP-')
    assert 'CI-0111 is not in the plan' in page

def test_codes_that_requisites_cannot_have(manager, plan_id):
    """ A code cannot be read as several ones, or none, nor make the requisites of the other courses
    longer than their column """
    for code in ('A,B', 'A;B', 'A y B', 'A or B', '|', 'o', '---', ',', 'A.'):
        for url in (f'/admin/plans/{plan_id}/courses/new', item_url('CI-0110')):
            assert fields_with_errors(manager.post(url, data={ **COURSE, 'code': code })) \
                == ['code']
    text = ', '.join(['CI-0110'] * 33)
    support.set_requisites(app, plan_id, { 'CI-0112': (text, '') })
    values = { **COURSE, 'term': '1' }
    assert fields_with_errors(manager.post(item_url('CI-0110'), data={ **values,
        'code': 'CI-0110-A' })) == ['code']
    assert requisites('CI-0112') == (text, '')
    assert manager.post(item_url('CI-0110'), data={ **values, 'code': 'CI-0111' }) \
        .status_code == 200

# Emphases and electives ---------------------------------------------------------------------------

@pytest.fixture(name='emphases')
def fixture_emphases(plan_id) -> list:
    """ The ids of two emphases of the plan. The second term has a course of each one after the
    common one: CI-0124 in the first, and CI-0135 in the second """
    support.add_plan_courses(app, plan_id, [('CI-0124', 'Computabilidad', 4, 2),
        ('CI-0135', 'Interacción', 3, 2)])
    with app.app_context():
        for position, item in enumerate(StudyPlan.find(plan_id).courses):
            item.position = position
        db.session.commit()
    return [support.add_emphasis(app, plan_id, 'Ciencias', ('CI-0124',)),
        support.add_emphasis(app, plan_id, 'Software', ('CI-0135',))]

def shown(emphasis_id: int | None = None) -> tuple:
    """ Return the codes of the courses of each term that the curriculum of the plan shows in the
    emphasis, or the common ones, and the ones of its electives """
    with app.app_context():
        curriculum = Curriculum(StudyPlan.find(1), PlanEmphasis.find(emphasis_id))
        return ([[item.code for item in term.courses] for term in curriculum.terms],
            [item.code for item in curriculum.electives])

def test_curriculum_of_an_emphasis(manager, units, plan_id, emphases):
    """ The page shows the common courses, or the ones that the students of an emphasis take, with
    their credits, and only the emphases of the plan """
    url = f'/unit/{units["ECCI"]}'
    pages = [manager.get(url, query_string={ 'plan': plan_id, **emphasis }).text
        for emphasis in ({}, { 'emphasis': emphases[0] }, { 'emphasis': emphases[1] })]
    assert [re.search(r'(\d+) credits', page)[1] for page in pages] == ['12', '16', '15']
    assert ['CI-0124' in page for page in pages] == [False, True, False]
    assert 'Only in: Software' in pages[2] and 'Only in' not in pages[0]
    common = [['EF-', 'MA-0291', 'CI-0110'], ['CI-0112']]
    assert shown() == (common, [])
    assert shown(emphases[1]) == ([common[0], ['CI-0112', 'CI-0135']], [])
    support.add_emphasis(app, 2, 'De otro plan')
    for emphasis in (3, 99, 'x', '', 2**40):
        assert manager.get(url, query_string={ 'plan': plan_id, 'emphasis': emphasis }) \
            .status_code == 404
        # Nothing changes before the error
        for action in ('/delete', '/move', ''):
            assert manager.post(item_url('CI-0110', action), query_string={ 'emphasis': emphasis },
                data={ **COURSE, 'position': 0 }).status_code == 404
    assert shown() == (common, [])

def test_change_emphases(manager, plan_id, log_events):
    """ An emphasis is added without courses of its own, and its name changes """
    url = f'/admin/plans/{plan_id}/emphases/new'
    page = manager.post(url, data={ 'name': ' Ingeniería  de Software ' })
    assert page.status_code == 200 and 'Ingeniería de Software' in page.text
    assert shown(1) == shown()
    manager.post('/admin/plan-emphases/1', data={ 'name': 'Software' })
    manager.post('/admin/plan-emphases/1', data={ 'name': 'Software' })
    manager.post(url, data={ 'name': 'Ciencias' })
    for name in ('', 'x' * 101, 'SOFTWARE'):
        assert fields_with_errors(manager.post(url, data={ 'name': name })) == ['name']
        assert fields_with_errors(manager.post('/admin/plan-emphases/2', data={ 'name': name })) \
            == ['name']
    # Another plan may have it
    assert manager.post('/admin/plans/2/emphases/new', data={ 'name': 'Software' }) \
        .status_code == 200
    assert [event['data'] for event in log_events('plan_emphasis')] == [
        { 'action': 'add', 'emphasis_id': 1, 'plan_id': plan_id, 'name': 'Ingeniería de Software' },
        { 'action': 'update', 'emphasis_id': 1,
            'changes': { 'name': ['Ingeniería de Software', 'Software'] } },
        { 'action': 'add', 'emphasis_id': 2, 'plan_id': plan_id, 'name': 'Ciencias' },
        { 'action': 'add', 'emphasis_id': 3, 'plan_id': 2, 'name': 'Software' }]

def test_limit_of_emphases(manager, plan_id):
    """ A plan has a limit of emphases """
    for number in range(MAX_EMPHASES):
        support.add_emphasis(app, plan_id, f'E{number}')
    assert fields_with_errors(manager.post(f'/admin/plans/{plan_id}/emphases/new',
        data={ 'name': 'x' })) == ['name']

def test_delete_emphasis(manager, units, plan_id, emphases, log_events):
    """ An emphasis is deleted with the courses that are only in it, which the page counts, and
    the ones that it shares stay in the others """
    with app.app_context():
        plan = StudyPlan.find(plan_id)
        next(item for item in plan.courses if item.code == 'MA-0291').emphases = list(plan.emphases)
        db.session.commit()
    page = manager.get(f'/unit/{units["ECCI"]}', query_string={ 'plan': plan_id,
        'emphasis': emphases[0] }).text
    assert 'Delete the emphasis Ciencias and the course that is only in it?' in page
    page = manager.post(f'/admin/plan-emphases/{emphases[0]}/delete')
    assert page.status_code == 200 and 'Ciencias' not in page.text
    assert 'CI-0124' not in catalog() and catalog()['MA-0291']
    assert shown() == ([['EF-', 'CI-0110'], ['CI-0112']], [])
    assert shown(emphases[1]) == ([['EF-', 'MA-0291', 'CI-0110'], ['CI-0112', 'CI-0135']], [])
    event, = log_events('plan_emphasis')
    assert event['data'] == { 'action': 'delete', 'emphasis_id': emphases[0], 'plan_id': plan_id,
        'name': 'Ciencias', 'courses': 1 }
    assert manager.post(f'/admin/plans/{plan_id}/delete').status_code == 302
    assert support.count(app, PlanEmphasis) == 0 and support.count(app, PlanCourse) == 0

def test_courses_of_several_emphases(manager, plan_id, emphases, log_events):
    """ A course may be again in the plan, with another term, only in emphases that do not have
    it """
    first, second = emphases
    add = f'/admin/plans/{plan_id}/courses/new'
    values = { **COURSE, 'code': 'CI-0124', 'name': '', 'term': '0' }
    for chosen in ([], [first], [first, second]):
        response = manager.post(add, data={ **values, 'emphases': chosen })
        assert fields_with_errors(response) == ['code']
        assert 'Ciencias' in response.json['errors']['code']
    response = manager.post(add, query_string={ 'emphasis': second }, data={ **values,
        'emphases': [second] })
    assert response.status_code == 200 and 'CI-0135' in response.text
    assert shown(second)[1] == ['CI-0124'] and shown(first)[0][1] == ['CI-0112', 'CI-0124']
    assert shown()[1] == []
    # A common course is in all of them
    assert fields_with_errors(manager.post(add, data={ **values, 'code': 'CI-0110',
        'emphases': [first] })) == ['code']
    assert fields_with_errors(manager.post(item_url('CI-0124'), data={ **values, 'term': '2',
        'emphases': [] })) == ['code']
    assert manager.post(item_url('CI-0135'), data={ **values, 'code': 'CI-0135', 'term': '2',
        'credits': '3', 'emphases': [first, second] }).status_code == 200
    assert shown(first)[0][1] == ['CI-0112', 'CI-0124', 'CI-0135']
    events = [event['data'] for event in log_events('plan_course')]
    assert events[0]['term'] is None and events[0]['emphases'] == [second]
    assert events[1]['changes'] == { 'emphases': [[second], [first, second]] }

def test_electives(manager, units, plan_id, log_events):
    """ The electives have no term nor count in the credits of the plan, and are in the order of
    their codes """
    page = manager.post(f'/admin/plans/{plan_id}/courses/new', data={ **COURSE, 'term': '0' }).text
    assert '12 credits' in page and 'Escuela de Computación: 12' in page
    for _ in range(2):
        assert manager.post(item_url('CI-0110', '/move'), data={ 'term': 0, 'position': 5 }) \
            .status_code == 200
    assert shown() == ([['EF-', 'MA-0291'], ['CI-0112']], ['CI-0110', 'CI-0113'])
    manager.post(item_url('CI-0113', '/move'), data={ 'term': 1, 'position': 1 })
    assert shown() == ([['EF-', 'CI-0113', 'MA-0291'], ['CI-0112']], ['CI-0110'])
    manager.post(item_url('CI-0110'), data={ **COURSE, 'code': 'CI-0110', 'name': 'x',
        'term': '1' })
    assert shown() == ([['EF-', 'CI-0113', 'MA-0291', 'CI-0110'], ['CI-0112']], [])
    assert [(event['data'].get('position'), event['data']['changes'])
        for event in log_events('plan_course')[1:3]] == [(None, { 'term': [1, None] }),
            (1, { 'term': [None, 1] })]
    # A plan may have only electives
    support.add_plan_courses(app, 2, [('CI-0148', 'Aprendizaje automático', 4, None)])
    page = manager.get(f'/unit/{units["ECCI"]}', query_string={ 'plan': 2 }).text
    assert 'CI-0148' in page and '0 credits' in page

def test_moves_in_an_emphasis(manager, emphases):
    """ A place is the one among the courses that the user sees, and the ones of other emphases
    keep their order """
    first, second = emphases
    def move(code: str, position: int, emphasis_id: int) -> list:
        """ Move the course in the second term, and return the codes of all its courses """
        assert manager.post(item_url(code, '/move'), query_string={ 'emphasis': emphasis_id },
            data={ 'term': 2, 'position': position }).status_code == 200
        with app.app_context():
            items = Curriculum(StudyPlan.find(1)).plan_items
            return [item.code for item in items if item.term == 2]
    assert move('CI-0135', 0, second) == ['CI-0135', 'CI-0112', 'CI-0124']
    assert move('CI-0112', 1, first) == ['CI-0135', 'CI-0124', 'CI-0112']
    assert move('MA-0291', 1, second) == ['CI-0135', 'CI-0124', 'MA-0291', 'CI-0112']
    assert move('MA-0291', 9, first) == ['CI-0135', 'CI-0124', 'CI-0112', 'MA-0291']

def test_requisites_of_the_emphases(manager, units, plan_id, emphases):
    """ The requisites of a course are the ones that its emphasis has, with the ones to review. An
    elective has no term, so it only needs that the emphasis has them """
    support.add_plan_courses(app, plan_id, [('CI-0148', 'Aprendizaje automático', 4, None)])
    support.set_requisites(app, plan_id, { 'CI-0112': ('CI-0124', ''),
        'CI-0135': ('CI-0148', 'CI-0148'), 'CI-0148': ('CI-0112, CI-0135', 'CI-0110') })
    def page(**emphasis) -> str:
        """ Return the page of the plan in the emphasis """
        return manager.get(f'/unit/{units["ECCI"]}', query_string={ 'plan': plan_id,
            **emphasis }).text
    assert warnings(page()) == ['CI-0112: CI-0124 is only in some emphases',
        'CI-0148: CI-0135 is only in some emphases']
    assert warnings(page(emphasis=emphases[0])) == ['CI-0112: CI-0124 is not in an earlier term',
        'CI-0148: CI-0135 is not in this emphasis']
    second = page(emphasis=emphases[1])
    assert warnings(second) == ['CI-0112: CI-0124 is not in this emphasis',
        'CI-0135: CI-0148 is an elective, CI-0148 is an elective']
    assert arrows(second, 'CI-0148') == (['CI-0112', 'CI-0135'], ['CI-0110'], [])

# Moves --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('code, place, expected', [
    ('EF-', (1, 2), [['MA-0291', 'CI-0110', 'EF-'], ['CI-0112']]),
    ('CI-0110', (1, 0), [['CI-0110', 'EF-', 'MA-0291'], ['CI-0112']]),
    ('CI-0110', (2, 0), [['EF-', 'MA-0291'], ['CI-0110', 'CI-0112']]),
    ('CI-0110', (2, 999), [['EF-', 'MA-0291'], ['CI-0112', 'CI-0110']]),
    ('CI-0110', (3, 0), [['EF-', 'MA-0291'], ['CI-0112'], ['CI-0110']]),
    ('CI-0112', (1, 1), [['EF-', 'CI-0112', 'MA-0291', 'CI-0110']])])
@pytest.mark.usefixtures('plan_id')
def test_move(manager, log_events, code, place, expected):
    """ A course moves to a place of any term, also of the next one, which is empty """
    data = { 'term': place[0], 'position': place[1] }
    assert manager.post(item_url(code, '/move'), data=data).status_code == 200
    assert terms() == expected
    # Moving it to its place again changes nothing
    assert manager.post(item_url(code, '/move'), data=data).status_code == 200
    assert terms() == expected
    event, = log_events('plan_course')
    assert event['data']['action'] == 'move' and event['data']['code'] == code

@pytest.mark.parametrize('data', [{}, { 'term': 1 }, { 'position': 1 },
    { 'term': -1, 'position': 0 }, { 'term': 4, 'position': 0 }, { 'term': 1, 'position': -1 },
    { 'term': 'x', 'position': 0 }])
@pytest.mark.usefixtures('plan_id')
def test_invalid_moves(manager, data):
    """ A course moves only to a term of its plan, or to the next one """
    before = terms()
    assert manager.post(item_url('CI-0110', '/move'), data=data).status_code == 400
    assert terms() == before

# Courses of the institution -----------------------------------------------------------------------

def test_shared_courses(manager, plan_id, units):
    """ The plans of an institution share their courses by the code, whatever its case, so a name
    changes in all of them. Each plan has its own credits, and a new code is another course """
    support.add_degree(app, units['EIE'], code='4208', plans=[{ 'code': '1' }])
    support.add_service_courses(app, units['ECCI'], [('CI-0112', '', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    add = '/admin/plans/3/courses/new'
    # The name may be left out, since the institution has it
    assert manager.post(add, data={ **COURSE, 'code': 'ci-0112', 'name': '', 'credits': '2',
        'term': '1' }).status_code == 200
    assert terms(3) == [['CI-0112']] and catalog()['CI-0112'] == 'Programación I'
    assert manager.post(item_url('CI-0112', plan_id=3), data={ **COURSE, 'code': 'CI-0112',
        'name': 'Programación 1', 'credits': '2', 'term': '1' }).status_code == 200
    page = manager.get(f'/unit/{units["ECCI"]}', query_string={ 'plan': plan_id }).text
    assert 'Programación 1' in page and '4 credits' in page
    assert manager.post(item_url('CI-0112', plan_id=3), data={ **COURSE, 'term': '1' }) \
        .status_code == 200
    assert terms(3) == [['CI-0113']] and terms()[1] == ['CI-0112']
    # Another institution has its own courses
    support.add_degree(app, units['UNA'], plans=[{ 'code': '1' }])
    assert manager.post('/admin/plans/5/courses/new', data={ **COURSE, 'name': 'Otro',
        'term': '1', 'unit_id': units['UNA'] }).status_code == 200
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).where(
            InstitutionCourse.code == 'CI-0113')) == 2

@pytest.mark.usefixtures('plan_id')
def test_change_case_of_a_code(manager):
    """ The form of a course fixes the case of the letters of its code """
    assert manager.post(item_url('CI-0112'), data={ **COURSE, 'code': 'Ci-0112',
        'name': 'Programación I', 'term': '2' }).status_code == 200
    assert terms()[1] == ['Ci-0112'] and 'CI-0112' not in catalog()

def test_names_of_other_units(client, units, make_user, director, plan_id):
    """ Only who manages the unit that teaches a course changes its name and unit, in the plans of
    every unit that has it. The others add it as it is """
    service_id = support.add_service_courses(app, units['EIE'],
        [('IE-0117', 'Programación bajo plataformas', 3, 1)])
    client.login(director)
    data = { **COURSE, 'code': 'IE-0117', 'name': 'Otro nombre', 'unit_id': units['EIE'] }
    response = client.post(f'/admin/plans/{plan_id}/courses/new', data=data)
    assert fields_with_errors(response) == ['name']
    assert 'Programación bajo plataformas' in response.json['errors']['name']
    response = client.post(f'/admin/plans/{plan_id}/courses/new', data={ **data,
        'name': 'Programación bajo plataformas', 'unit_id': units['ECCI'] })
    assert fields_with_errors(response) == ['unit']
    assert 'Escuela de Eléctrica (EIE)' in response.json['errors']['unit']
    assert client.post(f'/admin/plans/{plan_id}/courses/new', data={ **data, 'name': '' }) \
        .status_code == 200
    assert client.post(item_url('IE-0117'), data=data).status_code == 400
    assert catalog()['IE-0117'] == 'Programación bajo plataformas'
    client.login(make_head(make_user, units['EIE'], 'head'))
    # The head of the unit does not manage the plan of the other one, but the course is theirs
    assert client.post(item_url('IE-0117'), data=data).status_code == 403
    url = item_url('IE-0117', plan_id=service_id)
    data['term'] = '1'
    assert client.post(url, data=data).status_code == 200
    assert catalog()['IE-0117'] == 'Otro nombre'
    # They do not give it to a unit that they do not manage
    response = client.post(url, data={ **data, 'unit_id': units['ECCI'] })
    assert fields_with_errors(response) == ['unit']
    assert 'You do not manage this unit' in response.json['errors']['unit']

def test_units_of_the_courses(manager, units, plan_id, log_events):
    """ Any unit of the institution teaches a course, in all the plans that have it, while each slot
    has its own one, also the institution. A code alone takes the course as it is. A course goes to
    another unit from the plan of its service courses, since the others only take those ones """
    support.add_plan_courses(app, 2, [('MA-0291', '', 3, 1)])
    values = { 'code': 'MA-0291', 'name': 'Matemática para computación', 'credits': '4',
        'term': '1' }
    response = manager.post(item_url('MA-0291'), data={ **values, 'unit_id': units['EF'] })
    assert fields_with_errors(response) == ['code'] and unit_of('MA-0291') == units['ECCI']
    service_id = support.add_service_courses(app, units['EF'], [])
    assert manager.post(f'/admin/plans/{service_id}/courses/new', data={ **values,
        'unit_id': units['EF'] }).status_code == 200
    assert manager.post(item_url('EF-'), data={ **values, 'code': 'EF-', 'name': 'Deporte',
        'unit_id': units['UCR'] }).status_code == 200
    page = manager.get(f'/unit/{units["ECCI"]}?plan={plan_id}').text
    legend = re.findall(r'<li data-unit="?(\d+)"?[^>]*>([^<]*)<', page)
    # The unit of the plan goes first, and then the ones with the most credits
    assert legend == [('3', 'Escuela de Computación: 8'), ('6', 'Escuela de Física: 4'),
        ('1', 'Universidad de Costa Rica: 4')]
    assert unit_of('MA-0291', 2) == units['EF']
    assert [event['data'].get('changes') for event in log_events('plan_course')] == [None,
        { 'name': ['Actividad deportiva', 'Deporte'], 'unit_id': [3, 1], 'credits': [0, 4] }]
    manager.post(item_url('MA-0291', '/delete', plan_id))
    assert manager.post(f'/admin/plans/{plan_id}/courses/new', data={ **COURSE,
        'code': 'ma-0291', 'name': '' }).status_code == 200
    assert unit_of('MA-0291') == units['EF']

def test_units_with_courses_are_not_deleted(manager, units, plan_id):
    """ A unit that teaches a course of a plan of another one is not deleted, nor the ones that
    contain it, until the plan leaves the course """
    support.add_plan_courses(app, 1, [('FS-0100', 'Física general', 3, 2, units['EF']),
        ('RP-', 'Repertorio', 3, 2, units['EIE'])])
    page = manager.get(f'/institutions/{units["UCR"]}').text
    assert page.count('It teaches courses of study plans') == 2
    # Its institution has another reason, the degrees
    assert page.count('A unit inside it teaches courses of study plans') == 1
    for name in ('EF', 'FC', 'EIE'):
        manager.post(f'/admin/units/{units[name]}/delete')
        assert 'teaches courses of study plans' in manager.flashes()[-1][1]
    for code in ('FS-0100', 'RP-'):
        manager.post(item_url(code, '/delete', plan_id))
    for name in ('FC', 'EIE'):
        manager.post(f'/admin/units/{units[name]}/delete')
    assert support.count(app, AcademicUnit) == 4

def test_search(client, units, director, plan_id):
    """ The form finds the courses that the unit teaches, and the service ones of the others, by
    their codes and names, without accents, with their units, and the credits of their last plan """
    support.add_service_courses(app, units['EIE'],
        [('IE-0117', 'Programación bajo plataformas', 3, 1), ('MA-0291', '', 5, 1)])
    support.add_degree(app, units['UNA'], plans=[{ 'code': '1' }])
    support.add_plan_courses(app, 4, [('X-1', 'Programación de otra parte', 3, 1)])
    client.login(director)
    def find(text: str) -> list:
        """ Return the values of the courses found, as tuples """
        response = client.get(f'/admin/units/{units["ECCI"]}/courses', query_string={ 'q': text })
        assert response.status_code == 200 and response.json['more'] is False
        return [tuple(course[name] for name in ('code', 'credits', 'unit_id'))
            for course in response.json['courses']]
    assert find('PROGRAMACION') == [('CI-0112', 4, units['ECCI']), ('IE-0117', 3, units['EIE'])]
    assert find('ma-02') == [('MA-0291', 5, units['ECCI'])]
    assert find('programacion ie') == [('IE-0117', 3, units['EIE'])]
    assert not find('') and not find('nothing') and not find('deportiva')
    # A course that another unit only teaches to its own students
    support.add_degree(app, units['EIE'], code='4208', plans=[{ 'code': '1' }])
    support.add_plan_courses(app, 5, [('IE-0200', 'Programación de circuitos', 3, 1)])
    assert len(find('programacion')) == 2 and not find('IE-0200')
    # A course that left every plan, but has sections, has no credits
    with app.app_context():
        db.session.add(InstitutionCourse(institution_id=units['UCR'], code='CI-0999',
            name='Retirado', unit_id=units['ECCI']))
        db.session.commit()
    assert find('retirado') == [('CI-0999', None, units['ECCI'])]
    assert plan_id

def test_search_of_units(client, units, director, plan_id):
    """ The form finds the units of the institution, also itself, by their names, acronyms, and
    prefixes, and the page has the units of the prefixes, which choose the one of a new course """
    with app.app_context():
        AcademicUnit.find(units['EF']).course_prefixes = ['FS', 'CIE']
        AcademicUnit.find(units['UNA']).course_prefixes = ['MA']
        db.session.commit()
    client.login(director)
    def find(text: str) -> list:
        """ Return the ids of the units found """
        response = client.get(f'/admin/units/{units["ECCI"]}/teaching-units',
            query_string={ 'q': text })
        assert response.status_code == 200 and response.json['more'] is False
        return [unit['id'] for unit in response.json['units']]
    assert find('fisica') == find('fs') == find('EF') == [units['EF']]
    assert find('FÍSICA escuela') == [units['EF']]
    assert find('escuela elec') == [units['EIE']] and find('costa') == [units['UCR']]
    # A whole prefix goes before a part of a name
    assert find('cie') == [units['EF'], units['FC']]
    assert not find('') and not find('ma') and not find('nacional')
    assert not find('%') and not find('\0') and not find('x' * 5000)
    page = client.get(f'/unit/{units["ECCI"]}?plan={plan_id}').text
    prefixes = json.loads(html.unescape(re.search(r"data-prefixes='([^']*)'", page)[1]))
    assert prefixes == { prefix: { 'id': units['EF'], 'name': 'Escuela de Física (EF)' }
        for prefix in ('FS', 'CIE') }

# Copies -------------------------------------------------------------------------------------------

def test_copy_plan(manager, units, plan_id, log_events):
    """ A copy of a plan has its emphases, courses, slots, requisites, and electives, in the same
    order, and shares the courses of the institution, but changes apart """
    support.add_plan_courses(app, plan_id, [('CI-0140', 'Videojuegos', 3, None),
        ('FS-0210', 'Física', 3, 2, units['EF'])])
    support.set_requisites(app, plan_id, { 'CI-0112': ('CI-0110', 'MA-0291') })
    support.add_emphasis(app, plan_id, 'Software', ('CI-0140', 'EF-'))
    support.add_emphasis(app, plan_id, 'Redes', ('EF-',))
    response = manager.post(f'/admin/plans/{plan_id}/copy', data={ 'code': '420707',
        'title': 'Séptimo', 'start_year': '', 'start_term': '' })
    assert response.status_code == 200 and 'Plan 420707' in response.text
    def content(copied_id: int) -> tuple:
        """ Return the courses of the plan, in the order of their ids, and its emphases """
        with app.app_context():
            plan = db.session.get(StudyPlan, copied_id)
            return [{ **item.values(), 'course_id': item.course_id, 'position': item.position,
                'emphases': [emphasis.name for emphasis in item.emphases] }
                for item in sorted(plan.courses, key=lambda item: item.id)], \
                [emphasis.name for emphasis in plan.emphases]
    assert content(3) == content(plan_id) and len(content(3)[0]) == 6
    assert content(3)[1] == ['Software', 'Redes']
    assert log_events('study_plan')[-1]['data'] == { 'action': 'add', 'plan_id': 3,
        'degree_id': 1, 'code': '420707', 'title': 'Séptimo', 'start_year': None,
        'start_term': '', 'source_plan_id': plan_id, 'courses': 6 }
    before = content(plan_id)
    assert manager.post(item_url('CI-0112', '/delete', 3)).status_code == 200
    assert manager.post('/admin/plan-emphases/3/delete').status_code == 200
    assert len(content(3)[0]) == 4 and content(plan_id) == before
    # No column of the courses is forgotten
    assert { *COPIED_COLUMNS, 'id', 'plan_id' } == set(PlanCourse.__table__.columns.keys())
    # An invalid copy adds nothing
    count = support.count(app, PlanCourse)
    response = manager.post(f'/admin/plans/{plan_id}/copy', data={ 'code': '420707' })
    assert fields_with_errors(response) == ['code'] and support.count(app, PlanCourse) == count

# Users --------------------------------------------------------------------------------------------

@pytest.mark.usefixtures('plan_id')
def test_who_changes_the_courses(client, units, make_user, professor, director):
    """ Only who manages the degrees of the unit changes its courses and emphases, and finds
    courses """
    support.add_emphasis(app, 1, 'Ingeniería de Software')
    before = terms()
    requests = [('post', '/admin/plans/1/courses/new', COURSE),
        ('post', item_url('CI-0110'), { **COURSE, 'code': 'CI-0110', 'term': '1' }),
        ('post', item_url('CI-0112', '/move'), { 'term': 1, 'position': 0 }),
        ('post', item_url('EF-', '/delete'), None),
        ('post', '/admin/plans/1/emphases/new', { 'name': 'Redes' }),
        ('post', '/admin/plan-emphases/1', { 'name': 'Software' }),
        ('post', '/admin/plan-emphases/1/delete', None),
        ('post', '/admin/plans/1/copy', { 'code': '420707' }),
        ('get', f'/admin/units/{units["ECCI"]}/courses?q=ci', None),
        ('get', f'/admin/units/{units["ECCI"]}/teaching-units?q=ci', None)]
    def statuses() -> set:
        """ Return the statuses of the answers """
        return { getattr(client, method)(url, data=data).status_code
            for method, url, data in requests }
    assert statuses() == { 403 }
    for user in (professor, make_head(make_user, units['EIE'], 'other')):
        client.login(user)
        assert statuses() == { 403 }
    assert terms() == before
    client.login(director)
    assert statuses() == { 200 } and terms() != before
