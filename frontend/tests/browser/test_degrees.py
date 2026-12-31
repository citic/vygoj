""" The degrees of an academic unit in a browser (#246): the tabs of the page of the unit,
the forms that float over the table to add and change degrees and study plans, with the errors of
the server in their fields, the degrees that fold, and what the head of the unit sees """
import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, check_forms_fit, log_in, wait_for
from courses.section_calendar import today
from db import db
from units.academic_unit import AcademicUnit

app = conftest.app

PLANS = [{ 'code': '01', 'start_year': 1998, 'start_term': 'I' },
    { 'code': '02', 'start_year': 2024, 'start_term': 'I', 'title': 'Énfasis' }]

@pytest.fixture(name='unit_id')
def fixture_unit_id(database) -> int: # pylint: disable=unused-argument
    """ A school of an institution, without degrees """
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    return support.add_unit(app, 'Escuela de Computación', institution_id, acronym='ECCI')

# The rows of the table, without the ones of the service, complementary, and free courses before
# they have plans, which who manages the unit always sees
ROWS = '.degrees tbody tr:not(#degree_service, #degree_complementary, #degree_free)'

def open_degrees(page: Page, user, unit_id: int) -> Locator:
    """ Log the user in, open the degrees of the unit, and return the rows of its table, without the
    ones of the service and free courses """
    log_in(page, user)
    page.goto(f'/unit/{unit_id}#degrees')
    expect(page.locator('.degrees .add .open_form')).to_be_visible()
    return page.locator(ROWS)

def test_tabs_of_the_unit(page: Page, admin, unit_id):
    """ The page of a unit shows its degrees, or the tab of the fragment of the URL, which follows
    the chosen one """
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}')
    expect(page.locator('#degree_free')).to_be_visible()
    expect(page.locator('#name')).to_be_hidden()
    page.click('#settings_tab')
    expect(page.locator('#name')).to_be_visible()
    expect(page.locator('#degrees')).to_be_hidden()
    assert page.url.endswith('#settings')
    page.reload()
    expect(page.locator('#name')).to_be_visible()
    # A form that the server refuses shows again, with its errors
    page.fill('#name', ' ')
    page.click('#save')
    expect(page.locator('#settings .field_error').first).to_be_visible()
    expect(page.locator('#degrees')).to_be_hidden()
    # The rows of the institution link to the degrees of each unit, and to its settings
    for tab, shown in (('degrees', '#degree_free'), ('settings', '#name')):
        page.goto('/institutions/1')
        page.click(f'#unit_{unit_id} a[href$="#{tab}"]')
        expect(page.locator(shown)).to_be_visible()

def test_add_degrees_and_plans(page: Page, admin, unit_id):
    """ The forms add a degree and its plans without loading the page again, and the focus goes to
    the new row """
    rows = open_degrees(page, admin, unit_id)
    page.evaluate('window.isSamePage = true')
    form = page.locator('.floating_form')
    page.click('.degrees .add .open_form')
    expect(form.locator('[name="code"]')).to_be_focused()
    form.locator('[name="code"]').fill('4207')
    form.locator('[name="level"]').select_option('licentiate')
    form.locator('[name="title"]').fill('Computación <b>e</b> Informática')
    form.locator('[name="title"]').press('Enter')
    expect(rows).to_have_count(1)
    expect(form).to_have_count(0)
    expect(rows.locator('.name')).to_contain_text('4207 Computación <b>e</b> Informática')
    expect(rows.locator('.level')).to_have_text('Licentiate degree')
    expect(rows.locator('[data-form="degree_form"]')).to_be_focused()
    for count, (code, year) in enumerate((('01', '1998'), ('02', '')), 2):
        rows.first.locator('[data-form="plan_form"]').click()
        form.locator('[name="code"]').fill(code)
        form.locator('[name="start_year"]').fill(year)
        form.locator('[type="submit"]').click()
        expect(rows).to_have_count(count)
    # The plan without a start is in preparation, and goes first
    expect(rows.locator('.plan .state, .state')).to_have_text(['In preparation', 'In force'])
    expect(rows.nth(1).locator('.open_form').first).to_be_focused()
    assert page.evaluate('window.isSamePage')

def test_edit_and_cancel(page: Page, admin, unit_id):
    """ A form comes with the values of its row, Escape, Cancel, and its button drop it, and only
    one is open """
    support.add_degree(app, unit_id, plans=PLANS)
    rows = open_degrees(page, admin, unit_id)
    form = page.locator('.floating_form')
    edit = rows.nth(1).locator('.open_form').first
    edit.click()
    values = '(form) => Object.fromEntries(new FormData(form))'
    assert form.evaluate(values) == { 'code': '02', 'title': 'Énfasis', 'start_year': '2024',
        'start_term': 'I' }
    form.locator('[name="title"]').fill('Other')
    form.locator('[name="title"]').press('Escape')
    expect(form).to_have_count(0)
    expect(edit).to_be_focused()
    edit.click()
    form.locator('.cancel').click()
    expect(form).to_have_count(0)
    edit.click()
    edit.click()
    expect(form).to_have_count(0)
    edit.click()
    rows.first.locator('[data-form="degree_form"]').click()
    expect(form).to_have_count(1)
    assert form.evaluate(values) == { 'code': '4207', 'level': 'bachelor',
        'title': 'Computación e Informática' }
    form.locator('[name="title"]').fill('Computación')
    form.locator('[type="submit"]').click()
    expect(rows.first.locator('.name')).to_have_text('4207 Computación')
    expect(rows.first.locator('[data-form="degree_form"]')).to_be_focused()

@pytest.mark.browser_errors
def test_errors_of_the_server(page: Page, admin, unit_id):
    """ The errors of the server show in their fields, and the form stays with what the user wrote,
    until they write another value """
    support.add_degree(app, unit_id, plans=PLANS)
    rows = open_degrees(page, admin, unit_id)
    form = page.locator('.floating_form')
    rows.first.locator('[data-form="plan_form"]').click()
    code = form.locator('[name="code"]')
    code.fill('02')
    form.locator('[type="submit"]').click()
    wait_for(page, 'document.querySelector(".floating_form [name=code]").validationMessage !== ""')
    assert code.evaluate('(field) => field.validationMessage') == \
        'Another plan of the degree has this code.'
    expect(code).to_have_value('02')
    code.fill('03')
    assert code.evaluate('(field) => field.validity.valid')
    # A failure of the network, which has no field, shows in the first one
    page.route('**/plans/new', lambda route: route.abort())
    form.locator('[type="submit"]').click()
    wait_for(page, 'document.querySelector(".floating_form [name=code]").validationMessage !== ""')
    assert 'could not be saved' in code.evaluate('(field) => field.validationMessage')
    page.unroute('**/plans/new')
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(4)

def test_fold_degrees(page: Page, admin, unit_id):
    """ The title of a degree folds its plans, the header folds all of them, and the browser
    remembers the folded ones. A plan added to a folded degree shows """
    for code in ('1', '2'):
        support.add_degree(app, unit_id, code=code, plans=PLANS)
    rows = open_degrees(page, admin, unit_id)
    plans = page.locator('.degrees tr.plan:visible')
    expect(plans).to_have_count(4)
    rows.first.locator('.name button').click()
    expect(plans).to_have_count(2)
    page.reload()
    expect(page.locator('.degrees .add .open_form')).to_be_visible()
    expect(plans).to_have_count(2)
    rows.first.locator('[data-form="plan_form"]').click()
    page.fill('.floating_form [name="code"]', '03')
    page.click('.floating_form [type="submit"]')
    expect(plans).to_have_count(5)
    page.click('.degrees thead button')
    expect(plans).to_have_count(0)
    page.click('.degrees thead button')
    expect(plans).to_have_count(5)

def test_delete(page: Page, admin, unit_id):
    """ A degree is deleted after a confirmation that tells how many plans it has, and the page
    returns to the degrees """
    support.add_degree(app, unit_id, plans=PLANS)
    rows = open_degrees(page, admin, unit_id)
    questions = answer_confirmations(page)
    rows.first.locator('.danger').click()
    expect(rows).to_have_count(3)
    rows.nth(1).locator('.danger').click()
    expect(rows).to_have_count(2)
    rows.first.locator('.danger').click()
    expect(rows).to_have_count(0)
    name = '4207 Computación e Informática'
    assert questions == [f'Delete {name} and its 2 study plans?', f'Delete plan 02 of {name}?',
        f'Delete {name} and its study plan?']

def current_year() -> int:
    """ Return the current year in the time zone of VygOJ """
    with app.app_context():
        return today().year

def test_free_courses(page: Page, admin, unit_id):
    """ The free courses of the unit show before it has them. Their first plan, whose form comes
    with its code and year, stores their degree, whose form has no level, and the last one deletes
    it """
    rows = open_degrees(page, admin, unit_id)
    questions = answer_confirmations(page)
    free, form = page.locator('#degree_free'), page.locator('.floating_form')
    expect(free.locator('.name')).to_have_text('ECCI99 Open courses')
    expect(free.locator('.danger')).to_have_count(0)
    free.locator('.open_form').click()
    expect(form.locator('[name="code"]')).to_have_value('ECCI9901')
    expect(form.locator('[name="start_year"]')).to_have_value(str(current_year()))
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(2)
    expect(free).to_have_count(0)
    rows.first.locator('[data-form="unit_degree_form"]').click()
    expect(form.locator('[name="title"]')).to_have_value('Open courses of Escuela de Computación')
    expect(form.locator('[name="level"]')).to_have_count(0)
    form.locator('[name="title"]').fill('Cursos libres')
    form.locator('[type="submit"]').click()
    expect(rows.first.locator('.name')).to_have_text('ECCI99 Cursos libres')
    # The first confirmation is cancelled
    rows.nth(1).locator('.danger').click()
    expect(rows).to_have_count(2)
    rows.nth(1).locator('.danger').click()
    expect(free).to_be_visible()
    expect(rows).to_have_count(0)
    assert questions == ['Delete plan ECCI9901 of ECCI99 Cursos libres?'] * 2

@pytest.mark.parametrize('width', [1280, 360])
def test_forms_fit_in_the_page(page: Page, admin, unit_id, width):
    """ The forms stay inside the window, also in a phone, where the table fits too """
    support.add_degree(app, unit_id, plans=PLANS)
    page.set_viewport_size({ 'width': width, 'height': 700 })
    open_degrees(page, admin, unit_id)
    check_forms_fit(page, page.locator('.degrees .open_form'), 10)

def test_degrees_of_the_head(page: Page, make_user, unit_id):
    """ Who heads a unit manages its degrees from its row, without the form of the unit """
    director = make_user('director')
    with app.app_context():
        AcademicUnit.find(unit_id).head_id = director.id
        db.session.commit()
    support.add_degree(app, unit_id, plans=PLANS)
    log_in(page, director)
    page.goto('/institutions/1')
    page.click(f'#unit_{unit_id} a[href$="#degrees"]')
    expect(page.locator(ROWS)).to_have_count(3)
    expect(page.locator('[role="tab"]')).to_have_text(['Degrees', 'Course offer', 'Professors',
        'Students'])
    expect(page.locator('#name')).to_have_count(0)
    page.locator('.degrees .plan .danger').first.wait_for()
    page.locator('.degrees .plan .open_form').first.click()
    page.fill('.floating_form [name="title"]', 'Plan nuevo')
    page.click('.floating_form [type="submit"]')
    expect(page.locator('.degrees .plan').first).to_contain_text('Plan nuevo')
