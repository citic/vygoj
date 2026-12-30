""" The header of every page in the browser: a bar that stays at the top of the window, but not in
the page of a problem, its menus, and the color scheme, which the code editors and the diagrams
follow. See "Header of the site" in design/readme.adoc """
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import HEADER_HEIGHT, editor_code, log_in, set_editor_code, wait_for

app = conftest.app
# The buttons of the menus
USER_BUTTON = '.site_header [popovertarget="user_menu"]'
SETTINGS_BUTTON = '.site_header [popovertarget="settings_menu"]'
COURSES_BUTTON = '.site_header [popovertarget="courses_menu"]'
UNITS_BUTTON = '.site_header [popovertarget="units_menu"]'
MORE_BUTTON = '.site_header [popovertarget="site_menus"]'
# The background of the page
BACKGROUND = 'getComputedStyle(document.documentElement).colorScheme'

def choose_scheme(page: Page, name: str):
    """ Choose a color scheme in the menu of the user, and wait until the server saves it """
    page.click(USER_BUTTON)
    with page.expect_response('**/user/color-scheme') as saved:
        page.locator('#user_menu').get_by_role('radio', name=name).check(force=True)
    assert saved.value.status == 204
    page.keyboard.press('Escape')
    expect(page.locator('#user_menu')).to_be_hidden()

def header_box(page: Page) -> tuple:
    """ Return the top and the height of the header in the window """
    box = page.locator('.site_header').bounding_box()
    return box['y'], box['height']

def test_header_stays_in_the_window(page: Page, admin):
    """ The bar has one line, which stays at the top of the window, and its menus fit under it """
    width = 1280
    page.set_viewport_size({ 'width': width, 'height': 500 })
    log_in(page, admin)
    page.goto('/user')
    page.mouse.wheel(0, 400)
    wait_for(page, 'scrollY > 100')
    assert header_box(page) == (0, HEADER_HEIGHT)
    expect(page.locator('.site_header .more')).to_be_hidden()
    for button, menu in ((COURSES_BUTTON, '#courses_menu'), (UNITS_BUTTON, '#units_menu'),
            (SETTINGS_BUTTON, '#settings_menu'), (USER_BUTTON, '#user_menu')):
        page.click(button)
        box = page.locator(menu).bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
        assert box['y'] >= HEADER_HEIGHT and box['y'] + box['height'] <= 500
        # Opening a menu closes the other one
        expect(page.locator('.header_menu:popover-open')).to_have_count(1)
    page.mouse.click(5, 480)
    expect(page.locator('.header_menu:popover-open')).to_have_count(0)
    assert page.evaluate('document.documentElement.scrollWidth') <= width

def test_menus_of_a_phone(page: Page, admin):
    """ A phone has the path, the menu of the user, and a button that opens the others as rows below
    the bar, each one with its menu under it, which Escape closes first. A wide window has them in
    the bar again """
    page.set_viewport_size({ 'width': 360, 'height': 500 })
    log_in(page, admin)
    page.goto('/user')
    menus = page.locator('#site_menus')
    expect(menus).to_be_hidden()
    assert header_box(page) == (0, HEADER_HEIGHT)
    for button, menu in ((COURSES_BUTTON, '#courses_menu'), (SETTINGS_BUTTON, '#settings_menu')):
        page.click(MORE_BUTTON)
        expect(menus.locator('.shortcut .caption')).to_have_text(['Courses', 'Units',
            'Site settings', 'Search'])
        row = page.locator(button).bounding_box()
        assert row['width'] > 300 and row['y'] >= HEADER_HEIGHT
        page.click(button)
        box = page.locator(menu).bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= 360
        assert box['y'] >= row['y'] + row['height'] - 1 and box['y'] + box['height'] <= 500
        page.keyboard.press('Escape')
        expect(page.locator(menu)).to_be_hidden()
        expect(menus).to_be_visible()
        page.keyboard.press('Escape')
        expect(menus).to_be_hidden()
    page.click(USER_BUTTON)
    expect(page.locator('#user_menu')).to_be_visible()
    page.keyboard.press('Escape')
    assert page.evaluate('document.documentElement.scrollWidth') <= 360
    page.click(MORE_BUTTON)
    page.set_viewport_size({ 'width': 1000, 'height': 500 })
    expect(page.locator('#site_menus:popover-open')).to_have_count(0)
    assert page.locator(COURSES_BUTTON).bounding_box()['y'] < HEADER_HEIGHT

def test_menus_of_a_visitor_in_a_phone(page: Page):
    """ The menu of units is in the bar of a phone for the visitors too """
    page.set_viewport_size({ 'width': 360, 'height': 500 })
    page.goto('/help')
    page.click(UNITS_BUTTON)
    page.click('#units_menu .all a')
    page.wait_for_url('**/institutions')
    assert page.evaluate('document.documentElement.scrollWidth') <= 360

def test_header_leaves_the_page_of_a_problem(problem_page: Page):
    """ The bar scrolls away with the page of a problem, whose editors need the room """
    problem_page.set_viewport_size({ 'width': 1280, 'height': 500 })
    assert header_box(problem_page) == (0, HEADER_HEIGHT)
    problem_page.evaluate('scrollTo({ top: 300, behavior: "instant" })')
    assert header_box(problem_page)[0] < -100

def test_headers_of_the_tables_stick_below_the_bar(page: Page, admin, make_user):
    """ The parts of a page below the bar are not under it: a link to one of them, and the notice
    of a session that ended """
    make_user('ann')
    log_in(page, admin)
    page.set_viewport_size({ 'width': 1000, 'height': 400 })
    page.goto('/admin/reports')
    page.evaluate('document.getElementById("session_ended").hidden = false')
    page.evaluate('scrollTo({ top: 10000, behavior: "instant" })')
    notice = page.locator('#session_ended').bounding_box()
    page.goto('/user#photo_missing')
    padding = page.evaluate('getComputedStyle(document.documentElement).scrollPaddingTop')
    assert notice['y'] >= HEADER_HEIGHT and padding == f'{HEADER_HEIGHT}px'

def test_wide_tables_keep_their_headers(page: Page, professor, make_user, course_repo):
    """ The headers of the table of a section stick below the bar while the page scrolls, also
    when the table is wider than the page and its frame scrolls it """
    assert course_repo
    section_id = support.add_section(app)
    for number in range(40):
        support.enroll(app, make_user(f'student{number}'), section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    head = page.locator('.table_frame:visible thead th').first
    rows = page.locator('.table_frame:visible tbody tr')
    expect(rows.nth(39)).to_be_attached()
    for width, is_wide in ((1200, False), (300, True)):
        page.set_viewport_size({ 'width': width, 'height': 500 })
        expect(page.locator('.table_frame[data-wide]:visible')).to_have_count(int(is_wide))
        page.evaluate('scrollTo({ top: 0, behavior: "instant" })')
        # The first row is below the headers before the page scrolls
        box = head.bounding_box()
        assert rows.first.bounding_box()['y'] >= box['y'] + box['height'] - 2
        rows.nth(20).evaluate('(row) => row.scrollIntoView({ block: "center" })')
        assert head.bounding_box()['y'] == pytest.approx(HEADER_HEIGHT, abs=2), width

def test_stars_of_the_menus(page: Page, professor, units):
    """ The menu asks for its list when it opens. The star of a unit stays in its row while the menu
    is open, and takes it to the start of its list the next time, also with the keyboard """
    for name in ('ECCI', 'EIE'):
        support.add_professor(app, units[name], professor)
    log_in(page, professor)
    asked = []
    page.on('request', lambda request: asked.append(request.url) if '/menu/' in request.url
        else None)
    page.goto('/')
    page.wait_for_load_state()
    assert not asked
    names = page.locator('#units_menu .own_units .code')
    stars = page.locator('#units_menu .own_units .star')
    page.click(UNITS_BUTTON)
    expect(names).to_have_text(['ECCI', 'EIE'])
    # The star is filled only when it is given
    fill = '(star) => getComputedStyle(star.querySelector(".icon")).fontVariationSettings'
    empty = stars.nth(1).evaluate(fill)
    stars.nth(1).focus()
    with page.expect_response('**/star') as saved:
        page.keyboard.press('Enter')
    assert saved.value.status == 204
    expect(stars.nth(1)).to_have_attribute('aria-pressed', 'true')
    assert stars.nth(1).evaluate(fill) != empty
    expect(names).to_have_text(['ECCI', 'EIE'])
    page.keyboard.press('Escape')
    page.click(UNITS_BUTTON)
    expect(names).to_have_text(['EIE', 'ECCI'])
    # The list stays in the page until something changes
    page.keyboard.press('Escape')
    page.click(UNITS_BUTTON)
    assert len([url for url in asked if url.endswith('/menu/units')]) == 2
    names.first.click()
    expect(page.locator('.academic_unit h2')).to_contain_text('Escuela de Eléctrica')

def test_courses_of_the_menu(page: Page, professor, course_repo):
    """ A course of the menu opens its page """
    assert course_repo
    log_in(page, professor)
    page.goto('/user')
    page.click(COURSES_BUTTON)
    page.click('#courses_menu .course a')
    page.wait_for_url('**/course/CI0112')

@pytest.mark.browser_errors
def test_menus_that_fail(page: Page, student, units):
    """ A list that does not arrive says so, keeps its link to all of them, and loads the next time.
    A star that the server does not save goes back """
    assert units
    log_in(page, student)
    page.route('**/menu/units', lambda route: route.fulfill(status=500))
    page.click(UNITS_BUTTON)
    menu = page.locator('#units_menu')
    expect(menu.locator('.error')).to_contain_text('could not be loaded')
    expect(menu.locator('.all a')).to_be_visible()
    page.keyboard.press('Escape')
    page.unroute('**/menu/units')
    page.click(UNITS_BUTTON)
    star = menu.locator('.star').first
    expect(star).to_be_visible()
    answers = ['', '{"error": "Too many"}']
    page.route('**/star', lambda route: route.fulfill(status=409, body=answers.pop(0)))
    for text in ('could not be saved', 'Too many'):
        star.click()
        expect(menu.locator('.error')).to_contain_text(text)
        expect(menu.locator('.error')).to_have_count(1)
        expect(star).to_have_attribute('aria-pressed', 'false')

def test_color_scheme_of_the_header(page: Page, student):
    """ The scheme applies at once, stays in the next pages, and the form of the preferences takes
    it without unsaved changes, so saving another preference keeps it """
    page.emulate_media(color_scheme='light')
    log_in(page, student)
    page.goto('/user')
    choose_scheme(page, 'Dark mode')
    assert page.evaluate(BACKGROUND) == 'dark'
    expect(page.locator('#settings_form input[name="color_scheme"][value="dark"]')).to_be_checked()
    page.goto('/')
    assert page.evaluate(BACKGROUND) == 'dark'
    choose_scheme(page, 'The one of the system')
    assert page.evaluate(BACKGROUND) == 'light dark'

def test_preview_of_the_preferences(page: Page, student):
    """ The menu shows the scheme that the preferences preview, without saving it """
    log_in(page, student)
    page.goto('/user')
    page.locator('#settings_form input[name="color_scheme"][value="dark"]').check(force=True)
    page.click(USER_BUTTON)
    expect(page.locator('#user_menu input[value="dark"]')).to_be_checked()
    page.on('dialog', lambda dialog: dialog.accept())
    page.goto('/')
    expect(page.locator('#user_menu input[value="default"]')).to_be_checked()

@pytest.mark.browser_errors
def test_color_scheme_that_is_not_saved(page: Page, student):
    """ The menu says that the server did not save the scheme, which stays in the page """
    log_in(page, student)
    page.route('**/user/color-scheme', lambda route: route.fulfill(status=500))
    page.click(USER_BUTTON)
    page.locator('#user_menu').get_by_role('radio', name='Dark mode').check(force=True)
    expect(page.locator('#user_menu .error')).to_contain_text('could not be saved')
    assert page.evaluate(BACKGROUND) == 'dark'

def test_editors_and_diagrams_follow_the_scheme(page: Page, professor, course_repo):
    """ The code editors and the Mermaid diagrams change with the scheme of the header, and follow
    it instead of the one of the system """
    course_repo.commit({ 'intro/sum/problem.html': '<h1>Sum</h1>'
        '<pre class="mermaid">graph LR\n  A --&gt; B</pre>' })
    page.emulate_media(color_scheme='light')
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    diagram = page.locator('.statement pre.mermaid')
    expect(diagram.locator('svg')).to_be_visible()
    light = diagram.locator('svg style').text_content()
    choose_scheme(page, 'Dark mode')
    expect(page.locator('#code_editor .monaco-editor').first).to_have_class(re.compile('vs-dark'))
    expect(diagram.locator('svg style')).not_to_have_text(light)
    expect(diagram.locator('svg')).to_have_count(1)
    page.reload()
    expect(diagram.locator('svg')).to_be_visible()
    assert diagram.locator('svg style').text_content() != light

def test_logout_asks_for_the_unsaved_solution(problem_page: Page):
    """ The logout deletes the changes of the solution from the browser, so it asks first: Stay
    stays, and Save and leave saves them and logs out """
    dialog = problem_page.locator('#unsaved_dialog')
    set_editor_code(problem_page, '// unsaved\n')
    expect(problem_page.locator('#save_button')).to_have_attribute('data-unsaved', 'true')
    problem_page.click(USER_BUTTON)
    problem_page.click('#user_menu .logout button')
    expect(dialog.locator('.logout_warning')).to_be_visible()
    expect(dialog.locator('.link_warning')).to_be_hidden()
    dialog.get_by_role('button', name='Stay').click()
    # A link does not delete them
    problem_page.click('.breadcrumbs a')
    expect(dialog.locator('.logout_warning')).to_be_hidden()
    dialog.get_by_role('button', name='Stay').click()
    problem_page.click(USER_BUTTON)
    problem_page.click('#user_menu .logout button')
    dialog.get_by_role('button', name='Save and leave').click()
    expect(problem_page.locator('.site_header .login')).to_be_visible()
