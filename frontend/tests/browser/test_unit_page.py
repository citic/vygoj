""" The public page of an academic unit in a browser (#248), for a visitor: its tabs, the degrees
that fold, the curriculum of a plan, whose boxes highlight their arrows but do not change, and the
search of the professors, and the units of a professor in the header of the pages """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in

app = conftest.app

COURSES = [('CI-0110', 'Introducción a la computación', 3, 1), ('MA-0291', 'Matemática', 4, 1),
    ('CI-0112', 'Programación I', 4, 2), ('CI-0140', 'Videojuegos', 3, None)]

@pytest.fixture(name='unit_id')
def fixture_unit_id(professor, make_user) -> int:
    """ A school with a degree, whose plan has courses, and with two professors """
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    unit_id = support.add_unit(app, 'Escuela de Computación', institution_id, acronym='ECCI',
        website='https://www.ecci.ucr.ac.cr')
    support.add_degree(app, unit_id, plans=[{ 'code': '01', 'start_year': 2017 }])
    support.add_plan_courses(app, 1, COURSES)
    support.set_requisites(app, 1, { 'CI-0112': ('CI-0110', '') })
    support.add_professor(app, unit_id, professor, status='sabbatical')
    support.add_professor(app, unit_id, make_user('ann', fullname='Ann Mora',
        roles=('professor',)), appointment='interim', status='on_leave')
    return unit_id

def test_public_curriculum(page: Page, unit_id):
    """ The link of a plan shows its curriculum, with the widths, colors, and arrows of its courses.
    The pointer and the focus highlight the requisites of a course, and neither the keys, the mouse,
    nor a click change anything """
    page.goto(f'/unit/{unit_id}')
    page.click('#plan_1 .name a')
    boxes = page.locator('.plan_term .box')
    expect(page.locator('.arrows > g')).to_have_count(1)
    expect(boxes).to_have_count(4)
    assert boxes.nth(0).bounding_box()['width'] < boxes.nth(1).bounding_box()['width']
    expect(page.locator('.plan_term')).to_have_count(3)
    expect(page.locator('.academic_unit :is(form[method="post"], .open_form)')) \
        .to_have_count(0)
    linked = page.locator('.course[data-linked] .code')
    boxes.nth(2).focus()
    expect(linked).to_have_text(['CI-0110'])
    page.keyboard.press('Shift+ArrowUp')
    page.keyboard.press('Enter')
    boxes.nth(2).click()
    boxes.nth(0).hover()
    page.mouse.down()
    page.mouse.move(600, 400, steps=4)
    expect(page.locator('[data-dragged], [data-drop], .floating_form')).to_have_count(0)
    page.mouse.up()
    expect(page.locator('.plan_term .code')).to_have_text(['CI-0110', 'MA-0291', 'CI-0112',
        'CI-0140'])

def test_public_tabs(page: Page, unit_id):
    """ A visitor folds the degrees, and searches the professors by what the page tells of them """
    page.goto(f'/unit/{unit_id}')
    expect(page.locator('.academic_unit [role="tab"]')).to_have_text(['Degrees', 'Course offer',
        'Professors'])
    plan = page.locator('#plan_1')
    page.locator('.degrees tbody th button').click()
    expect(plan).to_be_hidden()
    page.click('#professors_tab')
    assert page.url.endswith('#professors')
    names = page.locator('.professor .name:visible')
    expect(names).to_have_text(['Ann Mora', 'Prof'])
    search = page.locator('.professor_list input[type="search"]')
    for text, expected in (('interim', ['Ann Mora']), ('ecci', ['Ann Mora', 'Prof']),
            ('sabbatical', []), ('40', [])):
        search.fill(text)
        expect(names).to_have_text(expected)

def test_narrow_public_page(page: Page, unit_id):
    """ The page fits in a phone, whose curriculum is a list """
    page.set_viewport_size({ 'width': 360, 'height': 740 })
    page.goto(f'/unit/{unit_id}?plan=1#curriculum')
    expect(page.locator('.plan_term .box').first).to_be_visible()
    for tab in ('degrees', 'professors'):
        page.click(f'#{tab}_tab')
        expect(page.locator(f'#{tab}')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth') <= 360
    expect(page.locator('.academic_unit h2 .website')).to_have_attribute('href',
        re.compile('ecci'))

def test_units_in_the_header(page: Page, professor, unit_id):
    """ The units of a professor are at the right of the breadcrumbs, below the user, and a long
    name is cut. In a phone they go to a line of their own, without widening the page """
    name = 'Centro de Investigaciones en Tecnologías de la Información y Comunicación'
    support.add_professor(app, support.add_unit(app, name, unit_id), professor)
    log_in(page, professor)
    links = page.locator('.user_units a')
    expect(links).to_have_text(['ECCI', name])
    crumbs, band = page.locator('.breadcrumbs'), page.locator('.navigation_bar')
    for width in (1280, 360):
        page.set_viewport_size({ 'width': width, 'height': 740 })
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        first, last, home, box = (item.bounding_box() for item in (links.first, links.last,
            crumbs, band))
        assert last['width'] < 200 and first['x'] < last['x']
        assert abs(last['x'] + last['width'] - (box['x'] + box['width'] - 16)) < 2
        # On the line of the breadcrumbs, or below them if both do not fit
        assert (first['y'] < home['y'] + home['height']) == (width == 1280 or home['x']
            + home['width'] < first['x'])
    links.first.click()
    expect(page.locator('.academic_unit h2')).to_contain_text('Escuela de Computación')
