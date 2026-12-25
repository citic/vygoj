""" The work of a student who takes an indefinite section and the one of a term at once in a browser
(#244): the notice of the pages of problems, a run and an answer that count in both sections, and
the ones of a tab that shows the section that the student left. The rules are in
../test_work_in_both_sections.py """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import editor_code, log_in, set_editor_code
from test_page_questions import QUIZ, commit_page, needs_asciidoctor
from db import db
from pages.answer import Answer
from users import Progress

app = conftest.app
CODES = [support.OPEN_CODE, support.TERM_CODE]

def section_codes(model) -> list:
    """ Return the codes of the sections of the rows of the table of the model, in order """
    with app.app_context():
        return sorted(db.session.scalars(db.select(model.section_code)))

def enter(page: Page, number: str):
    """ Enter the section of the number from the page of the course """
    page.goto('/course/CI0112')
    page.locator('.section_choice').get_by_role('button', name=number).click()
    expect(page.locator('.section_choice [aria-current="true"]')).to_have_text(number)

@pytest.mark.browser_errors
@pytest.mark.parametrize('width', [1280, 375])
def test_run_in_both_sections(page: Page, student, both_sections, backend, width):
    """ The problem tells that it counts in the other section, a run goes to both, and the page of
    the other section shows the same code. A tab that shows the section that the student left does
    not run, and works again once it is reloaded """
    assert both_sections
    page.set_viewport_size({ 'width': width, 'height': 760 })
    log_in(page, student)
    page.goto('/problem/CI0112/sum')
    notice = page.locator('.other_section')
    expect(notice).to_contain_text('What you solve here also counts in section 900.')
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    editor_code(page)
    set_editor_code(page, 'int main() { return 3; }')
    page.locator('#run_button').click()
    expect(page.locator('#passed_test_count')).to_have_text('2')
    assert section_codes(Progress) == CODES
    # The student enters the other section in another tab
    other = page.context.new_page()
    enter(other, '900')
    other.goto('/problem/CI0112/sum')
    expect(other.locator('.other_section')).to_contain_text('also counts in section 001.')
    assert editor_code(other) == 'int main() { return 3; }'
    page.locator('#save_button').click()
    expect(page.get_by_text('You entered another section of this course')).to_be_visible()
    page.reload()
    expect(notice).to_contain_text('also counts in section 001.')
    assert len(backend.submissions) == 1

@needs_asciidoctor
@pytest.mark.browser_errors
def test_answer_in_both_sections(page: Page, student, course_repo):
    """ An answer counts in both sections, and one of a tab that shows the section that the student
    left is rejected """
    commit_page(course_repo, 'quiz', QUIZ)
    for fields in (support.OPEN_SECTION, support.TERM_SECTION):
        support.enroll(app, student, support.add_section(app, **fields))
    log_in(page, student)
    page.goto('/page/CI0112/quiz')
    question = page.locator('#question_cursor_count')
    question.get_by_text('Two').click()
    question.locator('button[type="submit"]').click()
    expect(question).to_have_attribute('data-status', 'solved')
    assert section_codes(Answer) == CODES
    other = page.context.new_page()
    enter(other, '900')
    question = page.locator('#question_rewind')
    question.get_by_text('ftell').click()
    question.get_by_text('stdio.h').click()
    question.locator('button[type="submit"]').click()
    expect(question.locator('footer > output')).to_contain_text('You entered another section')
    assert section_codes(Answer) == CODES
