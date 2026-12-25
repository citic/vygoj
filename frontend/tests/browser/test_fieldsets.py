""" The fieldsets of every page in a browser (fieldset_legend of macros.html, fieldset-toggles.js,
form.css): their titles collapse and expand them, the browser keeps their states, and what the user
must see is never left collapsed: a field that stops the form from being sent, the errors of the
server, a dropped file, and the target of the fragment of the URL """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import editor_code, log_in

app = conftest.app
# Clicks the title of each fieldset of the page twice, also the ones of the closed tabs and
# sections, and returns the mistakes: a fieldset without a title that collapses it, or whose fields
# show while it is collapsed or do not come back. The options of a question have no title
CHECK_FIELDSETS = """() => [
  ...document.querySelectorAll('fieldset:not(.choice)'),
].flatMap((fieldset) => {
  const toggle = fieldset.querySelector(':scope > legend > .toggle');
  if (!toggle) {
    return [`${fieldset.className}: no title`];
  }
  const displays = () => [...fieldset.children].filter((child) => child.tagName !== 'LEGEND')
    .map((child) => getComputedStyle(child).display);
  if (fieldset.hasAttribute('data-collapsed')) {
    toggle.click();
  }
  const expanded = String(displays());
  toggle.click();
  const collapsed = displays();
  const state = toggle.getAttribute('aria-expanded');
  toggle.click();
  return [
    collapsed.every((display) => display === 'none') ? '' : `shows ${collapsed}`,
    state === 'false' ? '' : `aria-expanded ${state}`,
    String(displays()) === expanded ? '' : 'does not expand',
  ].filter(Boolean).map((mistake) => `${fieldset.className}: ${mistake}`);
})"""

def toggle_of(page: Page, name: str):
    """ Return the title of the fieldset of the given class """
    return page.locator(f'fieldset.{name} > legend > .toggle')

@pytest.mark.parametrize('role', list(support.PAGES))
def test_every_fieldset_collapses(page: Page, site, role):
    """ The title of every fieldset of every page collapses it to its title, whatever the display
    that the styles of the page give to its fields, and expands it again """
    if site[role]:
        log_in(page, site[role])
    found = 0
    for url in support.PAGES[role]:
        page.goto(url.format(section_id=site['section_id'], student_id=site['student'].id))
        if '/problem/' in url and role != 'visitor':
            editor_code(page)
        page.wait_for_load_state('networkidle')
        assert not page.evaluate(CHECK_FIELDSETS), url
        found += page.locator('fieldset:not(.choice)').count()
    assert found

def test_states_are_kept_in_every_section(page: Page, professor, course_repo):
    """ The browser keeps the state of each fieldset by its page, for every section, but not the
    one of the login, which every visitor of the browser needs """
    assert course_repo
    first, second = (support.add_section(app, number=number) for number in (1, 2))
    page.goto('/user')
    toggle_of(page, 'credentials').click()
    expect(page.locator('#email')).to_be_hidden()
    page.reload()
    expect(page.locator('#email')).to_be_visible()
    log_in(page, professor)
    page.goto(f'/section/{first}#settings')
    toggle_of(page, 'cost').click()
    expect(page.locator('#cost')).to_be_hidden()
    page.goto(f'/section/{second}#settings')
    expect(toggle_of(page, 'cost')).to_have_attribute('aria-expanded', 'false')
    expect(page.locator('#cost')).to_be_hidden()
    expect(page.locator('#modality')).to_be_visible()
    toggle_of(page, 'cost').click()
    page.reload()
    expect(page.locator('#cost')).to_be_visible()

def test_a_field_that_is_not_valid_expands_its_fieldset(page: Page, student):
    """ A form with a field that is not valid in a collapsed fieldset is not sent, and the fieldset
    expands to show it; a collapsed fieldset sends its fields """
    log_in(page, student)
    page.goto('/user')
    page.fill('#fullname', '')
    toggle_of(page, 'user_information').click()
    expect(page.locator('#fullname')).to_be_hidden()
    page.click('#confirm_button')
    expect(page.locator('#fullname')).to_be_focused()
    page.fill('#fullname', 'Ann Smith')
    toggle_of(page, 'user_information').click()
    page.click('#confirm_button')
    expect(page.locator('.flash_messages li', has_text='Preferences updated successfully.')
        ).to_be_visible()
    toggle_of(page, 'user_information').click()
    expect(page.locator('#fullname')).to_have_value('Ann Smith')

def test_typing_does_not_expand_other_fieldsets(page: Page, professor, course_repo):
    """ The form of a section checks its fields while the professor types, which leaves collapsed
    the fieldsets with fields that are not valid; the box of a fieldset around a form of its own,
    the one of the assistants, does not warn of its empty field """
    assert course_repo
    section_id = support.add_section(app)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#settings')
    page.fill('#start_date', '')
    toggle_of(page, 'period').click()
    page.fill('#campus', 'Rodrigo Facio')
    expect(page.locator('#section_form [type="submit"]')).to_be_disabled()
    expect(page.locator('#start_date')).to_be_hidden()
    toggle_of(page, 'assistants').click()
    warning = '(title) => getComputedStyle(title, "::after").content'
    assert '\u26a0' in toggle_of(page, 'period').locator('.title').evaluate(warning)
    assert toggle_of(page, 'assistants').locator('.title').evaluate(warning) == 'none'

def test_fragment_and_errors_expand_their_fieldset(page: Page, professor, course_repo):
    """ A fieldset kept collapsed expands when the fragment of the URL goes to it, and when it has
    errors of the server """
    assert course_repo
    section_id = support.add_section(app)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#settings')
    toggle_of(page, 'assistants').click()
    expect(page.locator('#assistant_user')).to_be_hidden()
    page.goto('/')
    page.goto(f'/section/{section_id}#assistants')
    expect(page.locator('#assistant_user')).to_be_visible()
    page.goto('/user')
    page.fill('#password', 'not the password')
    page.fill('#new_password', 'a new password')
    page.fill('#confirm_password', 'a new password')
    toggle_of(page, 'password').click()
    with page.expect_navigation():
        page.click('#confirm_button')
    expect(page.locator('fieldset.password .field_error').first).to_be_visible()

def test_dropped_file_expands_its_fieldset(page: Page, admin):
    """ The fieldset of the file of users to import takes a file dropped on it while it is
    collapsed, and expands to show it """
    log_in(page, admin)
    page.goto('/admin/users')
    page.click('#import_users > summary')
    toggle_of(page, 'users_file').click()
    expect(page.locator('#users_file')).to_be_hidden()
    page.locator('fieldset.users_file').evaluate("""(fieldset) => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File(['username'], 'users.csv'));
      fieldset.dispatchEvent(new DragEvent('drop', { dataTransfer, cancelable: true }));
    }""")
    expect(page.locator('#users_file')).to_be_visible()
    expect(page.locator('#import_users button[type="submit"]')).to_be_enabled()
