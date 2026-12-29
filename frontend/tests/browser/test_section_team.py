""" The settings and the assessment that the sections of a teaching team share in a browser (#176):
who coordinates the course changes them once for all the sections, from the page of one that they do
not teach, the professor of a section only reads them, but its password, and the pages fit in the
width of a phone """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in
from courses.assessment_scheme import AssessmentScheme
from courses.course_section import CourseSection
from db import db

app = conftest.app
MESSAGES = '.flash_messages:not([hidden])'
SAVE = '#section_form input[type="submit"]'

@pytest.fixture(name='people')
def fixture_people(make_user, professor, course_repo) -> dict:
    """ The sections of support.add_team_sections(), 1 of ann, and 2 and 3 of bob, which prof, who
    has the sample course, coordinates """
    assert course_repo
    people = { 'prof': professor, **{ name: make_user(name, fullname=f'{name.title()} Mora',
        roles=('professor',)) for name in ('ann', 'bob') } }
    support.add_team_sections(app, professor, people['ann'], people['bob'])
    return people

def stored(name: str) -> list:
    """ Return the values of the field of the sections, by their numbers """
    with app.app_context():
        return list(db.session.scalars(db.select(getattr(CourseSection, name))
            .order_by(CourseSection.number)))

def test_coordinator(page: Page, people, course_repo):
    """ The coordinator opens a section from their list, whose page only has the settings, without
    its password, and the assessment, saves them in all the sections, with the estimated end in the
    ones of the same period, and later updates all of them at once """
    log_in(page, people['prof'])
    page.goto('/#coordinated_courses')
    panel = page.locator('#coordinated_courses')
    expect(panel.locator('td.professors')).to_have_text(['Ann Mora', 'Bob Mora', 'Bob Mora'])
    panel.locator('a.edit').first.click()
    page.wait_for_url('**/section/1#settings')
    expect(page.locator('.section_tabs [role="tab"]')).to_have_text(['Settings', 'Assessment'])
    expect(page.locator('.section_page .section_choice .section')).to_have_text(
        ['001', '002', '003'])
    expect(page.locator('#password, .show_password, #assistants')).to_have_count(0)
    expect(page.locator('#share_period')).to_be_checked()
    expect(page.locator('#end_date')).not_to_have_value('')
    page.select_option('#course_id', label='prof/courses')
    page.fill('#weeks', '15')
    page.click(SAVE)
    page.wait_for_url('**/#coordinated_courses')
    expect(page.locator(MESSAGES)).to_contain_text('Sections 001, 002, 003 of')
    assert stored('course_id') == [1, 1, 1] and stored('weeks') == [15, 15, 16]
    assert stored('configured') == [True, True, False]
    # The update asks first, and tells how many sections it changes
    commit = course_repo.commit({ 'readme.md': 'New' })
    page.goto('/section/3')
    questions = answer_confirmations(page)
    page.click('form.update button')
    page.click('form.update button')
    expect(page.locator(MESSAGES)).to_contain_text('Sections 001, 002, 003 of')
    assert 'Update the 3 sections' in questions[0] and stored('commit') == [commit] * 3

def test_professor(page: Page, people):
    """ The professor of a section only writes in the field of its password, which the form saves,
    and leaving it asks first only if the password changed """
    log_in(page, people['ann'])
    page.goto('/section/1#settings')
    expect(page.locator('#settings .team_note')).to_contain_text('coordinates CI0112')
    fields = page.locator('#section_form fieldset :is(input:not([type="hidden"]), select)')
    assert fields.count() > 10
    assert fields.evaluate_all('(fields) => fields.filter((field) => field.id !== "unit_ids"'
        ' && !field.disabled && !field.readOnly).map((field) => field.id)') == ['password']
    questions = answer_confirmations(page)
    page.fill('#password', 'secret')
    page.click('#section_form .cancel')
    assert len(questions) == 1
    page.click('.show_password')
    expect(page.locator('#password')).to_have_attribute('type', 'text')
    page.click(SAVE)
    page.wait_for_url('**/#taught_courses')
    assert stored('password') == ['secret', None, None]
    expect(page.locator('#taught_courses .update, #taught_courses .delete')).to_have_count(0)
    page.goto('/section/1#settings')
    page.click('#section_form .cancel')
    page.wait_for_url('**/')
    assert len(questions) == 1

def test_assessment(page: Page, people):
    """ The coordinator applies the assessment of a section, as it is, to the ones that have others,
    after a question, and then only what they change; the professor of a section reads it, without
    buttons, with the totals """
    log_in(page, people['prof'])
    page.goto('/section/1#assessment')
    form, apply = page.locator('#assessment_form'), page.locator('#assessment_form .actions input')
    # The sections have no repo, so the components of their assessment are the ones that they add
    expect(apply).to_be_disabled()
    form.locator('.add_component').click()
    page.fill('#components-2-name', 'Quizzes')
    page.fill('#components-2-task_count', '3')
    page.fill('#components-2-weight', '100')
    questions = answer_confirmations(page)
    apply.click()
    apply.click()
    expect(page.locator(MESSAGES)).to_contain_text('Assessment of sections 001, 002, 003 of')
    assert len(questions) == 2 and 'Replace the assessments of sections 002, 003' in questions[0]
    assert len(set(stored('assessment_scheme_id'))) == 1
    expect(page.locator('.other_assessments')).to_have_count(0)
    expect(apply).to_be_disabled()
    page.fill('#components-2-task_count', '4')
    apply.click()
    expect(page.locator(MESSAGES)).to_contain_text('Assessment of sections 001, 002, 003 of')
    assert len(questions) == 2
    # Another assessment in a section enables the button without changes
    with app.app_context():
        db.session.get(CourseSection, 3).assessment_scheme = AssessmentScheme(weights=())
        db.session.commit()
    page.reload()
    expect(page.locator('.other_assessments')).to_contain_text('Section 003 still has')
    expect(apply).to_be_enabled()
    page.context.clear_cookies()
    log_in(page, people['ann'])
    page.goto('/section/1#assessment')
    expect(page.locator('#assessment .team_note')).to_contain_text('only they change')
    expect(form.locator('#components-2-name')).to_have_value('Quizzes')
    expect(form.locator('#components-2-name')).to_be_disabled()
    expect(form.locator('tfoot .task_total')).to_have_text('4')
    expect(form.locator('.components_table button:visible, .copy:visible, .actions')) \
        .to_have_count(0)

@pytest.mark.parametrize('width', [1280, 375])
def test_pages_fit(page: Page, people, width):
    """ The list and the page of a section fit in the width of the window for both """
    page.set_viewport_size({ 'width': width, 'height': 800 })
    for name, home in (('prof', '/#coordinated_courses'), ('ann', '/#taught_courses')):
        page.context.clear_cookies()
        log_in(page, people[name])
        for path in (home, '/section/1#settings', '/section/1#assessment'):
            page.goto(path)
            assert page.evaluate('document.documentElement.scrollWidth') <= width, (name, path)
