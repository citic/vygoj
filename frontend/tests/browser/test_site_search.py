""" The search of the header in the browser (#250): its button and its shortcut, which the code
editors keep for their commands, the keys that walk what it finds, and its place in a phone. What
each user finds is tested in ../test_site_search.py """
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import HEADER_HEIGHT, log_in, set_editor_code, wait_for, wait_for_code

app = conftest.app
BUTTON = '.site_header .shortcut[popovertarget="site_search"]'
MORE_BUTTON = '.site_header [popovertarget="site_menus"]'
PANEL = '#site_search'
FIELD = '#site_search_text'
# The shortcut is Ctrl+K, or ⌘K in a Mac
SHORTCUT = 'ControlOrMeta+k'
SUM, UNIT = 'Sum of two numbers', 'Escuela de Números (EN)'

def results(page: Page) -> Locator:
    """ Return the titles of what the search found """
    return page.locator(f'{PANEL} .result .title')

def marked(page: Page) -> Locator:
    """ Return the title of the result that Enter opens """
    return page.locator(f'{PANEL} .result[aria-selected="true"] .title')

@pytest.fixture(name='searches')
def fixture_searches(page: Page, professor, course_repo) -> list:
    """ The professor of the sample course in the home page, with an academic unit. Return the
    texts that the page asks the server for, which the list gets """
    assert course_repo
    support.add_unit(app, 'Escuela de Números', acronym='EN')
    log_in(page, professor)
    page.goto('/')
    searches = []
    page.on('request', lambda request: searches.append(request.url.rpartition('=')[2])
        if '/menu/search' in request.url else None)
    return searches

def test_search_with_the_keyboard(page: Page, searches):
    """ The shortcut opens the search with the focus in its field, and the page asks for the results
    once the user stops typing. The arrow keys walk the ones of every group, and Enter opens the
    marked one, at first the first one """
    expect(page.locator(BUTTON)).to_have_attribute('title', re.compile(r'^Search \((Ctrl\+|⌘)K\)$'))
    page.keyboard.press(SHORTCUT)
    # The focus is there at once, so the first letters are not lost
    page.keyboard.type('num', delay=20)
    expect(results(page)).to_have_text([SUM, UNIT])
    expect(page.locator(f'{PANEL} mark')).to_have_text(['num', 'Núm'])
    assert searches == ['num']
    field = page.locator(FIELD)
    expect(field).to_have_attribute('aria-expanded', 'true')
    for key, name in (('ArrowDown', UNIT), ('ArrowDown', SUM), ('ArrowUp', UNIT), ('ArrowUp', SUM)):
        expect(marked(page)).not_to_have_text(name)
        page.keyboard.press(key)
        expect(marked(page)).to_have_text(name)
        option = page.locator(f'{PANEL} .result[aria-selected="true"]').get_attribute('id')
        expect(field).to_have_attribute('aria-activedescendant', option)
    page.keyboard.press('Enter')
    page.wait_for_url('**/problem/CI0112/sum')

def test_search_with_the_pointer(page: Page, searches):
    """ The button opens the search. The pointer marks the result under it, and a click opens it """
    page.click(BUTTON)
    expect(page.locator(FIELD)).to_be_focused()
    page.keyboard.type('num')
    expect(marked(page)).to_have_text(SUM)
    results(page).nth(1).hover()
    expect(marked(page)).to_have_text(UNIT)
    results(page).nth(1).click()
    page.wait_for_url('**/institutions/*')
    assert searches == ['num']

def test_text_of_the_search(page: Page, searches):
    """ A letter finds nothing, and neither does a text that nothing has. The last text stays when
    the search opens again, selected, so the user may write another one """
    page.click(BUTTON)
    page.keyboard.type('n')
    page.keyboard.press('Enter')
    status = page.locator(f'{PANEL} .status')
    page.keyboard.type('othing')
    expect(status).to_have_text('Nothing was found.')
    expect(page.locator(FIELD)).to_have_attribute('aria-expanded', 'false')
    page.keyboard.press('Enter')
    page.keyboard.press('Escape')
    expect(page.locator(PANEL)).to_be_hidden()
    page.keyboard.press(SHORTCUT)
    page.keyboard.type('echo')
    expect(results(page)).to_have_text(['Echo'])
    expect(status).to_have_text('')
    page.locator(FIELD).fill('')
    expect(results(page)).to_have_count(0)
    page.click(f'{PANEL} .close')
    expect(page.locator(PANEL)).to_be_hidden()
    assert searches == ['nothing', 'echo']

def test_enter_waits_for_the_results_of_the_text(page: Page, searches):
    """ Enter opens nothing while the panel has the results of another text: it asks for the ones of
    the text without waiting, and the next one opens the first of them """
    page.click(BUTTON)
    page.keyboard.type('num')
    expect(marked(page)).to_have_text(SUM)
    page.locator(FIELD).fill('echo')
    page.keyboard.press('Enter')
    expect(marked(page)).to_have_text('Echo')
    assert page.url.endswith('/') and searches == ['num', 'echo']
    page.keyboard.press('Enter')
    page.wait_for_url('**/problem/CI0112/echo')

@pytest.mark.browser_errors
def test_search_that_fails(page: Page, searches):
    """ A search that the server does not answer says so, and the next one works """
    assert not searches
    page.route('**/menu/search*', lambda route: route.fulfill(status=500))
    page.click(BUTTON)
    page.keyboard.type('num')
    expect(page.locator(f'{PANEL} .status')).to_have_text('The search failed. Try again later.')
    page.unroute('**/menu/search*')
    page.keyboard.type('b')
    expect(results(page)).to_have_text([SUM])

def test_shortcut_in_the_code_editor(problem_page: Page):
    """ In the code editor, the keys of the shortcut start its commands, e.g. Ctrl+K Ctrl+C comments
    a line. In the rest of the page they open the search, but not under a dialog """
    page = problem_page
    set_editor_code(page, 'int a;')
    page.locator('#code_editor .view-lines').click()
    page.keyboard.press(SHORTCUT)
    page.keyboard.press('ControlOrMeta+c')
    wait_for_code(page, '// int a;')
    expect(page.locator(PANEL)).to_be_hidden()
    page.locator('.site_header .breadcrumbs a').first.focus()
    page.evaluate('''() => {
        const dialog = document.createElement('dialog');
        document.body.append(dialog);
        dialog.showModal();
    }''')
    page.keyboard.press(SHORTCUT)
    expect(page.locator(PANEL)).to_be_hidden()
    page.evaluate('document.querySelector("dialog:modal").close()')
    # The bar scrolls with this page, but the search opens in the window
    page.evaluate('scrollTo(0, 300)')
    wait_for(page, 'scrollY > 60')
    page.keyboard.press(SHORTCUT)
    expect(page.locator(FIELD)).to_be_focused()
    assert page.locator(PANEL).bounding_box()['y'] >= HEADER_HEIGHT

def test_search_in_a_phone(page: Page, searches):
    """ In a phone, the search takes the place of the menus that have its button, below the bar, and
    its results scroll inside it """
    assert not searches
    for number in range(8):
        support.add_unit(app, f'Instituto {number}')
    page.set_viewport_size({ 'width': 360, 'height': 420 })
    page.click(MORE_BUTTON)
    page.click(BUTTON)
    expect(page.locator('#site_menus:popover-open')).to_have_count(0)
    expect(page.locator(FIELD)).to_be_focused()
    page.keyboard.type('inst')
    expect(results(page)).to_have_count(8)
    page.keyboard.press('ArrowUp')
    expect(marked(page)).to_be_in_viewport()
    box = page.locator(PANEL).bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= 360
    assert box['y'] >= HEADER_HEIGHT and box['y'] + box['height'] <= 420
    page.keyboard.press('Escape')
    expect(page.locator(PANEL)).to_be_hidden()

def test_search_of_a_visitor_in_a_phone(page: Page):
    """ A visitor has the button in the bar of a phone, and finds the units """
    support.add_unit(app, 'Escuela de Números')
    page.set_viewport_size({ 'width': 360, 'height': 500 })
    page.goto('/institutions')
    page.click(BUTTON)
    page.keyboard.type('numeros')
    expect(results(page)).to_have_text(['Escuela de Números'])
    page.keyboard.press('Enter')
    page.wait_for_url('**/institutions/*')
    assert page.evaluate('document.documentElement.scrollWidth') <= 360
