""" The degrees of the academic units and their study plans (#246): the forms that add,
change, and delete them, with their errors and limits, which plan is in force, who manages them, the
units with degrees, which are not deleted, and the events of the log. See "Degrees" in
design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from db import db
from degrees import degree_controller
from degrees.degree import Degree, StudyPlan, degrees_of
from units.academic_unit import AcademicUnit

app = conftest.app

DEGREE = { 'code': '4207', 'level': 'bachelor', 'title': 'Computación e Informática' }
PLAN = { 'code': '01', 'title': '', 'start_year': '2024', 'start_term': 'I' }

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

def degrees() -> dict:
    """ Return the codes of the degrees of the database, with the ones of their plans """
    with app.app_context():
        return { degree.code: sorted(plan.code for plan in degree.plans)
            for degree in db.session.scalars(db.select(Degree)) }

def fields_with_errors(response) -> list:
    """ Return the names of the fields that a refused form has errors in """
    assert response.status_code == 400
    assert all(response.json['errors'].values())
    return sorted(response.json['errors'])

# Forms --------------------------------------------------------------------------------------------

def test_add_degree_and_plans(manager, units, log_events):
    """ A degree and its plans are added to a unit, which answers its table with them, and are
    logged """
    url = f'/unit/{units["ECCI"]}'
    page = manager.get(url).text
    assert 'offers no degrees' not in page and 'unit_tabs' in page
    response = manager.post(f'/admin/units/{units["ECCI"]}/degrees/new', data=DEGREE)
    assert response.status_code == 200 and '<html' not in response.text
    assert DEGREE['title'] in response.text
    assert "Bachelor's degree" in html.unescape(response.text)
    for plan in (PLAN, { 'code': '05', 'title': 'Quinto  plan', 'start_year': '',
            'start_term': '' }):
        response = manager.post('/admin/degrees/1/plans/new', data=plan)
        assert response.status_code == 200
    assert 'Plan 05' in response.text and 'Quinto plan' in response.text
    assert '2024-I' in response.text and '2024-I' in manager.get(url).text
    assert degrees() == { '4207': ['01', '05'] }
    assert [event['data'] for event in log_events('degree', 'study_plan')] == [
        { 'action': 'add', 'degree_id': 1, 'unit_id': units['ECCI'], **DEGREE },
        { 'action': 'add', 'plan_id': 1, 'degree_id': 1, **PLAN, 'start_year': 2024 },
        { 'action': 'add', 'plan_id': 2, 'degree_id': 1, 'code': '05', 'title': 'Quinto plan',
            'start_year': None, 'start_term': '' }]

def test_edit_degree_and_plan(manager, units, log_events):
    """ Only what changed is logged, and a form without changes logs nothing """
    support.add_degree(app, units['ECCI'], plans=[PLAN])
    for _ in range(2):
        assert manager.post('/admin/degrees/1', data={ **DEGREE,
            'level': 'licentiate' }).status_code == 200
        assert manager.post('/admin/plans/1', data={ **PLAN, 'start_term': 'II' }) \
            .status_code == 200
    assert [event['data'] for event in log_events('degree', 'study_plan')] == [
        { 'action': 'update', 'degree_id': 1, 'changes': { 'level': ['bachelor',
            'licentiate'] } },
        { 'action': 'update', 'plan_id': 1, 'changes': { 'start_term': ['I', 'II'] } }]

@pytest.mark.parametrize('fields, name', [({ 'code': ' ' }, 'code'), ({ 'code': 'x' * 17 }, 'code'),
    ({ 'title': '' }, 'title'), ({ 'title': 'x' * 201 }, 'title'), ({ 'level': 'phd' }, 'level'),
    ({ 'level': '' }, 'level')])
def test_invalid_degrees(manager, units, log_events, fields, name):
    """ Every field of a degree is checked, also when it changes """
    support.add_degree(app, units['ECCI'])
    for url in (f'/admin/units/{units["ECCI"]}/degrees/new', '/admin/degrees/1'):
        assert fields_with_errors(manager.post(url, data={ **DEGREE, 'code': '1', **fields })) \
            == [name]
    assert degrees() == { '4207': [] } and not log_events('degree')

@pytest.mark.parametrize('fields, name', [({ 'code': '' }, 'code'),
    ({ 'title': 'x' * 201 }, 'title'), ({ 'start_year': 'x' }, 'start_year'),
    ({ 'start_year': '1899' }, 'start_year'), ({ 'start_year': '99999999999' }, 'start_year'),
    ({ 'start_year': '' }, 'start_year'), ({ 'start_term': 'IV' }, 'start_term')])
def test_invalid_plans(manager, units, log_events, fields, name):
    """ Every field of a plan is checked, and a term needs its year """
    support.add_degree(app, units['ECCI'], plans=[PLAN])
    for url in ('/admin/degrees/1/plans/new', '/admin/plans/1'):
        assert name in fields_with_errors(manager.post(url, data={ **PLAN, 'code': '2',
            **fields }))
    assert degrees() == { '4207': ['01'] } and not log_events('study_plan')

def test_unique_codes(manager, units):
    """ A code is unique among the degrees of its institution, and among the plans of its degree,
    whatever their case, and both keep theirs when they change """
    first = support.add_degree(app, units['ECCI'], code='AB1', plans=[{ **PLAN, 'code': 'a' }])
    other = support.add_degree(app, units['EF'], code='AB2')
    new = { **DEGREE, 'code': 'ab1' }
    assert fields_with_errors(manager.post(f'/admin/units/{units["EIE"]}/degrees/new', data=new)) \
        == ['code']
    assert fields_with_errors(manager.post(f'/admin/degrees/{other}', data=new)) == ['code']
    assert manager.post(f'/admin/degrees/{first}', data=new).status_code == 200
    assert manager.post(f'/admin/units/{units["UNA"]}/degrees/new', data=new).status_code == 200
    plan = { **PLAN, 'code': 'A' }
    assert fields_with_errors(manager.post(f'/admin/degrees/{first}/plans/new', data=plan)) \
        == ['code']
    assert manager.post('/admin/plans/1', data=plan).status_code == 200
    assert manager.post(f'/admin/degrees/{other}/plans/new', data=plan).status_code == 200

def test_limits(manager, units, monkeypatch):
    """ A unit has a limit of degrees, and a degree of plans """
    monkeypatch.setattr(degree_controller, 'MAX_DEGREES', 1)
    monkeypatch.setattr(degree_controller, 'MAX_PLANS', 1)
    support.add_degree(app, units['ECCI'], plans=[PLAN])
    for url, fields in ((f'/admin/units/{units["ECCI"]}/degrees/new', DEGREE),
            ('/admin/degrees/1/plans/new', PLAN), ('/admin/plans/1/copy', PLAN)):
        response = manager.post(url, data={ **fields, 'code': 'new' })
        assert fields_with_errors(response) == ['code'] and 'at most 1' in \
            response.json['errors']['code']
    assert degrees() == { '4207': ['01'] }

def test_texts_are_escaped(manager, units):
    """ The titles and codes are texts, never HTML, also in the values for the forms """
    title = '<b>\'"</b>'
    response = manager.post(f'/admin/units/{units["ECCI"]}/degrees/new',
        data={ **DEGREE, 'title': title })
    assert '<b>' not in response.text
    values = re.search(r"data-values='([^']*)'", response.text)[1]
    assert app.json.loads(html.unescape(values)) == { **DEGREE, 'title': title }

def test_buttons_wait_for_the_scripts(manager, units):
    """ The buttons of the degrees come hidden, until the script that shows them is ready: the
    ones that delete would not ask first """
    support.add_degree(app, units['ECCI'], plans=[PLAN])
    page = manager.get(f'/unit/{units["ECCI"]}').text
    table = page[page.index('degree_list'):page.index('</table>', page.index('degree_list'))]
    buttons = [button for button in re.findall('<button[^>]*>', table)
        if 'aria-expanded' not in button]
    # The last ones add a plan to the service, complementary, and free courses
    assert len(buttons) == 10 and all(' hidden' in button for button in buttons)

def test_delete(manager, units, log_events):
    """ A plan is deleted alone, and a degree with its plans, each one logged """
    support.add_degree(app, units['ECCI'], plans=[PLAN, { **PLAN, 'code': '02' },
        { **PLAN, 'code': '03' }])
    response = manager.post('/admin/plans/1/delete')
    assert response.headers['Location'] == f'/unit/{units["ECCI"]}#degrees'
    assert degrees() == { '4207': ['02', '03'] }
    assert manager.post('/admin/degrees/1/delete').status_code == 302
    assert not degrees() and support.count(app, StudyPlan) == 0
    events = [event['data'] for event in log_events('degree', 'study_plan')]
    assert [(event['action'], event['code']) for event in events] == [('delete', code)
        for code in ('01', '02', '03', '4207')]

# Plans in force -----------------------------------------------------------------------------------

def states(*starts) -> list:
    """ Return the states of the plans of a degree with the given starts, (year, term), in the
    order of its table, as (code, state). The codes are the positions of the plans, from 1 """
    degree = Degree(plans=[StudyPlan(id=code, code=str(code), start_year=year,
        start_term=term) for code, (year, term) in enumerate(starts, 1)])
    return [(plan.code, state) for plan, state in degree.plan_rows()]

def test_plan_in_force(monkeypatch):
    """ Only the last plan that started is in force, and the ones without start go first """
    monkeypatch.setattr('degrees.degree.today', lambda: datetime.date(2026, 6, 30))
    assert not states()
    assert states((None, '')) == [('1', 'preparation')]
    assert states((1981, ''), (2016, 'II'), (None, ''), (1998, 'I')) == [('3', 'preparation'),
        ('2', 'current'), ('4', 'former'), ('1', 'former')]
    assert states((2026, 'I'), (2026, 'II'), (2027, '')) == [('3', 'upcoming'),
        ('2', 'upcoming'), ('1', 'current')]
    # Two plans that start at once: the last one added
    assert states((2024, 'I'), (2024, '')) == [('2', 'current'), ('1', 'former')]
    monkeypatch.setattr('degrees.degree.today', lambda: datetime.date(2026, 7, 1))
    assert states((2026, 'I'), (2026, 'II')) == [('2', 'current'), ('1', 'former')]

@pytest.mark.usefixtures('database')
def test_order_of_the_degrees(units):
    """ The degrees of a unit go by their levels and then by their titles, without accents """
    for code, level, title in (('1', 'doctorate', 'A'), ('2', 'bachelor', 'Óptica'),
            ('3', 'master', 'A'), ('4', 'bachelor', 'Zoología'), ('5', 'bachelor', 'física')):
        support.add_degree(app, units['EF'], code=code, level=level, title=title)
    support.add_degree(app, units['ECCI'], code='6')
    with app.app_context():
        assert [degree.code for degree in degrees_of(AcademicUnit.find(units['EF']))] == [
            '5', '2', '4', '3', '1']

# Units --------------------------------------------------------------------------------------------

def test_plans_with_offers_are_not_deleted(manager, units, log_events):
    """ A plan with offers of courses stays, and so does its degree, and their buttons tell why """
    support.add_degree(app, units['ECCI'], plans=[PLAN, { **PLAN, 'code': '02' }])
    offer_id = support.add_offer(app, 1, is_published=False)
    page = html.unescape(manager.get(f'/unit/{units["ECCI"]}').text)
    buttons = [(url, 'disabled' in button) for url, button in re.findall(
        r'action="?(/admin/(?:degrees|plans)/\d+/delete)\b.*?(<button.*?>)', page, re.DOTALL)]
    assert sorted(buttons) == [('/admin/degrees/1/delete', True), ('/admin/plans/1/delete', True),
        ('/admin/plans/2/delete', False)]
    assert 'It has offers of courses' in page
    for url in ('/admin/degrees/1/delete', '/admin/plans/1/delete'):
        response = manager.post(url, follow_redirects=True)
        assert 'A study plan with offers of courses is not deleted.' in response.text
    assert degrees() == { '4207': ['01', '02'] } and log_events('degree', 'study_plan') == []
    assert manager.post(f'/admin/offers/{offer_id}/delete').status_code == 302
    assert manager.post('/admin/plans/1/delete').status_code == 302
    assert degrees() == { '4207': ['02'] }

def test_units_with_degrees_are_not_deleted(manager, units):
    """ A unit that offers degrees, or that contains one that does, is not deleted, and its button
    tells why """
    support.add_degree(app, units['ECCI'])
    page = manager.get(f'/institutions/{units["UCR"]}').text
    assert page.count('It offers degrees') == 1
    assert page.count('A unit inside it offers degrees') == 2
    for name in ('ECCI', 'FI', 'UCR'):
        manager.post(f'/admin/units/{units[name]}/delete')
        assert 'offers sections or degrees' in manager.flashes()[-1][1]
    assert support.count(app, AcademicUnit) == len(units) and degrees()
    manager.post('/admin/degrees/1/delete')
    manager.post(f'/admin/units/{units["FI"]}/delete')
    assert support.count(app, AcademicUnit) == len(units) - 3

def test_who_manages_the_degrees(client, units, make_user, professor):
    """ Who heads a unit manages its degrees and the ones of the units inside it, but not the ones
    of the others, and neither do professors nor visitors """
    director = make_user('director')
    with app.app_context():
        AcademicUnit.find(units['FI']).head_id = director.id
        db.session.commit()
    ids = { name: support.add_degree(app, units[name], code=name, plans=[PLAN])
        for name in ('FI', 'ECCI', 'FC') }
    def statuses(name: str) -> set:
        """ Return the statuses of the changes of the degrees of a unit """
        degree = f'/admin/degrees/{ids[name]}'
        with app.app_context():
            plan_id = Degree.find(ids[name]).plans[0].id
        return { client.post(url, data=data).status_code for url, data in (
            (f'/admin/units/{units[name]}/degrees/new', { **DEGREE, 'code': f'{name}2' }),
            (degree, { **DEGREE, 'code': name }),
            (f'{degree}/plans/new', { **PLAN, 'code': '02' }),
            (f'/admin/plans/{plan_id}', PLAN),
            (f'/admin/plans/{plan_id}/delete', None), (f'{degree}/delete', None)) }
    before = degrees()
    assert statuses('ECCI') == { 403 }
    client.login(professor)
    assert statuses('ECCI') == { 403 } and degrees() == before
    client.login(director)
    assert statuses('FC') == { 403 } and degrees() == before
    assert statuses('FI') == statuses('ECCI') == { 200, 302 }
    assert degrees() == { 'FC': ['01'], 'FI2': [], 'ECCI2': [] }

def test_page_of_the_own_unit(client, units, make_user):
    """ Who heads a unit opens its page with its degrees and its professors, without its form, which
    has the page of the units inside it """
    director = make_user('director')
    with app.app_context():
        AcademicUnit.find(units['FI']).head_id = director.id
        db.session.commit()
    client.login(director)
    page = client.get(f'/unit/{units["FI"]}').text
    assert 'Add a degree' in page and 'Add a professor' in page
    assert 'settings_tab' not in page and 'acronym' not in page
    page = client.get(f'/unit/{units["ECCI"]}').text
    assert 'Add a degree' in page and 'settings_tab' in page and 'acronym' in page
    page = client.get(f'/unit/{units["UCR"]}').text
    assert 'Add a degree' not in page and 'settings_tab' not in page
    # A new unit has no degrees yet
    assert 'degrees_tab' not in client.get(f'/admin/units/{units["FI"]}/new').text
