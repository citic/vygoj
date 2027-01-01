""" The offers of the free courses of the academic units (#253): permanent, of a year, or of a term,
and of any duration, with their sections numbered from 999 down, which are apart from the ones that
the unit offers for its degrees in the same term, also their coordinators. See "Offers of free
courses" in design/readme.adoc """
import html
import io
import json
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection, section_code
from db import db
from offers import plan_offer
from offers.plan_offer import PlanOffer
from offers.teaching_team import TeachingTeam

app = conftest.app

# The plan 2 is the one of the free courses, and the plan 1 the one of a degree
ADD_URL = '/admin/plans/2/offers/new'
PERMANENT_FIELDS = { 'year': 0, 'term': '', 'duration': 'indefinite', 'weeks': None }
PERMANENT = { 'year': '', 'term': '', 'duration': 'indefinite' }
SECTION = { 'virtuality': 'virtual', 'in_team': 'y' }

@pytest.fixture(name='people')
def fixture_people(units, make_user) -> dict:
    """ ECCI has a degree with CI-0112 and CI-0113 in its plan 1, and free courses with CI-0112 and
    PY-1 in the plan 2. Return ann and bob, professors, and a student """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2017 }])
    support.add_degree(app, units['ECCI'], code='420799', level='free', title='Free',
        plans=[{ 'code': '42079901', 'start_year': 2020 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    support.add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, None),
        ('PY-1', 'Python', 0, 1)])
    return { 'student': make_user('student'), **{ name: make_user(name,
        fullname=f'{name.title()} Mora', roles=('professor',)) for name in ('ann', 'bob') } }

@pytest.fixture(name='manager')
def fixture_manager(client, admin, people):
    """ The administrator logged in """
    assert people
    client.login(admin)
    return client

@pytest.fixture(name='page')
def fixture_page(manager, units):
    """ A function that gets the page of ECCI, of the offer of the given id """
    def page(offer_id: int = None):
        return manager.get(f'/unit/{units["ECCI"]}' + (f'?offer={offer_id}' if offer_id else ''))
    return page

def offers() -> list:
    """ Return the plan and the values of the offers of the database """
    with app.app_context():
        return [(offer.plan_id, offer.year, offer.term, offer.duration, offer.weeks) for offer in
            db.session.scalars(db.select(PlanOffer).order_by(PlanOffer.id))]

def add_url(offer_id: int, code: str) -> str:
    """ Return the URL that adds a section of the course to the offer """
    course_id = support.institution_course_id(app, code)
    return f'/admin/offers/{offer_id}/courses/{course_id}/sections/new'

def shown_numbers(response) -> list:
    """ Return the numbers of the sections of the table of an offer """
    return re.findall(r'<button [^>]*class="choose code"[^>]*>(\d+)</button>', response.text)

def suggested(response, url: str) -> dict:
    """ Return the values of the form of the button of the page with the URL """
    match = re.search(rf'data-url="?{re.escape(url)}[^"\s]*"? data-values=\'([^\']*)\'',
        response.text)
    return json.loads(html.unescape(match[1]))

def teams() -> list:
    """ Return the code and the username of the coordinator of the teams of the database """
    with app.app_context():
        return sorted((team.code(), team.coordinator and team.coordinator.username)
            for team in db.session.scalars(db.select(TeachingTeam)))

# Offers -------------------------------------------------------------------------------------------

def test_add_offers(manager, page, monkeypatch, log_events):
    """ The form suggests the permanent offer, and once the plan has it, the next term. The table
    has the permanent one first. The degrees only have offers of a term """
    monkeypatch.setattr(plan_offer, 'next_term', lambda: { 'year': 2027, 'term': 'II' })
    assert suggested(page(), ADD_URL) == { 'year': None, 'term': '', 'duration': 'indefinite' }
    response = manager.post(ADD_URL, data={ **PERMANENT, 'weeks': '4' })
    assert response.status_code == 200
    assert suggested(response, ADD_URL) == { 'year': 2027, 'term': 'II' }
    for fields in ({ 'year': '2027', 'term': '', 'duration': 'annual' },
            { 'year': '2027', 'term': 'I', 'duration': 'monthly', 'weeks': '4' }):
        response = manager.post(ADD_URL, data=fields)
        assert response.status_code == 200
    # An indefinite section has no weeks
    assert offers() == [(2, 0, '', 'indefinite', None), (2, 2027, '', 'annual', None),
        (2, 2027, 'I', 'monthly', 4)]
    names = re.findall(r'<td class="?name"?><a [^>]*><span class="?code"?>([^<]*)', response.text)
    assert names == ['Permanent', '2027-I', '2027']
    assert '0-' not in ''.join(names) and 'Indefinite' in support.cells(response, 'lessons')
    assert suggested(response, '/admin/offers/1') == { **PERMANENT, 'year': None,
        'start_date': None, 'weeks': None }
    assert log_events('plan_offer')[0]['data'] == { 'action': 'add', 'offer_id': 1, 'plan_id': 2,
        'year': 0, 'term': '', 'start_date': None, 'duration': 'indefinite', 'weeks': None }
    for fields in (PERMANENT, { **PERMANENT, 'year': '2027' }):
        response = manager.post('/admin/plans/1/offers/new', data=fields)
        assert set(response.json['errors']) == { 'term', 'duration',
            *([] if fields['year'] else ['year']) }

@pytest.mark.usefixtures('people')
@pytest.mark.parametrize('fields, name, message', [
    ({}, 'term', 'The plan has a permanent offer already.'),
    ({ 'year': '2027' }, 'term', 'The plan has another offer of this year.'),
    ({ 'year': '2027', 'term': 'I' }, 'term', 'The plan has another offer in this term.'),
    ({ 'term': 'I' }, 'year', 'Write the year of the term.'), ({ 'year': '0' }, 'year', None),
    ({ 'year': '1' }, 'year', None), ({ 'term': 'IV' }, 'term', None),
    ({ 'duration': 'x' }, 'duration', None), ({ 'start_date': '0026-01-01' }, 'start_date', None),
    ({ 'year': '2028', 'start_date': '2030-01-01' }, 'start_date', None)])
def test_invalid_offers(manager, log_events, fields, name, message):
    """ The errors of the form are answered by field, and nothing is stored """
    for period in ({ 'year': 0, 'term': '' }, { 'term': '' }, {}):
        support.add_offer(app, 2, **period)
    response = manager.post(ADD_URL, data={ **PERMANENT, **fields })
    assert response.status_code == 400 and list(response.json['errors']) == [name]
    assert message in (None, response.json['errors'][name])
    assert len(offers()) == 3 and not log_events('plan_offer')

def test_edit_and_copy(manager, people, page):
    """ A permanent offer is copied to a term with its sections and coordinators, and is not another
    one while it has sections """
    support.add_offer(app, 2, year=0, term='', duration='indefinite')
    support.add_offered_section(app, 1, 'PY-1', [people['ann']], number=999)
    support.add_team(app, 'PY-1', people['ann'], year=0, term='', kind='free')
    term = { 'year': '2027', 'term': 'I', 'duration': 'monthly' }
    assert list(manager.post('/admin/offers/1', data=term).json['errors']) == ['term']
    values = suggested(page(), '/admin/offers/1/copy')
    assert values['year'] and values['term'] and values['duration'] == 'indefinite'
    assert manager.post('/admin/offers/1/copy', data=term).status_code == 200
    assert offers()[1] == (2, 2027, 'I', 'monthly', None)
    assert teams() == [('UCR-PY1-0000x-free', 'ann'), ('UCR-PY1-2027a-free', 'ann')]
    with app.app_context():
        copy = db.session.get(CourseSection, 2)
        assert (copy.number, copy.kind, copy.duration, copy.period()) == (999, 'free', 'monthly',
            '2027-I')
    # Without sections, it goes to another term with its teams
    manager.post('/admin/offers/2/sections/2/delete')
    assert manager.post('/admin/offers/2', data={ **term, 'term': '' }).status_code == 200
    assert offers()[1][:3] == (2, 2027, '') and teams()[1][0] == 'UCR-PY1-2027x-free'

# Sections -----------------------------------------------------------------------------------------

def test_numbers(manager, people, page, course_repo):
    """ The free sections are numbered from 999 down, and the others from 001 up, without the
    numbers of the other ones of the course in the term, nor the ones of professors out of the
    units """
    assert course_repo
    for plan_id in (1, 2):
        support.add_offer(app, plan_id)
    assert [suggested(page(offer_id), add_url(offer_id, 'CI-0112'))['number']
        for offer_id in (1, 2)] == ['001', '999']
    support.add_offered_section(app, 1, 'CI-0112', [people['ann']], number=999)
    support.add_offered_section(app, 2, 'CI-0112', number=998)
    support.add_section(app, year=2027, term='I', number=997)
    assert suggested(page(2), add_url(2, 'CI-0112'))['number'] == '996'
    assert suggested(page(2), add_url(2, 'PY-1'))['number'] == '999'
    response = manager.post(add_url(2, 'CI-0112'), data={ **SECTION, 'number': '999' })
    assert 'another section with this number' in response.json['errors']['number']
    # The new ones are of the offer, and its code tells its permanent period
    support.add_offer(app, 2, year=0, term='', duration='indefinite')
    response = manager.post(add_url(3, 'CI-0112'), data={ **SECTION, 'number': '999' })
    assert shown_numbers(response) == ['999']
    with app.app_context():
        section = db.session.get(CourseSection, 4)
        assert (section.kind, section_code(section), section.period()) == ('free', '0000x00999', '')

def test_offers_are_apart(people, page):
    """ The offers of a term show the sections of a shared course of their own kind, also in the
    schedule of the week """
    for plan_id in (1, 2):
        support.add_offer(app, plan_id)
    support.add_offered_section(app, 1, 'CI-0112', [people['ann']], 'L 9-12', number=1)
    support.add_offered_section(app, 2, 'CI-0112', [people['bob']], 'L 9-12', number=999)
    for offer_id, own, other in ((1, '001', '999'), (2, '999', '001')):
        response = page(offer_id)
        assert shown_numbers(response) == [own]
        assert f'"number": "{own}"' in html.unescape(response.text)
        assert f'"number": "{other}"' not in html.unescape(response.text)

def test_delete(manager, people):
    """ An offer is deleted with the coordinators of its courses, not with the ones of the other
    kind in the same term, which do not take its sections """
    for plan_id in (1, 2):
        support.add_offer(app, plan_id)
        support.add_offered_section(app, plan_id, 'CI-0112', number=plan_id)
    support.add_team(app, 'CI-0112', people['ann'], year=2027)
    support.add_team(app, 'CI-0112', people['bob'], year=2027, kind='free')
    assert teams() == [('UCR-CI0112-2027a', 'ann'), ('UCR-CI0112-2027a-free', 'bob')]
    assert manager.post('/admin/offers/2/delete').status_code == 302
    assert teams() == [('UCR-CI0112-2027a', 'ann')] and len(offers()) == 1
    with app.app_context():
        assert [section.offer_id for section in db.session.scalars(db.select(CourseSection))] \
            == [1]

def test_import(manager):
    """ A file does not add a section with the number of one of the other kind """
    for plan_id in (1, 2):
        support.add_offer(app, plan_id)
    support.add_offered_section(app, 1, 'CI-0112', number=5)
    text = 'code,number\nCI-0112,5\nCI-0112,999\nPY-1,5\n'
    def send(text: str):
        return manager.post('/admin/offers/2/import', data={ 'sections': (io.BytesIO(
            text.encode()), 'offer.csv') })
    response = send(text)
    assert 'the course has another section with this number' in response.text
    assert support.cells(response, 'line', 'th') == ['2']
    response = send(text.replace('CI-0112,5\n', ''))
    assert support.cells(response, 'import_state') == ['New', 'New']

# Teams and professors -----------------------------------------------------------------------------

def test_teams_are_apart(client, people, manager, log_events):
    """ Each kind of sections of a course has its own coordinator in a term, who only configures
    their ones """
    for plan_id in (1, 2):
        support.add_offer(app, plan_id)
        support.add_offered_section(app, plan_id, 'CI-0112', number=plan_id)
    course_id = support.institution_course_id(app, 'CI-0112')
    for offer_id, name in ((1, 'ann'), (2, 'bob')):
        assert manager.post(f'/admin/offers/{offer_id}/courses/{course_id}/coordinator', data={
            'coordinator': people[name].fullname, 'coordinator_id': people[name].id
            }).status_code == 200
    assert teams() == [('UCR-CI0112-2027a', 'ann'), ('UCR-CI0112-2027a-free', 'bob')]
    assert log_events('teaching_team')[1]['data']['team_code'] == 'UCR-CI0112-2027a-free'
    client.login(people['bob'])
    assert client.get('/section/1').status_code == 403
    page = client.get('/section/2').text
    assert 'You coordinate CI0112 in the open courses of 2027-I, so only you' in \
        html.unescape(page)
    data = { 'duration': 'monthly', 'weeks': '4', 'start_date': '2027-02-01',
        'modality': 'self_paced', 'self_enroll': 'y', 'cost': '0', 'currency': 'USD' }
    assert client.post('/section/2', data=data).status_code == 302
    with app.app_context():
        assert [(section.configured, section.modality) for section in db.session.scalars(
            db.select(CourseSection).order_by(CourseSection.id))] == [(False, 'regular'),
            (True, 'self_paced')]

def test_professor_of_a_permanent_section(client, people, units):
    """ The professor of a permanent section teaches now, also before they configure it, which they
    do without year, term, nor weeks. Students enroll in it then """
    support.add_professor(app, units['ECCI'], people['ann'])
    support.add_offer(app, 2, year=0, term='', duration='indefinite')
    support.add_offered_section(app, 1, 'PY-1', [people['ann']], number=999)
    support.add_team(app, 'PY-1', people['bob'], year=0, term='', kind='free')
    page = client.get(f'/unit/{units["ECCI"]}').text
    assert 'Ann Mora' in page
    client.login(people['bob'])
    page = html.unescape(client.get('/section/1').text)
    assert 'You coordinate PY1 in the permanent open courses, so only you' in page
    data = { 'duration': 'indefinite', 'start_date': '2026-01-01', 'modality': 'self_paced',
        'self_enroll': 'y', 'cost': '0', 'currency': 'USD', 'year': '2030', 'term': 'I' }
    assert client.post('/section/1', data=data).status_code == 302
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        assert section.configured and (section.year, section.term, section.weeks) == (0, '', None)
        assert section.kind == 'free' and section.is_open()
    client.login(people['student'])
    assert client.post('/section/1/enroll').status_code == 302
    with app.app_context():
        assert CourseSection.student_counts([db.session.get(CourseSection, 1)]) == { 1: 1 }

def test_marks_of_open_courses(client, people, course_repo):
    """ The card of a course tells that it is an open one, or its rows if only some of its sections
    are, as the ones that a professor teaches. The open courses are apart from the others where the
    user is enrolled or may enroll, so their cards have only open sections """
    def marks(user) -> dict:
        """ Return the elements with the mark of each list of the home page of the user """
        client.login(user)
        return { name: found for name, text in support.course_lists(client.get('/')).items()
            if (found := set(re.findall(r'<(li|small) class="?course_kind', text))) }
    professor, student = course_repo.professor, people['student']
    support.add_section(app, number=3)
    assert marks(professor) == marks(student) == {}
    support.enroll(app, student, support.add_section(app, self_enroll=True, number=4,
        **PERMANENT_FIELDS))
    # The professor may also enroll in the section
    assert marks(professor) == { 'taught_courses': { 'small' }, 'free_courses': { 'li' } }
    assert marks(student) == { 'free_courses': { 'li' } }
