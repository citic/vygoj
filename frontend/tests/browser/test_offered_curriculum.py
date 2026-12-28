""" The sections of an offer in the curriculum of its study plan, in a browser (#249): the buttons
that choose this view or the table, the tabs of the courses, the one that adds a section, the form
over the box of a section, which also deletes it, the arrows between the courses, and the width of a
phone """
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

def test_read_only_curriculum(page: Page, student, offer_url):
    """ Who does not manage the unit sees the sections, without the buttons that change them """
    first, second = open_curriculum(page, student, offer_url)
    tab(first, '01').click()
    expect(first.locator('.box:visible')).to_contain_text('Bob Mora')
    expect(second.get_by_role('tab')).to_have_count(0)
    expect(page.locator('.offers :is(.open_form, .add_section, .delete_section)')).to_have_count(0)
