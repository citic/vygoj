""" The institutions that professors ask for (#257): who sends a request, corrects it, and discards
it, who sees it, how an administrator accepts it, which makes the institution headed by the
professor, or rejects it with a reason, and what the professor then does as its rector. See
"Requests of institutions" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from test_academic_units import roles, send, tree
from db import db
from units.academic_unit import AcademicUnit
from units.institution_request import InstitutionRequest
from users import User

app = conftest.app
URL = '/institutions/request'
REVIEW_URL = '/admin/institution-requests/1'
FIELDS = { 'name': 'Programming with Ana', 'acronym': 'PWA', 'institution_type': 'private',
    'website': 'https://ana.example.org', 'message': 'Courses for\nteachers' }

@pytest.fixture(name='ana')
def fixture_ana(client, make_user) -> support.TestUser:
    """ A professor with a session """
    ana = make_user('ana', roles=('professor',), fullname='Ana Mora', email='ana@example.org')
    client.login(ana)
    return ana

@pytest.fixture(name='request_sent')
def fixture_request_sent(client, ana, admin) -> dict:
    """ A request of Ana, with the session of an administrator who reviews it. Return the data of
    the form that accepts it """
    assert ana and client.post(URL, data=FIELDS).status_code == 302
    client.login(admin)
    return { 'version': version(client) }

def version(client) -> str:
    """ Return the version of the request that its page has """
    return html.unescape(re.search(r'name="?version"? value="?([^" >]+)',
        client.get(REVIEW_URL).text)[1])

def requests() -> list:
    """ Return the names and the reasons of the rejection of the requests """
    with app.app_context():
        return [tuple(row) for row in db.session.execute(db.select(InstitutionRequest.name,
            InstitutionRequest.reject_reason).order_by(InstitutionRequest.id))]

# Professors ---------------------------------------------------------------------------------------

@pytest.mark.parametrize('user_roles', [None, ('student',), ('assistant',), ('staff',),
    ('professor', 'admin')])
def test_who_asks_for_an_institution(client, make_user, user_roles):
    """ Only the professors ask for institutions. The administrators add them without asking """
    if user_roles:
        client.login(make_user('eve', roles=user_roles))
    assert client.get(URL).status_code == 403
    assert client.post(URL, data=FIELDS).status_code == 403
    assert client.post(f'{URL}/discard').status_code == 403
    assert URL not in client.get('/institutions').text and not requests()

def test_send_a_request(client, ana, make_user, log_events):
    """ A request is not an institution: only its professor and the administrators see it. The log
    has neither the message nor who sent it, but as its user """
    assert URL in client.get('/institutions').text
    assert client.post(URL, data=FIELDS).headers['Location'] == '/institutions#requests'
    assert requests() == [('Programming with Ana', None)] and not tree()
    assert 'You requested Programming with Ana (PWA)' in client.get('/institutions').text
    form = client.get(URL).text
    assert 'Programming with Ana' in form and 'teachers' in form
    event, = log_events('institution_request')
    assert event['user'] == ana.username and event['data'] == { 'action': 'send', 'request_id': 1,
        **{ name: value for name, value in FIELDS.items() if name != 'message' } }
    for user in (make_user('bob', roles=('professor',)), make_user('sam'), None):
        client.logout()
        if user:
            client.login(user)
        for url in ('/institutions', '/menu/units', '/menu/search?q=Programming'):
            assert 'Programming with' not in client.get(url).text
        assert client.get(REVIEW_URL).status_code == 403

def test_one_request_at_a_time(client, ana, make_user):
    """ A second request takes the place of the first one. Each professor has theirs """
    assert ana
    for name in ('First', 'Second'):
        client.post(URL, data={ **FIELDS, 'name': name })
    assert requests() == [('Second', None)]
    client.login(make_user('bob', roles=('professor',)))
    client.post(URL, data={ **FIELDS, 'name': 'Third' })
    assert requests() == [('Second', None), ('Third', None)]
    client.post(f'{URL}/discard')
    assert requests() == [('Second', None)] and URL in client.get('/institutions').text
    # Discarding again does nothing
    assert client.post(f'{URL}/discard').status_code == 302 and len(requests()) == 1

@pytest.mark.parametrize('fields', [{ 'name': '' }, { 'name': 'x' * 129 }, { 'acronym': 'x' * 17 },
    { 'institution_type': '' }, { 'institution_type': 'personal' }, { 'message': 'x' * 501 },
    { 'website': 'http://ana.example.org' }, { 'website': 'javascript:alert(1)' },
    { 'name': 'universidad NACIONAL' }])
def test_requests_that_are_not_valid(client, ana, fields):
    """ The form refuses what the form of an institution does, also the name of another one """
    assert ana
    support.add_unit(app, 'Universidad Nacional')
    page = client.post(URL, data={ **FIELDS, **fields })
    assert page.status_code == 200 and 'field_error' in page.text and not requests()

def test_requests_of_deleted_users(client, ana, admin):
    """ The request of a user is deleted with them """
    client.post(URL, data=FIELDS)
    client.login(admin)
    client.post(f'/admin/users/{ana.id}/delete')
    assert not requests() and 'id=requests' not in client.get('/institutions').text.replace('"', '')

# Administrators -----------------------------------------------------------------------------------

def test_review_a_request(client, request_sent, units):
    """ The administrators see how many requests wait in the header, and open each one from the list
    of institutions. Its page tells who sent it, what they wrote, and what they could do """
    assert request_sent and units
    page = client.get('/institutions').text
    assert REVIEW_URL in page and '1 institution request' in page
    assert support.cells(client.get('/institutions'), 'requester') == ['Ana Mora']
    page = html.unescape(client.get(REVIEW_URL).text)
    for text in ('Programming with Ana (PWA)', 'Ana Mora', 'ana@example.org',
            'https://ana.example.org', '<p>Courses for<p>teachers', 'Give the professor role',
            'share with the administrative staff'):
        assert text in page

def test_accept_a_request(client, ana, request_sent, log_events):
    """ The institution that an administrator accepts is as any other one, headed by the professor,
    who gets the staff role and may ask for another one """
    response = client.post(f'{REVIEW_URL}/accept', data=request_sent)
    assert response.headers['Location'] == '/institutions/1#unit_1'
    assert tree() == ['PWA'] and not requests()
    assert roles(ana) == ['professor', 'staff']
    with app.app_context():
        assert AcademicUnit.find(1).values() == { 'name': 'Programming with Ana',
            'acronym': 'PWA', 'institution_type': 'private', 'code': None, 'course_prefixes': [],
            'campus': '', 'campus_code': 0, 'parent_id': None, 'head': 'ana',
            'website': 'https://ana.example.org', 'logo_url': None, 'logo_guid': None,
            'coordinators_see_grades': False, 'email_domains': [] }
    assert log_events('institution_request')[-1]['data']['unit_id'] == 1
    assert log_events('academic_unit')[-1]['data']['action'] == 'add'
    assert log_events('user_update')[-1]['data']['username'] == 'ana'
    assert 'institution request' not in client.get('/institutions').text
    client.login(ana)
    assert URL in client.get('/institutions').text
    client.post(URL, data={ **FIELDS, 'name': 'Another' })
    assert requests() == [('Another', None)]

def test_reject_a_request(client, ana, request_sent, log_events):
    """ The professor sees the reason of the rejection, which is not logged, and sends the request
    again, which is pending again. It needs a reason """
    for reason in ('', ' \n', 'x' * 501):
        page = client.post(f'{REVIEW_URL}/reject', data={ **request_sent, 'reason': reason })
        assert page.status_code == 200 and 'field_error' in page.text
    data = { **request_sent, 'reason': 'Write <b>your</b> name' }
    assert client.post(f'{REVIEW_URL}/reject', data=data).status_code == 302
    assert requests() == [('Programming with Ana', 'Write <b>your</b> name')] and not tree()
    assert REVIEW_URL not in client.get('/institutions').text
    assert 'reason' not in log_events('institution_request')[-1]['data']
    client.login(ana)
    page = client.get('/institutions').text
    assert 'rejected your request' in page and 'Write &lt;b' in page and '<b>your' not in page
    client.post(URL, data={ **FIELDS, 'name': 'Ana Mora' })
    assert requests() == [('Ana Mora', None)]

@pytest.mark.parametrize('action', ['accept', 'reject'])
def test_requests_that_changed(client, ana, admin, request_sent, action):
    """ Nobody answers a request that its professor changed after they read it, nor one that
    somebody else answered """
    data = { **request_sent, 'reason': 'No' }
    client.login(ana)
    client.post(URL, data={ **FIELDS, 'name': 'Universidad de Costa Rica' })
    client.login(admin)
    for sent in (data, { 'reason': 'No' }):
        response = client.post(f'{REVIEW_URL}/{action}', data=sent)
        assert response.headers['Location'] == REVIEW_URL
    assert requests() == [('Universidad de Costa Rica', None)] and not tree()
    data['version'] = version(client)
    client.post(f'{REVIEW_URL}/{action}', data=data)
    before = requests(), tree()
    for url in (f'{REVIEW_URL}/accept', f'{REVIEW_URL}/reject'):
        assert client.post(url, data=data).headers['Location'] == '/institutions#requests'
    assert client.get(REVIEW_URL).status_code == 302
    assert client.get(f'/admin/institution-requests/{2 ** 40}').status_code == 302
    assert (requests(), tree()) == before

@pytest.mark.parametrize('change', ['name', 'role', 'status'])
def test_requests_that_cannot_be_accepted(client, ana, request_sent, change):
    """ Neither a request with the name of an institution that was added meanwhile, nor the one of
    who is not an active professor anymore, is accepted. It stays, to be rejected """
    if change == 'name':
        support.add_unit(app, 'programming with ANA')
    with app.app_context():
        user = db.session.get(User, ana.id)
        user.roles = ['student'] if change == 'role' else user.roles
        user.status = 'suspended' if change == 'status' else user.status
        db.session.commit()
    page = client.post(f'{REVIEW_URL}/accept', data=request_sent)
    assert page.status_code == 200 and len(requests()) == 1
    assert tree() == (['programming with ANA'] if change == 'name' else [])
    assert 'staff' not in roles(ana)

@pytest.mark.parametrize('user_roles', [None, ('student',), ('professor',), ('staff',)])
def test_only_administrators_answer(client, request_sent, make_user, user_roles):
    """ Nobody else sees nor answers the requests, neither who sent them """
    client.logout()
    if user_roles:
        client.login(make_user('eve', roles=user_roles))
    assert client.get(REVIEW_URL).status_code == 403
    for action in ('accept', 'reject'):
        data = { **request_sent, 'reason': 'No' }
        assert client.post(f'{REVIEW_URL}/{action}', data=data).status_code == 403
    assert requests() == [('Programming with Ana', None)] and not tree()

# The head of an institution -----------------------------------------------------------------------

@pytest.fixture(name='rector')
def fixture_rector(client, units, make_user) -> support.TestUser:
    """ The head of the UCR of the units fixture, with a session """
    rector = make_user('rector', roles=('professor',), fullname='Rector Rojas')
    with app.app_context():
        AcademicUnit.find(units['UCR']).head_id = rector.id
        db.session.commit()
    client.login(rector)
    return rector

def test_settings_of_a_rector(client, rector, units, log_events):
    """ Who heads an institution changes its settings, but what identifies it nor who heads it,
    whatever they send """
    assert rector
    url = f'/unit/{units["UCR"]}'
    support.set_domains(app, units['UCR'], 'ucr.ac.cr')
    with app.app_context():
        old = AcademicUnit.find(units['UCR']).values()
    page = client.get(url).text
    assert 'settings_tab' in page and '/admin/units/heads' not in page
    response = send(client, url, name='Mine', acronym='MINE', institution_type='private', head='',
        code='01', website='https://www.ucr.ac.cr', campus='Sede', campus_code='11',
        email_domains='una.cr')
    assert response.status_code == 302
    with app.app_context():
        assert AcademicUnit.find(units['UCR']).values() == { **old, 'code': '01',
            'website': 'https://www.ucr.ac.cr', 'campus': 'Sede', 'campus_code': 11 }
    assert set(log_events('academic_unit')[-1]['data']['changes']) == { 'code', 'website',
        'campus', 'campus_code' }
    # The browser does not send the fields that are disabled
    data = { 'website': '', 'code': '', 'campus': '', 'campus_code': '' }
    assert client.post(url, data=data).status_code == 302
    with app.app_context():
        assert AcademicUnit.find(units['UCR']).values() == old

def test_pages_of_a_rector(client, rector, units):
    """ The page of the institution has its calendar and the import of its units for its head, who
    neither deletes it nor changes the other institutions """
    assert rector
    page = client.get(f'/institutions/{units["UCR"]}').text
    assert 'calendar_form' in page and f'/admin/institutions/{units["UCR"]}/import' in page
    assert f'/unit/{units["UCR"]}#settings' in page
    assert f'/admin/units/{units["UCR"]}/delete' not in page
    before = tree()
    assert client.post(f'/admin/units/{units["UCR"]}/delete').status_code == 403
    for url, data in ((f'/unit/{units["UNA"]}', { 'name': 'Mine' }),
            ('/admin/institutions/new', { 'name': 'Mine' }),
            ('/admin/institutions/import', { 'text': 'Mine', 'confirm': '1' }),
            (f'/admin/institutions/{units["UNA"]}/import', { 'text': 'Mine', 'confirm': '1' }),
            (f'/admin/institutions/{units["UNA"]}/calendar', { 'skips_holy_week': 'y' })):
        assert client.post(url, data=data).status_code == 403, url
    assert tree() == before

def test_calendar_and_import_of_a_rector(client, rector, units):
    """ Who heads an institution changes its calendar, and imports units inside it """
    assert rector
    url = f'/admin/institutions/{units["UCR"]}'
    assert client.post(f'{url}/calendar', data={ 'skips_holy_week': 'y' }).status_code == 302
    client.post(f'{url}/import', data={ 'text': 'Sede de Occidente\n', 'confirm': '1' })
    with app.app_context():
        assert AcademicUnit.find(units['UCR']).skips_holy_week
    assert ' Sede de Occidente' in tree()
