""" The pages of the academic units in a browser: the administrator adds an institution and its
units, with the head of one of them, deletes a unit after confirming it, and writes the calendar of
the institution """
import datetime
import re

from playwright.sync_api import Page, expect

import conftest
import support
from test_material_dates import DATES, commit_dates
from browser.helpers import answer_confirmations, log_in, right_edge
from db import db
from units.institution_calendar import LessonBreak

app = conftest.app

def test_institution_and_its_units(page: Page, admin, make_user):
    """ The administrator adds an institution and two levels of units from the rows of its page,
    names a head with the suggestions of the form, and deletes a unit after confirming it """
    make_user('ana', roles=('professor',), fullname='Ana Mora')
    log_in(page, admin)
    page.click('[popovertarget="units_menu"]')
    page.click('#units_menu a[href="/institutions"]')
    page.click('.add a')
    page.fill('#name', 'Universidad de Costa Rica')
    page.fill('#acronym', 'UCR')
    page.select_option('#institution_type', 'public')
    page.click('#save')
    rows = page.locator('#units tbody tr')
    expect(rows).to_have_count(1)
    for parent, name in ((0, 'Facultad de Ingeniería'), (1, 'Escuela de Computación')):
        rows.nth(parent).locator('a[href$="/new"]').click()
        page.fill('#name', name)
        page.click('#save')
        expect(rows).to_have_count(parent + 2)
    # Each level is indented more than the one that contains it, once the styles are loaded
    page.wait_for_load_state()
    starts = rows.locator('.name').evaluate_all(
        'cells => cells.map((cell) => parseFloat(getComputedStyle(cell).paddingInlineStart))')
    assert starts[0] < starts[1] < starts[2]
    rows.nth(2).locator('a[href$="#settings"]').click()
    # Both scripts of the page: the tabs, and the field that finds the users
    expect(page.locator('#head')).to_be_visible()
    expect(page.locator('#head')).to_have_attribute('role', 'combobox')
    page.locator('#head').press_sequentially('mora')
    page.locator('[role="option"]').click()
    page.click('#save')
    expect(rows.nth(2).locator('.head')).to_have_text('Ana Mora')
    # A unit is deleted with the ones inside it, after a confirmation that tells how many they are,
    # which needs the scripts of the page
    page.wait_for_load_state()
    questions = answer_confirmations(page)
    rows.nth(1).locator('button.danger').click()
    expect(rows).to_have_count(3)
    rows.nth(2).locator('button.danger').click()
    expect(rows).to_have_count(2)
    page.wait_for_load_state()
    rows.nth(1).locator('button.danger').click()
    expect(rows).to_have_count(1)
    assert questions == ['Delete Facultad de Ingeniería and the unit inside it?',
        'Delete Escuela de Computación?', 'Delete Facultad de Ingeniería?']

def test_search_the_head(page: Page, admin, make_user):
    """ The field of the head lists the users that have what the administrator writes, chosen with
    the mouse or the keyboard, and does not send a text that is not a user """
    make_user('ana', fullname='Ana Mora', roles=('professor',), email='ana@ucr.ac.cr')
    make_user('eva', fullname='Eva Mora')
    make_user('bob', fullname='Bob <b>Rojas</b>')
    support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    log_in(page, admin)
    page.goto('/unit/1#settings')
    head, options = page.locator('#head'), page.locator('.head_search [role="option"]')
    chosen = page.locator('.chosen_head')
    expect(head).to_be_visible()
    expect(head).to_have_attribute('role', 'combobox')
    head.press_sequentially('mor')
    expect(options).to_have_text(['Ana Mora ana@ucr.ac.cr', re.compile('Eva Mora')])
    # A text that is not a user stays in the page
    page.click('#save')
    assert page.evaluate('!document.querySelector("#head").validity.valid')
    assert page.url.endswith('/unit/1#settings')
    expect(page.locator('.head_search [role="listbox"]')).to_be_visible()
    head.press('ArrowDown')
    head.press('ArrowDown')
    expect(options.nth(1)).to_have_attribute('aria-selected', 'true')
    head.press('Enter')
    expect(head).to_have_value('eva')
    expect(chosen).to_have_text('Eva Mora')
    expect(options.first).to_be_hidden()
    # The names of the users are texts, never HTML
    head.fill('rojas')
    expect(options).to_have_count(1)
    expect(options.locator('b')).to_have_count(0)
    # Somebody without an account
    head.fill('zoe@ucr.ac.cr')
    expect(chosen).to_contain_text('must log in to VygOJ first')
    # A whole email needs no choice
    head.fill('ANA@ucr.ac.cr')
    expect(chosen).to_have_text('Ana Mora')
    page.click('#save')
    expect(page.locator('#units .head')).to_have_text('Ana Mora')
    # The field shows the current head, and an empty one leaves the unit without head
    page.goto('/unit/1#settings')
    expect(head).to_have_value('ana')
    expect(chosen).to_have_text('Ana Mora')
    head.fill('')
    page.click('#save')
    expect(page.locator('#units .head')).to_have_text('')

def test_units_of_a_head(page: Page, make_user):
    """ The head of a faculty opens its institution from the menu of units, adds a school inside the
    faculty, and chooses its head, a student found only by their whole email """
    dean = make_user('dean', fullname='Dean Mora')
    make_user('ann', fullname='Ann Mora', email='ann@ucr.ac.cr')
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    faculty_id = support.add_unit(app, 'Facultad de Ingeniería', institution_id, head=dean)
    log_in(page, dean)
    page.click('[popovertarget="units_menu"]')
    expect(page.locator('#units_menu .own_units')).to_contain_text('I head it')
    page.click('#units_menu a[href="/institutions"]')
    page.click('#institutions a')
    rows = page.locator('#units tbody tr')
    expect(rows).to_have_count(2)
    expect(page.locator('#units .actions a')).to_have_count(2)
    page.click(f'#unit_{faculty_id} .actions a[href$="/new"]')
    page.fill('#name', 'Escuela de Computación')
    page.locator('#head').press_sequentially('mora')
    options = page.locator('.head_search [role="option"]')
    expect(options).to_have_count(1)
    expect(options).to_contain_text('Dean Mora')
    page.fill('#head', 'ann@ucr.ac.cr')
    expect(page.locator('.chosen_head')).to_have_text('Ann Mora')
    page.click('#save')
    expect(rows).to_have_count(3)
    expect(rows.nth(2).locator('.head')).to_have_text('Ann Mora')
    expect(rows.nth(2).locator('.actions a')).to_have_count(3)
    expect(rows.nth(2).locator('button.danger')).to_be_enabled()

def test_filter_the_units(page: Page, admin, make_user, course_repo):
    """ The search above the tree finds the units by any of its columns, with the ones that contain
    them in gray, and it ends where the table does, also while it hides rows """
    assert course_repo
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    log_in(page, admin)
    # An institution without units has nothing to filter
    page.goto(f'/institutions/{institution_id}')
    expect(page.locator('.unit')).to_have_count(1)
    expect(page.locator('#units_search')).to_have_count(0)
    faculty_id = support.add_unit(app, 'Facultad de Ingeniería', institution_id)
    school_id = support.add_unit(app, 'Escuela de Computación', faculty_id, acronym='ECCI',
        head=make_user('ana', fullname='Ana Mora'), website='https://www.ecci.ucr.ac.cr/')
    support.add_unit(app, 'Escuela de Topografía', faculty_id)
    support.add_unit(app, 'Facultad de Letras', institution_id)
    support.add_section(app, unit_ids=[school_id])
    page.reload()
    names = ['Universidad de Costa Rica (UCR)', 'Facultad de Ingeniería',
        'Escuela de Computación (ECCI)', 'Escuela de Topografía', 'Facultad de Letras']
    search, table = page.locator('#units_search'), page.locator('#units')
    shown = page.locator('.unit:visible .full_name')
    context = page.locator('.unit[data-context]:visible .full_name')
    expect(search).to_be_visible()
    expect(shown).to_have_text(names)
    # The icons are as wide as their names until their font loads
    page.wait_for_load_state('networkidle')
    edge = right_edge(search)
    assert edge == right_edge(table) < right_edge(page.locator('main')) - 50
    # By name without accents, acronym, head, and words of several columns
    for text in ('computacion', 'ecci', 'MORA', 'ana escuela'):
        search.fill(text)
        expect(shown).to_have_text(names[:3])
        expect(context).to_have_text(names[:2])
        assert right_edge(search) == right_edge(table) == edge
    # The units inside the ones found do not show, and the ones that match are not gray
    search.fill('facultad')
    expect(shown).to_have_text([names[0], names[1], names[4]])
    expect(context).to_have_text(names[:1])
    # By the whole number of sections
    search.fill('0')
    expect(shown).to_have_text([names[0], names[1], names[3], names[4]])
    expect(context).to_have_text(names[:1])
    # The names of the icons are not data
    for text in ('language', 'delete'):
        search.fill(text)
        expect(table).to_be_hidden()
        expect(page.locator('#units_empty')).to_be_visible()
        assert right_edge(search) == edge
    page.click('.unit_tree .clear')
    expect(shown).to_have_text(names)
    expect(context).to_have_count(0)
    expect(page.locator('#units_empty')).to_be_hidden()

def test_import_units(page: Page, admin):
    """ The administrator imports the units of an outline in the page of an institution, after
    seeing the tree that it leaves, whose indentation the form keeps, with the buttons below it """
    support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    log_in(page, admin)
    page.goto('/institutions/1')
    page.click('.import_units summary')
    button = page.locator('.import_units button[type="submit"]')
    expect(button).to_be_disabled()
    page.set_input_files('#units_file', { 'name': 'units.txt', 'mimeType': 'text/plain',
        'buffer': 'Docencia (VD)\n  Ingeniería (FI)\n    Eléctrica: EIE\n'.encode() })
    button.click()
    rows = page.locator('#units tbody tr')
    expect(rows).to_have_count(4)
    expect(page.locator('#units [data-state="new"]')).to_have_count(3)
    expect(page.locator('#units ~ form .actions > .button')).to_have_text(['Import', 'Cancel'])
    page.click('.unit_import button.confirm')
    page.wait_for_url('**/institutions/1')
    expect(rows).to_have_count(4)
    assert rows.evaluate_all('rows => rows.map((row) => row.dataset.level)') == [
        '0', '1', '2', '3']

def test_tree_at_phone_width(page: Page, admin, professor, course_repo):
    """ The deepest tree fits the width of a phone, without a horizontal scroll bar, and so does
    the path of the unit that offers a section """
    assert course_repo
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    for level in range(1, 8):
        unit_id = support.add_unit(app, f'Unidad académica del nivel {level}', unit_id)
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    log_in(page, admin)
    section_id = support.add_section(app, unit_ids=[unit_id])
    for url in ('/institutions', '/institutions/1', f'/unit/{unit_id}',
            f'/section/{section_id}#settings'):
        if url.startswith('/section'):
            page.context.clear_cookies()
            log_in(page, professor)
        page.goto(url)
        # The icons are as wide as their names until their font loads
        page.wait_for_load_state('networkidle')
        width = page.evaluate('document.documentElement.scrollWidth')
        assert width <= 375, f'{url} is {width} pixels wide'

def test_import_at_phone_width(page: Page, admin):
    """ The units of a file and its errors fit the width of a phone too """
    support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    log_in(page, admin)
    page.goto('/institutions/1')
    page.click('.import_units summary')
    outline = '\n'.join(f'{" " * level}Unidad académica del nivel {level}'
        for level in range(1, 10))
    page.set_input_files('#units_file', { 'name': 'units.txt', 'mimeType': 'text/plain',
        'buffer': outline.encode() })
    for _ in range(2):
        page.wait_for_load_state('networkidle')
        assert page.evaluate('document.documentElement.scrollWidth') <= 375
        if page.url.endswith('/1'):
            page.click('.import_units button[type="submit"]')
            page.wait_for_url('**/import')
    expect(page.locator('.unit_import [data-result="rejected"]')).to_have_count(2)

def test_calendar_of_an_institution(page: Page, admin, professor, make_repo):
    """ The administrator adds and removes rows of breaks, and saves the calendar after the page
    shows the dates of a section that it changes, going back to the form once """
    course_repo = make_repo(professor)
    commit_dates(course_repo, DATES)
    support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    support.add_section(app, institution_id=1, start_date=datetime.date(2090, 3, 13))
    log_in(page, admin)
    page.goto('/institutions/1')
    rows = page.locator('.breaks .break')
    expect(rows).to_have_count(1)
    rows.nth(0).locator('.name input').fill('Labor day')
    rows.nth(0).locator('.first_day input').fill('2090-05-01')
    # A holiday has one day until the administrator writes another one
    rows.nth(0).locator('.first_day input').blur()
    expect(rows.nth(0).locator('.last_day input')).to_have_value('2090-05-01')
    rows.nth(0).locator('.yearly input').check()
    page.click('.add_break')
    expect(rows.nth(1).locator('.name input')).to_be_focused()
    expect(rows.nth(1).locator('.name input')).to_have_value('')
    expect(rows.nth(1).locator('.yearly input')).not_to_be_checked()
    page.click('.add_break')
    rows.nth(2).locator('.name input').fill('Vacations')
    rows.nth(2).locator('.first_day input').fill('2090-03-20')
    rows.nth(2).locator('.last_day input').fill('2090-03-24')
    rows.nth(1).locator('.remove').click()
    expect(rows).to_have_count(2)
    page.click('#calendar_form button[type="submit"]')
    expect(page.locator('.section_changes h3')).to_have_text('CI0112, section 001')
    page.click('button[name="edit"]')
    # The breaks by their dates
    expect(rows.nth(0).locator('.name input')).to_have_value('Vacations')
    expect(rows.nth(1).locator('.yearly input')).to_be_checked()
    page.click('#calendar_form button[type="submit"]')
    page.click('.calendar_update button.confirm')
    # The breaks, and an empty row
    expect(rows).to_have_count(3)
    expect(rows.nth(0).locator('.name input')).to_have_value('Vacations')
    # The only row is left empty instead of removed
    for _ in range(3):
        rows.nth(0).locator('.remove').click()
    expect(rows).to_have_count(1)
    expect(rows.nth(0).locator('.name input')).to_have_value('')
    page.click('#calendar_form button[type="submit"]')
    page.click('.calendar_update button.confirm')
    expect(page.get_by_text('Calendar of Universidad de Costa Rica (UCR) saved.')).to_be_visible()
    with app.app_context():
        assert not db.session.scalars(db.select(LessonBreak)).all()

def test_sso_provider_of_an_institution(page: Page, admin):
    """ The administrator adds a provider: without institutions the page sends them to add one, with
    its email domains, and then the form offers it """
    log_in(page, admin)
    page.goto('/admin/sso/new')
    page.click('.sso_provider .empty a')
    page.fill('#name', 'Universidad de Costa Rica')
    page.fill('#acronym', 'UCR')
    page.select_option('#institution_type', 'public')
    page.fill('#email_domains', 'ucr.ac.cr, ecci.ucr.ac.cr')
    page.click('#save')
    expect(page.locator('#units tbody tr')).to_have_count(1)
    page.goto('/admin/sso/new')
    page.fill('#alias', 'ucr')
    page.fill('#name', 'Universidad de Costa Rica')
    page.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    page.fill('#discovery_url', 'https://sso.example.com/realms/ucr')
    page.fill('#client_id', 'vygoj')
    page.check('input[name="status"][value="active"]')
    page.click('#save')
    expect(page.locator('.domains code')).to_have_text('ecci.ucr.ac.cr, ucr.ac.cr')
    page.click('.domains a')
    expect(page.locator('#email_domains')).to_have_value('ecci.ucr.ac.cr, ucr.ac.cr')
