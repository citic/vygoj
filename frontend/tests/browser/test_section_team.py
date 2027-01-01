""" The settings and the assessment that the sections of a teaching team share in a browser (#176):
who coordinates the course changes them once for all the sections, from the page of one that they do
not teach, the professor of a section only reads them, but its password, and the pages fit in the
width of a phone """
import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in
from courses.assessment_scheme import AssessmentScheme
from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
from db import db
from units.academic_unit import AcademicUnit
from users import Progress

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
    expect(page.locator('.section_tabs [role="tab"]')).to_have_text(
        ['Settings', 'Assessment', 'Letter'])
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
    """ The professor of a section of a career changes nothing in its form, which has no Save. The
    one of a complementary course only writes in the field of its password, which the form saves,
    and leaving it asks first only if the password changed """
    editable = ('(fields) => fields.filter((field) => !field.disabled && !field.readOnly)'
        '.map((field) => field.id)')
    log_in(page, people['ann'])
    page.goto('/section/1#settings')
    expect(page.locator('#settings .team_note')).to_contain_text('coordinates CI0112')
    fields = page.locator('#section_form fieldset :is(input:not([type="hidden"]), select)')
    assert fields.count() > 5 and fields.evaluate_all(editable) == []
    expect(page.locator(SAVE)).to_have_count(0)
    support.open_team_sections(app)
    page.reload()
    expect(page.locator(SAVE)).to_be_visible()
    assert fields.evaluate_all(editable) == ['password']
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

def fill_component(row: Locator, name: str, task_count: int, weight: int):
    """ Write a component of tasks in its row of the table of a scheme """
    row.locator('.name input').fill(name)
    row.locator('.task_count input').fill(str(task_count))
    row.locator('.weight input').fill(str(weight))

def leave_quizzes_out(page: Page):
    """ The coordinator applies an assessment with exams and quizzes, and leaves the quizzes to the
    professors of each section, in the page of the section 1 """
    page.goto('/section/1#assessment')
    form, apply = page.locator('#assessment_form'), page.locator('#assessment_form .actions input')
    rows = form.locator('fieldset.components tbody tr:visible')
    form.locator('.add_component').click()
    fill_component(rows.first, 'Exams', 2, 70)
    rows.first.locator('.add').click()
    fill_component(rows.nth(1), 'Quizzes', 5, 30)
    boxes = rows.locator('.in_team input')
    expect(boxes).to_have_count(2)
    expect(boxes.nth(1)).to_be_checked()
    boxes.nth(1).uncheck()
    # The first question is cancelled (answer_confirmations())
    apply.click()
    apply.click()
    expect(page.locator(MESSAGES)).to_contain_text('Assessment of sections 001, 002, 003 of')
    expect(boxes.first).to_be_checked()
    expect(boxes.nth(1)).not_to_be_checked()
    expect(apply).to_be_disabled()

def test_component_out_of_the_team(page: Page, people):
    """ The coordinator unchecks the box of a component, and the professor of a section breaks it
    down in its own way, in a scheme whose components have no box, and later goes back to the one
    of the team, after a question """
    questions = answer_confirmations(page)
    log_in(page, people['prof'])
    leave_quizzes_out(page)
    page.context.clear_cookies()
    log_in(page, people['ann'])
    page.goto('/section/1#assessment')
    form, apply = page.locator('#assessment_form'), page.locator('#assessment_form .actions input')
    change = page.locator('.open_components .breakdown_change')
    expect(change).to_have_count(1)
    expect(change).to_contain_text('Quizzes (30%) is out of the team')
    expect(apply).to_have_count(0)
    change.get_by_role('button', name='Change it in this section').click()
    expect(page.locator(MESSAGES)).to_contain_text('has its own breakdown of Quizzes now')
    own = form.locator('fieldset.scheme:not(.components)')
    rows = own.locator('tbody tr')
    expect(page.locator('#components-3-weight')).to_be_disabled()
    expect(apply).to_be_disabled()
    rows.first.locator('.add').click()
    fill_component(rows.nth(1), 'Reading', 4, 40)
    expect(own.locator('.in_team')).to_have_count(0)
    expect(apply).to_be_disabled()
    rows.first.locator('.weight input').fill('60')
    # The tasks of the component in the scheme of the sections are the ones of its breakdown
    expect(form.locator('tr:has(#components-3-name) .task_total')).to_have_text('9')
    expect(own.locator('legend .title')).to_have_text('Scheme of Quizzes in section 001')
    apply.click()
    expect(page.locator(MESSAGES)).to_contain_text('Assessment of section 001 of')
    expect(rows).to_have_count(2)
    change.get_by_role('button', name='Use the one of the team').click()
    expect(page.locator(MESSAGES)).to_contain_text('has the breakdown of the team for Quizzes')
    assert 'Use the breakdown of the team for Quizzes?' in questions[-1]
    expect(own).to_have_count(0)
    expect(page.locator('#components-3-task_count')).to_have_value('5')

@pytest.mark.browser_errors
def test_section_out_of_the_team(page: Page, people, admin, course_repo):
    """ The box of the form of a section takes it out of the team, which both views tell, and puts
    it again in the team after a question, or the form shows why it cannot return """
    assert course_repo and people
    with app.app_context():
        db.session.get(CourseSection, 2).configured = True
        db.session.get(CourseSection, 2).cost = 20
        db.session.commit()
    log_in(page, admin)
    page.goto('/unit/2?offer=1#offer')
    row, form = page.locator('#offered_section_1'), page.locator('.floating_form')
    mark, box = row.locator('.out_of_team'), form.locator('[name="in_team"]')
    edit, save = row.locator('.open_form'), form.locator('[type="submit"]')
    edit.click()
    expect(box).to_be_checked()
    form.get_by_label('In the teaching team').uncheck()
    save.click()
    expect(mark).to_have_text('Out of the teaching team')
    assert stored('in_team') == [False, True, True]
    questions = answer_confirmations(page)
    edit.click()
    expect(box).not_to_be_checked()
    box.check()
    with page.expect_event('dialog'):
        save.click()
    expect(form).to_have_js_property('ariaBusy', 'false')
    save.click()
    expect(mark).to_have_count(0)
    assert len(questions) == 2 and questions[0].startswith('Section 001 of CI-0112 returns')
    assert stored('in_team') == [True] * 3 and stored('cost') == [20, 20, 0]
    # A new section starts in the team, and both views have the mark
    page.locator('.offered_course .actions .open_form').first.click()
    expect(box).to_be_checked()
    box.uncheck()
    save.click()
    expect(page.locator('.table_view .out_of_team')).to_have_count(1)
    page.click('.views [data-view="curriculum"]')
    page.locator('.curriculum_view').get_by_role('tab', name='04').click()
    expect(page.locator('.curriculum_view .box:visible .out_of_team')).to_be_visible()

def test_grades_of_the_coordinator(page: Page, people, make_user, admin, course_repo):
    """ The unit gives the coordinator the permission to see grades, which another coordinator does
    not take, and they open the ones of a section that they do not teach, in tables without links
    nor buttons, and go to the ones of another section """
    assert course_repo
    student = make_user('sam', fullname='Sam Student')
    with app.app_context():
        db.session.get(AcademicUnit, 1).coordinators_see_grades = True
        course = db.session.get(RepoCourse, 1)
        for section in db.session.scalars(db.select(CourseSection)).all():
            section.course, section.commit, section.configured = course, course.commit, True
        db.session.add(Progress(user_id=student.id, course='CI0112', grade=80, evaluation='sum',
            section_code=f'{support.NEXT_YEAR}a00001'))
        db.session.commit()
    support.enroll(app, student, 1)
    log_in(page, admin)
    page.goto('/unit/2?offer=1#offer')
    button = page.locator('.table_view .coordinator .open_form').first
    form, box = page.locator('.coordinator_form'), page.locator('#sees_grades')
    button.click()
    expect(box).not_to_be_checked()
    box.check()
    form.locator('#course_coordinator').fill('bob')
    expect(box).not_to_be_checked()
    form.locator('.cancel').click()
    button.click()
    box.check()
    form.locator('[type="submit"]').click()
    expect(form).to_have_count(0)
    button.click()
    expect(box).to_be_checked()
    form.locator('#remove_coordinator').check()
    expect(box).to_be_disabled()
    page.context.clear_cookies()
    log_in(page, people['prof'])
    page.goto('/section/1')
    page.click('.section_page a[href="/section/1/grades"]')
    page.wait_for_url('**/section/1/grades')
    expect(page.locator('.section_tabs [role="tab"]')).to_have_text(['Exercises', 'Concepts',
        'Settings', 'Assessment', 'Letter'])
    table = page.locator('#exercises_table')
    expect(table.locator('thead th[scope="col"] .label')).to_have_text(['Sam Student'])
    expect(table.locator('tbody tr').nth(1).locator('td').first).to_have_text('80')
    page.click('#concepts_tab')
    expect(page.locator('#concepts_table tbody tr').first).to_be_visible()
    expect(page.locator('.progress_table :is(.assess, a[href*="/student/"])')).to_have_count(0)
    page.set_viewport_size({ 'width': 375, 'height': 800 })
    assert page.evaluate('document.documentElement.scrollWidth') <= 375
    page.click('.section_choice a[href^="/section/2"]')
    page.wait_for_url('**/section/2/grades#concepts')
    expect(page.locator('#concepts .empty').first).to_have_text('The section has no students yet.')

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

def test_section_without_professor(page: Page, admin, professor, course_repo):
    """ The unit adds a free section without a professor, and a warning asks for who coordinates its
    course, who configures it with its password, and only sees that students enroll by
    themselves """
    assert course_repo
    unit_id = support.add_school(app)
    support.add_degree(app, unit_id, code='ECCI99', level='free', title='Free',
        plans=[{ 'code': 'ECCI9901', 'start_year': 2020 }])
    support.add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, None)])
    support.add_offer(app, 2, year=0, term='', duration='indefinite')
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}?offer=1#offered_courses')
    form, warning = page.locator('.floating_form'), page.locator('.unattended_note')
    expect(page.locator('.offered_course, .offered_section').first).to_be_visible()
    expect(warning).to_have_count(0)
    page.locator('.table_view .actions .open_form').first.click()
    expect(form.locator('.professors_field .hint')).to_contain_text('Without a professor')
    form.locator('[type="submit"]').click()
    expect(page.locator('.table_view .offered_section .section_professors')).to_have_text(
        'Without a professor')
    expect(warning).to_contain_text('without a professor of CI-0112')
    page.locator('.table_view .coordinator .open_form').click()
    form.locator('[name="coordinator"]').fill('prof')
    form.locator('[role="option"]').first.click()
    form.locator('[type="submit"]').click()
    expect(page.locator('.table_view .coordinator .open_form')).not_to_have_text('not assigned')
    expect(warning).to_have_count(0)
    page.context.clear_cookies()
    log_in(page, professor)
    page.goto('/section/1#settings')
    expect(page.locator('.section_tabs [role="tab"]')).to_have_text(
        ['Settings', 'Assessment', 'Letter'])
    expect(page.locator('#modality')).to_have_value('self_paced')
    expect(page.locator('.enrollment .self_taught')).to_be_visible()
    page.select_option('#course_id', label='prof/courses')
    page.fill('#start_date', '2026-01-01')
    page.fill('#password', 'open sesame')
    page.click('.show_password')
    expect(page.locator('#password')).to_have_attribute('type', 'text')
    page.click(SAVE)
    page.wait_for_url('**/#coordinated_courses')
    assert stored('password') == ['open sesame'] and stored('configured') == [True]
