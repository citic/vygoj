""" The offers of courses of the study plans of the academic units (#249): the forms that add,
change, copy, publish, and delete them, with their errors and limits, the courses that they have,
who sees the ones in preparation, who manages them, and the events of the log. See "Offers of
courses" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection
from db import db
from degrees.plan_course import PlanCourse
from offers import offer_controller, plan_offer
from offers.plan_offer import PlanOffer, next_term
from units.academic_unit import AcademicUnit
from users import User

app = conftest.app

OFFER = { 'year': '2027', 'term': 'I', 'start_date': '2027-03-08', 'duration': 'semester',
    'weeks': '16' }
# The offer as the log and the form have it
VALUES = { **OFFER, 'year': 2027, 'weeks': 16 }
ADD_URL = '/admin/plans/1/offers/new'

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='unit_url')
def fixture_unit_url(units) -> str:
    """ The page of ECCI, which has a degree with the plan 1, in force, with courses of ECCI, of
    a unit inside it, of another unit, and a slot, and the plan 2, in preparation """
    inside_id = support.add_unit(app, 'Sección de Datos', units['ECCI'])
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2017 },
        { 'code': '02', 'title': 'Draft plan' }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('MA-0291', 'Cálculo', 4, 1, units['EF']), ('CI-0127', 'Bases <b>de</b> datos', 4, 2,
        inside_id), ('OPT-', 'Optativo', 3, 2), ('CI-0148', 'Aprendizaje', 4, None)])
    return f'/unit/{units["ECCI"]}'

def offers() -> list:
    """ Return the plan, the term, and the state of the offers of the database """
    with app.app_context():
        return [(offer.plan_id, offer.term_name(), offer.state()) for offer in
            db.session.scalars(db.select(PlanOffer).order_by(PlanOffer.id))]

def rows(page: str) -> list:
    """ Return the ids of the rows of the table of offers of a page, in order """
    return re.findall(r'<tr[^>]* id="?(offer(?:s_of_plan)?_\d+)', page)

# Forms --------------------------------------------------------------------------------------------

def test_add_offer(manager, unit_url, log_events):
    """ An offer is added to a plan in preparation, and the answer is the table with it """
    page = manager.get(unit_url).text
    # A plan in preparation offers nothing
    assert rows(page) == ['offers_of_plan_1'] and page.count(ADD_URL) == 1
    response = manager.post(ADD_URL, data=OFFER)
    assert response.status_code == 200 and '<html' not in response.text
    assert manager.post(ADD_URL, data={ 'year': '2027', 'term': 'II', 'duration': 'quarter' }) \
        .status_code == 200
    page = manager.get(unit_url).text
    # The last term goes first
    assert rows(page) == ['offers_of_plan_1', 'offer_2', 'offer_1']
    assert '2027-I' in page and '2027-03-08' in page and '(16 weeks)' in page
    assert offers() == [(1, '2027-I', 'preparation'), (1, '2027-II', 'preparation')]
    assert [event['data'] for event in log_events('plan_offer')] == [
        { 'action': 'add', 'offer_id': 1, 'plan_id': 1, **VALUES },
        { 'action': 'add', 'offer_id': 2, 'plan_id': 1, 'year': 2027, 'term': 'II',
            'start_date': None, 'duration': 'quarter', 'weeks': None }]

def test_edit_offer(manager, unit_url, log_events):
    """ Only what changed is logged, and a form without changes logs nothing """
    assert manager.post(ADD_URL, data=OFFER).status_code == 200
    for _ in range(2):
        response = manager.post('/admin/offers/1', data={ **OFFER, 'term': 'II', 'weeks': '' })
        assert response.status_code == 200 and '2027-II' in response.text
    assert '2027-II' in manager.get(unit_url).text
    assert [event['data'] for event in log_events('plan_offer')][1:] == [
        { 'action': 'update', 'offer_id': 1, 'changes': { 'term': ['I', 'II'],
            'weeks': [16, None] } }]

@pytest.mark.usefixtures('unit_url')
@pytest.mark.parametrize('term, date, status', [('III', '2028-01-10', 200),
    ('I', '2026-12-28', 200), ('II', '2028-01-10', 400), ('III', '2029-01-10', 400)])
def test_start_date(manager, term, date, status):
    """ The third term of a year is often in the first months of the next one, and the first term
    may start at the end of the previous one """
    assert manager.post(ADD_URL, data={ **OFFER, 'term': term,
        'start_date': date }).status_code == status

@pytest.mark.usefixtures('unit_url')
@pytest.mark.parametrize('fields, name', [({ 'year': '' }, 'year'), ({ 'year': '1' }, 'year'),
    ({ 'year': '99999' }, 'year'), ({ 'year': 'x' }, 'year'), ({ 'term': 'IV' }, 'term'),
    ({ 'term': '' }, 'term'), ({ 'start_date': '2027-02-30' }, 'start_date'),
    ({ 'start_date': '2028-03-08' }, 'start_date'), ({ 'start_date': '2025-03-08' }, 'start_date'),
    ({ 'duration': 'indefinite' }, 'duration'), ({ 'duration': 'x' }, 'duration'),
    ({ 'weeks': '0' }, 'weeks'), ({ 'weeks': '61' }, 'weeks'), ({ 'weeks': 'x' }, 'weeks')])
def test_invalid_offers(manager, log_events, fields, name):
    """ The errors of the forms are answered by field, and nothing is stored """
    offer_id = support.add_offer(app, 1, term='III')
    for url in (ADD_URL, f'/admin/offers/{offer_id}'):
        response = manager.post(url, data={ **OFFER, **fields })
        assert response.status_code == 400 and list(response.json['errors']) == [name]
    assert offers() == [(1, '2027-III', 'published')] and log_events('plan_offer') == []

@pytest.mark.usefixtures('unit_url')
def test_one_offer_per_term(manager):
    """ A plan has one offer in each term, but the lessons of the first one may start at the end of
    the previous year """
    assert manager.post(ADD_URL, data=OFFER).status_code == 200
    assert manager.post(ADD_URL, data=OFFER).json['errors'].keys() == { 'term' }
    assert manager.post(ADD_URL, data={ **OFFER, 'term': 'II' }).status_code == 200
    assert manager.post('/admin/offers/2', data=OFFER).json['errors'].keys() == { 'term' }
    assert manager.post(ADD_URL, data={ **OFFER, 'year': '2028',
        'start_date': '2027-12-28' }).status_code == 200
    assert [offer[1] for offer in offers()] == ['2027-I', '2027-II', '2028-I']

@pytest.mark.usefixtures('unit_url')
def test_refused_offers(manager, monkeypatch):
    """ A plan in preparation has no offers, and the others have up to MAX_OFFERS """
    response = manager.post('/admin/plans/2/offers/new', data=OFFER)
    assert response.status_code == 400
    assert response.json['errors']['term'].startswith('The plan is in preparation.')
    monkeypatch.setattr(offer_controller, 'MAX_OFFERS', 1)
    assert manager.post(ADD_URL, data=OFFER).status_code == 200
    response = manager.post(ADD_URL, data={ **OFFER, 'term': 'II' })
    assert response.json['errors']['term'] == 'A study plan has at most 1 offers.'
    assert len(offers()) == 1

@pytest.mark.parametrize('date, term', [((2026, 12, 28), (2027, 'I')), ((2027, 1, 5), (2027, 'II')),
    ((2027, 6, 30), (2027, 'II')), ((2027, 8, 1), (2028, 'I'))])
def test_next_term(monkeypatch, date: tuple, term: tuple):
    """ The form of a new offer suggests the first or the second term, whichever starts next """
    monkeypatch.setattr(plan_offer, 'today', lambda: datetime.date(*date))
    assert next_term() == { 'year': term[0], 'term': term[1] }

# Copy ---------------------------------------------------------------------------------------------

def copied(offer_id: int) -> list:
    """ Return what the unit decided of the sections of the offer, in order """
    # The texts of the schedules are in the language of a request
    with app.test_request_context():
        return [(section.offered_course.code, section.number, section.professor_ids,
            section.schedule(), section.room, section.virtuality) for section in db.session.scalars(
            db.select(CourseSection).filter_by(offer_id=offer_id).order_by(CourseSection.id))]

def test_copy_offer(manager, units, unit_url, people, log_events):
    """ The copy of an offer has its sections, with what the unit decided, but the professors who
    no longer are, and the dates of its form. Both change apart """
    support.add_offer(app, 1, start_date=datetime.date(2027, 3, 8), weeks=16)
    for code, number, names, schedule in (('CI-0112', 1, ('ann', 'eve'), 'L 9-12, J 10-12'),
            ('CI-0112', 5, (), ''), ('CI-0148', 1, ('eve',), 'S 8-12')):
        support.add_offered_section(app, 1, code, [people[name] for name in names], schedule,
            number=number, room='Aula 102', virtuality='low')
    with app.app_context():
        db.session.get(User, people['eve'].id).status = 'suspended'
        AcademicUnit.find(units['ECCI']).campus_code = 21
        db.session.commit()
    before = copied(1)
    page = html.unescape(manager.get(unit_url).text)
    assert '{"duration": "semester", "term": "I", "weeks": 16, "year": 2028}' in page
    data = { **OFFER, 'year': '2028', 'start_date': '2028-03-06', 'weeks': '15' }
    response = manager.post('/admin/offers/1/copy', data=data)
    assert response.status_code == 200 and rows(response.text) == ['offers_of_plan_1', 'offer_2',
        'offer_1']
    assert '3 sections copied from 2027-I to 2028-I.' in response.text
    assert offers() == [(1, '2027-I', 'published'), (1, '2028-I', 'preparation')]
    assert copied(1) == before and copied(2) == [
        ('CI-0112', 1, [people['ann'].id], 'Mon 9:00-12:00, Thu 10:00-12:00', 'Aula 102', 'low'),
        ('CI-0148', 1, [], 'Sat 8:00-12:00', 'Aula 102', 'low'),
        ('CI-0112', 5, [], '', 'Aula 102', 'low')]
    with app.app_context():
        section = db.session.get(CourseSection, 4)
        assert (section.period(), section.start_date, section.weeks, section.campus_code) == \
            ('2028-I', datetime.date(2028, 3, 6), 15, 21)
        assert (section.unit_ids, section.course_id) == ([units['ECCI']], None)
    assert [event['data'] for event in log_events('plan_offer')] == [{ 'action': 'add',
        'offer_id': 2, 'plan_id': 1, 'year': 2028, 'term': 'I', 'start_date': '2028-03-06',
        'duration': 'semester', 'weeks': 15, 'source_offer_id': 1, 'sections': 3 }]
    assert manager.post('/admin/offers/2/delete').status_code == 302
    assert copied(1) == before

def test_copy_shared_courses(manager, units, unit_url):
    """ The sections of a course that two plans share are copied with the first of their offers, and
    the course keeps the ones that it has in the term. The ones that other units offer, and the ones
    of the courses that left the plan, are not copied """
    assert unit_url
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '09', 'start_year': 2010 }], code='900')
    support.add_plan_courses(app, 3, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0200', 'Redes', 4, 2)])
    support.add_degree(app, units['FI'], plans=[{ 'code': '10', 'start_year': 2010 }], code='901')
    support.add_plan_courses(app, 4, [('CI-0112', 'Programación I', 4, 1)])
    for plan_id in (1, 3, 4):
        support.add_offer(app, plan_id)
    for offer_id, code, number in ((1, 'CI-0112', 1), (1, 'CI-0127', 1), (1, 'CI-0148', 1),
            (2, 'CI-0200', 1), (3, 'CI-0112', 9)):
        support.add_offered_section(app, offer_id, code, number=number)
    with app.app_context():
        db.session.delete(db.session.scalar(db.select(PlanCourse).filter(
            PlanCourse.course.has(code='CI-0148'))))
        db.session.commit()
    data = { **OFFER, 'term': 'II', 'start_date': '' }
    response = manager.post('/admin/offers/2/copy', data=data)
    assert '2 sections copied' in response.text and 'already had' not in response.text
    assert [section[:2] for section in copied(4)] == [('CI-0112', 1), ('CI-0200', 1)]
    response = manager.post('/admin/offers/1/copy', data=data)
    assert '1 section copied' in response.text
    assert 'theirs were not copied: CI-0112.' in response.text
    assert [section[:2] for section in copied(5)] == [('CI-0127', 1)]

@pytest.mark.usefixtures('unit_url')
def test_refused_copies(manager, monkeypatch, log_events):
    """ A copy goes to a term without an offer of the plan, and has the limits of any other offer.
    An error copies nothing """
    support.add_offer(app, 1)
    for number in (1, 2):
        support.add_offered_section(app, 1, 'CI-0112', number=number)
    data = { **OFFER, 'term': 'II' }
    url = '/admin/offers/1/copy'
    assert manager.post(url, data=OFFER).json['errors'].keys() == { 'term' }
    assert manager.post(url, data={ **data, 'weeks': 'x' }).json['errors'].keys() == { 'weeks' }
    assert manager.post('/admin/offers/9/copy', data=data).status_code == 404
    monkeypatch.setattr(offer_controller, 'MAX_OFFER_SECTIONS', 1)
    assert manager.post(url, data=data).json['errors']['term'] == \
        'An offer has at most 1 sections.'
    monkeypatch.undo()
    monkeypatch.setattr(offer_controller, 'commit_unique', lambda: db.session.rollback() or False)
    assert manager.post(url, data=data).json['errors']['term'].startswith('The offer could not')
    monkeypatch.undo()
    monkeypatch.setattr(offer_controller, 'MAX_OFFERS', 1)
    assert manager.post(url, data=data).json['errors'].keys() == { 'term' }
    assert len(offers()) == 1 and support.count(app, CourseSection) == 2
    assert log_events('plan_offer') == []

# States -------------------------------------------------------------------------------------------

def test_publish(manager, unit_url, log_events):
    """ An offer is published and taken back to its preparation, and twice changes nothing """
    offer_id = support.add_offer(app, 1, is_published=False)
    for value, state in (('1', 'published'), ('1', 'published'), ('0', 'preparation')):
        response = manager.post(f'/admin/offers/{offer_id}/publish', data={ 'published': value })
        assert response.status_code == 302
        assert response.location.endswith(f'{unit_url}?offer={offer_id}#offer')
        assert offers() == [(1, '2027-I', state)]
    for data in ({}, { 'published': 'x' }):
        assert manager.post(f'/admin/offers/{offer_id}/publish', data=data).status_code == 400
    assert [event['data'] for event in log_events('plan_offer')] == [
        { 'action': 'publish', 'offer_id': 1 }, { 'action': 'unpublish', 'offer_id': 1 }]

def test_delete(manager, unit_url, log_events):
    """ A deleted offer leaves the plan and its other offers """
    for term in ('I', 'II'):
        support.add_offer(app, 1, term=term)
    response = manager.post('/admin/offers/1/delete')
    assert response.status_code == 302 and response.location.endswith(f'{unit_url}#offer')
    assert offers() == [(1, '2027-II', 'published')]
    assert manager.post('/admin/offers/1/delete').status_code == 404
    assert [event['data'] for event in log_events('plan_offer')] == [{ 'action': 'delete',
        'offer_id': 1, 'plan_id': 1, 'year': 2027, 'term': 'I', 'start_date': None,
        'duration': 'semester', 'weeks': None, 'sections': 0 }]

# Page ---------------------------------------------------------------------------------------------

def test_courses_of_the_offer(client, unit_url):
    """ An offer has the courses of its plan that the unit, or one inside it, teaches, with their
    terms: neither the ones of other units nor the slots """
    support.add_offer(app, 1)
    assert 'offered_courses_title' not in client.get(unit_url).text
    page = client.get(f'{unit_url}?offer=1').text.rpartition('offered_courses_title')[2]
    courses = page[page.index('<tbody'):page.index('</table>')]
    assert re.findall(r'[A-Z]{2,3}-\d*', courses) == ['CI-0112', 'CI-0127', 'CI-0148']
    assert '<b>' not in courses and 'Bases <b>de</b> datos' in html.unescape(courses)
    assert re.findall(r'<td class="?term"?[^>]*>([^<]+)', courses) == ['Term I · No sections',
        'Term II · No sections', 'Electives · No sections']

def test_buttons_wait_for_the_scripts(manager, unit_url):
    """ Without scripts, the buttons that publish and delete would not ask: they come hidden """
    support.add_offer(app, 1)
    page = manager.get(unit_url).text
    forms = re.findall(r'<form[^>]*action="?/admin/offers/.*?</form>', page, re.DOTALL)
    assert len(forms) == 2
    for form in forms:
        assert 'data-confirm' in form and re.search(r'<button[^>]*\shidden', form)

@pytest.fixture(name='people')
def fixture_people(units, make_user, professor) -> dict:
    """ Who opens the page: visitor, student, prof, a professor of ECCI, ann, a former one, dean,
    who heads ECCI, boss, the unit that contains it, and eve, another unit """
    people = { 'visitor': None, 'student': make_user('student'), 'prof': professor,
        **{ name: make_user(name, fullname=name.title(), roles=('professor',))
            for name in ('ann', 'dean', 'boss', 'eve') } }
    support.add_professor(app, units['ECCI'], professor)
    support.add_professor(app, units['ECCI'], people['ann'], status='retired')
    with app.app_context():
        for name, head in (('ECCI', 'dean'), ('FI', 'boss'), ('FC', 'eve')):
            AcademicUnit.find(units[name]).head_id = people[head].id
        db.session.commit()
    return people

@pytest.mark.parametrize('name, sees, changes', [('visitor', False, False),
    ('student', False, False), ('eve', False, False), ('ann', False, False), ('prof', True, False),
    ('dean', True, True), ('boss', True, True)])
def test_who_sees_and_changes_offers(client, units, unit_url, people, name, sees, changes): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ Everybody sees the published offers. The ones in preparation only exist for who manages the
    unit, who changes them, and for its professors """
    support.add_offer(app, 1)
    support.add_offer(app, 1, is_published=False, term='II')
    if people[name]:
        client.login(people[name])
    page = html.unescape(client.get(unit_url).text)
    assert rows(page) == ['offers_of_plan_1', *(['offer_2'] if sees else []), 'offer_1']
    assert (ADD_URL in page) == ('publish_form' in page) == ('offer_form' in page) == changes
    for query, status in (('1', 200), ('2', 200 if sees else 404), ('3', 404), ('x', 404),
            ('', 404), ('9' * 30, 404)):
        assert client.get(f'{unit_url}?offer={query}').status_code == status, query
    # The offer is not one of another unit
    assert client.get(f'/unit/{units["FC"]}?offer=1').status_code == 404
    before = offers()
    for url, data in ((ADD_URL, { **OFFER, 'term': 'III' }), ('/admin/offers/1', OFFER),
            ('/admin/offers/1/copy', { **OFFER, 'year': '2028', 'start_date': '' }),
            ('/admin/offers/2/publish', { 'published': '1' }), ('/admin/offers/1/delete', {})):
        response = client.post(url, data=data)
        if changes:
            assert response.status_code in (200, 302), url
        else:
            assert response.status_code == 403 or '/user' in response.location, url
    assert (offers() != before) == changes

def test_page_without_offers(client, manager, unit_url):
    """ Only who manages the unit sees the plans without offers """
    assert rows(manager.get(unit_url).text) == ['offers_of_plan_1']
    client.logout()
    page = client.get(unit_url).text
    assert rows(page) == [] and 'The unit has not published its offer of courses.' in page
