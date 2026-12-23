""" The switch between the view of the students and the one of the professor in the header of a
course (templates/course_header.html, #214), and the layout of that header in a browser """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from test_material_dates import FUTURE, PAST

app = conftest.app

def test_switch_keeps_the_section(page: Page, professor, course_repo):
    """ The professor goes from the view of the students of a section to their own one, and back """
    assert course_repo
    section_id = support.add_section(app, **PAST)
    support.add_section(app, **FUTURE)
    log_in(page, professor)
    page.goto(f'/course/CI0112?section={section_id}')
    name = page.locator('.summary .view_name')
    expect(name).to_have_text('Student view · 001')
    page.get_by_role('link', name='Switch to the professor view').click()
    page.wait_for_url(f'**/section/{section_id}')
    expect(name).to_have_text('Professor view · 001')
    expect(page.locator('#exercises')).to_be_visible()
    page.get_by_role('link', name='Switch to the student view').click()
    page.wait_for_url(f'**/course/CI0112?section={section_id}')
    expect(name).to_have_text('Student view · 001')
    expect(page.locator('.section_choice [aria-current="true"]')).to_have_text('001')

@pytest.mark.parametrize('width', [1280, 800, 375])
def test_layout_of_the_header(page: Page, professor, course_repo, width):
    """ The switch is toward the center of the header, and leaves the title of the course and its
    code in a line each, in both views """
    assert course_repo
    section_id = support.add_section(app, **PAST)
    log_in(page, professor)
    page.set_viewport_size({ 'width': width, 'height': 760 })
    for url in (f'/course/CI0112?section={section_id}', f'/section/{section_id}'):
        page.goto(url)
        header, switch = (page.locator(selector).bounding_box()
            for selector in ('.summary', '.summary .view'))
        middle = switch['x'] + switch['width'] / 2 - header['x']
        assert middle == pytest.approx(header['width'] / 2, abs=header['width'] * 0.08), url
        for text in ('.summary h2', '.summary dd', '.summary .view_button'):
            lines = page.locator(text).first.evaluate("""(element) => {
                const range = document.createRange();
                range.selectNodeContents(element.lastChild);
                return range.getClientRects().length;
            }""")
            assert lines == 1, (url, text)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), url
