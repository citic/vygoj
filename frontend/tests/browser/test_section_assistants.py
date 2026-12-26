""" The assistants of a section in a browser: the professor adds and removes them in the Settings
tab of its page, which asks before losing the changes of its form, and the assistant chooses in
their résumé the sections that it shows """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from browser.test_resumes import answer_dialogs, open_tab
from courses.section_assistant import SectionAssistant

app = conftest.app
MESSAGES = '.flash_messages:not([hidden])'

def open_settings(page: Page, section_id: int):
    """ Open the assistants of the section, inside its Settings tab """
    page.goto('/')
    page.goto(f'/section/{section_id}#assistants')
    expect(page.locator('#assistants')).to_be_visible()
    wait_for(page, 'document.querySelector("#section_form .cancel") !== null')

def test_add_and_remove(page: Page, professor, student, course_repo): # pylint: disable=unused-argument
    """ The professor adds an assistant, stays in the tab, and removes them after a question """
    section_id = support.add_section(app)
    answers, texts = answer_dialogs(page)
    log_in(page, professor)
    open_settings(page, section_id)
    page.fill('#assistant_user', student.username)
    page.click('.add_assistant button')
    expect(page.locator(MESSAGES)).to_contain_text('is an assistant of the section')
    expect(page.locator('#settings_tab')).to_have_attribute('aria-selected', 'true')
    expect(page.locator('.assistants li')).to_contain_text(student.username)
    assert not texts
    page.click('.assistants li button')
    assert len(texts) == 1 and 'Remove' in texts[0]
    assert support.count(app, SectionAssistant) == 1
    answers.append(True)
    page.click('.assistants li button')
    expect(page.locator(MESSAGES)).to_contain_text('is not an assistant')
    expect(page.locator('.assistants li')).to_have_count(0)

def test_unsaved_changes(page: Page, professor, student, course_repo): # pylint: disable=unused-argument
    """ Adding an assistant asks before losing the changes of the form of the section """
    section_id = support.add_section(app)
    answers, texts = answer_dialogs(page)
    log_in(page, professor)
    open_settings(page, section_id)
    page.fill('#section_form [name=campus]', 'Sede Central')
    page.fill('#assistant_user', student.username)
    page.click('.add_assistant button')
    assert len(texts) == 1
    expect(page.locator('#section_form [name=campus]')).to_have_value('Sede Central')
    assert support.count(app, SectionAssistant) == 0
    answers.append(True)
    page.click('.add_assistant button')
    expect(page.locator('.assistants li')).to_have_count(1)

def test_choose_the_ones_of_the_resume(page: Page, professor, student, course_repo): # pylint: disable=unused-argument
    """ The assistant unmarks a section in the Résumé tab, whose page does not show it anymore """
    section_id = support.add_section(app)
    log_in(page, professor)
    open_settings(page, section_id)
    page.fill('#assistant_user', student.username)
    page.click('.add_assistant button')
    expect(page.locator('.assistants li')).to_have_count(1)
    page.context.clear_cookies()
    log_in(page, student)
    page.goto('/user/resume')
    expect(page.locator('.resume')).to_contain_text('Course assistant')
    open_tab(page)
    box = page.get_by_role('checkbox', name='Programming I, section 001')
    expect(box).to_be_checked()
    box.uncheck()
    page.click('#resume_form > .actions [type=submit]')
    expect(page.locator(MESSAGES)).to_contain_text('Résumé saved')
    expect(page.get_by_role('checkbox', name='Programming I, section 001')).not_to_be_checked()
    page.goto('/user/resume')
    expect(page.locator('.resume')).to_be_visible()
    expect(page.locator('.resume')).not_to_contain_text('Course assistant')
