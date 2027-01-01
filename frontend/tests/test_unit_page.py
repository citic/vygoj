""" The public page of an academic unit (#248): its degrees and professors, read only, for visitors
and for the users who do not manage it, without the hours, status, nor suspended accounts of the
professors, nor the study plans in preparation, but for the professors of the unit, who also see
their own data, and the tab of its settings, only for who changes the unit. See "Public page of a
unit" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from db import db
from units.academic_unit import AcademicUnit

app = conftest.app

PLANS = [{ 'code': '01', 'start_year': 2017 }, { 'code': '05', 'title': 'Draft plan' }]
# What only the page of who manages the unit has
PRIVATE_PARTS = ('open_form', 'delete_form', 'publish_form', 'data-csrf-token', 'data-values',
    'data-url', 'data-move-url', 'data-delete-url', 'add_section', 'delete_section', 'clashes',
    'data-prefixes', 'data-status', '<template', 'settings_tab', 'weekly_hours',
    'students_tab', 'student_list', 'import_students', 'data-progress',
    'class=status', 'class="status"', 'Actions', '/admin/', 'outlines_title',
    'data-outline-url')

@pytest.fixture(name='school')
def fixture_school(units, professor, make_user) -> dict:
    """ The users of a unit, ECCI, with a degree with a plan in force, 1, which has courses, and
    another one in preparation, 2, and with professors: prof, on sick leave, ann, retired, sam,
    whose account is suspended, and nia, without a full name. Who heads it is dean, and who heads
    the unit FC is eve """
    users = { 'prof': professor, 'visitor': None, 'student': make_user('student'),
        'ann': make_user('ann', fullname='Ann Mora', roles=('professor',)),
        'sam': make_user('sam', fullname='Sam Mora', roles=('professor',), status='suspended'),
        'nia': make_user('nia', fullname='', roles=('professor',)),
        'dean': make_user('dean', roles=('professor',)), 'eve': make_user('eve') }
    for name, fields in (('prof', { 'status': 'sick_leave', 'weekly_hours': 37 }),
            ('ann', { 'status': 'retired' }), ('sam', { 'status': 'on_leave' }),
            ('nia', { 'status': 'on_leave' })):
        support.add_professor(app, units['ECCI'], users[name], **fields)
    support.add_degree(app, units['ECCI'], plans=PLANS)
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    support.set_requisites(app, 1, { 'CI-0113': ('CI-0112, X-1', '') })
    with app.app_context():
        for name, head in (('ECCI', 'dean'), ('FC', 'eve')):
            AcademicUnit.find(units[name]).head_id = users[head].id
        db.session.commit()
    return users

@pytest.fixture(name='open_as')
def fixture_open_as(client, units, school):
    """ A function that returns the text of the page of ECCI for the user of the given name """
    def open_page(name: str, query: str = '') -> str:
        client.logout()
        if school[name]:
            client.login(school[name])
        response = client.get(f'/unit/{units["ECCI"]}{query}')
        assert response.status_code == 200
        return html.unescape(response.text)
    return open_page

def names(page: str) -> list:
    """ Return the names of the professors of the page, in order """
    return [re.sub('<[^>]*>', '', name).strip()
        for name in re.findall(r'id="?professor_\d+.*?<th[^>]*>(.*?)</th>', page, re.DOTALL)]

# Everybody ----------------------------------------------------------------------------------------

@pytest.mark.parametrize('name', ['visitor', 'student', 'ann', 'eve', 'prof'])
def test_read_only_page(client, units, open_as, name):
    """ Who does not manage the unit sees its degrees, the curriculum of its plans, and its
    professors, without any form, button, nor data of the changes, and changes nothing """
    page = open_as(name, '?plan=1')
    assert 'Computación e Informática' in page and 'Plan 01' in page
    assert 'CI-0112' in page and 'Programación II' in page and 'Ann Mora' in page
    # The course box is a group, and the last term has courses
    main = page.partition('<main')[2].partition('</main>')[0]
    assert [part for part in PRIVATE_PARTS if part in main] == []
    assert len(re.findall(r'class="?plan_term', main)) == 2 and 'Requisites to review' not in main
    response = client.post(f'/unit/{units["ECCI"]}', data={ 'name': 'Mine' })
    assert response.status_code == 403
    with app.app_context():
        assert AcademicUnit.find(units['ECCI']).name == 'Escuela de Computación'

def test_public_professors(open_as):
    """ The page tells the names, base units, and appointments of the professors, neither their
    hours nor status, and leaves out the suspended accounts and who has no full name. Only logged
    users get the links to their pages """
    for name in ('visitor', 'student', 'eve'):
        page = open_as(name)
        assert names(page) == ['Prof', 'Ann Mora']
        assert page.index('Prof<') < page.index('Former professors') < page.index('Ann Mora<')
        assert 'Tenured' in page and 'nia' not in page and 'Sam' not in page
        assert 'sick' not in page.lower() and '37' not in re.findall(r'>([^<>]*)<', page)
        assert ('/user/' in page.partition('<main')[2]) == (name != 'visitor')
    assert names(open_as('dean')) == ['nia', 'Prof', 'Sam Mora', 'Ann Mora']

def test_own_data(open_as):
    """ A professor of the unit sees their own hours and status, and not the ones of the others """
    page = open_as('prof')
    assert 'On sick leave' in page and '>37<' in page and 'Only you' in page
    page = open_as('ann')
    assert 'Retired' in page and 'sick' not in page.lower() and '>37<' not in page
    for name in ('visitor', 'student', 'dean'):
        assert 'own_data' not in open_as(name)

@pytest.mark.parametrize('name, sees', [('visitor', False), ('student', False), ('eve', False),
    ('ann', False), ('prof', True), ('nia', True), ('dean', True)])
def test_plans_in_preparation(client, units, school, open_as, name, sees): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ Only who manages the unit and its professors, but the former ones, see the plans in
    preparation, also by the id of the URL. To the others they do not exist """
    assert school
    assert ('Draft plan' in open_as(name)) == sees
    for plan_id, status in ((1, 200), (2, 200 if sees else 404), (3, 404), ('x', 404)):
        assert client.get(f'/unit/{units["ECCI"]}?plan={plan_id}').status_code == status, plan_id
    # The plan is not one of another unit
    assert client.get(f'/unit/{units["FC"]}?plan=1').status_code == 404

def test_empty_units(client, units):
    """ The page of a unit without degrees nor professors says so, without asking to add them """
    page = client.get(f'/unit/{units["EF"]}').text
    assert 'The unit offers no degrees.' in page and 'Add the ones' not in page
    assert 'The unit has not published its professors.' in page

def test_place_of_the_unit(client, units, open_as):
    """ The breadcrumbs are the units that contain it, whose pages are public too, or, for who
    manages it, the tree of its institution """
    page = open_as('visitor')
    crumbs = page.partition('breadcrumbs')[2].partition('</nav>')[0]
    assert re.findall(r'/unit/(\d+)', crumbs) == [str(units['UCR']), str(units['FI'])]
    crumbs = open_as('dean').partition('breadcrumbs')[2].partition('</nav>')[0]
    assert f'/institutions/{units["UCR"]}' in crumbs and '/unit/' not in crumbs
    client.logout()
    assert client.get(f'/unit/{units["UCR"]}').status_code == 200

def test_visits(client, units, log_events):
    """ The visits to the page are logged as the ones to the other pages """
    client.get(f'/unit/{units["ECCI"]}')
    assert len(log_events('visit')) == 1

# Who changes the unit -----------------------------------------------------------------------------

def test_settings(client, units, admin):
    """ The tab of the settings is the last one, and only the one that shows when its form has
    errors """
    client.login(admin)
    def tabs(page: str) -> dict:
        """ Return whether each tab of the page is selected, in order, by their ids """
        return { re.search(r'id="?(\w+)_tab', tab)[1]: bool(re.search(r'selected="?true', tab))
            for tab in re.findall(r'<button[^>]*role="?tab\b[^>]*>', page) }
    url = f'/unit/{units["ECCI"]}'
    assert tabs(client.get(url).text) == { 'degrees': True, 'offer': False, 'professors': False,
        'students': False, 'settings': False }
    response = client.post(url, data={ 'name': '', 'parent_id': units['FI'] })
    assert response.status_code == 200
    assert tabs(response.text) == { 'degrees': False, 'offer': False, 'professors': False,
        'students': False, 'settings': True }
