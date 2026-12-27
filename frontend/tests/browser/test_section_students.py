""" The Students tab of a section in a browser: the professor adds students from a file dropped on
the form and from cells pasted from a spreadsheet, filters them, and withdraws them, which asks
before losing the changes of the settings """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from browser.test_resumes import answer_dialogs
from test_user_activity import add_activity
from courses.course_section import Enrollment
from courses.section_invitation import SectionInvitation
from resumes.resume import Resume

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
    # They stay in the table, without actions
    expect(page.locator('.student[data-status=withdrawn] .status')).to_contain_text('Withdrawn')
    expect(page.locator('.student[data-status=withdrawn] .actions button')).to_have_count(0)

def test_hide_who_withdrew(page: Page, professor, make_user, course_repo): # pylint: disable=unused-argument
    """ The professor hides and shows the students who withdrew, in gray, and the page remembers it.
    The filter goes on meanwhile """
    section_id = support.add_section(app)
    for name in ('ana', 'bob'):
        support.enroll(app, make_user(name), section_id)
    with app.app_context():
        conftest.db.session.scalars(conftest.db.select(Enrollment)
            .order_by(Enrollment.id.desc())).first().withdraw(by_themselves=True)
        conftest.db.session.commit()
    log_in(page, professor)
    page.goto(f'/section/{section_id}#students')
    names = page.locator('.student:visible .fullname')
    button = page.locator('#show_withdrawn')
    expect(names).to_have_text(['Ana', 'Bob'])
    expect(button).to_contain_text('Withdrawn (1)')
    expect(button).to_have_attribute('aria-pressed', 'true')
    ana, bob = (page.locator('.student', has_text=name).locator('.email')
        for name in ('Ana', 'Bob'))
    background = 'cell => getComputedStyle(cell).backgroundColor'
    assert ana.evaluate(background) != bob.evaluate(background)
    button.click()
    expect(names).to_have_text(['Ana'])
    expect(button).to_have_attribute('aria-pressed', 'false')
    page.fill('#students_search', 'bob')
    expect(page.locator('#students_empty')).to_be_visible()
    page.reload()
    expect(names).to_have_text(['Ana'])
    button.click()
    expect(names).to_have_text(['Ana', 'Bob'])
    page.reload()
    expect(names).to_have_text(['Ana', 'Bob'])

def test_sort_by_last_activity(page: Page, professor, make_user, course_repo): # pylint: disable=unused-argument
    """ The professor sorts the students by their last activity, first the ones who are more likely
    to have left the course, and by their name again. The pending ones, who have none, are always
    the last ones, and the filter goes on """
    section_id = support.add_section(app, manual_enroll=True)
    for name, days_before in (('ana', 3), ('bob', None), ('eva', 40), ('leo', 0)):
        user = make_user(name)
        support.enroll(app, user, section_id)
        if days_before is not None:
            add_activity(user, days_before, '2026b00001', visits=1)
    with app.app_context():
        conftest.db.session.add(SectionInvitation(section_id=section_id, email='cid@example.com',
            fullname='Cid'))
        conftest.db.session.commit()
    log_in(page, professor)
    open_students(page, section_id)
    names, header = page.locator('.student .fullname'), page.locator('th.last_active')
    expect(names).to_have_text(['Ana', 'Bob', 'Cid', 'Eva', 'Leo'])
    header.get_by_role('button').click()
    expect(names).to_have_text(['Bob', 'Eva', 'Ana', 'Leo', 'Cid'])
    expect(header).to_have_attribute('aria-sort', 'ascending')
    expect(page.locator('td.last_active')).to_have_text(['never', '40 days ago', '3 days ago',
        'today', ''])
    page.fill('#students_search', 'enrolled')
    header.get_by_role('button').click()
    expect(page.locator('.student:visible .fullname')).to_have_text(['Leo', 'Ana', 'Eva', 'Bob'])
    expect(page.locator('[aria-sort]')).to_have_count(1)
    page.click('#students .clear')
    page.get_by_role('button', name='Name', exact=True).click()
    expect(names).to_have_text(['Ana', 'Bob', 'Cid', 'Eva', 'Leo'])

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

def test_profile_of_a_student(page: Page, professor, student, course_repo): # pylint: disable=unused-argument
    """ The name of a student opens their Profile tab, whose résumé goes back to it, and the link
    to the section goes back to its students. The other tabs go back to theirs """
    section_id = support.add_section(app, manual_enroll=True)
    support.enroll(app, student, section_id)
    add_activity(student, 3, '2026b00001', visits=2)
    with app.app_context():
        Resume.store_sharing(student.id, shared_roles=['professor'])
        conftest.db.session.commit()
    log_in(page, professor)
    open_students(page, section_id)
    page.locator('.student .fullname a').click()
    page.wait_for_url(f'**/section/{section_id}/student/{student.id}#profile')
    expect(page.locator('#profile .activity_chart')).to_be_visible()
    expect(page.locator('#exercises')).to_be_hidden()
    page.locator('#profile').get_by_role('link', name='Résumé').click()
    expect(page.locator('main.resume')).to_be_visible()
    page.locator('.breadcrumbs a', has_text=student.username).click()
    expect(page.locator('#profile')).to_be_visible()
    page.locator('.breadcrumbs a', has_text='2026b00001').click()
    page.wait_for_url(f'**/section/{section_id}#students')
    expect(page.locator('#students')).to_be_visible()
    page.locator('.student .fullname a').click()
    # The tabs work once their script shows the one of the URL
    expect(page.locator('#profile')).to_be_visible()
    page.click('#concepts_tab')
    expect(page.locator('#concepts')).to_be_visible()
    page.locator('.breadcrumbs a', has_text='2026b00001').click()
    page.wait_for_url(f'**/section/{section_id}#concepts')
