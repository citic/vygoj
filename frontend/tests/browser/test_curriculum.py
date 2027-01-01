""" The curriculum of a study plan in a browser (#246): the boxes of the courses, as wide as their
credits, the form that floats over them, with the courses found while the user writes, the moves
with the mouse and the keyboard, the arrows of the requisites, the emphases, the electives, the
list of the narrow pages, the copy of a plan, and the import of its courses """
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in
from db import db
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan

app = conftest.app

# The courses of the plan of the school, whose id is 2. The ones of the units 3 and 4 are of others
COURSES = [('EG-I', 'Humanidades I', 6, 1, 3), ('EF-', 'Actividad deportiva', 0, 1),
    ('MA-0291', 'Matemática para computación', 4, 1, 4), ('CI-0112', 'Programación I', 4, 2),
    ('SR-I', 'Seminario de Realidad Nacional I', 2, 2, 3)]

@pytest.fixture(name='rows')
def fixture_rows(page: Page, admin) -> Locator:
    """ The terms of a study plan with courses, open by the administrator from the link of the plan
    in the degrees of its unit. The plan is in a school, whose id is 2 """
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    unit_id = support.add_unit(app, 'Escuela de Computación', institution_id, acronym='ECCI')
    support.add_unit(app, 'Escuela de Estudios Generales', institution_id,
        course_prefixes=['EG', 'SR'])
    support.add_unit(app, 'Escuela de Matemática', institution_id, course_prefixes=['MA'])
    support.add_degree(app, unit_id, plans=[{ 'code': '420705', 'title': 'Varios énfasis',
        'start_year': 2017 }, { 'code': '420706' }])
    support.add_plan_courses(app, 1, COURSES)
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}#degrees')
    page.click('#plan_1 .name a')
    # The script of the page takes the attribute away once it answers the keys and the mouse
    expect(page.locator('.plan_term .add button').first).not_to_have_attribute('hidden', '')
    return page.locator('.plan_term:not(.electives)')

def box(page: Page, code: str) -> Locator:
    """ Return the button of the box of the course """
    return page.locator('.course .box', has=page.get_by_text(code, exact=True))

def shown(page: Page) -> list:
    """ Return the codes of the courses of each term that the page shows """
    return page.locator('.plan_term:not(.electives)').evaluate_all('''(terms) => terms.map((term) =>
        [...term.querySelectorAll('.course .code')].map((code) => code.textContent))''')

def stored() -> list:
    """ Return the codes of the courses of each term of the plan in the database """
    with app.app_context():
        return [[item.code for item in term.courses]
            for term in Curriculum(db.session.get(StudyPlan, 1)).terms]

def expect_terms(page: Page, expected: list):
    """ Wait until the page shows the courses of the terms, without the empty one at the end, and
    check that they are the ones of the database """
    for index, codes in enumerate(expected):
        expect(page.locator('.plan_term').nth(index).locator('.course .code')).to_have_text(codes)
    assert shown(page) == [*expected, []] and stored() == expected

def drag(page: Page, source: Locator, target: Locator, side: float):
    """ Drag the box to a side of the target, a fraction of its width """
    source.scroll_into_view_if_needed()
    start, end = source.bounding_box(), target.bounding_box()
    page.mouse.move(start['x'] + start['width'] / 2, start['y'] + start['height'] / 2)
    page.mouse.down()
    page.mouse.move(end['x'] + end['width'] * side, end['y'] + end['height'] / 2, steps=8)

# Boxes --------------------------------------------------------------------------------------------

def test_boxes(page: Page, rows):
    """ The boxes are as wide as their credits, in the scale of the widest term, and the ones
    without credits have a width too """
    expect(page.locator('#curriculum_title')).to_have_text('Plan 420705 Varios énfasis')
    expect(page.locator('#plan_1 .name a')).to_have_attribute('aria-current', 'true')
    expect(rows).to_have_count(3)
    page.wait_for_load_state()
    def width(code: str) -> float:
        """ Return the width of a box, with the gap beside it """
        return box(page, code).bounding_box()['width'] + 8
    unit = width('MA-0291') / 4
    assert width('EG-I') == pytest.approx(6 * unit, abs=1)
    assert width('CI-0112') == pytest.approx(4 * unit, abs=1)
    assert width('SR-I') == pytest.approx(2 * unit, abs=1)
    assert width('EF-') == pytest.approx(1.5 * unit, abs=1)
    # No box covers another one
    for index in range(2):
        boxes = [item.bounding_box() for item in rows.nth(index).locator('.box').all()]
        for left, right in zip(boxes, boxes[1:]):
            assert left['x'] + left['width'] < right['x']
    # Each unit has its color, also in the legend
    colors = [box(page, code).evaluate('(box) => getComputedStyle(box).backgroundColor')
        for code in ('CI-0112', 'EG-I', 'MA-0291', 'EF-', 'SR-I')]
    assert len(set(colors)) == 3 and colors[3:] == colors[:2]
    legend = page.locator('.unit_credits [data-unit]')
    expect(legend).to_have_text(['Escuela de Computación: 4', 'Escuela de Estudios Generales: 8',
        'Escuela de Matemática: 4'])
    assert legend.evaluate_all('(units) => units.map((unit) => unit.dataset.color)') == ['0', '1',
        '2']
    page.click('#plan_2 .name a')
    expect(page.locator('.curriculum .empty')).to_be_visible()
    expect(page.locator('#plan_2 .name a')).to_have_attribute('aria-current', 'true')

def test_rename_the_plan(page: Page, rows):
    """ The curriculum takes the new name of its plan, which stays marked in the table """
    page.locator('#plan_1 [title="Edit"]').click()
    page.fill('.floating_form [name="title"]', 'Tres énfasis')
    page.click('.floating_form [type="submit"]')
    expect(page.locator('#curriculum_title')).to_have_text('Plan 420705 Tres énfasis')
    expect(page.locator('#plan_1 .name a')).to_have_attribute('aria-current', 'true')
    expect(rows).to_have_count(3)

# Form ---------------------------------------------------------------------------------------------

def test_add_courses(page: Page, rows):
    """ The button of a term adds a course to it, the first one of an empty term adds another empty
    one, and a course that another plan has, or a service one of another unit, fills the form """
    support.add_plan_courses(app, 2, [('CI-0113', 'Programación II', 4, 1)])
    support.add_service_courses(app, 4, [('MA-0293', 'Cálculo I', 3, 1)])
    rows.nth(2).locator('.add button').click()
    form = page.locator('.curriculum .floating_form')
    expect(form.locator('[name="term"]')).to_have_value('3')
    expect(form.locator('.delete')).to_have_count(0)
    # The list of the courses found, chosen with the keyboard. Its Escape does not close the form
    code = form.locator('[name="code"]')
    code.press_sequentially('calculo')
    option = page.locator('.curriculum [role="option"]')
    expect(option).to_have_text('MA-0293 Cálculo I')
    code.press('Escape')
    expect(option).to_be_hidden()
    expect(form).to_be_visible()
    code.press_sequentially(' i')
    expect(option).to_be_visible()
    code.press('ArrowDown')
    code.press('Enter')
    expect(code).to_have_value('MA-0293')
    expect(form.locator('[name="name"]')).to_have_value('Cálculo I')
    expect(form.locator('[name="credits"]')).to_have_value('3')
    expect(form.locator('[name="unit"]')).to_have_value('Escuela de Matemática')
    code.press('Enter')
    expect(rows).to_have_count(4)
    expect(box(page, 'MA-0293')).to_be_focused()
    # A whole code fills the form without the list, and a new course is written by hand
    rows.nth(2).locator('.add button').click()
    code.fill('ci-0113')
    expect(form.locator('[name="name"]')).to_have_value('Programación II')
    form.locator('[type="submit"]').click()
    expect(rows.nth(2).locator('.box')).to_have_count(2)
    rows.nth(2).locator('.add button').click()
    code.fill('CI-0114')
    form.locator('[name="name"]').fill('Fundamentos <b>de</b> arquitectura')
    form.locator('[name="credits"]').fill('4')
    form.locator('[type="submit"]').click()
    expect(box(page, 'CI-0114')).to_contain_text('<b>de</b>')
    expect(rows.nth(2).locator('.term_credits')).to_have_text('11 credits')
    expect_terms(page, [['EG-I', 'EF-', 'MA-0291'], ['CI-0112', 'SR-I'], ['MA-0293', 'CI-0113',
        'CI-0114']])

def test_unit_of_a_course(page: Page, rows):
    """ The letters of the code choose the unit that teaches a new course, until the user chooses
    another one, which the field finds while they write """
    rows.nth(2).locator('.add button').click()
    form = page.locator('.curriculum .floating_form')
    code, unit = form.locator('[name="code"]'), form.locator('[name="unit"]')
    expect(unit).to_have_value('Escuela de Computación (ECCI)')
    for text, name in (('ma-02', 'Escuela de Matemática'), ('SR-II',
            'Escuela de Estudios Generales'), ('MAT-1', 'Escuela de Computación (ECCI)'),
            ('OPT-', 'Escuela de Computación (ECCI)')):
        code.fill(text)
        expect(unit).to_have_value(name)
    form.locator('[name="name"]').fill('Optativo')
    form.locator('[name="credits"]').fill('3')
    # The first letter takes the place of the whole name. A text is not a unit until it is chosen
    unit.focus()
    page.keyboard.type('mat')
    option = page.locator('.curriculum [role="option"]:visible')
    expect(option).to_have_text('Escuela de Matemática')
    expect(form.locator('[name="unit_id"]')).to_have_value('')
    page.keyboard.press('Enter')
    expect(unit).to_have_value('Escuela de Matemática')
    expect(option).to_have_count(0)
    # The code does not change the unit that the user chose
    code.fill('OP-')
    expect(unit).to_have_value('Escuela de Matemática')
    page.keyboard.press('Enter')
    expect(box(page, 'OP-')).to_be_focused()
    assert box(page, 'OP-').locator('..').get_attribute('data-unit') == '4'

@pytest.mark.browser_errors
def test_text_that_is_not_a_unit(page: Page, rows):
    """ The server refuses a unit that is not chosen in the list, which stays as it was """
    box(page, 'CI-0112').click()
    unit = page.locator('.curriculum .floating_form [name="unit"]')
    unit.fill('nothing')
    page.click('.curriculum .floating_form [type="submit"]')
    expect(page.locator('.curriculum .floating_form')).to_have_attribute('aria-busy', 'false')
    message = unit.evaluate('(field) => field.validationMessage')
    assert message == 'Choose an academic unit in the list.'
    page.keyboard.press('Escape')
    expect(rows.nth(1).locator('.course').first).to_have_attribute('data-unit', '2')

def test_edit_and_delete(page: Page, rows):
    """ A box opens the form of its course, which changes it, or deletes it after asking """
    questions = answer_confirmations(page)
    form = page.locator('.curriculum .floating_form')
    box(page, 'SR-I').click()
    form.locator('[name="credits"]').fill('3')
    form.locator('[name="term"]').select_option('1')
    form.locator('[type="submit"]').click()
    expect(rows.first.locator('.term_credits')).to_have_text('13 credits')
    expect(box(page, 'SR-I')).to_be_focused()
    page.keyboard.press('Enter')
    form.locator('.delete').click()
    expect(form).to_be_visible()
    form.locator('.delete').click()
    expect(form).to_have_count(0)
    expect_terms(page, [['EG-I', 'EF-', 'MA-0291'], ['CI-0112']])
    assert questions == ['Delete SR-I Seminario de Realidad Nacional I from the plan?'] * 2
    # The keyboard goes on in the term
    expect(rows.first.locator('.add button')).to_be_focused()

@pytest.mark.browser_errors
@pytest.mark.usefixtures('rows')
def test_errors_of_the_form(page: Page):
    """ The errors of the server show in their fields """
    box(page, 'CI-0112').click()
    code = page.locator('.curriculum .floating_form [name="code"]')
    code.fill('EG-I')
    page.click('.curriculum .floating_form [type="submit"]')
    expect(page.locator('.curriculum .floating_form')).to_have_attribute('aria-busy', 'false')
    message = code.evaluate('(field) => field.validationMessage')
    assert message == 'The plan already has this course.'

# Requisites ---------------------------------------------------------------------------------------

def drawn(page: Page) -> list:
    """ Return the arrows of the page, as (from, to, kind, number of heads), in order """
    return sorted(map(tuple, page.locator('.arrows > g').evaluate_all("""(arrows) => {
        const codeOf = (id) => document.querySelector(`#${id} .code`).textContent;
        return arrows.map(({ dataset, children }) => [codeOf(dataset.from), codeOf(dataset.to),
            dataset.kind, children.length - 1]);
    }""")))

def linked(page: Page) -> set:
    """ Return the codes of the courses that the page marks beside the one of the pointer or the
    focus """
    return set(page.locator('.course[data-linked] .code').all_text_contents())

def test_arrows(page: Page, rows):
    """ The requisites that the form takes are arrows between the boxes, which go around the ones of
    the terms between them, and stand out with the pointer or the focus """
    support.set_requisites(app, 1, { 'SR-I': ('EG-I', 'CI-0112'), 'CI-0112': ('', 'SR-I') })
    page.reload()
    expect(page.locator('.arrows > g')).to_have_count(2)
    rows.nth(2).locator('.add button').click()
    form = page.locator('.curriculum .floating_form')
    for name, value in (('code', 'CI-0113'), ('name', 'Programación II'), ('credits', '4'),
            ('requisites', 'ci-0112, EG-I or X-1')):
        form.locator(f'[name="{name}"]').fill(value)
    form.locator('[type="submit"]').click()
    expect(page.locator('.arrows > g')).to_have_count(4)
    assert drawn(page) == [('CI-0112', 'CI-0113', 'requisites', 1),
        ('EG-I', 'CI-0113', 'requisites', 1), ('EG-I', 'SR-I', 'requisites', 1),
        ('SR-I', 'CI-0112', 'corequisites', 2)]
    # The new box has the focus
    page.mouse.move(0, 0)
    expect(box(page, 'CI-0113')).to_be_focused()
    assert linked(page) == {'CI-0112', 'EG-I'}
    box(page, 'SR-I').hover()
    assert linked(page) == {'CI-0112', 'EG-I'}
    box(page, 'EG-I').hover()
    assert linked(page) == {'CI-0113', 'SR-I'}
    expect(page.locator('.arrows > g[data-linked]')).to_have_count(2)
    box(page, 'MA-0291').hover()
    assert not linked(page)
    # No line is over a box, but at its ends
    page.set_viewport_size({ 'width': 1000, 'height': 800 })
    page.wait_for_function("""() => {
        const boxes = [...document.querySelectorAll('.course .box')]
            .map((box) => box.getBoundingClientRect());
        const lines = [...document.querySelectorAll('.arrows .line')];
        return lines.length === 4 && lines.every((line) => {
            const { x, y } = line.ownerSVGElement.getBoundingClientRect();
            const length = line.getTotalLength();
            return Array.from({ length: 200 }, (_, step) => line.getPointAtLength(length * step / 199))
                .every((point) => !boxes.some(({ left, right, top, bottom }) => x + point.x > left + 1
                    && x + point.x < right - 1 && y + point.y > top + 1 && y + point.y < bottom - 1));
        });
    }""", timeout=5000)
    box(page, 'CI-0113').click()
    expect(form.locator('[name="requisites"]')).to_have_value('CI-0112, EG-I or X-1')

def test_requisites_to_review(page: Page, rows):
    """ A requisite that is too late has a mark in its course until a move solves it. The narrow
    pages show the requisites as text, without arrows """
    support.set_requisites(app, 1, { 'SR-I': ('CI-0112', '') })
    page.reload()
    expect(page.locator('.arrows > g[data-late]')).to_have_count(1)
    expect(box(page, 'SR-I').locator('.review')).to_have_attribute('title',
        'CI-0112 is not in an earlier term')
    expect(page.locator('.requisite_warnings li')).to_have_text(
        'SR-I: CI-0112 is not in an earlier term')
    expect(box(page, 'SR-I').locator('.needs')).to_be_hidden()
    box(page, 'SR-I').focus()
    page.keyboard.press('Shift+ArrowDown')
    expect(rows.nth(2).locator('.code')).to_have_text('SR-I')
    expect(page.locator('.review, .requisite_warnings')).to_have_count(0)
    expect(page.locator('.arrows > g:not([data-late])')).to_have_count(1)
    page.set_viewport_size({ 'width': 360, 'height': 740 })
    expect(page.locator('.arrows')).to_be_hidden()
    expect(page.locator('.arrows_hint')).to_be_hidden()
    expect(box(page, 'SR-I').locator('.needs')).to_have_text('Requisites: CI-\u20600112')
    page.set_viewport_size({ 'width': 1000, 'height': 740 })
    expect(page.locator('.arrows > g')).to_have_count(1)

@pytest.mark.browser_errors
@pytest.mark.usefixtures('rows')
def test_requisites_that_are_not_codes(page: Page):
    """ The errors of the requisites show in their field """
    box(page, 'CI-0112').click()
    field = page.locator('.curriculum .floating_form [name="requisites"]')
    field.fill('EG-I or')
    field.press('Enter')
    expect(page.locator('.curriculum .floating_form')).to_have_attribute('aria-busy', 'false')
    assert field.evaluate('(field) => field.validationMessage').startswith('Write the codes')

# Emphases and electives ---------------------------------------------------------------------------

def test_coordinator_of_an_emphasis(page: Page, rows, make_user):
    """ The name of who coordinates an emphasis opens the form that finds another one, whose change
    shows in the emphasis that the page has, with the focus in the same place """
    make_user('eve', fullname='Eve Mora', roles=('professor',))
    support.add_emphasis(app, 1, 'Ciencias')
    page.reload()
    expect(rows.first).to_be_visible()
    coordinator = page.locator('#emphasis_coordinator_1 .open_form')
    expect(coordinator).to_have_text('not assigned')
    coordinator.click()
    form = page.locator('.coordinator_form')
    # Nobody to remove yet
    expect(form.locator('.remove')).to_have_count(0)
    form.locator('[name="coordinator"]').press_sequentially('eve')
    page.get_by_role('option', name='Eve Mora').click()
    form.get_by_role('button', name='Save').click()
    expect(coordinator).to_have_text('Eve Mora')
    expect(coordinator).to_be_focused()
    expect(page.locator('.emphasis_choice a[aria-current]')).to_have_text('Common courses')
    coordinator.click()
    form.locator('[name="remove_coordinator"]').check()
    form.get_by_role('button', name='Save').click()
    expect(coordinator).to_have_text('not assigned')

def test_emphases(page: Page, rows):
    """ The emphases are links above the terms, which show their courses with the common ones. The
    changes keep the emphasis that the page shows, also in its address """
    questions = answer_confirmations(page)
    choice, form = page.locator('.emphasis_choice'), page.locator('.curriculum .floating_form')
    def add_emphasis(name: str):
        """ Add an emphasis to the plan, which the page shows then """
        choice.locator('.add_emphasis button').click()
        form.locator('[name="name"]').fill(name)
        form.locator('[type="submit"]').click()
        expect(choice.locator('[aria-current]')).to_have_text(name)
        expect(choice.locator('[aria-current]')).to_be_focused()
    add_emphasis('Ciencias')
    add_emphasis('Software')
    assert page.url.endswith('/unit/2?plan=1&emphasis=2#curriculum')
    expect(choice.locator('a')).to_have_text(['Common courses', 'Ciencias', 'Software'])
    # A new course is of the emphasis of the page
    rows.nth(1).locator('.add button').click()
    boxes = form.locator('[name="emphases"]')
    assert [option.is_checked() for option in boxes.all()] == [False, True]
    for name, value in (('code', 'CI-0135'), ('name', 'Interacción'), ('credits', '4')):
        form.locator(f'[name="{name}"]').fill(value)
    form.locator('[type="submit"]').click()
    expect(box(page, 'CI-0135')).to_be_focused()
    expect(box(page, 'CI-0135').locator('.only_in')).to_have_attribute('title',
        'Only in: Software')
    expect(rows.nth(1).locator('.term_credits')).to_have_text('10 credits')
    # Its box has dots, which tell it from the common ones, with their name in the legend
    backgrounds = [box(page, code).evaluate('(box) => getComputedStyle(box).backgroundImage')
        for code in ('CI-0135', 'CI-0112')]
    assert 'radial-gradient' in backgrounds[0] and backgrounds[1] == 'none'
    expect(page.locator('.unit_credits .of_emphasis')).to_have_text('Only of the emphasis: 4')
    # The colors of the units are the same in every emphasis
    colors = page.locator('.course').evaluate_all('(items) => items.map((i) => i.dataset.color)')
    choice.get_by_text('Ciencias').click()
    page.wait_for_url('**&emphasis=1#curriculum')
    expect(box(page, 'CI-0112')).to_be_visible()
    expect(box(page, 'CI-0135')).to_have_count(0)
    choice.get_by_text('Common courses').click()
    page.wait_for_url('**?plan=1#curriculum')
    expect(page.locator('.unit_credits .of_emphasis')).to_have_count(0)
    expect(rows.nth(1).locator('.term_credits')).to_have_text('6 credits')
    assert page.locator('.course').evaluate_all(
        '(items) => items.map((i) => i.dataset.color)') == colors[:-1]
    # A course leaves the common ones when it gets an emphasis
    box(page, 'SR-I').click()
    boxes.first.check()
    form.locator('[type="submit"]').click()
    expect(box(page, 'SR-I')).to_have_count(0)
    choice.get_by_text('Software').click()
    page.wait_for_url('**&emphasis=2#curriculum')
    choice.locator('[aria-label="Edit the emphasis Software"]').click()
    expect(form.locator('[name="name"]')).to_have_value('Software')
    form.locator('.delete').click()
    expect(form).to_be_visible()
    form.locator('.delete').click()
    expect(choice.locator('a')).to_have_text(['Common courses', 'Ciencias'])
    assert page.url.endswith('/unit/2?plan=1#curriculum')
    assert questions == [
        'Delete the emphasis Software and the course that is only in it?'] * 2

@pytest.mark.usefixtures('rows')
def test_electives(page: Page):
    """ A box dropped in the electives has no term. They are in the order of their codes, below the
    terms, with their requisites as text, and without arrows, though they stand out """
    support.set_requisites(app, 1, { 'MA-0291': ('CI-0112', ''), 'CI-0112': ('EG-I', '') })
    page.reload()
    page.wait_for_load_state()
    electives = page.locator('.electives')
    for code in ('MA-0291', 'EF-'):
        drag(page, box(page, code), electives.locator('.courses'), 0.9)
        expect(page.locator('.electives > .courses[data-drop]')).to_be_visible()
        page.mouse.up()
        expect(electives.locator('.code').first).to_have_text(code)
    expect(electives.locator('.code')).to_have_text(['EF-', 'MA-0291'])
    expect(electives.locator('.needs')).to_have_text('Requisites: CI-\u20600112')
    expect(electives.locator('.needs')).to_be_visible()
    expect(page.locator('.unit_credits .total')).to_have_text('12 credits')
    expect(page.locator('.arrows > g')).to_have_count(1)
    box(page, 'MA-0291').hover()
    assert linked(page) == {'CI-0112'}
    box(page, 'CI-0112').hover()
    assert linked(page) == {'EG-I', 'MA-0291'}
    # The keyboard moves the boxes of the terms. The form takes an elective to one of them
    box(page, 'EF-').focus()
    for key in ('ArrowUp', 'ArrowRight', 'ArrowDown'):
        page.keyboard.press(f'Shift+{key}')
    expect(electives.locator('.code')).to_have_text(['EF-', 'MA-0291'])
    page.keyboard.press('Enter')
    term = page.locator('.curriculum .floating_form [name="term"]')
    expect(term).to_have_value('0')
    term.select_option('2')
    page.click('.curriculum .floating_form [type="submit"]')
    expect(electives.locator('.code')).to_have_text(['MA-0291'])
    drag(page, box(page, 'MA-0291'), box(page, 'EG-I'), 0.2)
    page.mouse.up()
    expect_terms(page, [['MA-0291', 'EG-I'], ['CI-0112', 'SR-I', 'EF-']])

# Height and names ---------------------------------------------------------------------------------

def names_that_overflow(page: Page) -> list:
    """ Return the names of the visible boxes that are taller than their room """
    return page.locator('.box > .course_name:visible').evaluate_all("""(names) => names
        .filter((name) => name.scrollHeight > name.clientHeight + 1)
        .map((name) => name.textContent)""")

def test_height_of_the_boxes(page: Page, rows):
    """ Every box has the same height, also the electives. A name that does not fit loses words of
    its middle, which come back with more room, and its box has the whole one in its title """
    names = ['Seminario de Realidad Nacional de las comunidades rurales y costeras del país '
        f'{number}' for number in ('I', 'II')]
    support.add_plan_courses(app, 1, [('SR-0001', names[0], 2, 1), ('SR-0002', names[1], 2, None),
        ('XX-0001', 'Electroencefalografía', 1, 2), ('XX-0002', 'Redes', 1, None)])
    support.set_requisites(app, 1, { 'SR-0002': ('CI-0112, EG-I, SR-0001, MA-0291', '') })
    page.set_viewport_size({ 'width': 1000, 'height': 800 })
    page.reload()
    for code, name, end in (('SR-0001', names[0], 'I'), ('SR-0002', names[1], 'II')):
        label = box(page, code).locator('.course_name')
        expect(label).to_have_text(re.compile(rf'^Seminario[^…]*…[^…]*\b{end}$'))
        expect(box(page, code)).to_have_attribute('title', re.compile(f'^{name} · '))
    expect(box(page, 'XX-0002').locator('.course_name')).to_have_text('Redes')
    assert not names_that_overflow(page)
    heights = page.locator('.course .box').evaluate_all(
        '(boxes) => boxes.map((box) => box.getBoundingClientRect().height)')
    assert len(heights) == 9 and max(heights) - min(heights) < 1
    # The empty term at the end has the same height
    assert rows.last.locator('.courses').bounding_box()['height'] == pytest.approx(heights[0],
        abs=1)
    label = box(page, 'SR-0001').locator('.course_name')
    short_name = label.text_content()
    page.set_viewport_size({ 'width': 2400, 'height': 800 })
    expect(label).not_to_have_text(short_name)
    assert len(label.text_content()) > len(short_name)
    # The list of a phone has the whole names, and the grid shortens them again
    page.set_viewport_size({ 'width': 360, 'height': 740 })
    expect(label).to_have_text(names[0])
    page.set_viewport_size({ 'width': 1000, 'height': 800 })
    expect(label).to_have_text(short_name)

# Moves --------------------------------------------------------------------------------------------

def test_drag(page: Page, rows):
    """ A box goes before or after another one, to another term, and to the empty one, and a drag
    out of the terms, or dropped with Escape, moves nothing nor opens the form """
    page.wait_for_load_state()
    drag(page, box(page, 'MA-0291'), box(page, 'EG-I'), 0.2)
    expect(page.locator('.course[data-drop="before"] .code')).to_have_text('EG-I')
    page.mouse.up()
    expect_terms(page, [['MA-0291', 'EG-I', 'EF-'], ['CI-0112', 'SR-I']])
    drag(page, box(page, 'EG-I'), box(page, 'SR-I'), 0.9)
    expect(page.locator('.course[data-drop="after"] .code')).to_have_text('SR-I')
    page.mouse.up()
    expect_terms(page, [['MA-0291', 'EF-'], ['CI-0112', 'SR-I', 'EG-I']])
    drag(page, box(page, 'CI-0112'), rows.nth(2).locator('.courses'), 0.5)
    page.mouse.up()
    expected = [['MA-0291', 'EF-'], ['SR-I', 'EG-I'], ['CI-0112']]
    expect_terms(page, expected)
    drag(page, box(page, 'EF-'), page.locator('#curriculum_title'), 0.5)
    page.mouse.up()
    drag(page, box(page, 'EF-'), box(page, 'CI-0112'), 0.5)
    page.keyboard.press('Escape')
    page.mouse.up()
    expect(page.locator('[data-dragged], [data-drop], .floating_form')).to_have_count(0)
    expect_terms(page, expected)

@pytest.mark.usefixtures('rows')
def test_move_with_the_keyboard(page: Page):
    """ Shift and the arrow keys move the box of the focus, which keeps it """
    box(page, 'EF-').focus()
    for key, expected in (
            ('ArrowLeft', [['EF-', 'EG-I', 'MA-0291'], ['CI-0112', 'SR-I']]),
            ('ArrowLeft', [['EF-', 'EG-I', 'MA-0291'], ['CI-0112', 'SR-I']]),
            ('ArrowDown', [['EG-I', 'MA-0291'], ['EF-', 'CI-0112', 'SR-I']]),
            ('ArrowRight', [['EG-I', 'MA-0291'], ['CI-0112', 'EF-', 'SR-I']]),
            ('ArrowDown', [['EG-I', 'MA-0291'], ['CI-0112', 'SR-I'], ['EF-']]),
            ('ArrowUp', [['EG-I', 'MA-0291'], ['EF-', 'CI-0112', 'SR-I']])):
        page.keyboard.press(f'Shift+{key}')
        expect_terms(page, expected)
        expect(box(page, 'EF-')).to_be_focused()

@pytest.mark.browser_errors
@pytest.mark.usefixtures('rows')
def test_move_that_fails(page: Page):
    """ A move that the server does not store leaves the box in its place, and tells it """
    page.route('**/move', lambda route: route.abort())
    box(page, 'EF-').focus()
    page.keyboard.press('Shift+ArrowLeft')
    expect(page.locator('.move_error')).to_contain_text('could not be saved')
    page.unroute('**/move')
    page.keyboard.press('Shift+ArrowLeft')
    expect_terms(page, [['EF-', 'EG-I', 'MA-0291'], ['CI-0112', 'SR-I']])
    expect(page.locator('.move_error')).to_have_text('')

# Narrow pages -------------------------------------------------------------------------------------

def test_narrow_page(page: Page, rows):
    """ A phone lists the courses of each term one below the other, and the forms fit in it """
    page.set_viewport_size({ 'width': 360, 'height': 740 })
    first, second = (rows.first.locator('.box').nth(index).bounding_box() for index in (0, 1))
    assert first['x'] == second['x'] and first['width'] == second['width']
    assert second['y'] >= first['y'] + first['height']
    for button in (box(page, 'EG-I'), rows.first.locator('.add button')):
        button.click()
        form = page.locator('.curriculum .floating_form').bounding_box()
        assert form['x'] >= 0 and form['x'] + form['width'] <= 360
        assert page.evaluate('document.documentElement.scrollWidth') <= 360
        page.keyboard.press('Escape')
    drag(page, box(page, 'MA-0291'), box(page, 'EG-I'), 0.5)
    page.mouse.move(180, box(page, 'EG-I').bounding_box()['y'] + 3)
    page.mouse.up()
    expect_terms(page, [['MA-0291', 'EG-I', 'EF-'], ['CI-0112', 'SR-I']])

def test_duplicate_a_plan(page: Page, rows):
    """ A plan is duplicated with its courses, with another code, and opens from its row """
    expect(rows).to_have_count(3)
    page.click('#plan_1 .open_form[data-url$="/copy"]')
    form = page.locator('.floating_form')
    expect(form.locator('[name="code"]')).to_be_focused()
    expect(form.locator('[name="title"]')).to_have_value('Varios énfasis')
    form.locator('[name="code"]').fill('420707')
    form.locator('[type="submit"]').click()
    expect(page.locator('#plan_3 .open_form').first).to_be_focused()
    expect(page.locator('#plan_3 .state')).to_have_text('In preparation')
    page.click('#plan_3 .name a')
    expect(page.locator('#curriculum_title')).to_contain_text('420707')
    expect(page.locator('.course')).to_have_count(len(COURSES))

def test_import_courses(page: Page, rows):
    """ A plan without courses imports them from a file, after its review, and the form comes back
    when the plan has no courses again """
    support.add_service_courses(app, 4, [('MA-0291', '', 4, 1)])
    page.click('#plan_2 .name a')
    expect(rows).to_have_count(1)
    summary, button = (page.locator(f'.import_courses {name}') for name in ('summary',
        'button[type="submit"]'))
    summary.click()
    expect(button).to_be_disabled()
    file = { 'name': 'plan.csv', 'mimeType': 'text/csv', 'buffer':
        'code,name,credits,term\nMA-0291,,4,1\nCI-0113,Programación II,4,2\n'.encode() }
    page.set_input_files('#courses_file', file)
    button.click()
    page.wait_for_url('**/admin/plans/2/import')
    reviewed = page.locator('#courses tbody tr')
    expect(reviewed.locator('.name')).to_have_text(['Matemática para computación',
        'Programación II'])
    expect(reviewed.locator('.import_state')).to_have_text(['Already exists', 'New'])
    page.click('.plan_import button.confirm')
    page.wait_for_url('**?plan=2#curriculum')
    expect(page.locator('.import_courses')).to_have_count(0)
    assert shown(page) == [['MA-0291'], ['CI-0113'], []]
    page.on('dialog', lambda dialog: dialog.accept())
    for code in ('CI-0113', 'MA-0291'):
        box(page, code).click()
        page.click('.floating_form .delete')
        expect(box(page, code)).to_have_count(0)
    summary.click()
    expect(button).to_be_disabled()
    page.set_input_files('#courses_file', file)
    expect(button).to_be_enabled()

@pytest.mark.parametrize('scheme', ['light', 'dark'])
def test_import_at_phone_width(page: Page, rows, scheme):
    """ The review of a file fits the width of a phone: only its table scrolls sideways """
    page.emulate_media(color_scheme=scheme)
    page.click('#plan_2 .name a')
    expect(rows).to_have_count(1)
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    page.click('.import_courses summary')
    page.wait_for_load_state('networkidle')
    assert page.evaluate('document.documentElement.scrollWidth') <= 375
    page.set_input_files('#courses_file', { 'name': 'plan.csv', 'mimeType': 'text/csv', 'buffer':
        b'code,name,credits,term,emphases\nCI-1,Course,4,1,A long name of an emphasis\n' })
    page.click('.import_courses button[type="submit"]')
    page.wait_for_url('**/admin/plans/2/import')
    page.wait_for_load_state('networkidle')
    assert page.evaluate('document.documentElement.scrollWidth') <= 375

def test_plan_of_the_url(page: Page, rows):
    """ The address of a curriculum opens its tab again, and a deleted plan leaves none """
    assert re.search(r'/unit/2\?plan=1#curriculum$', page.url)
    page.reload()
    expect(rows).to_have_count(3)
    expect(page.locator('#degrees_tab')).to_have_attribute('aria-selected', 'true')
    page.on('dialog', lambda dialog: dialog.accept())
    page.locator('#plan_1 .danger').click()
    expect(page.locator('#plan_1, .curriculum')).to_have_count(0)

def test_outline_of_a_course(page: Page, rows):
    """ The form of a course links its published outline, which a visitor opens from its name """
    expect(rows).not_to_have_count(0)
    outline_id = support.add_outline(app, 'CI-0112', (2020, 'I'))
    page.reload()
    box(page, 'MA-0291').click()
    expect(page.locator('.outline_link')).to_be_hidden()
    page.keyboard.press('Escape')
    box(page, 'CI-0112').click()
    page.locator('.outline_link a').click()
    page.wait_for_url(f'**/outline/{outline_id}?plan=1')
    expect(page.locator('.course_document h2')).to_have_text('Course outline')
    expect(page.locator('#print')).to_be_visible()
    page.context.clear_cookies()
    page.goto('/unit/2?plan=1#curriculum')
    page.get_by_role('link', name='Programación I').click()
    page.wait_for_url(f'**/outline/{outline_id}?plan=1')
