""" The professors of the academic units (#248): the forms that add, change, and remove them, with
their errors and limits, their base unit, who is shown as inactive because they teach no section,
who manages them, the search of the users, the units with professors, which are not deleted, the
links to their units in the header, and the events of the log, which never tell their status. See
"Professors of the units" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from db import db
from units import professor_controller, unit_professor
from units.academic_unit import AcademicUnit
from units.unit_professor import UnitProfessor, choose_base
from users import User

app = conftest.app

PROFESSOR = { 'user': 'prof', 'appointment': 'tenured', 'weekly_hours': '40', 'status': 'active' }
DAY = datetime.timedelta(days=1)

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

def new_url(unit_id: int) -> str:
    """ Return the URL that adds professors to the unit """
    return f'/admin/units/{unit_id}/professors/new'

def bases() -> dict:
    """ Return whether each unit is the base one of its professors, from the database, as
    {(username, acronym of the unit): is_base} """
    with app.app_context():
        return { (professor.user.username, professor.unit.acronym): professor.is_base
            for professor in db.session.scalars(db.select(UnitProfessor)) }

def shown(response) -> dict:
    """ Return the professors of the tables of the page or fragment, in order, as
    {name: (base unit, status)} """
    assert response.status_code == 200
    names, units, statuses = (support.cells(response, *cell)
        for cell in (('name', 'th'), ('base_unit',), ('status',)))
    # The page of the unit has other tables, whose rows have names too
    return dict(zip(names[-len(units):] if units else [], zip(units, statuses)))

def fields_with_errors(response) -> list:
    """ Return the names of the fields that a refused form has errors in """
    assert response.status_code == 400
    assert all(response.json['errors'].values())
    return sorted(response.json['errors'])

# Forms --------------------------------------------------------------------------------------------

def test_add_professor(manager, units, professor, make_user, course_repo, log_events): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ A registered user is added to a unit, which answers its tables with them, gets the role of
    professor, and is logged. Who teaches no section of the unit is among the former ones """
    assert course_repo
    ann = make_user('ann', fullname='Ann Mora', email='ann@ucr.ac.cr')
    support.add_section(app, unit_ids=[units['ECCI']])
    url = f'/unit/{units["ECCI"]}'
    assert 'The unit has no professors.' in manager.get(url).text
    response = manager.post(new_url(units['ECCI']), data=PROFESSOR)
    assert '<html' not in response.text and 'Former professors' not in response.text
    assert shown(response) == { 'Prof': ('ECCI', 'Active') }
    response = manager.post(new_url(units['ECCI']), data={ **PROFESSOR, 'user': 'ANN@ucr.ac.cr',
        'appointment': 'interim', 'weekly_hours': '0' })
    expected = { 'Prof': ('ECCI', 'Active'), 'Ann Mora': ('ECCI', 'Inactive without sections') }
    assert shown(response) == expected == shown(manager.get(url))
    assert response.text.index('Prof<') < response.text.index('Former professors') \
        < response.text.index('Ann Mora<')
    with app.app_context():
        assert db.session.scalar(db.select(User).filter_by(username='ann')).roles \
            == ['student', 'professor']
    assert [event['data'] for event in log_events('unit_professor')] == [
        { 'action': 'add', 'unit_professor_id': 1, 'unit_id': units['ECCI'],
            'professor_user_id': professor.id, 'appointment': 'tenured', 'weekly_hours': 40,
            'is_base': True },
        { 'action': 'add', 'unit_professor_id': 2, 'unit_id': units['ECCI'],
            'professor_user_id': ann.id, 'appointment': 'interim', 'weekly_hours': 0,
            'is_base': True }]
    # Only the student got a role
    assert [event['data'] for event in log_events('user_update')] == [{ 'username': 'ann',
        'changes': { 'roles': [['student'], ['student', 'professor']] } }]

def test_edit_professor(manager, units, professor, data_folder, log_events):
    """ Only what changed is logged, a form without changes logs nothing, and the log tells that the
    status changed, but never which one it is, which may be health data """
    support.add_professor(app, units['ECCI'], professor)
    fields = { **PROFESSOR, 'weekly_hours': '20', 'status': 'sick_leave' }
    for _ in range(2):
        response = manager.post('/admin/unit-professors/1', data=fields)
        assert shown(response) == { 'Prof': ('ECCI', 'On sick leave') }
    ids = { 'unit_professor_id': 1, 'unit_id': units['ECCI'], 'professor_user_id': professor.id }
    assert [event['data'] for event in log_events('unit_professor')] == [{ 'action': 'update',
        **ids, 'changes': { 'weekly_hours': [40, 20] }, 'status_changed': True }]
    logs = [file.read_text() for file in (data_folder / 'log').iterdir()]
    assert logs and not any('sick_leave' in text for text in logs)

@pytest.mark.parametrize('fields, name', [({ 'appointment': 'other' }, 'appointment'),
    ({ 'appointment': '' }, 'appointment'), ({ 'weekly_hours': '' }, 'weekly_hours'),
    ({ 'weekly_hours': '-1' }, 'weekly_hours'), ({ 'weekly_hours': '61' }, 'weekly_hours'),
    ({ 'weekly_hours': '7.5' }, 'weekly_hours'), ({ 'weekly_hours': '9' * 30 }, 'weekly_hours'),
    ({ 'status': 'x' }, 'status'), ({ 'status': '' }, 'status')])
def test_invalid_professors(manager, units, professor, make_user, log_events, fields, name): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ Every field of a professor is checked, also when it changes """
    make_user('ann')
    support.add_professor(app, units['ECCI'], professor)
    for url in (new_url(units['ECCI']), '/admin/unit-professors/1'):
        response = manager.post(url, data={ **PROFESSOR, 'user': 'ann', **fields })
        assert fields_with_errors(response) == [name]
    assert support.count(app, UnitProfessor) == 1 and not log_events('unit_professor')

def test_invalid_users(manager, units, professor, make_user):
    """ Only an active user is added, once to each unit, also when they are a former professor """
    make_user('gone', status='suspended')
    support.add_professor(app, units['ECCI'], professor, status='retired')
    for user in ('', ' ', 'nobody', 'gone', 'x' * 500, 'prof'):
        response = manager.post(new_url(units['ECCI']), data={ **PROFESSOR, 'user': user })
        assert fields_with_errors(response) == ['user'], user
    assert 'already among the professors' in response.json['errors']['user']
    assert support.count(app, UnitProfessor) == 1

def test_limit(manager, units, professor, make_user, monkeypatch):
    """ A unit has a limit of professors """
    monkeypatch.setattr(professor_controller, 'MAX_PROFESSORS', 1)
    support.add_professor(app, units['ECCI'], make_user('ann'))
    response = manager.post(new_url(units['ECCI']), data=PROFESSOR)
    assert fields_with_errors(response) == ['user']
    assert 'at most 1' in response.json['errors']['user']
    assert manager.post(new_url(units['EIE']), data=PROFESSOR).status_code == 200
    assert professor and support.count(app, UnitProfessor) == 2

def test_texts_are_escaped(manager, units, make_user):
    """ The names are texts, never HTML, also in the values for the form """
    name = '<b>\'"</b>'
    support.add_professor(app, units['ECCI'], make_user('ann', fullname=name))
    page = manager.get(f'/unit/{units["ECCI"]}').text
    assert '<b>' not in page
    assert html.unescape(re.search(r'data-name="([^"]*)"', page)[1]) == name

def test_buttons_wait_for_the_scripts(manager, units, professor):
    """ The buttons of the professors come hidden, until the script that shows them is ready: the
    one that removes would not ask first """
    support.add_professor(app, units['ECCI'], professor)
    page = manager.get(f'/unit/{units["ECCI"]}').text
    start = page.index('professor_list')
    buttons = re.findall('<button[^>]*>', page[start:page.index('<template', start)])
    assert len(buttons) == 3 and all(' hidden' in button for button in buttons)

# Base unit ----------------------------------------------------------------------------------------

def test_base_unit(manager, units, professor, log_events):
    """ The first unit of a professor is their base one, whatever the form sends, and another one
    takes its place only if the user marks it, after a question that tells which one it is """
    assert professor
    assert manager.post(new_url(units['ECCI']), data=PROFESSOR).status_code == 200
    # The form of the only unit sends nothing: its box is disabled
    assert manager.post('/admin/unit-professors/1', data=PROFESSOR).status_code == 200
    assert bases() == { ('prof', 'ECCI'): True }
    response = manager.post(new_url(units['EIE']), data=PROFESSOR)
    assert shown(response) == { 'Prof': ('ECCI', 'Inactive without sections') }
    assert bases() == { ('prof', 'ECCI'): True, ('prof', 'EIE'): False }
    marked = { **PROFESSOR, 'is_base': 'y' }
    # Also if the user accepted to replace another one, which was the base unit before
    for fields in (marked, { **marked, 'replaced_base_id': units['EF'] }):
        response = manager.post('/admin/unit-professors/2', data=fields)
        assert response.status_code == 409 and response.json == { 'confirm': {
            'question': 'The base unit of Prof is ECCI. Change it to EIE?',
            'values': { 'replaced_base_id': units['ECCI'] } } }
    assert bases()['prof', 'ECCI'] and len(log_events('unit_professor')) == 2
    response = manager.post('/admin/unit-professors/2',
        data={ **marked, 'replaced_base_id': units['ECCI'] })
    assert shown(response) == { 'Prof': ('EIE', 'Inactive without sections') }
    assert bases() == { ('prof', 'ECCI'): False, ('prof', 'EIE'): True }
    event = log_events('unit_professor')[-1]['data']
    assert event['changes'] == { 'is_base': [False, True] }
    assert event['old_base_unit_id'] == units['ECCI']

def test_base_unit_of_a_new_professor(manager, units, professor, log_events):
    """ A professor who is added with the box marked moves their base unit too, after the same
    question, which is not asked if they do not work in the base one anymore """
    support.add_professor(app, units['ECCI'], professor)
    marked = { **PROFESSOR, 'is_base': 'y' }
    assert manager.post(new_url(units['EIE']), data=marked).status_code == 409
    assert support.count(app, UnitProfessor) == 1
    assert manager.post(new_url(units['EIE']), data={ **marked,
        'replaced_base_id': units['ECCI'] }).status_code == 200
    assert bases() == { ('prof', 'ECCI'): False, ('prof', 'EIE'): True }
    for status, unit in (('retired', 'EF'), ('inactive', 'FC')):
        with app.app_context():
            db.session.scalar(db.select(UnitProfessor).filter_by(is_base=True)).status = status
            db.session.commit()
        assert manager.post(new_url(units[unit]), data=marked).status_code == 200
        assert [unit for (_, unit), is_base in bases().items() if is_base] == [unit]
    assert [event['data'].get('old_base_unit_id') for event in log_events('unit_professor')] \
        == [units['ECCI'], units['EIE'], units['EF']]

@pytest.mark.parametrize('status', ['on_leave', 'sabbatical', 'sick_leave'])
def test_base_unit_of_who_is_away(manager, units, professor, status):
    """ Who is away for a while still works in their base unit, so the user is asked """
    support.add_professor(app, units['ECCI'], professor, status=status)
    assert manager.post(new_url(units['EIE']), data={ **PROFESSOR, 'is_base': 'y' }) \
        .status_code == 409

def test_base_unit_in_each_institution(manager, units, professor):
    """ A professor of two institutions has a base unit in each one """
    support.add_professor(app, units['ECCI'], professor)
    response = manager.post(new_url(units['UNA']), data={ **PROFESSOR, 'is_base': 'y' })
    assert shown(response) == { 'Prof': ('UNA', 'Inactive without sections') }
    assert bases() == { ('prof', 'ECCI'): True, ('prof', 'UNA'): True }

def test_remove(manager, units, professor, log_events):
    """ Another unit takes the place of the base one of who is removed from it, which the question
    tells, and who is removed from every unit keeps the role of professor """
    for name, fields in (('ECCI', {}), ('EIE', { 'weekly_hours': 10 }), ('EF',
            { 'weekly_hours': 20 }), ('FC', { 'status': 'retired' })):
        support.add_professor(app, units[name], professor, **fields)
    page = html.unescape(manager.get(f'/unit/{units["ECCI"]}').text)
    assert 'Remove Prof from the professors of ECCI? Their base unit will be EF.' in page
    page = html.unescape(manager.get(f'/unit/{units["EIE"]}').text)
    assert 'professors of EIE?' in page and 'Their base unit will be' not in page
    response = manager.post('/admin/unit-professors/1/delete')
    assert response.headers['Location'] == f'/unit/{units["ECCI"]}#professors'
    assert [unit for (_, unit), is_base in bases().items() if is_base] == ['EF']
    for number in (2, 3, 4):
        manager.post(f'/admin/unit-professors/{number}/delete')
    assert not bases()
    assert [event['data'].get('new_base_unit_id') for event in log_events('unit_professor')] == [
        units['EF'], None, units['FC'], None]
    with app.app_context():
        assert db.session.get(User, professor.id).roles == ['professor']

def test_next_base():
    """ The next base unit is one where the professor still works, the one with more hours, and
    else the first one """
    def chosen(*places) -> int:
        """ Return the position of the chosen place, among the ones of (status, hours), from 1 """
        return choose_base([UnitProfessor(id=number, status=status, weekly_hours=hours)
            for number, (status, hours) in enumerate(places, 1)]).id
    assert chosen(('retired', 40), ('active', 5), ('sabbatical', 10)) == 3
    assert chosen(('active', 10), ('active', 10)) == 1
    assert chosen(('inactive', 0), ('retired', 40)) == 2

# Professors without sections ----------------------------------------------------------------------

def test_professors_without_sections(manager, units, professor, course_repo):
    """ An active professor is among the current ones only with a section, offered by the unit or by
    one inside it, that did not end, also one that has not started """
    assert course_repo
    names = ('UCR', 'FI', 'ECCI', 'EIE')
    for name in names:
        support.add_professor(app, units[name], professor)
    def active() -> list:
        """ Return the units where the professor is active """
        return [name for name in names
            if shown(manager.get(f'/unit/{units[name]}'))['Prof'][1] == 'Active']
    today = datetime.date.today()
    assert not active()
    support.add_section(app, unit_ids=[units['ECCI']], start_date=today - 90 * DAY,
        end_date=today - DAY)
    assert not active()
    support.add_section(app, unit_ids=[units['ECCI']], number=2, start_date=today + 30 * DAY,
        end_date=today + 90 * DAY)
    assert active() == ['UCR', 'FI', 'ECCI']

def test_section_of_the_institution(manager, units, professor, course_repo):
    """ A section that no unit offers is only of its institution """
    assert course_repo
    for name in ('UCR', 'ECCI'):
        support.add_professor(app, units[name], professor)
    support.add_section(app, institution_id=units['UCR'])
    assert shown(manager.get(f'/unit/{units["UCR"]}'))['Prof'] == ('UCR', 'Active')
    assert shown(manager.get(f'/unit/{units["ECCI"]}'))['Prof'][1] != 'Active'

@pytest.mark.parametrize('status, text, is_former', [('on_leave', 'On leave', False),
    ('sabbatical', 'On sabbatical', False), ('sick_leave', 'On sick leave', False),
    ('retired', 'Retired', True), ('inactive', 'Inactive', True)])
def test_other_statuses(manager, units, professor, status, text, is_former): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The other statuses are the ones that the head chose, with or without sections, and the form
    keeps the status that they chose, never the computed one """
    support.add_professor(app, units['ECCI'], professor, status=status)
    response = manager.get(f'/unit/{units["ECCI"]}')
    assert shown(response) == { 'Prof': ('ECCI', text) }
    assert ('Former professors' in response.text) == is_former
    assert f'"status": "{status}"' in html.unescape(response.text)

# Units and users ----------------------------------------------------------------------------------

def test_units_with_professors_are_not_deleted(manager, units, professor):
    """ A unit that has professors, or that contains one that does, is not deleted, and its button
    tells why """
    support.add_professor(app, units['ECCI'], professor)
    page = manager.get(f'/admin/institutions/{units["UCR"]}').text
    assert page.count('It has professors') == 1
    assert page.count('A unit inside it has professors') == 2
    for name in ('ECCI', 'FI', 'UCR'):
        manager.post(f'/admin/units/{units[name]}/delete')
        assert 'or has professors, so it was not deleted' in manager.flashes()[-1][1]
    assert support.count(app, AcademicUnit) == len(units)
    manager.post('/admin/unit-professors/1/delete')
    manager.post(f'/admin/units/{units["FI"]}/delete')
    assert support.count(app, AcademicUnit) == len(units) - 3

def test_deleted_users(manager, units, professor, make_user):
    """ Deleting a user deletes them from their units, and a suspended one stays, without a link to
    their page, which the others do not see """
    support.add_professor(app, units['ECCI'], make_user('ann', roles=('professor',)))
    support.add_professor(app, units['ECCI'], professor)
    url, link = f'/unit/{units["ECCI"]}', re.compile(f'href="?/user/{professor.id}\\b')
    assert link.search(manager.get(url).text)
    manager.post(f'/admin/users/{professor.id}/suspend')
    page = manager.get(url)
    assert list(shown(page)) == ['Ann', 'Prof'] and not link.search(page.text)
    manager.post(f'/admin/users/{professor.id}/delete')
    assert bases() == { ('ann', 'ECCI'): True }

def test_who_manages_the_professors(client, units, make_user, professor):
    """ Who heads a unit manages its professors and the ones of the units inside it, but not the
    ones of the others, and neither do professors, also the ones of the unit, nor visitors """
    director = make_user('director')
    with app.app_context():
        AcademicUnit.find(units['FI']).head_id = director.id
        db.session.commit()
    make_user('ann', roles=('professor',))
    ids = { name: support.add_professor(app, units[name], professor)
        for name in ('FI', 'ECCI', 'FC') }
    before = bases()
    def statuses(name: str) -> set:
        """ Return the statuses of the search and changes of the professors of a unit """
        url = f'/admin/unit-professors/{ids[name]}'
        return { client.get(f'/admin/units/{units[name]}/professors?q=ann').status_code,
            *(client.post(url, data=data).status_code for url, data in (
                (new_url(units[name]), { **PROFESSOR, 'user': 'ann' }), (url, PROFESSOR),
                (f'{url}/delete', None))) }
    assert statuses('ECCI') == { 403 }
    client.login(professor)
    assert statuses('ECCI') == { 403 } and bases() == before
    client.login(director)
    assert statuses('FC') == { 403 } and bases() == before
    assert statuses('FI') == statuses('ECCI') == { 200, 302 }

def test_users_that_a_head_finds(client, units, make_user):
    """ Who heads a unit adds a student only by their whole email, as the search finds them, and may
    add themselves """
    director = make_user('director')
    make_user('ann', fullname='Ann Mora', email='ann@ucr.ac.cr')
    unit_id = support.add_unit(app, 'Escuela de Artes', units['UCR'], head=director, acronym='EA')
    client.login(director)
    fields = { **PROFESSOR, 'user': 'ann' }
    assert fields_with_errors(client.post(new_url(unit_id), data=fields)) == ['user']
    for user in ('ann@ucr.ac.cr', 'director'):
        assert client.post(new_url(unit_id), data={ **PROFESSOR, 'user': user }) \
            .status_code == 200
    assert set(bases()) == { ('ann', 'EA'), ('director', 'EA') }

def test_search(manager, units, professor, make_user, log_events):
    """ The search finds the same users as the one of the heads, with what the form tells about
    their base unit in the institution, and is not a visit """
    make_user('ann', fullname='Ann Profeta', email='ann@ucr.ac.cr')
    support.add_professor(app, units['ECCI'], professor)
    def found(name: str) -> dict:
        """ Return the base units of the users that the search of the unit finds """
        response = manager.get(f'/admin/units/{units[name]}/professors?q=prof',
            headers={ 'Sec-Fetch-Dest': 'empty' })
        assert response.headers['Cache-Control'] == 'no-store' and not response.json['more']
        return { user['head']: user['base'] for user in response.json['users'] }
    nowhere = { 'unit': None, 'is_here': False }
    assert found('EIE') == { 'prof': { 'unit': 'ECCI', 'is_here': False }, 'ann': nowhere }
    assert found('ECCI')['prof'] == { 'unit': None, 'is_here': True }
    assert found('UNA') == { 'prof': nowhere, 'ann': nowhere }
    assert manager.get(f'/admin/units/{units["EIE"]}/professors?q=p').json['users'] == []
    assert manager.get('/admin/units/999/professors?q=prof').status_code == 404
    assert not log_events('visit')

# Header -------------------------------------------------------------------------------------------

def header_units(client, url: str = '/help') -> list:
    """ Return the units of the header of the page, as (id, text, title) """
    page = html.unescape(client.get(url).text)
    nav = page.partition('user_units')[2].partition('</nav>')[0]
    return [(int(unit_id), text, title) for unit_id, title, text in
        re.findall(r'<a href="?/unit/(\d+)"? title="?([^">]*)"?>([^<]*)</a>', nav)]

def test_units_in_the_header(client, units, professor):
    """ The header of every page links to the units where the logged professor works, the base ones
    first, by their acronyms, or by their names without one. The computed status does not matter:
    the professor teaches no section """
    lab = support.add_unit(app, 'Laboratorio', units['ECCI'])
    for unit_id, fields in ((lab, { 'is_base': False }),
            (units['EIE'], { 'is_base': False, 'status': 'on_leave' }),
            (units['ECCI'], { 'is_base': True }), (units['FC'], { 'status': 'retired' }),
            (units['EF'], { 'status': 'inactive' }), (units['UNA'], { 'is_base': True })):
        support.add_professor(app, unit_id, professor, **fields)
    assert not header_units(client)
    client.login(professor)
    expected = [(units['ECCI'], 'ECCI', 'Escuela de Computación (ECCI) · Base unit'),
        (units['UNA'], 'UNA', 'Universidad Nacional (UNA) · Base unit'),
        (lab, 'Laboratorio', 'Laboratorio'), (units['EIE'], 'EIE', 'Escuela de Eléctrica (EIE)')]
    for url in ('/', '/user', f'/unit/{units["ECCI"]}', '/missing'):
        assert header_units(client, url) == expected, url

def test_header_without_units(client, units, make_user):
    """ Neither who is in no unit, nor who lost the role of professor, nor a head who is not one of
    the professors, has units in the header """
    support.add_professor(app, units['ECCI'], make_user('old'))
    head = make_user('head', roles=('professor', 'staff'))
    with app.app_context():
        AcademicUnit.find(units['ECCI']).head_id = head.id
        db.session.commit()
    for name, roles in (('old', ('student',)), ('head', ('professor',)), ('new', ('professor',))):
        client.login(head if name == 'head' else make_user(f'{name}2', roles=roles))
        assert 'user_units' not in client.get('/').text, name

def test_header_has_few_units(client, units, professor, monkeypatch):
    """ The header has room for some units, the base one among them """
    monkeypatch.setattr(unit_professor, 'MAX_HEADER_UNITS', 2)
    for name, is_base in (('FI', False), ('FC', False), ('ECCI', True)):
        support.add_professor(app, units[name], professor, is_base=is_base)
    client.login(professor)
    assert [text for _, text, _ in header_units(client)] == ['ECCI', 'FI']
