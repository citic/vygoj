""" The Students tab of a section in a browser: the professor adds students from a file dropped on
the form and from cells pasted from a spreadsheet, filters them, and withdraws them, which asks
before losing the changes of the settings """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from browser.test_resumes import answer_dialogs
from courses.course_section import Enrollment
from courses.section_invitation import SectionInvitation

app = conftest.app
ADD = '.add_students button[type=submit]'
MESSAGES = '.flash_messages:not([hidden])'

def open_students(page: Page, section_id: int):
    """ Open the Students tab of the section, with its scripts working """
    page.goto(f'/section/{section_id}#students')
    expect(page.locator('#students')).to_be_visible()
    wait_for(page, f'document.querySelector("{ADD}").disabled')

def drop_file(page: Page, text: str):
    """ Drop a CSV file with the text on the form """
    page.locator('.students_file').evaluate("""(fieldset, text) => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(new File([text], 'list.csv'));
      fieldset.dispatchEvent(new DragEvent('drop', { dataTransfer, bubbles: true }));
    }""", text)

def test_add_filter_and_withdraw(page: Page, professor, make_user, course_repo): # pylint: disable=unused-argument
    """ The professor adds students from a file and a text, stays in the tab with the result, finds
    some with the filter, and withdraws them after a question """
    make_user('bob', email='bob@example.com')
    section_id = support.add_section(app, manual_enroll=True)
    answers, texts = answer_dialogs(page)
    log_in(page, professor)
    open_students(page, section_id)
    drop_file(page, 'nombre,correo,tipo matricula\nMORA ANA,ana@example.com,Inclusión\n')
    expect(page.locator(ADD)).to_be_enabled()
    page.fill('#students_emails', 'email\tname\nbob@example.com\tBob\nmistyped@exmple.com\t')
    page.click(ADD)
    expect(page.locator('.table_report .result')).to_have_text(['Invited', 'Enrolled', 'Invited'])
    expect(page.locator('#students_tab')).to_have_attribute('aria-selected', 'true')
    expect(page.locator('#students_table .student')).to_have_count(3)
    page.fill('#students_search', 'pending INCLUSION')
    expect(page.locator('#students_table .student:visible')).to_have_count(1)
    expect(page.locator('#students_table .student:visible')).to_contain_text('Mora Ana')
    page.fill('#students_search', 'nobody')
    expect(page.locator('#students_empty')).to_be_visible()
    page.click('#students .clear')
    expect(page.locator('#students_table .student:visible')).to_have_count(3)
    expect(page.locator('#students_table thead .date')).to_have_attribute('title',
        'Date of enrollment, or of the invitation of a pending student')
    expect(page.locator('.student .actions button')).to_have_text(['delete'] * 3)
    mistyped = page.locator('.student', has_text='mistyped@exmple.com')
    mistyped.get_by_role('button').click()
    assert len(texts) == 1 and 'mistyped@exmple.com' in texts[0]
    assert support.count(app, SectionInvitation) == 2
    answers.append(True)
    mistyped.get_by_role('button').click()
    expect(page.locator(MESSAGES)).to_contain_text('was withdrawn')
    expect(page.locator('#students_tab')).to_have_attribute('aria-selected', 'true')
    page.locator('.student', has_text='bob@example.com').get_by_role('button').click()
    expect(page.locator(MESSAGES)).to_contain_text('is not a student of the section anymore')
    assert 'grades and solutions are kept' in texts[-1]
    assert support.count(app, Enrollment) == 0

def test_add_button_and_unsaved_settings(page: Page, professor, course_repo): # pylint: disable=unused-argument
    """ Add works only with a file or a text, and asks before losing the changes of the settings """
    section_id = support.add_section(app, manual_enroll=True)
    answers, texts = answer_dialogs(page)
    log_in(page, professor)
    open_students(page, section_id)
    page.fill('#students_emails', '  ')
    expect(page.locator(ADD)).to_be_disabled()
    page.click('#settings_tab')
    page.fill('#section_form [name=campus]', 'Sede Central')
    page.click('#students_tab')
    page.fill('#students_emails', 'ana@example.com')
    page.click(ADD)
    assert len(texts) == 1 and support.count(app, SectionInvitation) == 0
    expect(page.locator('#students_emails')).to_have_value('ana@example.com')
    answers.append(True)
    page.click(ADD)
    expect(page.locator('.table_report .result')).to_have_text(['Invited'])
