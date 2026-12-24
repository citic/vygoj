""" The résumé of a user in a browser: its tab in the preferences, with the rows of its lists and
the question before losing the changes of the other tab, and its page, read and printed """
from playwright.sync_api import Page, expect

import conftest
from browser.helpers import log_in
from resumes.resume import Resume

app = conftest.app

def open_tab(page: Page):
    """ Open the Résumé tab of the preferences """
    page.goto('/user')
    page.click('#resume_tab')
    expect(page.locator('#resume')).to_be_visible()

def content_of(user) -> dict:
    """ Return the stored content of the résumé of the user """
    with app.app_context():
        return Resume.content_of(user.id)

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
    open_tab(page)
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
    page.click('#resume_form [type=submit]')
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
    page.click('#resume_form [type=submit]')
    expect(page.locator('#resume .field_error')).to_have_text('Write the role.')
    expect(page.locator('#experience-0-organization')).to_have_value('ACME')
    assert content_of(student) == {}
    # Those changes are not saved yet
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
    page.click('#resume_form [type=submit]')
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Résumé saved')
    assert len(texts) == 3
    assert content_of(student) == { 'address': 'San José' }
