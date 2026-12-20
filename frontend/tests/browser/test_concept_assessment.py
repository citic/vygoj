""" Assessment of the concepts of a student by the professor of their section in a browser: the
levels that the professor types move to the next field and save themselves, the row tells that
they were saved, and the achievement and the total row change; the notes save themselves when the
field is left; after an assessment closes, [+] opens a new one, which shows the levels of the
earlier one as placeholders, and the dates of the history show the earlier assessment, read only;
and the search filters the concepts. The server side is in test_concept_assessment.py """
import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from test_concept_assessment import age_assessments, assessments
from browser.helpers import log_in

app = conftest.app

@pytest.fixture(name='row')
def fixture_row(page: Page, professor, student, course_repo) -> Locator:
    """ The page of the student enrolled in a section of the sample course, opened by its
    professor. Return the row of the concept addition """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}')
    return page.locator('tr[data-concept="addition"]')

def fields_of(row: Locator) -> dict:
    """ Return the fields of the assessment of the row by their names """
    return { name: row.locator(f'[name="{name}"]')
        for name in ('explains', 'applies', 'transfers', 'student_notes') }

def test_assessment_of_a_concept(page: Page, row: Locator):
    """ Typed levels move to the next field and save themselves, which the row tells, and the
    achievement and the total row change; a note saves when its field is left; the search shows
    the concepts of a topic and the topics that hold it """
    fields = fields_of(row)
    fields['explains'].click()
    page.keyboard.type('3')
    expect(fields['applies']).to_be_focused()
    page.keyboard.type('2')
    expect(fields['transfers']).to_be_focused()
    expect(row.locator('.achievement')).to_have_text('57%')
    expect(row.locator('.save_status')).to_have_text('Saved')
    expect(page.locator('tfoot .achievement')).to_have_text('14.17%')
    expect(row.locator('.history option')).to_have_count(1)
    fields['student_notes'].fill('Use examples')
    expect(row.locator('.save_status')).to_have_text('Not saved')
    fields['student_notes'].press('Tab')
    expect(row.locator('.save_status')).to_have_text('Saved')
    assert assessments() == [('addition', 3, 2, None, 'Use examples')]
    page.fill('#concepts_search', 'files')
    expect(page.locator('tr[data-concept="cursor"]')).to_be_visible()
    expect(row).to_be_hidden()
    expect(page.locator('tr.topic:visible')).to_have_count(2)
    page.fill('#concepts_search', 'nothing like this')
    expect(page.locator('tr.concept:visible')).to_have_count(0)
    expect(page.locator('#concepts_empty')).to_be_visible()
    page.fill('#concepts_search', '')
    expect(page.locator('tr.concept:visible')).to_have_count(3)
    expect(page.locator('#concepts_empty')).to_be_hidden()

def test_new_assessments(page: Page, row: Locator):
    """ After an assessment closed, [+] opens a new one, empty, with the earlier levels as
    placeholders; the dates of the history show the earlier assessment read only, and the last
    one again as it was """
    fields = fields_of(row)
    fields['explains'].fill('3')
    fields['student_notes'].fill('Use examples')
    fields['student_notes'].press('Tab')
    expect(row.locator('.save_status')).to_have_text('Saved')
    age_assessments(121)
    page.reload()
    expect(fields['explains']).to_be_disabled()
    row.locator('.new_assessment').click()
    expect(fields['explains']).to_be_enabled()
    expect(fields['explains']).to_have_value('')
    expect(fields['explains']).to_have_attribute('placeholder', '3')
    expect(fields['student_notes']).to_have_value('')
    expect(row.locator('.new_assessment')).to_be_hidden()
    expect(row.locator('.history option')).to_have_count(2)
    fields['explains'].fill('1')
    fields['explains'].press('Tab')
    expect(row.locator('.achievement')).to_have_text('10%')
    expect(row.locator('.save_status')).to_have_text('Saved')
    row.locator('.history').select_option(index=1)
    expect(fields['explains']).to_have_value('3')
    expect(fields['student_notes']).to_have_value('Use examples')
    expect(fields['explains']).to_be_disabled()
    row.locator('.history').select_option(index=0)
    expect(fields['explains']).to_have_value('1')
    expect(fields['explains']).to_be_enabled()
    assert assessments() == [('addition', 3, None, None, 'Use examples'),
        ('addition', 1, None, None, '')]
