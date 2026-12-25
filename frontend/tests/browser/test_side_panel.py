""" The side panel of every page in a browser (static/js/components/side-panel.js): the
information of a problem that the buttons of the problem page and of the course contents show and
hide (#206), its place beside the page, between the header and the footer of the site, its edges
and size, kept in localStorage, its close button and Escape, and the buttons, hidden without
scripts """
import json

import pytest
from playwright.sync_api import Page, expect

from browser.helpers import editor_code, log_in

# Configuration of the problem sum with its information: its second test case is hidden
INFO = { 'authors': ['Ada Lovelace'], 'concepts': ['sums'], 'creation_date': '2026-12-05',
    'recommended_time': '0h 30m 0s', 'tests': { 'default': { 'difficulty': 'easy' },
    '002': { 'hidden': True, 'points': 4, 'difficulty': 'hard',
        'description': 'Large numbers' } } }

@pytest.fixture(name='problem_page')
def fixture_problem_page(page: Page, professor, course_repo) -> Page:
    """ The page of the problem sum with its information, opened by its professor """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps(INFO) })
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    return page

def width(page: Page, selector: str) -> float:
    """ Return the width in pixels of the first element of the selector """
    return page.locator(selector).first.evaluate('element => element.getBoundingClientRect().width')

def scroll(page: Page, top: float) -> None:
    """ Scroll the page to the given position, and wait for the panel to fit the window in the
    next frame """
    page.evaluate("""top => new Promise((done) => {
        window.scrollTo(0, top);
        requestAnimationFrame(() => requestAnimationFrame(done));
    })""", top)

def edges(page: Page, selector: str) -> tuple[float, float]:
    """ Return the top and bottom of the first element of the selector in the window """
    return tuple(page.locator(selector).first.evaluate(
        'element => [element.getBoundingClientRect().top, element.getBoundingClientRect().bottom]'))

def test_information_of_the_problem_page(problem_page: Page):
    """ The information button at the end of the title of the statement shows the information of
    the problem in the panel on the right, and the page gets narrower; pressing it again hides
    the panel, and the page gets its width back """
    page = problem_page
    button = page.locator('.problem > .material_info')
    panel = page.locator('#side_panel')
    expect(button).to_be_visible()
    expect(panel).to_be_hidden()
    full = width(page, '.problem')
    button.click()
    expect(panel).to_be_visible()
    expect(button).to_have_attribute('aria-expanded', 'true')
    expect(panel.locator('header h2')).to_have_text('Problem information')
    info = panel.locator('.problem_info')
    expect(info.locator('h3')).to_have_text('Sum of two numbers')
    expect(info.locator('.authors')).to_have_text('Ada Lovelace')
    expect(info.locator('.created time')).to_have_text('December 5, 2026')
    rows = info.locator('.tests tbody tr')
    expect(rows).to_have_count(2)
    expect(rows.nth(1).locator('.hidden_mark')).to_have_attribute('aria-label', 'Hidden test case')
    expect(rows.nth(1).locator('.description')).to_have_text('Large numbers')
    # The bars are as long as the share of the most points, in the colors of their difficulties
    bars = info.locator('.bar')
    assert width(page, '.problem_info tr:nth-child(2) .bar') == pytest.approx(
        4 * bars.first.evaluate('bar => bar.getBoundingClientRect().width'), abs=1)
    colors = [bars.nth(index).evaluate('bar => getComputedStyle(bar).backgroundColor')
        for index in range(2)]
    assert colors[0] != colors[1]
    expect(info.locator('.legend li')).to_have_text(['Easy', 'Hard'])
    assert width(page, '.problem') < full - 200
    panel_box = panel.bounding_box()
    viewport = page.viewport_size
    assert panel_box['x'] + panel_box['width'] == pytest.approx(viewport['width'], abs=20)
    button.click()
    expect(panel).to_be_hidden()
    expect(button).to_have_attribute('aria-expanded', 'false')
    assert width(page, '.problem') == pytest.approx(full, abs=1)

def test_information_of_the_course_contents(page: Page, professor, course_repo):
    """ The icon of each problem and page of the course contents, before its link, is the button of
    its information; pressing another one shows its material instead, and the close button hides the
    panel. The search of the contents does not read the icons """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps(INFO) })
    log_in(page, professor)
    page.goto('/course/CI0112')
    buttons = page.locator('.course .contents td.name .material_info')
    expect(buttons).to_have_count(4)
    panel = page.locator('#side_panel')
    sum_button = page.get_by_role('button', name='Information of 1.1 Sum of two numbers')
    sum_button.click()
    expect(panel.locator('.problem_info h3')).to_have_text('Sum of two numbers')
    other = page.get_by_role('button', name='Information of 1.3 Picture')
    other.click()
    expect(panel).to_be_visible()
    expect(sum_button).to_have_attribute('aria-expanded', 'false')
    expect(other).to_have_attribute('aria-expanded', 'true')
    expect(panel.locator('.problem_info h3')).not_to_have_text('Sum of two numbers')
    panel.locator('header .close').click()
    expect(panel).to_be_hidden()
    expect(other).to_have_attribute('aria-expanded', 'false')
    link = page.locator('.contents a', has_text='Sum of two numbers')
    assert sum_button.bounding_box()['x'] < link.bounding_box()['x']
    page_button = page.get_by_role('button', name='Information of 1.4 cursors')
    page_button.click()
    expect(panel.locator('header')).to_contain_text('Video information')
    expect(panel.locator('.page_info h3')).to_have_text('Files and cursors')
    expect(panel.locator('.page_info .empty')).to_be_visible()
    page_button.click()
    expect(panel).to_be_hidden()
    # The search does not find the materials by the names of their icons
    page.fill('.course .list_search input[type="search"]', 'videocam')
    expect(page.locator('#contents_empty')).to_be_visible()

def test_place_and_size_of_the_panel(problem_page: Page):
    """ The panel goes to the edge chosen in its header, where the page leaves room for it; its
    separator changes its size with the keyboard; a new page starts with the panel hidden, and
    keeps its edge and size """
    page = problem_page
    page.locator('.problem > .material_info').click()
    panel = page.locator('#side_panel')
    panel.get_by_label('On the bottom').check(force=True)
    expect(panel).to_have_attribute('data-position', 'bottom')
    height = panel.bounding_box()['height']
    # At the end of the page, the panel is below the page and above the footer
    scroll(page, 100000)
    assert edges(page, '.page_content')[1] <= edges(page, '#side_panel')[0]
    assert edges(page, '#side_panel')[1] == pytest.approx(edges(page, '.site_footer')[0], abs=1)
    splitter = panel.locator('.splitter')
    expect(splitter).to_have_attribute('aria-orientation', 'horizontal')
    splitter.focus()
    page.keyboard.press('ArrowUp')
    page.keyboard.press('Shift+ArrowUp')
    assert panel.bounding_box()['height'] == pytest.approx(height + 16 + 64, abs=1)
    page.reload()
    editor_code(page)
    expect(panel).to_be_hidden()
    page.locator('.problem > .material_info').click()
    expect(panel).to_have_attribute('data-position', 'bottom')
    expect(panel.get_by_label('On the bottom')).to_be_checked()
    assert panel.bounding_box()['height'] == pytest.approx(height + 80, abs=1)
    panel.get_by_label('On the left').check(force=True)
    expect(splitter).to_have_attribute('aria-orientation', 'vertical')
    assert panel.bounding_box()['x'] == 0
    assert page.locator('.problem').bounding_box()['x'] > panel.bounding_box()['width']

def test_drag_the_separator(problem_page: Page):
    """ Dragging the separator of the panel on the top, below the header of the site, toward the
    page makes the panel as much higher, and away from it as much lower """
    page = problem_page
    page.locator('.problem > .material_info').click()
    panel = page.locator('#side_panel')
    panel.get_by_label('On the top').check(force=True)
    expect(panel).to_have_attribute('data-position', 'top')
    box = panel.bounding_box()
    assert box['y'] == pytest.approx(edges(page, '.site_header')[1], abs=1)
    splitter = panel.locator('.splitter').bounding_box()
    x = splitter['x'] + splitter['width'] / 2
    y = splitter['y'] + splitter['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 30, steps=3)
    page.mouse.move(x, y + 60, steps=3)
    page.mouse.up()
    assert panel.bounding_box()['height'] == pytest.approx(box['height'] + 60, abs=1)
    assert panel.bounding_box()['y'] == pytest.approx(box['y'], abs=1)
    page.mouse.move(x, y + 60)
    page.mouse.down()
    page.mouse.move(x, y - 20, steps=3)
    page.mouse.up()
    assert panel.bounding_box()['height'] == pytest.approx(box['height'] - 20, abs=1)

def test_panel_between_the_header_and_the_footer(problem_page: Page):
    """ The panel on the right starts below the header of the site, sticks to the top of the window
    while the page scrolls, always ends in the window, and stops above the footer at the end of the
    page, which is never higher for the panel """
    page = problem_page
    page.set_viewport_size({ 'width': 1280, 'height': 600 })
    scroll(page, 0)
    scroll_height = 'document.documentElement.scrollHeight'
    page_height = page.evaluate(scroll_height)
    page.locator('.problem > .material_info').click()
    panel = page.locator('#side_panel')
    expect(panel.locator('.problem_info')).to_be_visible()
    scroll(page, 0)
    header_bottom = edges(page, '.site_header')[1]
    assert edges(page, '#side_panel') == pytest.approx((header_bottom, 600), abs=1)
    scroll(page, header_bottom + 50)
    assert edges(page, '#side_panel') == pytest.approx((0, 600), abs=1)
    scroll(page, 100000)
    footer_top = edges(page, '.site_footer')[0]
    assert footer_top < 600
    assert edges(page, '#side_panel') == pytest.approx((0, footer_top), abs=1)
    assert page.evaluate(scroll_height) == pytest.approx(page_height, abs=1)

def test_escape_closes_the_panel(problem_page: Page):
    """ Escape in the panel hides it, and the focus goes back to the button that opened it """
    page = problem_page
    button = page.locator('.problem > .material_info')
    button.click()
    panel = page.locator('#side_panel')
    panel.locator('.splitter').focus()
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    expect(button).to_be_focused()

def test_narrow_windows_put_the_panel_on_the_bottom(problem_page: Page):
    """ A window too narrow for the panel beside the page puts the one of the right on the
    bottom """
    page = problem_page
    page.set_viewport_size({ 'width': 480, 'height': 800 })
    page.locator('.problem > .material_info').click()
    panel = page.locator('#side_panel')
    expect(panel).to_have_attribute('data-position', 'right')
    box = panel.bounding_box()
    assert box['x'] == 0 and box['y'] + box['height'] == pytest.approx(800, abs=1)
    expect(panel.locator('.splitter')).to_have_attribute('aria-orientation', 'horizontal')

def test_buttons_need_the_script(browser, browser_context_args, professor, course_repo):
    """ Without scripts, the information buttons do nothing, so they are hidden """
    assert course_repo
    context = browser.new_context(**browser_context_args, java_script_enabled=False)
    try:
        page = context.new_page()
        log_in(page, professor)
        page.goto('/course/CI0112')
        expect(page.locator('.course .contents td.name a').first).to_be_visible()
        expect(page.locator('.material_info').first).to_be_hidden()
        page.goto('/problem/CI0112/sum')
        expect(page.locator('.problem > .material_info')).to_be_hidden()
    finally:
        context.close()
