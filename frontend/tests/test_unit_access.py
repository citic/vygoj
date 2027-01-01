""" What the heads of the academic units may do (#236): add, change, move, and delete the units
inside theirs, and choose their heads, but nothing of their own unit nor of the others, whatever
their roles; and the users that they find for it. See "Units managed by their heads" in
design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from test_academic_units import roles, send, tree
from db import db
from units import unit_access
from units.academic_unit import AcademicUnit

app = conftest.app
TREE = ['UCR', ' FC', ' FI', '  ECCI', '  EIE', '   PE', 'UNA']

@pytest.fixture(name='dean')
def fixture_dean(make_user) -> support.TestUser:
    """ The head of a faculty, FI """
    return make_user('dean', fullname='Dean Mora', email='dean@ucr.ac.cr')

@pytest.fixture(name='units')
def fixture_units(client, dean) -> dict:
    """ The ids of the units of two institutions by their names, with the dean logged in: UCR, with
    FC and FI, which has two schools, ECCI and EIE, with a program, PE, and UNA """
    units = {}
    for name, parent, head in (('UCR', None, None), ('FI', 'UCR', dean), ('ECCI', 'FI', None),
            ('EIE', 'FI', None), ('PE', 'EIE', None), ('FC', 'UCR', None), ('UNA', None, None)):
        units[name] = support.add_unit(app, name, units.get(parent), head)
    client.login(dean)
    return units

def set_head(unit_id: int, user_id: int | None):
    """ Change the head of the unit in the database, without the roles of the users """
    with app.app_context():
        AcademicUnit.find(unit_id).head_id = user_id
        db.session.commit()

def manages(page: str) -> bool:
    """ Return whether the page of an institution, or of the list, has something of the ones who
    manage units """
    return re.search(r'["=]/admin/|section_count|class="?actions', page) is not None

def head_of(unit_id: int) -> str | None:
    """ Return the username of the head of the unit """
    with app.app_context():
        return AcademicUnit.find(unit_id).values()['head']

# Units --------------------------------------------------------------------------------------------

def test_pages_of_a_head(client, units, dean):
    """ A head sees the page of their institution with the actions of the units inside their own,
    and neither the ones of the other institutions nor what only administrators do """
    assert roles(dean) == ['student', 'staff']
    page = client.get('/institutions').text
    assert f'/institutions/{units["UCR"]}' in page and not manages(page)
    page = client.get(f'/institutions/{units["UNA"]}').text
    assert f'unit_{units["UNA"]}' in page and not manages(page)
    page = client.get(f'/institutions/{units["UCR"]}').text
    ids = { value: name for name, value in units.items() }
    def linked(pattern: str) -> set:
        return { ids[int(number)] for number in re.findall(pattern, page) }
    assert linked(r'id="?unit_(\d+)') == { 'UCR', 'FI', 'ECCI', 'EIE', 'PE', 'FC' }
    assert linked(r'/admin/units/(\d+)/new') == { 'FI', 'ECCI', 'EIE', 'PE' }
    assert linked(r'/unit/(\d+)#settings') == { 'ECCI', 'EIE', 'PE' }
    assert linked(r'/admin/units/(\d+)/delete') == { 'ECCI', 'EIE', 'PE' }
    assert linked(r'/unit/(\d+)#degrees') == { 'FI', 'ECCI', 'EIE', 'PE' }
    assert 'calendar_form' not in page and 'import' not in page and '/admin/users' not in page
    assert 'You head FI' in page

def test_manage_the_units_inside(client, units, log_events):
    """ A head adds units inside their own and inside the ones that it contains, at any level, and
    changes, moves, and deletes them, as themselves in the log """
    response = send(client, f'/admin/units/{units["FI"]}/new', name='EII')
    assert response.headers['Location'].startswith(f'/institutions/{units["UCR"]}#')
    send(client, f'/admin/units/{units["ECCI"]}/new', name='Lab', website='https://ucr.ac.cr')
    send(client, f'/unit/{units["PE"]}', name='Program', parent_id=units['ECCI'])
    client.post(f'/admin/units/{units["EIE"]}/delete')
    assert tree() == ['UCR', ' FC', ' FI', '  ECCI', '   Lab', '   Program', '  EII', 'UNA']
    events = log_events('academic_unit')
    assert [(event['user'], event['data']['action']) for event in events] == [
        ('dean', action) for action in ('add', 'add', 'update', 'delete')]

@pytest.mark.parametrize('name', ['UCR', 'FI', 'FC', 'UNA'])
def test_other_units(client, units, name):
    """ A head changes neither their own unit, nor who heads it, nor the units outside it """
    # The page of every unit is public (test_unit_page.py), without its form
    page = client.get(f'/unit/{units[name]}')
    assert page.status_code == 200 and 'settings_tab' not in page.text
    assert send(client, f'/unit/{units[name]}', name='Mine', head='dean').status_code == 403
    url = f'/admin/units/{units[name]}'
    assert client.post(f'{url}/delete').status_code == 403
    if name != 'FI':
        assert client.get(f'{url}/new').status_code == 403
        assert send(client, f'{url}/new', name='Mine').status_code == 403
    assert tree() == TREE

def test_actions_of_administrators(client, units):
    """ Who heads a unit inside an institution changes neither the institution nor its calendar nor
    the list of institutions, and imports no units. The head of the whole institution does some of
    them (test_institution_requests.py) """
    institution = f'/admin/institutions/{units["UCR"]}'
    for url, data in (('/admin/institutions/new', { 'name': 'Mine' }),
            ('/admin/institutions/import', { 'text': 'Mine', 'confirm': '1' }),
            (f'{institution}/import', { 'text': 'Mine', 'confirm': '1' }),
            (f'{institution}/calendar', { 'skips_holy_week': 'y' }),
            (f'/unit/{units["UCR"]}', { 'name': 'Mine' })):
        assert client.post(url, data=data).status_code == 403, url
    assert client.get('/admin/institutions/new').status_code == 403
    assert tree() == TREE

def test_move_only_inside(client, units):
    """ A head moves a unit only to the places that they manage, or to their own unit """
    url = f'/unit/{units["PE"]}'
    # The tab of the settings is the last one
    settings = client.get(url).text.rpartition('settings_tab')[2]
    options = settings.partition('<select')[2].partition('</select>')[0]
    values = { int(value) for value in re.findall(r'value="?(\d+)', options) }
    assert values == { units['FI'], units['ECCI'], units['EIE'] }
    for name in ('UCR', 'FC', 'UNA'):
        assert send(client, url, name='PE', parent_id=units[name]).status_code == 200
    assert tree() == TREE
    assert send(client, url, name='PE', parent_id=units['FI']).status_code == 302
    assert tree() == ['UCR', ' FC', ' FI', '  ECCI', '  EIE', '  PE', 'UNA']

def test_heads_of_several_units(client, units, dean):
    """ Who also heads another unit manages the units inside both, and moves them between them.
    Heading a unit inside their own one takes nothing from them """
    set_head(units['FC'], dean.id)
    set_head(units['ECCI'], dean.id)
    assert 'settings_tab' in client.get(f'/unit/{units["ECCI"]}').text
    fields = { 'name': 'PE', 'parent_id': units['FC'] }
    assert send(client, f'/unit/{units["PE"]}', **fields).status_code == 302
    assert tree() == ['UCR', ' FC', '  PE', ' FI', '  ECCI', '  EIE', 'UNA']

def test_the_unit_gives_the_access(client, units, make_user):
    """ Who no longer heads the unit loses its access at once, whatever their roles tell, and the
    staff role alone gives none """
    set_head(units['FI'], None)
    assert client.get('/admin/units/heads?q=dean').status_code == 403
    assert not manages(client.get(f'/institutions/{units["UCR"]}').text)
    assert 'settings_tab' not in client.get(f'/unit/{units["ECCI"]}').text
    assert send(client, f'/unit/{units["ECCI"]}', name='Mine').status_code == 403
    client.login(make_user('eve', roles=('staff',)))
    assert not manages(client.get(f'/institutions/{units["UCR"]}').text)
    assert client.post(f'/admin/units/{units["ECCI"]}/delete').status_code == 403
    assert tree() == TREE

def test_visitors_head_nothing(client, units):
    """ Units without head are not the ones of whoever has no user: a visitor manages none """
    client.post('/logout')
    for url in (f'/admin/units/{units["UCR"]}/new', '/admin/units/heads?q=dean'):
        assert client.get(url).status_code == 403, url
    assert send(client, f'/unit/{units["ECCI"]}', name='Mine').status_code == 403
    assert client.post(f'/admin/units/{units["PE"]}/delete').status_code == 403
    assert send(client, f'/admin/units/{units["UCR"]}/new', name='Mine').status_code == 403
    assert tree() == TREE

def test_access_lost_meanwhile(client, units, monkeypatch):
    """ The units that the user heads are read again once the units are locked, so a request that
    waited for the one that took their unit changes nothing """
    lock = unit_access.lock_units
    def lock_late():
        lock()
        db.session.execute(db.update(AcademicUnit).values(head_id=None))
    monkeypatch.setattr(unit_access, 'lock_units', lock_late)
    assert client.post(f'/admin/units/{units["ECCI"]}/delete').status_code == 403
    assert tree() == TREE

def test_units_with_sections(client, units, course_repo):
    """ A unit that offers sections is not deleted by a head either """
    assert course_repo
    support.add_section(app, unit_ids=[units['PE']])
    client.post(f'/admin/units/{units["EIE"]}/delete')
    assert 'offers sections' in client.flashes()[-1][1] and tree() == TREE

# Heads --------------------------------------------------------------------------------------------

def test_choose_heads(client, units, make_user, log_events):
    """ A head chooses the ones of the units inside theirs, who get the staff role and manage what
    is inside their own unit """
    eva = make_user('eva', roles=('professor',))
    support.add_identities(app, units['UCR'], eva)
    fields = { 'name': 'EIE', 'parent_id': units['FI'] }
    assert send(client, f'/unit/{units["EIE"]}', **fields, head='eva').status_code == 302
    assert roles(eva) == ['professor', 'staff']
    assert [event['user'] for event in log_events('user_update')] == ['dean']
    client.login(eva)
    assert send(client, f'/unit/{units["EIE"]}', **fields).status_code == 403
    assert send(client, f'/unit/{units["PE"]}', name='PE', parent_id=units['EIE'],
        head='eva').status_code == 302
    assert head_of(units['PE']) == 'eva' and head_of(units['EIE']) == 'eva'

def found(client, text: str) -> list:
    """ Return the texts of the head field for the users that it finds with the text """
    response = client.get('/admin/units/heads', query_string={ 'q': text })
    return [user['head'] for user in response.json['users']]

def test_users_that_heads_find(client, units, make_user):
    """ Heads find the professors and the staff of their institution by their names, and the other
    users, also the professors of other institutions, only by their whole email, since
    the list of users is only for administrators """
    prof = make_user('prof', fullname='Ana Mora', roles=('professor',), email='prof@ucr.ac.cr')
    support.add_professor(app, units['FC'], prof, status='retired')
    eva = make_user('eva', fullname='Eva Mora', roles=('professor',))
    support.add_identities(app, units['UCR'], eva)
    uma, una = (make_user(name, fullname='Una Mora', roles=('professor',),
        email=f'{name}@una.cr') for name in ('uma', 'una'))
    support.add_identities(app, units['UNA'], uma)
    support.set_head(app, units['UNA'], una)
    ann = make_user('ann', fullname='Ann Mora', email='ann@ucr.ac.cr')
    make_user('sue', fullname='Sue Mora', email='sue@ucr.ac.cr', status='suspended')
    support.add_identities(app, units['UCR'], ann)
    # By their emails, but who has none
    assert found(client, 'mora') == ['prof@ucr.ac.cr', 'dean@ucr.ac.cr', 'eva']
    assert found(client, 'una@una.cr') == ['una@una.cr']
    for text in ('uma', 'una', 'Una Mora', 'ann', 'ann@', 'ann@ucr.ac.c', 'Ann Mora',
            '%@ucr.ac.cr', 'sue@ucr.ac.cr'):
        assert not found(client, text)
    assert found(client, 'ANN@ucr.ac.cr') == ['ann@ucr.ac.cr']
    url, fields = f'/unit/{units["PE"]}', { 'name': 'PE', 'parent_id': units['EIE'] }
    # Neither does the form tell who has a username
    for username in ('ann', 'uma'):
        response = send(client, url, **fields, head=username)
        assert response.status_code == 200 and 'Mora</output>' not in response.text
    assert send(client, url, **fields, head='uma@una.cr').status_code == 302
    assert send(client, url, **fields, head='ann@ucr.ac.cr').status_code == 302
    assert roles(ann) == ['student', 'staff'] and head_of(units['PE']) == 'ann'
    # The head that the unit has stays, by the username that the form shows
    assert 'Ann Mora' in html.unescape(client.get(url).text)
    assert send(client, url, **fields, head='ann').status_code == 302

def test_administrators_who_head_units(client, units, admin):
    """ An administrator who heads a unit still manages all of them """
    set_head(units['PE'], admin.id)
    client.login(admin)
    page = client.get(f'/institutions/{units["UCR"]}').text
    assert 'calendar_form' in page and f'/unit/{units["UCR"]}' in page
    assert 'settings_tab' in client.get(f'/unit/{units["UNA"]}').text
