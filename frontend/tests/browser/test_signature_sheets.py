""" The signature sheets of a section in a browser: the form of the Students tab, whose fields the
browser keeps by section, and the page that it opens in another tab, read and printed """
import re

from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for

app = conftest.app
BUTTON = '#signature_form button[type=submit]'

# Whether the script of the form checks its fields: an end before the start is not valid. The fields
# get their values again
CHECKS = """(() => {
  const { start_time: start, end_time: end } = document.getElementById('signature_form').elements;
  const input = () => end.dispatchEvent(new Event('input', { bubbles: true }));
  const values = [start.value, end.value];
  [start.value, end.value] = ['02:00', '01:00'];
  input();
  const checks = end.validity.customError;
  [start.value, end.value] = values;
  input();
  return checks;
})()"""

# The distance from the dotted line of each name to the line of its signature, at the bottom of the
# next cell
LEADER_GAPS = """(names) => names.map((name) => {
  const signature = name.closest('tr').querySelector('.signature');
  const bottom = name.getBoundingClientRect().bottom
    - parseFloat(getComputedStyle(name, '::after').bottom);
  return Math.round(signature.getBoundingClientRect().bottom - bottom);
})"""

# The lines of text that each name shows, whether some of it is hidden, and whether the dotted line
# has room after the ones that it shows
SHOWN_NAMES = """(names) => names.map((name) => {
  const { lineHeight, fontSize } = getComputedStyle(name);
  const [shown] = name.querySelector('.fullname').getClientRects();
  const room = name.getBoundingClientRect().right - shown.right;
  return [Math.round(name.clientHeight / parseFloat(lineHeight)),
    name.scrollHeight > name.clientHeight * 1.5, room >= parseFloat(fontSize) * 0.7];
})"""

def open_form(page: Page, section_id: int):
    """ Open the Students tab of the section, with the script of its form working """
    page.goto('/')
    page.goto(f'/section/{section_id}#students')
    expect(page.locator('#signature_form')).to_be_visible()
    wait_for(page, CHECKS)

def is_valid(page: Page) -> bool:
    """ Return whether the form of the sheets may be sent """
    return page.evaluate('!document.getElementById("signature_form").matches(":invalid")')

def test_generate_a_sheet(page: Page, professor, make_user, course_repo): # pylint: disable=unused-argument
    """ The professor fills the form, which opens the sheet in another tab, prints it, and finds the
    fields again in the page of the section, but not in the one of another section """
    section_id, other_id = (support.add_section(app, number=number) for number in (1, 2))
    for name in ('ana', 'bob'):
        for enrolled_id in (section_id, other_id):
            support.enroll(app, make_user(f'{name}{enrolled_id}', fullname=f'{name} Mora'),
                enrolled_id)
    log_in(page, professor)
    open_form(page, section_id)
    expect(page.locator('#signatures_count')).to_have_value('2')
    expect(page.locator('#signatures_uppercase')).to_be_checked()
    page.fill('#signatures_date', '2026-12-25')
    page.fill('#signatures_start_time', '09:00')
    page.fill('#signatures_end_time', '08:00')
    assert not is_valid(page)
    page.fill('#signatures_end_time', '10:50')
    page.fill('#signatures_description', 'First exam')
    page.fill('#signatures_count', '1')
    assert not is_valid(page)
    page.fill('#signatures_count', '4')
    assert is_valid(page)
    with page.context.expect_page() as opened:
        page.click(BUTTON)
    sheet = opened.value
    sheet.wait_for_load_state() # With its styles
    expect(sheet.locator('tbody .name')).to_have_text(['ANA MORA', 'BOB MORA', '', ''])
    expect(sheet.locator('.description')).to_have_text('First exam')
    # Only the empty cells have a line to write on, apart from the ones of the other columns, and
    # the names have a dotted one up to the signature
    lines = sheet.locator('.signature_sheet tbody td').evaluate_all("""(cells) => cells.map(
      (cell) => [cell.textContent === '', getComputedStyle(cell, '::after').borderBottomStyle])""")
    assert len(lines) == 16 and all(empty == (line == 'solid') for empty, line in lines)
    assert sheet.locator('.signature_sheet tbody td').evaluate_all(
        '(cells) => cells.every((cell) => parseFloat(getComputedStyle(cell).paddingRight) >= 4)')
    assert sheet.locator('.leader').evaluate_all("""(names) => names.map(
      (name) => getComputedStyle(name, '::after').borderBottomStyle)""") == ['dotted'] * 2
    assert sheet.locator('.leader').evaluate_all(LEADER_GAPS) == [0, 0]
    sheet.evaluate('window.print = () => { document.body.dataset.printed = "yes"; }')
    sheet.click('#print')
    assert sheet.evaluate('document.body.dataset.printed') == 'yes'
    # The paper has only the sheet
    sheet.emulate_media(media='print')
    for selector in ('.site_header', '.site_footer', '.page_actions'):
        expect(sheet.locator(selector)).to_be_hidden()
    expect(sheet.locator('.signature_sheet table')).to_be_visible()
    sheet.close()
    open_form(page, section_id)
    for name, value in (('date', '2026-12-25'), ('start_time', '09:00'), ('end_time', '10:50'),
            ('description', 'First exam'), ('count', '4')):
        expect(page.locator(f'#signatures_{name}')).to_have_value(value)
    open_form(page, other_id)
    expect(page.locator('#signatures_description')).to_have_value('')

def test_signatures_of_a_page_of_paper(page: Page, professor, make_user, units, course_repo): # pylint: disable=unused-argument
    """ A letter page has 20 signatures below the whole header, and the next one 23. A name that
    does not fit is cut, so it takes one line as the others, with dots after it """
    section_id = support.add_section(app, unit_ids=[units['ECCI']])
    for name, fullname in (('ana', 'Ana María de los Ángeles Rodríguez Hernández'),
            ('bob', 'Bob Mora')):
        support.enroll(app, make_user(name, fullname=fullname), section_id)
    log_in(page, professor)
    for count, pages in ((20, 1), (21, 2), (43, 2), (44, 3)):
        page.goto(f'/section/{section_id}/signatures?uppercase=y&count={count}&date=2026-12-25'
            '&start_time=08:00&end_time=09:50&description=First+exam')
        expect(page.locator('.facts > *')).to_have_count(6)
        names = page.locator('.leader')
        assert names.evaluate_all(LEADER_GAPS) == [0, 0]
        page.emulate_media(media='print')
        page.set_viewport_size({'width': 740, 'height': 980})
        assert names.evaluate_all(SHOWN_NAMES) == [[1, True, True], [1, False, True]]
        paper = page.pdf(format='Letter')
        assert len(re.findall(rb'/Type /Page\b', paper)) == pages, count

def test_generic_sheet(page: Page, professor, make_user, course_repo): # pylint: disable=unused-argument
    """ A generic sheet takes any number of signatures. The suggested number follows the students of
    the section, and a kept one that is less than them grows """
    section_id = support.add_section(app)
    users = [make_user(name) for name in ('ana', 'bob', 'cid')]
    for user in users[:2]:
        support.enroll(app, user, section_id)
    log_in(page, professor)
    open_form(page, section_id)
    page.check('#signatures_generic')
    expect(page.locator('#signatures_uppercase')).to_be_disabled()
    page.fill('#signatures_count', '1')
    assert is_valid(page)
    with page.context.expect_page() as opened:
        page.click(BUTTON)
    expect(opened.value.locator('tbody .number')).to_have_text([''])
    opened.value.close()
    open_form(page, section_id)
    expect(page.locator('#signatures_generic')).to_be_checked()
    expect(page.locator('#signatures_count')).to_have_value('1')
    page.uncheck('#signatures_generic')
    assert not is_valid(page)
    page.fill('#signatures_count', '2')
    support.enroll(app, users[2], section_id)
    open_form(page, section_id)
    expect(page.locator('#signatures_count')).to_have_value('3')
