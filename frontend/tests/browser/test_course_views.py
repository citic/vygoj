""" The switch between the view of the students and the one of the professor in the header of a
course (templates/course_header.html, #214), and the layout of that header in a browser """
import json
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from test_material_dates import FUTURE, PAST, commit_dates

app = conftest.app

def test_switch_keeps_the_section(page: Page, professor, course_repo):
    """ The professor goes from the view of the students of a section to their own one, and back """
    assert course_repo
    section_id = support.add_section(app, **PAST)
    support.add_section(app, **FUTURE)
    log_in(page, professor)
    page.goto(f'/course/CI0112?section={section_id}')
    name = page.locator('.summary .view_name')
    expect(name).to_have_text('Student view • Section 001')
    page.get_by_role('link', name='Switch to the professor view').click()
    page.wait_for_url(f'**/section/{section_id}')
    expect(name).to_have_text('Professor view • Section 001')
    expect(page.locator('#exercises')).to_be_visible()
    page.get_by_role('link', name='Switch to the student view').click()
    page.wait_for_url(f'**/course/CI0112?section={section_id}')
    expect(name).to_have_text('Student view • Section 001')
    expect(page.locator('.section_choice [aria-current="true"]')).to_have_text('001')

def test_choice_keeps_the_view(page: Page, professor, course_repo):
    """ The buttons below the header open the other section in the view where the professor is, in
    the same tab of the page of the section, and the course without section """
    assert course_repo
    first = support.add_section(app, **PAST)
    second = support.add_section(app, **FUTURE)
    log_in(page, professor)
    page.goto(f'/section/{first}')
    choice, name = page.locator('.section_choice'), page.locator('.summary .view_name')
    page.click('#settings_tab')
    choice.get_by_text('002').click()
    page.wait_for_url(f'**/section/{second}#settings')
    expect(name).to_have_text('Professor view • Section 002')
    expect(choice.locator('[aria-current="true"]')).to_have_text('002')
    expect(page.locator('#settings')).to_be_visible()
    expect(page.locator('#exercises')).to_be_hidden()
    choice.get_by_text('Course').click()
    page.wait_for_url('**/course/CI0112')
    expect(name).to_have_text('Course')
    choice.get_by_text('001').click()
    page.wait_for_url(f'**/course/CI0112?section={first}')
    expect(name).to_have_text('Student view • Section 001')

def test_problems_return_to_the_section(page: Page, professor, course_repo):
    """ The professor opens a problem from a section, goes to the next ones, and returns to the
    section, at the row of the material, or to its contents about a concept """
    course_repo.commit({ 'intro/echo/vygoj.json': json.dumps({ 'concepts': ['output'] }) })
    section_id = support.add_section(app, **PAST)
    log_in(page, professor)
    page.goto(f'/course/CI0112?section={section_id}')
    name, course = page.locator('.summary .view_name'), f'**/course/CI0112?section={section_id}'
    page.click('.contents a[href^="/problem/CI0112/sum"]')
    page.wait_for_url(f'**/problem/CI0112/sum?section={section_id}')
    page.click('.materials a[rel="next"]')
    page.wait_for_url(f'**/problem/CI0112/echo?section={section_id}')
    page.click('.materials a:not([rel])')
    page.wait_for_url(f'{course}#echo')
    expect(name).to_have_text('Student view • Section 001')
    page.go_back()
    page.locator('.breadcrumbs a', has_text='CI0112').click()
    page.wait_for_url(course)
    page.go_back()
    page.locator('.material_info').click()
    page.locator('#side_panel a.concept').click()
    page.wait_for_url(re.compile(rf'/course/CI0112\?(?=.*section={section_id}\b)(?=.*q=concept)'))
    expect(name).to_have_text('Student view • Section 001')
    expect(page.locator('.contents a[href^="/problem/CI0112/sum"]')).to_be_hidden()

@pytest.mark.parametrize('banner', ['', 'img/course.svg'])
def test_switch_looks_as_enter(page: Page, professor, course_repo, banner):
    """ The button of the switch looks as Enter of the card of the course in the home page, in both
    views, also over the banner of the course, where they are filled """
    commit_dates(course_repo, banner=banner)
    section_id = support.add_section(app, **PAST)
    def look(selector: str) -> dict:
        """ Return the style of the visible button of the selector """
        return page.locator(f'{selector}:visible').first.evaluate("""(button) => {
            const style = getComputedStyle(button);
            return Object.fromEntries(['color', 'backgroundColor', 'borderColor', 'borderRadius',
              'boxShadow', 'fontSize', 'fontWeight', 'height', 'minWidth'].map(
              (name) => [name, style[name]]));
        }""")
    log_in(page, professor)
    page.mouse.move(0, 0)
    enter = look('.enter')
    assert (enter['color'] == 'rgb(255, 255, 255)') == bool(banner)
    for url in (f'/course/CI0112?section={section_id}', f'/section/{section_id}'):
        page.goto(url)
        assert look('.view_button') == enter, url

@pytest.mark.parametrize('scheme', ['light', 'dark'])
def test_header_looks_as_a_card(page: Page, professor, student, course_repo, scheme):
    """ The header of a course has the frame, the surface, and the line above the sections of the
    cards of the home page, in both views and for the students, who have no sections to choose """
    assert course_repo
    section_id = support.add_section(app, **PAST)
    support.enroll(app, student, section_id)
    def look(card: str, sections: str = None) -> list:
        """ Return the styles of the frame of the card and of the line above its sections """
        return [page.locator(selector).first.evaluate("""(element, names) => {
            const style = getComputedStyle(element);
            return names.map((name) => style[name]);
        }""", names) for selector, names in ((card, ['border', 'borderRadius', 'backgroundColor']),
            (sections, ['borderTop', 'backgroundColor'])) if selector]
    page.emulate_media(color_scheme=scheme)
    log_in(page, professor)
    card = look('#taught_courses .course_item', '#taught_courses .sections')
    assert card[0][0].startswith('1px solid') and card[1][0].startswith('1px solid')
    for url in ('/course/CI0112', f'/course/CI0112?section={section_id}', f'/section/{section_id}'):
        page.goto(url)
        assert look('.course_details', '.section_choice') == card, url
    page.context.clear_cookies()
    log_in(page, student)
    page.goto('/course/CI0112')
    expect(page.locator('.section_choice')).to_have_count(0)
    assert look('.course_details') == card[:1]

@pytest.mark.parametrize('width', [1280, 800, 375])
def test_layout_of_the_header(page: Page, professor, course_repo, width):
    """ The switch is toward the center of the header, and leaves the title of the course and its
    code in a line each, in both views, also with the button that updates the section. The
    buttons of the sections continue the header, after a label that a phone leaves out """
    section_id = support.add_section(app, **PAST)
    commit_dates(course_repo, { 'intro': { 'finish': 6 } })
    log_in(page, professor)
    page.set_viewport_size({ 'width': width, 'height': 760 })
    for url in (f'/course/CI0112?section={section_id}', f'/section/{section_id}'):
        page.goto(url)
        header, switch = (page.locator(selector).bounding_box()
            for selector in ('.summary', '.summary .view'))
        middle = switch['x'] + switch['width'] / 2 - header['x']
        assert middle == pytest.approx(header['width'] / 2, abs=header['width'] * 0.08), url
        choice = page.locator('.section_choice').bounding_box()
        assert (choice['x'], choice['width']) == (header['x'], header['width']), url
        assert choice['y'] == pytest.approx(header['y'] + header['height'], abs=1), url
        label = page.locator('.section_choice .label')
        expect(label).to_have_text('Section:')
        expect(label).to_be_visible(visible=width > 640)
        for text in ('.summary h2', '.summary .code', '.summary .view_button'):
            lines = page.locator(text).first.evaluate("""(element) => {
                const range = document.createRange();
                range.selectNodeContents(element.lastChild);
                return range.getClientRects().length;
            }""")
            assert lines == 1, (url, text)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), url
