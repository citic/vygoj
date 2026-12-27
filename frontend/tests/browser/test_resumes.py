""" The résumé of a user in a browser: its tab in the preferences, with the rows of its lists and
the question before losing the changes of the other tab, its page, read and printed, and its public
link """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from resumes.resume import Resume

app = conftest.app
SAVE = '#resume_form > .actions [type=submit]'

def open_tab(page: Page):
    """ Open the Résumé tab of the preferences. The script of the page shows the one of the URL """
    page.goto('/')
    page.goto('/user#resume')
    expect(page.locator('#resume')).to_be_visible()

def content_of(user) -> dict:
    """ Return the stored content of the résumé of the user """
    with app.app_context():
        return Resume.of_user(user.id).content

def answer_dialogs(page: Page) -> tuple:
    """ Answer the questions of the page with the last of the returned answers ([bool], accept or
    not), and return them and the texts of the questions """
    answers, texts = [False], []
    def answer(dialog):
        texts.append(dialog.type if dialog.type == 'beforeunload' else dialog.message)
        if answers[-1]:
            dialog.accept()
        else:
            dialog.dismiss()
    page.on('dialog', answer)
    return answers, texts

def test_write_and_read_the_resume(page: Page, student):
    """ The user adds and removes rows of the lists, saves the résumé, stays in its tab, and reads
    and prints it """
    log_in(page, student)
    page.goto('/user')
    wait_for(page, 'customElements.get("tab-control") !== undefined')
    page.click('#resume_tab')
    expect(page.locator('#resume')).to_be_visible()
    assert page.url.endswith('/user#resume')
    page.fill('#phones-0', '2511-0000')
    page.click('.phones .add_row')
    expect(page.locator('#phones-1')).to_be_focused()
    page.fill('#phones-1', '2511-1111')
    page.click('.phones .add_row')
    page.fill('#phones-2', '2511-2222')
    page.locator('.phones .remove').nth(1).click()
    page.fill('#education-0-title', 'Bachelor')
    page.select_option('#education-0-start_month', '3')
    page.fill('#education-0-start_year', '2015')
    page.click('fieldset.education .add_row')
    # The new row is a copy of the last one without its values
    expect(page.locator('#education-1-title')).to_have_value('')
    expect(page.locator('#education-1-start_month')).to_have_value('0')
    page.fill('#education-1-title', 'Master')
    page.fill('#education-1-start_year', '2020')
    page.click(SAVE)
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Résumé saved')
    expect(page.locator('#resume')).to_be_visible()
    assert content_of(student) == { 'phones': ['2511-0000', '2511-2222'], 'education': [
        { 'start_year': 2020, 'title': 'Master' },
        { 'start_year': 2015, 'start_month': 3, 'title': 'Bachelor' }] }
    page.click('#resume a[href="/user/resume"]')
    expect(page.locator('.resume h4')).to_have_text(['Master', 'Bachelor'])
    page.evaluate('window.print = () => { document.body.dataset.printed = "yes"; }')
    page.click('#print')
    assert page.evaluate('document.body.dataset.printed') == 'yes'
    # The paper has only the résumé
    page.emulate_media(media='print')
    for selector in ('.site_header', '.site_footer', '.page_actions'):
        expect(page.locator(selector)).to_be_hidden()
    expect(page.locator('.resume h2')).to_be_visible()

def test_courses_without_dates(page: Page, student, professor, course_repo): # pylint: disable=unused-argument
    """ The empty dates of a course without them keep their columns in the table, so the other cells
    stay below their headers, and take no room in the lines of a phone """
    section_id = support.add_section(app, duration='indefinite', weeks=None, year=0, term='')
    support.enroll(app, student, section_id)
    for user, table in ((professor, '.courses_taught'), (student, '.courses_taken')):
        log_in(page, user)
        page.set_viewport_size({ 'width': 1280, 'height': 760 })
        page.goto('/user/resume')
        headers = page.locator(f'{table} thead th')
        cells = page.locator(f'{table} tbody tr > *')
        expect(cells.first).to_have_text('')
        expect(cells).to_have_count(headers.count())
        for index in range(headers.count()):
            header, cell = headers.nth(index).bounding_box(), cells.nth(index).bounding_box()
            assert cell and (cell['x'], cell['width']) == (header['x'], header['width']), index
        page.set_viewport_size({ 'width': 375, 'height': 760 })
        expect(cells.first).to_be_hidden()
        page.context.clear_cookies()

def test_links_to_the_courses_taught(page: Page, student, professor, course_repo): # pylint: disable=unused-argument
    """ The link of a course taught opens its contents as the students of its section see them, and
    on paper it is a text as the others """
    support.add_section(app, number=1)
    section_id = support.add_section(app, number=2)
    support.enroll(app, student, section_id)
    log_in(page, professor)
    page.goto('/user/resume')
    link = page.locator('.courses_taught tbody a')
    def color(selector: str) -> str:
        return page.locator(selector).evaluate('element => getComputedStyle(element).color')
    title, cell = '.courses_taught tbody a', '.courses_taught tbody .course'
    assert color(title) != color(cell)
    page.emulate_media(media='print')
    assert color(title) == color(cell)
    page.emulate_media(media='screen')
    link.click()
    page.wait_for_url(f'**/course/CI0112?section={section_id}')
    expect(page.locator('.section_choice [aria-current="true"]')).to_have_text('002')
    expect(page.locator('.contents')).to_be_visible()

def test_rows_of_the_resume_are_bounded(page: Page, student):
    """ The page adds no more rows than the server takes, and the only row of a list empties """
    log_in(page, student)
    open_tab(page)
    add = page.locator('.emails .add_row')
    for _ in range(4):
        add.click()
    expect(add).to_be_disabled()
    page.locator('.emails .remove').first.click()
    expect(add).to_be_enabled()
    page.fill('#websites-0', 'https://example.com')
    page.click('.websites .remove')
    expect(page.locator('.websites .rows > li')).to_have_count(1)
    expect(page.locator('#websites-0')).to_have_value('')

def test_errors_of_the_resume(page: Page, student):
    """ A résumé with errors comes back in its tab, with its values """
    log_in(page, student)
    open_tab(page)
    page.fill('#experience-0-organization', 'ACME')
    page.click(SAVE)
    expect(page.locator('#resume .field_error')).to_have_text('Write the role.')
    expect(page.locator('#experience-0-organization')).to_have_value('ACME')
    assert content_of(student) == {}
    # Those changes are not saved yet. The server shows the tab, before the scripts of the page run
    expect(page.locator('.phones .add_row')).to_be_visible()
    answers, texts = answer_dialogs(page)
    page.click('#settings_tab')
    page.click('#confirm_button')
    assert len(texts) == 1 and 'not saved' in texts[0]
    answers.append(True)
    page.click('#confirm_button')
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Preferences updated')

def test_unsaved_changes(page: Page, student):
    """ The page asks before losing the changes of a tab, when the user sends the other one or
    leaves, and does not ask without changes, nor when it saves them """
    log_in(page, student)
    answers, texts = answer_dialogs(page)
    open_tab(page)
    page.fill('#address', 'San José')
    page.click('.phones .add_row')
    page.click('#settings_tab')
    page.click('#confirm_button')
    assert len(texts) == 1 and 'not saved' in texts[0]
    page.click('#reject_button')
    assert len(texts) == 2
    # Leaving the page asks with the question of the browser
    answers.append(True)
    page.click('.site_header .breadcrumbs a')
    page.wait_for_url('**/')
    assert texts[2:] == ['beforeunload']
    # A row that is added and removed changes nothing, and neither the preview of a change undone
    open_tab(page)
    page.click('.phones .add_row')
    page.click('#settings_tab')
    page.fill('#fullname', 'Ann Li')
    page.fill('#fullname', student.fullname)
    page.click('.site_header .breadcrumbs a')
    page.wait_for_url('**/')
    open_tab(page)
    page.fill('#address', 'San José')
    page.click(SAVE)
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Résumé saved')
    assert len(texts) == 3
    assert content_of(student) == { 'address': 'San José' }

def test_public_link(page: Page, student, browser):
    """ The user makes the public link, copies it, changes it after confirming, and disables it,
    and a visitor reads the résumé with it. Its buttons ask before losing the changes of the
    résumé, whose only button saves what the link shows too, and the page shows the link again
    after each button """
    log_in(page, student)
    answers, texts = answer_dialogs(page)
    open_tab(page)
    page.fill('#address', 'San José')
    page.check('#shows_contact')
    page.click('.link_actions [value=change]')
    assert len(texts) == 1 and 'not saved' in texts[0]
    expect(page.locator('#resume').get_by_role('button', name='Save')).to_have_count(1)
    page.click(SAVE)
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Résumé saved')
    page.click('.link_actions [value=change]')
    field = page.locator('#resume_link')
    expect(field).to_be_in_viewport()
    expect(page.locator('#shows_contact')).to_be_checked()
    link = field.input_value()
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    page.click('.copy_link')
    expect(page.locator('.copy_link')).to_have_attribute('aria-label', 'Copied')
    assert page.evaluate('navigator.clipboard.readText()') == link
    # A visitor, without the session of the user
    context = browser.new_context(ignore_https_errors=True)
    visitor = context.new_page()
    visitor.goto(link)
    expect(visitor.locator('.resume h2')).to_have_text(student.fullname)
    expect(visitor.locator('.resume .address')).to_have_text('San José')
    expect(visitor.locator('#print')).to_be_visible()
    expect(visitor.locator('.page_actions a')).to_have_count(0)
    # The question of the button that changes the link, refused and accepted
    page.click('.link_actions [value=change]')
    assert len(texts) == 2 and 'stop working' in texts[1]
    expect(field).to_have_value(link)
    answers.append(True)
    page.click('.link_actions [value=change]')
    expect(field).not_to_have_value(link)
    assert visitor.goto(link).status == 404
    page.click('.link_actions [value=disable]')
    expect(field).to_have_count(0)
    context.close()

def test_enter_saves_and_makes_no_link(page: Page, student):
    """ Enter in a field of the résumé saves it, with whom the user shares it, and never presses the
    button that makes the public link, which is before the one that saves """
    log_in(page, student)
    open_tab(page)
    page.get_by_label('Staff members').check()
    page.fill('#phones-0', '2511-0000')
    page.press('#phones-0', 'Enter')
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Résumé saved')
    expect(page.get_by_label('Staff members')).to_be_checked()
    expect(page.locator('#resume_link')).to_have_count(0)
    with app.app_context():
        resume = Resume.of_user(student.id)
        assert (resume.shared_roles, resume.public_guid) == (['staff'], None)

def test_disable_the_link_of_a_form_with_errors(page: Page, student):
    """ The user disables the link though a field of the résumé has an error, after confirming that
    their changes are lost """
    log_in(page, student)
    answers, texts = answer_dialogs(page)
    answers.append(True)
    open_tab(page)
    page.click('.link_actions [value=change]')
    expect(page.locator('#resume_link')).to_have_count(1)
    page.fill('#phones-0', 'call me')
    page.click(SAVE)
    expect(page.locator('.phones .field_error')).to_be_visible()
    # The server shows the tab, and the script that asks about the changes, this button
    expect(page.locator('.copy_link')).to_be_visible()
    page.click('.link_actions [value=disable]')
    expect(page.locator('#resume_link')).to_have_count(0)
    assert len(texts) == 2 and 'not saved' in texts[1]
    with app.app_context():
        assert Resume.of_user(student.id).public_guid is None
