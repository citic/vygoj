""" Academic units: the institutions and the tree of the units inside them, which administrators
manage, with the head of each one, who gets the staff role, and the limits of the trees. See
"Academic units" in design/readme.adoc """
import html
import re
import threading

import pytest

import conftest
import support
from courses.course_section import CourseSection
from db import db
from units import unit_form
from units.academic_unit import MAX_LEVELS, AcademicUnit, lock_units, unit_trees
from users import User

app = conftest.app

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='units')
def fixture_units() -> dict:
    """ The ids of two institutions and the units of one of them, by their acronyms: UCR, with FI
    (with ECCI and EIE inside) and FC (with EF inside), and UNA """
    ids = { 'UCR': support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR') }
    for name, acronym, parent in (('Facultad de Ingeniería', 'FI', 'UCR'),
            ('Escuela de Computación', 'ECCI', 'FI'), ('Escuela de Eléctrica', 'EIE', 'FI'),
            ('Facultad de Ciencias', 'FC', 'UCR'), ('Escuela de Física', 'EF', 'FC')):
        ids[acronym] = support.add_unit(app, name, ids[parent], acronym=acronym)
    ids['UNA'] = support.add_unit(app, 'Universidad Nacional', acronym='UNA')
    return ids

def tree() -> list:
    """ Return the acronyms (or names) of the units of every institution, indented by level """
    with app.app_context():
        return [f'{" " * row.level}{row.unit.short_name()}' for rows in unit_trees()
            for row in rows]

def roles(user: support.TestUser) -> list:
    """ Return the roles that the user has in the database """
    with app.app_context():
        return db.session.get(User, user.id).roles

def send(client, url: str, **fields):
    """ Send the form of a unit with the given fields """
    return client.post(url, data={ 'name': 'Unit', 'acronym': '', 'head': '', 'website': '',
        'logo_url': '', 'save': 'Save', **fields })

# Trees --------------------------------------------------------------------------------------------

@pytest.mark.usefixtures('database')
def test_trees(units):
    """ Each unit is followed by the ones inside it, by their names, and tells its institution """
    assert tree() == ['UCR', ' FC', '  EF', ' FI', '  ECCI', '  EIE', 'UNA']
    with app.app_context():
        school = AcademicUnit.find(units['ECCI'])
        assert school.label() == 'ECCI, UCR' and school.institution().id == units['UCR']
        assert school.path_name() == ('Universidad de Costa Rica › Facultad de Ingeniería ›'
            ' Escuela de Computación')
        assert school.full_name() == 'Escuela de Computación (ECCI)'
        assert AcademicUnit.find(units['UNA']).label() == 'UNA'

def test_pages(manager, units, course_repo):
    """ The list of institutions counts their units and sections, and the page of an institution
    shows its tree, with the sections of each unit """
    assert course_repo
    support.add_section(app, unit_id=units['ECCI'])
    support.add_section(app, unit_id=units['UCR'], number=2)
    page = manager.get('/admin/institutions')
    assert support.cells(page, 'name', 'th') == ['Universidad de Costa Rica (UCR)',
        'Universidad Nacional (UNA)']
    assert support.cells(page, 'units') == ['5', '0']
    assert support.cells(page, 'section_count') == ['2', '0']
    page = manager.get(f'/admin/institutions/{units["UCR"]}')
    assert [name.partition('(')[2] for name in support.cells(page, 'name', 'th')] == ['UCR)',
        'FC)', 'EF)', 'FI)', 'ECCI)', 'EIE)']
    assert support.cells(page, 'section_count') == ['1', '0', '0', '0', '1', '0']
    # Only institutions have a page
    assert manager.get(f'/admin/institutions/{units["ECCI"]}').status_code == 404

# Changes ------------------------------------------------------------------------------------------

def test_add_units(manager, log_events):
    """ The administrator adds an institution and a unit inside it, and goes to its row """
    response = send(manager, '/admin/institutions/new', name='  Universidad Nacional ',
        acronym=' UNA ')
    assert response.headers['Location'] == '/admin/institutions/1#unit_1'
    response = send(manager, '/admin/units/1/new', name='Informática')
    assert response.headers['Location'] == '/admin/institutions/1#unit_2'
    assert tree() == ['UNA', ' Informática']
    empty = { 'head': None, 'website': None, 'logo_url': None, 'logo_guid': None }
    assert [event['data'] for event in log_events('academic_unit')] == [
        { 'action': 'add', 'unit_id': 1, 'name': 'Universidad Nacional', 'acronym': 'UNA',
            'parent_id': None, **empty },
        { 'action': 'add', 'unit_id': 2, 'name': 'Informática', 'acronym': None, 'parent_id': 1,
            **empty }]

def test_edit_unit(manager, units, log_events):
    """ The administrator renames a unit and moves it with the ones inside it, and only what
    changed is logged """
    url = f'/admin/units/{units["FC"]}'
    assert manager.get(url).status_code == 200
    response = send(manager, url, name='Ciencias', acronym='FC', parent_id=units['FI'])
    assert response.status_code == 302
    assert tree() == ['UCR', ' FI', '  FC', '   EF', '  ECCI', '  EIE', 'UNA']
    send(manager, url, name='Ciencias', acronym='FC', parent_id=units['FI'])
    assert [event['data'] for event in log_events('academic_unit')] == [{ 'action': 'update',
        'unit_id': units['FC'], 'changes': { 'name': ['Facultad de Ciencias', 'Ciencias'],
            'parent_id': [units['UCR'], units['FI']] } }]

@pytest.mark.parametrize('parent', ['FI', 'ECCI', 'UNA', '', 'x', '999'])
def test_units_never_contain_themselves(manager, units, parent):
    """ A unit does not move into itself, nor the units inside it, nor another institution """
    before = tree()
    response = send(manager, f'/admin/units/{units["FI"]}', name='Moved',
        parent_id=units.get(parent, parent))
    assert response.status_code == 200 and tree() == before

@pytest.mark.parametrize('fields', [{ 'name': '' }, { 'name': '   ' }, { 'name': 'x' * 129 },
    { 'acronym': 'x' * 17 }, { 'head': 'nobody' }, { 'head': 'x' * 129 },
    { 'name': 'facultad de CIENCIAS' }])
def test_invalid_units(manager, units, log_events, fields):
    """ Every field is checked: the names are unique in their parent, whatever their case """
    before = tree()
    assert send(manager, f'/admin/units/{units["UCR"]}/new', **fields).status_code == 200
    assert send(manager, f'/admin/units/{units["FI"]}', **{ 'parent_id': units['UCR'],
        **fields }).status_code == 200
    assert tree() == before and not log_events('academic_unit')

def test_names_in_other_places(manager, units):
    """ Units of several parents may have the same name, but not two institutions """
    assert send(manager, f'/admin/units/{units["UNA"]}/new',
        name='Facultad de Ciencias').status_code == 302
    response = send(manager, '/admin/institutions/new', name='universidad nacional')
    assert response.status_code == 200 and 'Another institution has this name.' in response.text

def test_levels_of_a_tree(manager):
    """ An institution has at most MAX_LEVELS levels, also after a unit moves with the ones inside
    it """
    ids = [support.add_unit(app, 'Level 0')]
    for level in range(1, MAX_LEVELS):
        response = send(manager, f'/admin/units/{ids[-1]}/new', name=f'Level {level}')
        assert response.status_code == 302
        ids.append(ids[-1] + 1)
    response = send(manager, f'/admin/units/{ids[-1]}/new', name='Too deep')
    assert response.status_code == 200 and f'at most {MAX_LEVELS} levels' in response.text
    outer = support.add_unit(app, 'Outer', ids[0])
    support.add_unit(app, 'Inner', outer)
    url = f'/admin/units/{outer}'
    assert send(manager, url, name='Outer', parent_id=ids[-2]).status_code == 200
    assert send(manager, url, name='Outer', parent_id=ids[-3]).status_code == 302
    assert max(name.count(' ', 0, len(name) - len(name.lstrip())) for name in tree()) \
        == MAX_LEVELS - 1

def test_units_of_an_institution_are_bounded(manager, units, monkeypatch):
    """ An institution has at most MAX_UNITS units, itself included """
    monkeypatch.setattr(unit_form, 'MAX_UNITS', 7)
    url = f'/admin/units/{units["EF"]}/new'
    assert send(manager, url, name='Last').status_code == 302
    response = send(manager, url, name='One more')
    assert response.status_code == 200 and 'at most 7 units' in response.text

def test_delete_units(manager, units, course_repo, log_events):
    """ A unit is deleted with the ones inside it, and an institution too, but not if one of them
    offers sections """
    assert course_repo
    support.add_section(app, unit_id=units['EF'])
    for unit in ('FC', 'EF', 'UCR'):
        manager.post(f'/admin/units/{units[unit]}/delete')
        assert 'was not deleted' in manager.flashes()[-1][1]
    assert len(tree()) == 7
    response = manager.post(f'/admin/units/{units["EIE"]}/delete')
    assert response.headers['Location'] == f'/admin/institutions/{units["UCR"]}'
    response = manager.post(f'/admin/units/{units["UNA"]}/delete')
    assert response.headers['Location'] == '/admin/institutions'
    assert tree() == ['UCR', ' FC', '  EF', ' FI', '  ECCI']
    manager.post(f'/admin/units/{units["FI"]}/delete')
    assert manager.flashes()[-1][1] == 'Facultad de Ingeniería (FI) and the unit inside it deleted.'
    assert tree() == ['UCR', ' FC', '  EF']
    assert [(event['data']['action'], event['data']['acronym'])
        for event in log_events('academic_unit')] == [('delete', 'EIE'), ('delete', 'UNA'),
        ('delete', 'FI'), ('delete', 'ECCI')]

@pytest.mark.usefixtures('database')
def test_changes_wait_for_each_other(units):
    """ Two changes at the same time run one after the other, so they do not make a cycle, and
    reading the units does not wait """
    locked, order = threading.Event(), []
    def change():
        with app.app_context():
            locked.set()
            lock_units()
            order.append('second')
            db.session.rollback()
    with app.app_context():
        lock_units()
        thread = threading.Thread(target=change)
        thread.start()
        assert locked.wait(10)
        with db.engine.connect() as connection:
            assert connection.scalar(db.select(db.func.count()).select_from(AcademicUnit)) \
                == len(units)
        thread.join(0.3)
        order.append('first')
        db.session.commit()
    thread.join(10)
    assert order == ['first', 'second']

# Sections -----------------------------------------------------------------------------------------

# The fields of the form of a section that has only its start date
SECTION = { 'duration': 'semester', 'weeks': '16', 'year': '2026', 'term': 'II',
    'start_date': '2026-08-10', 'campus': 'Sede Rodrigo Facio', 'campus_code': '11',
    'number': '1', 'modality': 'regular', 'self_enroll': 'y', 'cost': '0',
    'currency': 'USD', 'save': 'Save' }

def unit_of_section(section_id: int) -> int | None:
    """ Return the id of the unit that offers the section """
    with app.app_context():
        return db.session.get(CourseSection, section_id).unit_id

def test_unit_of_a_section(site, log_events):
    """ The professor chooses the unit that offers the section from the trees of the institutions,
    and the lists of sections show its short name and the one of its institution """
    client = site['client']
    # The unit of the site is inside UCR, its first institution
    faculty = support.add_unit(app, 'Ingeniería', 1)
    school = support.add_unit(app, 'Eléctrica', faculty, acronym='EIE')
    client.login(site['professor'])
    page = client.get('/course/CI0112/section/new').text
    options = [html.unescape(option) for option in re.findall(r'<option[^>]*>([^<]*)',
        page.partition('unit_id')[2].partition('</select>')[0])]
    assert options == ['No academic unit', 'Universidad de Costa Rica (UCR)',
        '\xa0' * 4 + 'Escuela de Computación', '\xa0' * 8 + 'Bachillerato en Computación',
        '\xa0' * 4 + 'Ingeniería', '\xa0' * 8 + 'Eléctrica (EIE)']
    fields = { **SECTION, 'unit_id': school }
    assert client.post('/course/CI0112/section/new', data=fields).status_code == 302
    event = log_events('section_create')[0]['data']
    assert event['unit_id'] == unit_of_section(event['section_id']) == school
    client.login(site['admin'])
    home = client.get('/').text
    assert 'EIE, UCR' in home and 'Sede Rodrigo Facio' in home
    assert 'Universidad de Costa Rica › Ingeniería › Eléctrica' in home
    client.login(site['professor'])
    response = client.post(f'/section/{event["section_id"]}', data={ **SECTION, 'unit_id': '' })
    assert response.status_code == 302 and unit_of_section(event['section_id']) is None

def test_unit_deleted_meanwhile(client, professor, course_repo, monkeypatch):
    """ The field tells that an administrator deleted the unit after the form read the units """
    assert course_repo
    unit_id = support.add_unit(app, 'Universidad Nacional')
    section_id = support.add_section(app, unit_id=unit_id)
    monkeypatch.setattr('courses.section_controller.unit_choices',
        lambda rows: [('999', 'Deleted')])
    client.login(professor)
    response = client.post(f'/section/{section_id}', data={ **SECTION, 'unit_id': '999' })
    assert response.status_code == 200 and 'This academic unit was deleted' in response.text
    assert unit_of_section(section_id) == unit_id

# Heads --------------------------------------------------------------------------------------------

def test_heads_are_staff(manager, units, make_user, log_events):
    """ The head of a unit gets the staff role, which they lose when they head no unit """
    ana = make_user('ana', roles=('professor',), email='ana@ucr.ac.cr')
    bob = make_user('bob')
    fields = { 'name': 'Escuela de Computación', 'acronym': 'ECCI', 'parent_id': units['FI'] }
    url = f'/admin/units/{units["ECCI"]}'
    # By their email, whatever its case, or by their username
    assert send(manager, url, **fields, head='ANA@ucr.ac.cr').status_code == 302
    assert roles(ana) == ['professor', 'staff']
    send(manager, f'/admin/units/{units["UCR"]}', name='UCR', head='ana')
    send(manager, url, **fields, head='bob')
    assert roles(ana) == ['professor', 'staff'] and roles(bob) == ['student', 'staff']
    send(manager, f'/admin/units/{units["UCR"]}', name='UCR')
    assert roles(ana) == ['professor']
    manager.post(f'{url}/delete')
    assert roles(bob) == ['student']
    assert [event['data'] for event in log_events('user_update')] == [
        { 'username': username, 'changes': { 'roles': [old, new] } } for username, old, new in (
        ('ana', ['professor'], ['professor', 'staff']),
        ('bob', ['student'], ['student', 'staff']),
        ('ana', ['professor', 'staff'], ['professor']),
        ('bob', ['student', 'staff'], ['student']))]
    assert log_events('academic_unit')[0]['data']['changes'] == { 'head': [None, 'ana'] }

def test_heads_keep_their_unit_in_other_changes(manager, units, make_user):
    """ The form shows the username and the full name of the head, who stays in other changes, also
    while they are suspended, but a suspended user is not chosen again """
    ana = make_user('ana', fullname='Ana Mora')
    unit_id = support.add_unit(app, 'Matemática', units['UCR'], head=ana)
    manager.post(f'/admin/users/{ana.id}/suspend')
    page = manager.get(f'/admin/units/{unit_id}').text
    assert 'value="ana"' in page.replace('value=ana', 'value="ana"') and 'Ana Mora' in page
    fields = { 'name': 'Matemática', 'parent_id': units['UCR'], 'head': 'ana' }
    assert send(manager, f'/admin/units/{unit_id}', **fields).status_code == 302
    fields['parent_id'] = units['FC']
    response = send(manager, f'/admin/units/{units["EF"]}', **{ **fields, 'name': 'Física' })
    assert response.status_code == 200 and 'must log in to VygOJ first' in response.text

def found(client, text: str) -> list:
    """ Return the usernames of the users that the head field finds with the text """
    response = client.get('/admin/units/heads', query_string={ 'q': text })
    assert response.headers['Cache-Control'] == 'no-store'
    return [user['head'] for user in response.json['users']]

def test_search_heads(manager, make_user):
    """ The words of a search are in the names, usernames, or emails of the active users, without
    regard to case nor accents, the professors and the staff first """
    make_user('ana', fullname='Ana María Núñez', email='ana.nunez@ucr.ac.cr')
    make_user('bob', fullname='Bob Núñez', roles=('professor',))
    make_user('carl', fullname='Carl Núñez', roles=('professor',), status='suspended')
    assert found(manager, 'NUNEZ') == ['bob', 'ana']
    assert found(manager, ' núñez  mar') == ['ana'] and found(manager, 'nez@ucr') == ['ana']
    # A whole username or email is first
    assert found(manager, 'Ana.Nunez@ucr.ac.cr') == ['ana']
    # Too short, unknown, and special characters of the patterns of SQL, and of its texts
    for text in ('', 'n', ' n ', 'zoe', '%%', '__', "n'", 'n\0', 'x' * 5000):
        assert not found(manager, text)
    user, = manager.get('/admin/units/heads?q=ana').json['users']
    assert user == { 'head': 'ana', 'fullname': 'Ana María Núñez',
        'email': 'ana.nunez@ucr.ac.cr' }

def test_searches_are_bounded(manager, make_user):
    """ A search answers a few users, and tells that there are more """
    for number in range(12):
        make_user(f'user{number:02}', fullname=f'User {number:02}')
    answer = manager.get('/admin/units/heads?q=user').json
    assert [user['head'] for user in answer['users']] == [f'user{number:02}'
        for number in range(10)] and answer['more']
    assert manager.get('/admin/units/heads?q=user+01').json['more'] is False

@pytest.mark.parametrize('role', ['student', 'professor'])
def test_only_administrators_search_heads(client, make_user, role):
    """ Nobody else reads the names nor the emails of the users """
    make_user('ana')
    client.login(make_user('bob', roles=(role,)))
    assert client.get('/admin/units/heads?q=ana').status_code == 403

def test_heads_of_deleted_units(manager, units, make_user):
    """ The heads of the units that are deleted with the one that contains them leave the staff,
    but the ones who head another unit """
    ana, bob = make_user('ana', roles=('professor',)), make_user('bob')
    faculty = support.add_unit(app, 'Letras', units['UCR'], head=ana)
    support.add_unit(app, 'Filología', faculty, head=bob)
    support.add_unit(app, 'Filosofía', units['UNA'], head=ana)
    page = html.unescape(manager.get(f'/admin/institutions/{units["UCR"]}').text)
    assert 'Delete Letras and the unit inside it?' in page
    manager.post(f'/admin/units/{faculty}/delete')
    assert roles(ana) == ['professor', 'staff'] and roles(bob) == ['student']

def test_deleted_heads(manager, units, make_user):
    """ A unit stays without head when an administrator deletes its user """
    ana = make_user('ana', roles=('professor',))
    unit_id = support.add_unit(app, 'Matemática', units['UCR'], head=ana)
    assert manager.post(f'/admin/users/{ana.id}/delete').status_code == 302
    with app.app_context():
        assert AcademicUnit.find(unit_id).head is None
