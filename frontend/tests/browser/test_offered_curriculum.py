""" The sections of an offer in the curriculum of its study plan, in a browser (#249): the buttons
that choose this view or the table, the tabs of the courses, the one that adds a section, the form
over the box of a section, which also deletes it, the arrows between the courses, and the width of a
phone """
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, check_forms_fit, log_in, wait_for
from courses.course_section import CourseSection
from db import db

app = conftest.app

@pytest.fixture(name='offer_url')
def fixture_offer_url(make_user) -> str:
    """ The offer of a study plan with CI-0112, which has two sections, and CI-0113, which needs
    it """
    unit_id = support.add_school(app)
    support.set_requisites(app, 1, { 'CI-0113': ('CI-0112', '') })
    support.add_offer(app, 1)
    bob = make_user('bob', fullname='Bob Mora', roles=('professor',))
    for number in (1, 2):
        support.add_offered_section(app, 1, 'CI-0112', [bob], 'L 9-12', number=number)
    return f'/unit/{unit_id}?offer=1#offered_courses'

def open_curriculum(page: Page, user, offer_url: str) -> tuple:
    """ Log the user in, open the offer, choose its curriculum, and return the tab controls of both
    courses """
    log_in(page, user)
    page.goto(offer_url)
    expect(page.locator('.table_view')).to_be_visible()
    page.locator('.views button', has_text='Curriculum').click()
    expect(page.locator('.table_view')).to_be_hidden()
    return tuple(page.locator('.course', has=page.get_by_text(code, exact=True))
        for code in ('CI-0112', 'CI-0113'))

def tab(course: Locator, name: str) -> Locator:
    """ Return the tab of the course with the given text """
    return course.get_by_role('tab', name=name, exact=True)

def test_choose_the_view(page: Page, admin, offer_url):
    """ The browser remembers the view, and the tabs show the course or one of its sections, whose
    box tells its data. The arrows go between the boxes """
    course, _ = open_curriculum(page, admin, offer_url)
    page.reload()
    expect(page.locator('.views [aria-pressed="true"]')).to_have_text('grid_view Curriculum')
    expect(page.locator('.table_view')).to_be_hidden()
    expect(page.locator('.curriculum_view .arrows .line')).to_have_count(1)
    box = course.locator('.box:visible')
    expect(box).to_have_count(1)
    expect(box).to_contain_text('Programación I')
    tab(course, '02').click()
    expect(box).to_contain_text('CI-0112 002')
    expect(box).to_contain_text('Mon 9:00-12:00')
    expect(box).to_contain_text('Bob Mora')
    page.keyboard.press('Home')
    expect(tab(course, 'C')).to_be_focused()
    expect(box).to_contain_text('Programación I')
    page.locator('.views button', has_text='Table').click()
    expect(page.locator('.section_list tbody tr')).to_have_count(4)
    expect(page.locator('.curriculum_view')).to_be_hidden()

def test_height_of_the_rows(page: Page, admin, offer_url):
    """ The rows have the same height with and without tabs, and the names that do not fit are
    shortened once the curriculum shows """
    name = 'Seminario de Realidad Nacional de las comunidades rurales y costeras del país II'
    support.add_plan_courses(app, 1, [('SR-0002', name, 2, 1), ('OPT-', 'Optativa', 4, 3)])
    page.set_viewport_size({ 'width': 1000, 'height': 800 })
    open_curriculum(page, admin, offer_url)
    label = page.locator('.curriculum_view .course_name', has_text='Seminario')
    expect(label).to_have_text(re.compile(r'^Seminario[^…]*….*\bII$'))
    heights = page.locator('.curriculum_view .courses').evaluate_all(
        '(rows) => rows.map((row) => row.getBoundingClientRect().height)')
    assert len(heights) == 3 and max(heights) - min(heights) < 1

def test_boxes_of_an_emphasis(page: Page, admin, offer_url):
    """ The courses that are only in an emphasis have dots, as in the curriculum of the plan, also
    in the boxes of their sections, but not in their form. The courses that the arrows of the one
    with the focus link have an outline """
    emphasis_id = support.add_emphasis(app, 1, 'Redes', ['CI-0113'])
    support.add_offered_section(app, 1, 'CI-0113')
    first, second = open_curriculum(page, admin,
        offer_url.replace('#', f'&emphasis={emphasis_id}#'))
    background = '(box) => getComputedStyle(box).backgroundImage'
    box = second.locator('.box:visible')
    assert first.locator('.box:visible').evaluate(background) == 'none'
    assert 'radial-gradient' in box.evaluate(background)
    first.locator('.box:visible').focus()
    expect(box).to_have_css('outline-style', 'solid')
    tab(second, '01').click()
    expect(box).to_contain_text('CI-0113 001')
    assert 'radial-gradient' in box.evaluate(background)
    box.click()
    assert second.locator('.professors_field .box').evaluate(background) == 'none'

def test_change_sections(page: Page, admin, offer_url):
    """ The number after the last section adds it at once, and its box opens the form that changes
    and deletes it, without loading the page again. The other courses keep their tabs """
    first, second = open_curriculum(page, admin, offer_url)
    page.evaluate('window.isSamePage = true')
    tab(first, '02').click()
    add = second.locator('.add_section')
    expect(add).to_have_text('01')
    add.click()
    expect(tab(second, '01')).to_have_attribute('aria-selected', 'true')
    expect(add).to_have_text('02')
    box = second.locator('.box:visible')
    expect(box).to_be_focused()
    expect(box).to_contain_text('To be assigned')
    expect(box).not_to_contain_text('Out of the teaching team')
    expect(tab(first, '02')).to_have_attribute('aria-selected', 'true')
    page.keyboard.press('Enter')
    form = page.locator('.floating_form')
    expect(form.locator('[name="number"]')).to_have_value('001')
    form.locator('[name="number"]').fill('4')
    form.locator('[name="room"]').fill('Aula 102')
    page.keyboard.press('Enter')
    expect(tab(second, '04')).to_have_attribute('aria-selected', 'true')
    expect(box).to_contain_text('Aula 102')
    expect(box).to_be_focused()
    # Another tab closes the form
    box.click()
    expect(form).to_have_count(1)
    tab(second, 'C').click()
    expect(form).to_have_count(0)
    tab(second, '04').click()
    questions = answer_confirmations(page)
    box.click()
    form.locator('.delete').click()
    expect(form).to_have_count(1)
    form.locator('.delete').click()
    expect(tab(second, 'C')).to_have_attribute('aria-selected', 'true')
    expect(second.get_by_role('tab')).to_have_count(1)
    expect(box).to_be_focused()
    assert questions == ['Delete section 004 of CI-0113?'] * 2
    assert page.evaluate('window.isSamePage')
    with app.app_context():
        assert support.count(app, CourseSection) == 2

@pytest.mark.browser_errors
def test_number_that_another_user_took(page: Page, admin, offer_url):
    """ The error of a section that cannot be added shows over the curriculum """
    _, second = open_curriculum(page, admin, offer_url)
    support.add_offered_section(app, 1, 'CI-0113')
    second.locator('.add_section').click()
    wait_for(page, "document.querySelector('.change_error').textContent")
    expect(page.locator('.change_error')).to_have_text(
        'The course has another section with this number.')
    with app.app_context():
        db.session.delete(db.session.get(CourseSection, 3))
        db.session.commit()
    second.locator('.add_section').click()
    expect(tab(second, '01')).to_be_visible()
    expect(page.locator('.change_error')).to_be_empty()

@pytest.mark.parametrize('width', [1280, 360])
def test_curriculum_fits_in_the_page(page: Page, admin, offer_url, width):
    """ The boxes, with several lines of tabs, and the form stay inside the window """
    for number in range(3, 26):
        support.add_offered_section(app, 1, 'CI-0112', number=number)
    page.set_viewport_size({ 'width': width, 'height': 700 })
    first, _ = open_curriculum(page, admin, offer_url)
    expect(first.get_by_role('tab')).to_have_count(26)
    tab(first, '02').click()
    check_forms_fit(page, first.locator('.open_form:visible'), 1)

@pytest.mark.browser_errors
def test_name_the_coordinator(page: Page, admin, make_user, offer_url):
    """ The box of a course names who coordinates it, found while the user writes, changes them,
    and removes them with a box that shows only while there is one. The table shows them too """
    make_user('ann', fullname='Ann Mora', roles=('professor',))
    course, _ = open_curriculum(page, admin, offer_url)
    button = course.locator('.coordinator .open_form')
    expect(course.locator('.box:visible .coordinator')).to_have_text('Coordinator: not assigned')
    button.click()
    form = page.locator('.floating_form')
    field, remove = (form.locator(f'[name="{name}"]')
        for name in ('coordinator', 'remove_coordinator'))
    expect(field).to_be_focused()
    expect(remove).to_have_count(0)
    # A text that is not a professor is refused by the server
    field.fill('nobody')
    expect(form.locator('output')).to_contain_text('No professor has this name or email')
    field.press('Enter')
    wait_for(page, "document.querySelector('[name=coordinator]').validationMessage")
    field.fill('mora')
    expect(form.locator('[role="option"]')).to_have_count(2)
    form.locator('[role="option"]', has_text='Bob Mora').click()
    expect(field).to_have_value('Bob Mora')
    field.press('Enter')
    expect(form).to_have_count(0)
    expect(button).to_have_text('Bob Mora')
    expect(course.locator('.box:visible')).to_be_focused()
    # The first letter takes the place of the name
    button.click()
    expect(field).to_have_value('Bob Mora')
    page.keyboard.type('ann')
    expect(form.locator('[role="option"]')).to_have_count(1)
    field.press('Enter')
    field.press('Enter')
    expect(button).to_have_text('Ann Mora')
    page.locator('.views button', has_text='Table').click()
    button = page.locator('.table_view .coordinator .open_form').first
    expect(button).to_have_text('Ann Mora')
    button.click()
    remove.check()
    expect(field).to_be_disabled()
    form.locator('[type="submit"]').click()
    expect(button).to_have_text('not assigned')
    expect(button).to_be_focused()

@pytest.mark.parametrize('width', [1280, 360])
def test_coordinator_form_fits_in_the_page(page: Page, admin, offer_url, width):
    """ The form of the coordinator of each course stays inside the window """
    page.set_viewport_size({ 'width': width, 'height': 700 })
    open_curriculum(page, admin, offer_url)
    check_forms_fit(page, page.locator('.curriculum_view .coordinator .open_form'), 2)

def test_read_only_curriculum(page: Page, student, offer_url):
    """ Who does not manage the unit sees the sections, without the buttons that change them """
    first, second = open_curriculum(page, student, offer_url)
    tab(first, '01').click()
    expect(first.locator('.box:visible')).to_contain_text('Bob Mora')
    expect(second.get_by_role('tab')).to_have_count(0)
    expect(page.locator('.offers :is(.open_form, .add_section, .delete_section)')).to_have_count(0)
