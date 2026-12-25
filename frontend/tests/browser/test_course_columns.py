""" The columns of the contents of a course in a browser (static/js/course/contents-table.js and
static/js/table-columns.js, #207): the search by the concepts that the problems and pages cite, from
the field, the links of the Concepts column, and the ones of the information of a problem, kept in
the URL, and the columns that the user hides with their menu and resizes with their separators, kept
in localStorage """
import json
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for

app = conftest.app

# Concepts of the problems of the sample course: the map has addition, output, and cursor
CONCEPTS = { 'sum': ['addition', 'whole numbers'], 'echo': ['output', 'addition_table'],
    'picture': ['output'] }

@pytest.fixture(name='course_page')
def fixture_course_page(page: Page, professor, course_repo) -> Page:
    """ The page of the sample course, whose problems cite concepts and close in the week 4 of its
    plan, opened by its professor """
    configs = { name: { 'concepts': codes } for name, codes in CONCEPTS.items() }
    configs['sum']['tests'] = { '002': { 'hidden': True, 'points': 2 } }
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['finish'] = 4
    course_repo.commit({ 'vygoj.json': json.dumps(catalog),
        **{ f'intro/{name}/vygoj.json': json.dumps(config) for name, config in configs.items() } })
    log_in(page, professor)
    page.goto('/course/CI0112')
    expect(page.locator('#contents_search')).to_be_visible()
    return page

def shown_materials(page: Page) -> list:
    """ Return the names of the problems and pages that the contents show """
    return page.locator('.contents .progress[data-material]:visible').evaluate_all(
        'cells => cells.map((cell) => cell.dataset.material)')

def search(page: Page, text: str) -> list:
    """ Type the text in the search of the contents, and return the materials that they show """
    page.fill('#contents_search input[type="search"]', text)
    return shown_materials(page)

def test_search_by_concept(course_page: Page):
    """ The words of the search look in the concepts too, by their code, name, and synonyms, and
    the ones of the field concept only in them: a whole concept is not the others that contain it,
    and quotes keep its spaces. The titles of the sections narrow the search of their contents """
    page = course_page
    assert search(page, 'OUTPUT') == ['echo', 'picture']
    assert search(page, 'picture') == ['picture']
    assert search(page, 'concept:picture') == []
    expect(page.locator('#contents_empty')).to_be_visible()
    assert search(page, 'concept:addi') == ['sum', 'echo']
    assert search(page, 'concept:addition') == ['sum']
    assert search(page, 'concept:"whole numbers"') == ['sum']
    assert search(page, 'concept:"whole nu') == ['sum']
    assert search(page, 'concept:output echo') == ['echo']
    assert search(page, 'introduction concept:output') == ['echo', 'picture']
    # A field without its text yet, and other words with a colon
    assert search(page, 'concept:') == ['sum', 'echo', 'picture', 'cursors']
    assert search(page, 'other:output') == []
    assert search(page, '') == ['sum', 'echo', 'picture', 'cursors']

def test_links_of_the_concepts(course_page: Page):
    """ A click on a concept filters the contents by it without loading the page again, the URL
    keeps the search, also after a reload, and the X clears both """
    page = course_page
    field = page.locator('#contents_search input[type="search"]')
    page.evaluate('window.sameDocument = true')
    page.locator('.contents .concept[data-concept="output"]').first.click()
    expect(field).to_have_value('concept:output')
    assert shown_materials(page) == ['echo', 'picture']
    expect(page).to_have_url(re.compile(r'/course/CI0112\?q=concept%3Aoutput$'))
    assert page.evaluate('window.sameDocument')
    page.reload()
    expect(field).to_have_value('concept:output')
    wait_for(page, '!document.querySelector("#contents_search").hidden')
    expect(page.locator('#contents_search .clear')).to_be_visible()
    assert shown_materials(page) == ['echo', 'picture']
    page.click('#contents_search .clear')
    assert len(shown_materials(page)) == 4
    expect(page).to_have_url(re.compile(r'/course/CI0112$'))

def test_a_search_opens_the_collapsed_sections(course_page: Page):
    """ The page of a search shows its materials also in the sections that the user collapsed """
    page = course_page
    page.click('.contents tr[data-type="section"] button')
    assert not shown_materials(page)
    page.goto('/course/CI0112?q=concept:addition')
    expect(page.locator('.contents [data-material="sum"]')).to_be_visible()
    assert shown_materials(page) == ['sum']

def test_concepts_of_the_information_of_a_problem(course_page: Page):
    """ The concepts of the side panel open the course filtered by them from the page of the
    problem, and filter the contents in the page of the course """
    page = course_page
    page.locator('.contents .material_info').first.click()
    page.click('#side_panel .concept[data-concept="whole numbers"]')
    assert shown_materials(page) == ['sum']
    page.goto('/problem/CI0112/picture')
    page.click('.problem > .material_info')
    page.click('#side_panel .concept[data-concept="output"]')
    page.wait_for_url('**/course/CI0112?q=concept:output')
    expect(page.locator('.contents [data-material="sum"]')).to_be_hidden()
    assert shown_materials(page) == ['echo', 'picture']

def test_marks_of_the_concepts_out_of_the_map(course_page: Page):
    """ The professor sees the concepts that the map lacks in another color, after an icon of the
    same one, in the contents of the course, and in the information of the problem there and in the
    page of the problem """
    page = course_page
    def check_marks(place):
        """ Check the color and the warning of the concepts of the problem sum in the place """
        warning = place.locator('.concept_warning')
        expect(warning).to_have_attribute('title',
            re.compile('The concept whole numbers is not in the concept map'))
        right, lacking, icon = [element.evaluate('element => getComputedStyle(element).color')
            for element in (*[place.locator(f'.concept[data-concept="{code}"]')
                for code in CONCEPTS['sum']], warning)]
        assert right != lacking == icon
    check_marks(page.locator('.contents tr', has=page.locator('[data-material="sum"]')))
    page.locator('.contents .material_info').first.click()
    check_marks(page.locator('#side_panel'))
    page.goto('/problem/CI0112/sum')
    page.click('.problem > .material_info')
    check_marks(page.locator('#side_panel'))

def test_hide_the_columns(course_page: Page):
    """ The menu of the columns hides and shows them, and the browser remembers it. Escape and a
    press out of the menu close it """
    page = course_page
    button = page.locator('.column_menu button')
    menu = page.locator('.column_menu .columns')
    expect(menu).to_be_hidden()
    button.click()
    expect(menu.locator('label')).to_have_text(['Concepts', 'Deadline', 'Points', 'Progress'])
    menu.get_by_label('Concepts').uncheck()
    menu.get_by_label('Points').uncheck()
    expect(page.locator('.contents th.concepts')).to_be_hidden()
    expect(page.locator('#course_points')).to_be_hidden()
    expect(page.locator('.contents th.progress')).to_be_visible()
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(button).to_be_focused()
    page.reload()
    expect(page.locator('.contents th.points')).to_be_hidden()
    button.click()
    expect(menu.get_by_label('Concepts')).not_to_be_checked()
    menu.get_by_label('Concepts').check()
    expect(page.locator('.contents th.concepts')).to_be_visible()
    page.locator('.course .summary h2').click()
    expect(menu).to_be_hidden()

def test_resize_the_columns(course_page: Page):
    """ The separators at the start of the concepts and of the progress set their widths, dragged
    or with the arrow keys, within their bounds, and the browser remembers them """
    page = course_page
    header = page.locator('.contents th.concepts')
    resizer = header.locator('.resizer')
    def width() -> float:
        """ Return the width of the column of the concepts """
        return header.bounding_box()['width']
    start = width()
    box = resizer.bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 60, y, steps=4)
    page.mouse.up()
    assert width() == pytest.approx(start + 60, abs=2)
    page.reload()
    expect(resizer).to_be_visible()
    wait_for(page, '!document.querySelector("#contents_search").hidden')
    assert width() == pytest.approx(start + 60, abs=2)
    resizer.focus()
    page.keyboard.press('ArrowRight')
    assert width() < start + 60
    page.keyboard.press('End')
    assert width() == pytest.approx(
        page.locator('.contents').bounding_box()['width'] * 0.45, abs=20)
    bar_width = """() => parseFloat(getComputedStyle(
        document.querySelector('td.progress[data-graded="true"]'), '::before').width)"""
    before = page.evaluate(bar_width)
    page.locator('.contents th.progress .resizer').focus()
    page.keyboard.press('ArrowLeft')
    assert page.evaluate(bar_width) > before
    page.keyboard.press('Home')
    assert page.evaluate(bar_width) == 0

def test_columns_of_a_narrow_page(course_page: Page):
    """ A narrow page hides the widest columns, and the points to leave their room to the deadlines,
    until the user shows them, and it never scrolls sideways """
    page = course_page
    page.set_viewport_size({ 'width': 400, 'height': 800 })
    concepts = page.locator('.contents th.concepts')
    expect(concepts).to_be_hidden()
    expect(page.locator('.contents th.points')).to_be_hidden()
    expect(page.locator('.contents th.deadline')).to_be_visible()
    page.click('.column_menu button')
    box = page.locator('.column_menu').get_by_label('Concepts')
    expect(box).not_to_be_checked()
    box.check()
    expect(concepts).to_be_visible()
    page.set_viewport_size({ 'width': 1280, 'height': 800 })
    expect(page.locator('.column_menu').get_by_label('Points')).to_be_checked()
    page.set_viewport_size({ 'width': 400, 'height': 800 })
    expect(page.locator('.column_menu').get_by_label('Points')).not_to_be_checked()
    expect(page.locator('.column_menu').get_by_label('Deadline')).to_be_checked()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

def widths(page: Page) -> dict:
    """ Return the widths of the columns of the contents, 0 the hidden ones """
    return { name: page.locator(f'.contents thead .{name}').evaluate(
        '(header) => header.getBoundingClientRect().width')
        for name in ('name', 'concepts', 'deadline', 'points', 'progress') }

def test_contents_and_concepts_share_the_room(course_page: Page, course_repo):
    """ The contents take three quarters of the room that the other columns leave, and the concepts
    the other one, whatever their texts, also when another column hides. Once the user resizes the
    concepts, they keep that width, and the contents take all the rest """
    page = course_page
    course_repo.commit({ 'intro/echo/vygoj.json': json.dumps(
        { 'concepts': [f'long concept {number}' for number in range(12)] }) })
    page.reload()
    expect(page.locator('.contents .concept[data-concept="long concept 11"]')).to_be_visible()
    def share() -> float:
        """ Return the part of the room of both columns that the concepts take """
        shown = widths(page)
        return shown['concepts'] / (shown['name'] + shown['concepts'])
    for width in (1600, 1280, 1000):
        page.set_viewport_size({ 'width': width, 'height': 800 })
        assert share() == pytest.approx(0.25, abs=0.03)
    page.set_viewport_size({ 'width': 1280, 'height': 800 })
    before = widths(page)
    page.click('.column_menu button')
    page.locator('.column_menu').get_by_label('Deadline').uncheck()
    after = widths(page)
    assert after['name'] > before['name'] and after['concepts'] > before['concepts']
    assert share() == pytest.approx(0.25, abs=0.03)
    page.locator('.contents th.concepts .resizer').focus()
    page.keyboard.press('ArrowLeft')
    resized = widths(page)['concepts']
    assert after['concepts'] < resized < after['concepts'] + 50
    # The menu closed when the focus left it
    page.click('.column_menu button')
    page.locator('.column_menu').get_by_label('Deadline').check()
    shown = widths(page)
    assert shown['concepts'] == pytest.approx(resized, abs=1)
    assert shown['name'] < after['name']

def test_concepts_leave_their_room_first(course_page: Page):
    """ The column of the concepts gets narrower with the page, and it is the first one that hides,
    before the deadlines lose a part, so the contents are always the widest column """
    page = course_page
    concepts = []
    for width in (1400, 1100, 960):
        page.set_viewport_size({ 'width': width, 'height': 800 })
        shown = widths(page)
        assert max(shown, key=shown.get) == 'name'
        concepts.append(shown['concepts'])
    assert concepts[0] > concepts[1] > concepts[2] > 0
    page.set_viewport_size({ 'width': 900, 'height': 800 })
    shown = widths(page)
    assert [name for name, width in shown.items() if not width] == ['concepts']
    assert max(shown, key=shown.get) == 'name'
    expect(page.locator('.contents')).to_have_attribute('data-date-size', 'long')

def test_columns_of_a_student(page: Page, student, professor, course_repo):
    """ A student gets the menu without the concepts in a course that cites none, and without the
    deadlines in a course without dates, whose points a narrow page shows """
    assert professor and course_repo
    support.enroll(app, student, support.add_section(app))
    log_in(page, student)
    page.goto('/course/CI0112')
    page.click('.column_menu button')
    expect(page.locator('.column_menu label')).to_have_text(['Points', 'Progress'])
    expect(page.locator('.contents .concepts')).to_have_count(0)
    expect(page.locator('.contents .deadline')).to_have_count(0)
    page.set_viewport_size({ 'width': 400, 'height': 800 })
    expect(page.locator('.contents th.points')).to_be_visible()
