""" The professors of an academic unit in a browser (#248): the form that adds them, which finds
the users while somebody writes and tells their base unit, the one that changes them, the question
before their base unit moves, the ones who are removed, the page of the head of the unit, and the
search above the tables """
import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in, right_edge, wait_for

app = conftest.app

def open_professors(page: Page, user, unit_id: int) -> Locator:
    """ Log the user in, open the professors of the unit, and return the rows of its tables """
    log_in(page, user)
    page.goto(f'/admin/units/{unit_id}#professors')
    expect(page.locator('.professors .add .open_form')).to_be_visible()
    return page.locator('.professors tbody tr')

def test_add_a_professor(page: Page, admin, professor, make_user, units, course_repo): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The form finds the user while the administrator writes, tells their base unit, and adds them
    without loading the page again, and the focus goes to the new row """
    assert course_repo
    make_user('ann', fullname='Ann <b>Mora</b>', email='ann@ucr.ac.cr')
    support.add_professor(app, units['EIE'], professor)
    support.add_section(app, unit_ids=[units['ECCI']])
    rows = open_professors(page, admin, units['ECCI'])
    page.evaluate('window.isSamePage = true')
    form = page.locator('.floating_form')
    add = page.locator('.professors .add .open_form')
    user, box, hint = (form.locator(selector)
        for selector in ('[name="user"]', '[name="is_base"]', '.is_base .hint'))
    add.click()
    expect(user).to_be_focused()
    expect(box).to_be_disabled()
    expect(hint).to_have_text('')
    # Who has a base unit keeps it, unless the box is marked
    user.press_sequentially('prof')
    options = form.locator('[role="option"]')
    expect(options).to_have_count(1)
    expect(hint).to_have_text('Current base unit: EIE')
    expect(box).to_be_enabled()
    expect(box).not_to_be_checked()
    form.locator('[name="weekly_hours"]').fill('10')
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(1)
    expect(form).to_have_count(0)
    expect(rows.locator('td:not(.actions)')).to_have_text(['EIE', 'Interim', '10', 'Active'])
    expect(rows.locator('.open_form')).to_be_focused()
    # Who has none gets this one
    add.click()
    user.press_sequentially('mora')
    expect(options).to_contain_text('Ann <b>Mora</b>')
    options.click()
    expect(user).to_have_value('ann')
    expect(form.locator('.chosen_head')).to_have_text('Ann <b>Mora</b>')
    expect(hint).to_have_text('It is their only unit.')
    expect(box).to_be_checked()
    expect(box).to_be_disabled()
    # Another text is not that user anymore
    user.fill('nobody')
    expect(hint).to_have_text('')
    expect(box).not_to_be_checked()
    user.fill('ann@ucr.ac.cr')
    expect(hint).to_have_text('It is their only unit.')
    form.locator('[name="weekly_hours"]').fill('40')
    form.locator('[name="appointment"]').select_option('tenured')
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(2)
    expect(page.locator('.professors caption')).to_have_text(['Professors', 'Former professors'])
    expect(rows.nth(1).locator('.name')).to_have_text('Ann <b>Mora</b>')
    expect(rows.nth(1).locator('.status')).to_have_text('Inactive without sections')
    expect(rows.nth(1).locator('.open_form')).to_be_focused()
    assert page.evaluate('window.isSamePage')

@pytest.mark.browser_errors
def test_errors_of_the_server(page: Page, admin, professor, units):
    """ The errors of the server show in their fields, and the form stays """
    support.add_professor(app, units['ECCI'], professor)
    rows = open_professors(page, admin, units['ECCI'])
    page.click('.professors .add .open_form')
    form = page.locator('.floating_form')
    user = form.locator('[name="user"]')
    user.fill('prof')
    expect(form.locator('.is_base .hint')).to_have_text('It is their only unit.')
    form.locator('[name="weekly_hours"]').fill('10')
    form.locator('[type="submit"]').click()
    wait_for(page, 'document.querySelector(".floating_form [name=user]").validationMessage !== ""')
    assert 'already among the professors' in user.evaluate('(field) => field.validationMessage')
    expect(rows).to_have_count(1)

@pytest.mark.browser_errors
def test_change_the_base_unit(page: Page, admin, professor, units):
    """ The form of a professor of several units comes with the values of the row, and moves their
    base unit after a question, which leaves the form as it is when the administrator cancels """
    support.add_professor(app, units['EIE'], professor)
    support.add_professor(app, units['ECCI'], professor, status='on_leave', weekly_hours=20)
    rows = open_professors(page, admin, units['ECCI'])
    questions = answer_confirmations(page)
    form = page.locator('.floating_form')
    rows.locator('.open_form').click()
    expect(form.locator('p.user')).to_have_text('Prof')
    expect(form.locator('[name="user"]')).to_have_count(0)
    assert form.evaluate('(form) => Object.fromEntries(new FormData(form))') == {
        'appointment': 'tenured', 'weekly_hours': '20', 'status': 'on_leave' }
    expect(form.locator('.is_base .hint')).to_have_text('Current base unit: EIE')
    form.locator('[name="is_base"]').check()
    form.locator('[type="submit"]').click()
    wait_for(page, 'document.querySelector(".floating_form").ariaBusy === "false"')
    expect(rows.locator('.base_unit')).to_have_text('EIE')
    expect(form.locator('[name="is_base"]')).to_be_checked()
    form.locator('[type="submit"]').click()
    expect(rows.locator('.base_unit')).to_have_text('ECCI')
    assert questions == ['The base unit of Prof is EIE. Change it to ECCI?'] * 2
    # The base unit does not change here anymore
    rows.locator('.open_form').click()
    expect(form.locator('[name="is_base"]')).to_be_disabled()
    expect(form.locator('.is_base .hint')).to_have_text('To change it, mark it in the other unit.')

def test_remove(page: Page, admin, professor, units):
    """ A professor is removed after a confirmation that tells their next base unit, and the page
    returns to the professors """
    for name in ('ECCI', 'EIE'):
        support.add_professor(app, units[name], professor)
    rows = open_professors(page, admin, units['ECCI'])
    questions = answer_confirmations(page)
    rows.locator('.danger').click()
    expect(rows).to_have_count(1)
    rows.locator('.danger').click()
    expect(page.locator('.professors .empty')).to_be_visible()
    expect(rows).to_have_count(0)
    assert questions == ['Remove Prof from the professors of ECCI? Their base unit will be EIE.'] \
        * 2

@pytest.mark.parametrize('width', [1280, 360])
def test_forms_fit_in_the_page(page: Page, admin, professor, make_user, units, width): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The forms and the list of users stay inside the window, also in a phone, where the tables
    fit too, and no table clips the form of its last row """
    support.add_professor(app, units['ECCI'], professor)
    support.add_professor(app, units['ECCI'], make_user('ann', status='active',
        fullname='Ann Mora Fernández de la Vega y Rodríguez'), status='sick_leave')
    page.set_viewport_size({ 'width': width, 'height': 700 })
    open_professors(page, admin, units['ECCI'])
    form = page.locator('.floating_form')
    buttons = page.locator('.professors .open_form')
    expect(buttons).to_have_count(3)
    for index in range(3):
        buttons.nth(index).click()
        box = form.bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        # What is at the middle of the button that saves is the button: nothing covers nor clips it
        save = form.locator('[type="submit"]')
        save.scroll_into_view_if_needed()
        assert save.evaluate('''(button) => {
          const { left, top, width, height } = button.getBoundingClientRect();
          return button.contains(document.elementFromPoint(left + width / 2, top + height / 2));
        }''')
        page.keyboard.press('Escape')
    buttons.first.click()
    form.locator('[name="user"]').press_sequentially('mora')
    option = form.locator('[role="option"]')
    expect(option).to_be_visible()
    field, item = form.locator('[name="user"]').bounding_box(), option.bounding_box()
    assert item['x'] >= 0 and item['x'] + item['width'] <= width
    assert 0 <= item['y'] - field['y'] - field['height'] <= 12

def test_professors_of_the_head(page: Page, make_user, professor, units):
    """ Who heads a unit manages its professors from its page, without the form of the unit """
    director = make_user('director', fullname='Dora Rojas')
    unit_id = support.add_unit(app, 'Escuela de Artes', units['UCR'], head=director, acronym='EA')
    support.add_professor(app, unit_id, professor)
    log_in(page, director)
    page.goto(f'/admin/units/{unit_id}')
    page.click('#professors_tab')
    assert page.url.endswith('#professors')
    rows = page.locator('.professors tbody tr')
    expect(rows).to_have_count(1)
    rows.locator('.open_form').click()
    page.select_option('.floating_form [name="status"]', 'sabbatical')
    page.click('.floating_form [type="submit"]')
    expect(rows.locator('td.status')).to_have_text('On sabbatical')
    page.click('.professors .add .open_form')
    page.fill('.floating_form [name="user"]', 'dora')
    page.locator('.floating_form [role="option"]').click()
    page.fill('.floating_form [name="weekly_hours"]', '10')
    page.click('.floating_form [type="submit"]')
    expect(rows).to_have_count(2)

def add_professors(make_user, units: dict):
    """ Add two current professors to the unit ECCI, one of them with another base unit, and a
    former one """
    for username, name, fields in (('ana', 'Ana Mora', { 'status': 'sabbatical' }),
            ('eva', 'Eva Solís', { 'status': 'on_leave', 'weekly_hours': 10 }),
            ('leo', 'Leo Mora', { 'status': 'retired', 'appointment': 'interim' })):
        user = make_user(username, fullname=name)
        if username == 'eva':
            support.add_professor(app, units['EIE'], user)
        support.add_professor(app, units['ECCI'], user, **fields)

@pytest.mark.parametrize('width', [1280, 360])
def test_filter_the_professors(page: Page, admin, make_user, units, width):
    """ The search above the tables finds the current and the former professors by any of their
    columns, and ends where the tables do, also while it hides rows """
    page.set_viewport_size({ 'width': width, 'height': 700 })
    add_professors(make_user, units)
    open_professors(page, admin, units['ECCI'])
    search, tables = page.locator('#professors_search'), page.locator('.professors_table')
    shown = page.locator('.professors tbody tr:visible .name')
    captions = page.locator('.professors caption:visible')
    empty = page.locator('#professors_empty')
    everyone = ['Ana Mora', 'Eva Solís', 'Leo Mora']
    expect(shown).to_have_text(everyone)
    # The icons are as wide as their names until their font loads
    page.wait_for_load_state('networkidle')
    edge = right_edge(search)
    assert edge == right_edge(tables.first) == right_edge(tables.nth(1)) <= width
    for text, names in (('mora', ['Ana Mora', 'Leo Mora']), ('SOLIS', ['Eva Solís']),
            ('sabbatical', ['Ana Mora']), ('interim', ['Leo Mora']), ('eie', ['Eva Solís']),
            ('mora retired', ['Leo Mora']), ('40', ['Ana Mora', 'Leo Mora'])):
        search.fill(text)
        expect(shown).to_have_text(names)
        assert right_edge(search) == edge
        assert page.evaluate('document.documentElement.scrollWidth') <= width
    search.fill('retired')
    expect(captions).to_have_text(['Former professors'])
    # The names of the icons are not data, and part of the hours is not the hours
    for text in ('delete', '4'):
        search.fill(text)
        expect(shown).to_have_count(0)
        expect(captions).to_have_count(0)
        expect(empty).to_be_visible()
        assert right_edge(search) == edge
    page.click('.professor_list .clear')
    expect(shown).to_have_text(everyone)
    expect(empty).to_be_hidden()

def test_filter_after_a_change(page: Page, admin, professor, make_user, units):
    """ The search stays after a change, unless it would hide the professor who changed, and there
    is no search without professors """
    open_professors(page, admin, units['EIE'])
    search = page.locator('#professors_search')
    expect(search).to_have_count(0)
    for user in (professor, make_user('ann', fullname='Ann Mora')):
        support.add_professor(app, units['EIE'], user, status='sabbatical')
    page.reload()
    rows = page.locator('.professors tbody tr:visible')
    form = page.locator('.floating_form')
    search.fill('mora')
    for hours, status in (('20', 'sabbatical'), ('10', 'on_leave')):
        rows.locator('.open_form').click()
        form.locator('[name="weekly_hours"]').fill(hours)
        form.locator('[name="status"]').select_option(status)
        form.locator('[type="submit"]').click()
        expect(form).to_have_count(0)
        expect(rows).to_have_count(1)
        expect(rows.locator('.weekly_hours')).to_have_text(hours)
        expect(search).to_have_value('mora')
        expect(rows.locator('.open_form')).to_be_focused()
    search.fill('on leave')
    expect(rows).to_have_count(1)
    rows.locator('.open_form').click()
    form.locator('[name="status"]').select_option('retired')
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(2)
    expect(search).to_have_value('')
    expect(page.locator('#former_professors .open_form')).to_be_focused()
