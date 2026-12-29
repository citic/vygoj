""" The sections of the offers of an academic unit in a browser (#249): the form that floats over
the table to add and change them, with the professors that it finds while the user writes, the
courses that fold their sections, the confirmation that deletes them, the import of a file, and the
width of a phone """
import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, check_forms_fit, log_in, wait_for
from db import db
from users import User

app = conftest.app

@pytest.fixture(name='offer_url')
def fixture_offer_url(make_user) -> str:
    """ The offer of a study plan with two courses, in a school with a professor, prof, among the
    ones of the system, prof, ann, and bob, who share a last name """
    unit_id = support.add_school(app)
    support.add_offer(app, 1)
    people = [make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
        for name in ('ann', 'bob', 'prof')]
    support.add_professor(app, unit_id, people[-1])
    return f'/unit/{unit_id}?offer=1#offered_courses'

def open_sections(page: Page, user, offer_url: str) -> Locator:
    """ Log the user in, open the offer, and return the rows of its courses and sections """
    log_in(page, user)
    page.goto(offer_url)
    rows = page.locator('.section_list tbody tr')
    expect(rows.first).to_be_visible()
    return rows

def choose_professor(page: Page, text: str, name: str):
    """ Write the text in the field of the professors of the open form, and choose the one of the
    given name """
    page.locator('#offered_professors').fill(text)
    page.locator('.professors_field [role="option"]', has_text=name).click()

@pytest.mark.browser_errors
def test_add_and_edit_sections(page: Page, admin, offer_url):
    """ The form adds sections with the next number, and changes them, without loading the page
    again. The errors of the server show in their fields """
    rows = open_sections(page, admin, offer_url)
    page.evaluate('window.isSamePage = true')
    form = page.locator('.floating_form')
    rows.first.locator('.actions .open_form').click()
    expect(form.locator('[name="number"]')).to_have_value('001')
    chosen = form.locator('.chosen li .name')
    search = page.locator('#offered_professors')
    # The professors of the unit go first, and Enter chooses the first one
    search.fill('mora')
    expect(form.locator('[role="option"]')).to_have_count(3)
    search.press('Enter')
    expect(chosen).to_have_text(['Prof Mora'])
    choose_professor(page, 'ann', 'Ann Mora')
    expect(chosen).to_have_text(['Prof Mora', 'Ann Mora'])
    form.locator('[name="schedule"]').fill('L 9')
    form.locator('[type="submit"]').click()
    # The browser logs the status 400 of the answer with the errors as one
    wait_for(page, "document.querySelector('.floating_form [name=schedule]').validationMessage")
    form.locator('[name="schedule"]').fill('K-V 17-18:50')
    form.locator('[name="room"]').fill('Aula 102')
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(3)
    expect(form).to_have_count(0)
    expect(rows.nth(1).locator('.section_professors')).to_have_text('Prof Mora, Ann Mora')
    expect(rows.nth(1).locator('.schedule')).to_have_text('Tue 17:00-18:50, Fri 17:00-18:50')
    edit = rows.nth(1).locator('.open_form')
    expect(edit).to_be_focused()
    edit.click()
    expect(chosen).to_have_text(['Prof Mora', 'Ann Mora'])
    expect(form.locator('[name="schedule"]')).to_have_value('Tue 17:00-18:50, Fri 17:00-18:50')
    form.locator('.chosen .remove').first.click()
    form.locator('[type="submit"]').click()
    expect(rows.nth(1).locator('.section_professors')).to_have_text('Ann Mora')
    rows.first.locator('.actions .open_form').click()
    expect(form.locator('[name="number"]')).to_have_value('002')
    assert page.evaluate('window.isSamePage')

@pytest.mark.browser_errors
def test_professors_that_are_not_chosen(page: Page, admin, offer_url, make_user):
    """ A text that is not a professor of the list keeps the form from being sent, and the error of
    one who can no longer be chosen is told """
    zoe = make_user('zoe', fullname='Zoe Solano', roles=('professor',))
    rows = open_sections(page, admin, offer_url)
    rows.first.locator('.actions .open_form').click()
    form, search = page.locator('.floating_form'), page.locator('#offered_professors')
    state = form.locator('.professors_field output')
    search.fill('nobody')
    expect(state).to_contain_text('No professor has this name or email')
    form.locator('[type="submit"]').click()
    expect(form).to_be_visible()
    choose_professor(page, 'solano', 'Zoe Solano')
    expect(state).to_be_hidden()
    search.fill('zoe')
    expect(state).to_have_text('The professor is already in the list.')
    search.fill('')
    with app.app_context():
        db.session.get(User, zoe.id).roles = ['student']
        db.session.commit()
    form.locator('[type="submit"]').click()
    wait_for(page, "document.querySelector('.floating_form [name=number]').validationMessage")
    form.locator('.chosen .remove').click()
    form.locator('[type="submit"]').click()
    expect(rows).to_have_count(3)

def test_limit_of_professors(page: Page, admin, offer_url, make_user):
    """ The field of the professors is disabled while the section has 5 """
    for number in range(5):
        make_user(f'p{number}', fullname=f'Persona {number}', roles=('professor',))
    rows = open_sections(page, admin, offer_url)
    rows.first.locator('.actions .open_form').click()
    search = page.locator('#offered_professors')
    for number in range(5):
        choose_professor(page, f'persona {number}', f'Persona {number}')
    expect(search).to_be_disabled()
    expect(page.locator('.professors_field output')).to_have_text(
        'A section has at most 5 professors.')
    page.locator('.professors_field .remove').first.click()
    expect(search).to_be_focused()

def test_fold_and_delete_sections(page: Page, admin, offer_url):
    """ A course folds its sections, also after loading the page again, and deleting one asks first,
    and does not load the page again """
    for number in (1, 2):
        support.add_offered_section(app, 1, 'CI-0112', schedule='L 9-12', number=number)
    rows = open_sections(page, admin, offer_url)
    expect(rows).to_have_count(4)
    title = rows.first.locator('th.name button')
    title.click()
    expect(rows.nth(1)).to_be_hidden()
    page.reload()
    expect(rows.first).to_be_visible()
    expect(rows.nth(1)).to_be_hidden()
    title.click()
    questions = answer_confirmations(page)
    page.evaluate('window.isSamePage = true')
    delete = rows.nth(1).locator('.delete_section')
    delete.click()
    expect(rows).to_have_count(4)
    delete.click()
    expect(rows).to_have_count(3)
    expect(title).to_be_focused()
    assert questions == ['Delete section 001 of CI-0112?'] * 2
    assert page.evaluate('window.isSamePage')

@pytest.mark.parametrize('width', [1280, 360])
def test_sections_fit_in_the_page(page: Page, admin, make_user, offer_url, width): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The table and its forms stay inside the window, also in a phone, where each section is a
    block """
    professor = make_user('sam', roles=('professor',))
    support.add_offered_section(app, 1, 'CI-0112', [professor], 'L 9-12, J 10-12',
        room='Laboratorio 102 del edificio anexo')
    page.set_viewport_size({ 'width': width, 'height': 700 })
    open_sections(page, admin, offer_url)
    expect(page.locator('.section_list thead')).to_be_visible(visible=width > 640)
    # The coordinators of both courses, a new section in each one, and the section
    check_forms_fit(page, page.locator('.table_view .open_form'), 5)

@pytest.mark.parametrize('width', [1280, 360])
def test_name_the_coordinator_in_the_table(page: Page, admin, offer_url, width):
    """ The row of a course names who coordinates it. The professors found show below the field, as
    wide as it, without covering what the user writes """
    page.set_viewport_size({ 'width': width, 'height': 700 })
    rows = open_sections(page, admin, offer_url)
    button = rows.first.locator('.coordinator .open_form')
    button.click()
    field = page.locator('.floating_form [name="coordinator"]')
    field.fill('mora')
    options = page.locator('.floating_form [role="option"]')
    expect(options).to_have_count(3)
    box, found = field.bounding_box(), page.locator('.floating_form [role="listbox"]') \
        .bounding_box()
    assert found['y'] >= box['y'] + box['height'] and abs(found['width'] - box['width']) < 2
    # The professors of the unit go first
    field.press('Enter')
    field.press('Enter')
    expect(button).to_have_text('Prof Mora')
    expect(button).to_be_focused()

def import_file(page: Page, text: str):
    """ Send the text as the file of the form that imports sections, below the courses, whose page
    shows them """
    page.click('.import_sections summary')
    button = page.locator('.import_sections button[type="submit"]')
    expect(button).to_be_disabled()
    page.set_input_files('#sections_file', { 'name': 'offer.csv', 'mimeType': 'text/csv',
        'buffer': text.encode() })
    button.click()
    page.wait_for_url('**/admin/offers/1/import')

@pytest.mark.parametrize('width', [1200, 360])
def test_add_the_section_of_a_professor(page: Page, admin, course_repo, width):
    """ The sections that professors offer by themselves with the unit go into the offer, one by
    one, after a confirmation, in the views that the user is seeing """
    assert course_repo
    unit_id = support.add_school(app)
    support.add_offer(app, 1)
    for number in (7, 8):
        support.add_section(app, unit_ids=[unit_id], year=2027, term='I', number=number)
    page.set_viewport_size({ 'width': width, 'height': 800 })
    rows = open_sections(page, admin, f'/unit/{unit_id}?offer=1#offered_courses')
    questions, buttons = answer_confirmations(page), page.locator('.adopt_section')
    expect(buttons).to_have_text(['Add to the offer'] * 2)
    assert page.evaluate('document.documentElement.scrollWidth') <= width
    count = rows.count()
    buttons.first.click()
    expect(buttons).to_have_count(2)
    buttons.first.click()
    expect(buttons).to_have_count(1)
    assert 'Add section 007 of CI-0112 to the offer?' in questions[1]
    expect(rows).to_have_count(count + 1)
    expect(page.locator('.table_view .offered_section .choose')).to_have_text('007')
    page.locator('.views [data-view="curriculum"]').click()
    buttons.first.click()
    expect(page.locator('.adoptable_sections')).to_have_count(0)
    # The curriculum shows the tab of the section that it got
    expect(page.locator('.course_tabs [data-section][aria-selected="true"]').first).to_have_text(
        '08')

def test_import_sections(page: Page, admin, offer_url):
    """ The sections of a file show before their import, with the accounts of their professors and
    what is left out, and then the offer has them """
    rows = open_sections(page, admin, offer_url)
    expect(rows).to_have_count(2)
    import_file(page, 'code,number,professors,schedule\nCI-0112,G1,Mora Ann; Eva Vega,'
        '"L 10-11:50, J 9-11:50"\nCI-0113,2,,\nMA-0291,1,,\n')
    reviewed = page.locator('#sections tbody tr')
    expect(reviewed.locator('.import_state')).to_have_text(['New', 'New'])
    expect(reviewed.first.locator('.professor')).to_have_text(['Ann Mora ann',
        'Eva Vega Not found'], use_inner_text=True)
    expect(page.locator('.missing_professors')).to_contain_text('Eva Vega')
    expect(page.locator('.table_report .row')).to_have_count(1)
    page.click('.section_import button.confirm')
    page.wait_for_url('**?offer=1#offered_courses')
    expect(rows).to_have_count(4)
    expect(rows.nth(1).locator('.schedule')).to_have_text('Mon 10:00-11:50, Thu 9:00-11:50')
    expect(rows.nth(1).locator('.section_professors')).to_have_text('Ann Mora')
    # A later file changes them
    import_file(page, 'code,number,professors,room\nCI-0112,1,Bob Mora,302\nCI-0113,2,,\n')
    expect(reviewed.locator('.import_state')).to_have_text(['Changes',
        'Already exists It does not change'])
    page.click('.section_import button.confirm')
    page.wait_for_url('**?offer=1#offered_courses')
    expect(rows.nth(1).locator('.section_professors')).to_have_text('Ann Mora, Bob Mora')
    expect(rows.nth(1).locator('.room')).to_have_text('302')

@pytest.mark.parametrize('scheme', ['light', 'dark'])
def test_import_at_phone_width(page: Page, admin, offer_url, scheme):
    """ The form and the review of a file fit the width of a phone: only its table scrolls
    sideways """
    page.emulate_media(color_scheme=scheme)
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    open_sections(page, admin, offer_url)
    page.click('.import_sections summary')
    assert page.evaluate('document.documentElement.scrollWidth') <= 375
    page.click('.import_sections summary')
    import_file(page, 'code,number,professors\nCI-0112,1,A long name of a professor without account'
        '\nMA-0291,1,\n')
    page.wait_for_load_state('networkidle')
    assert page.evaluate('document.documentElement.scrollWidth') <= 375
