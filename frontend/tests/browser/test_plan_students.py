""" The students of the study plans of an academic unit in a browser (#256): the tab of who heads
it, the import of a file with its review, the search above the table, and the form that the name of
a student opens, which corrects their data or removes them """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import answer_confirmations, log_in, right_edge, wait_for
from db import db
from units.academic_unit import AcademicUnit

app = conftest.app

FILE = 'student code,name,email\nB1,Ana Mora,ana@ucr.ac.cr\nB2,<b>Luis</b> Solís,luis@ucr.ac.cr\n'

@pytest.fixture(name='unit_id')
def fixture_unit_id(professor) -> int:
    """ A school that the professor heads, with a degree with the plans 1, former, and 2, in
    force """
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    unit_id = support.add_unit(app, 'Escuela de Computación', institution_id, acronym='ECCI',
        head=professor)
    support.add_degree(app, unit_id, plans=[{ 'code': '01', 'start_year': 2010 },
        { 'code': '02', 'start_year': 2020 }])
    return unit_id

def test_import(page: Page, professor, unit_id):
    """ The head of the unit chooses a file, reviews its students, and imports them, and comes back
    to the plan that they chose """
    log_in(page, professor)
    page.goto(f'/unit/{unit_id}#students')
    expect(page.locator('#students_tab')).to_have_attribute('aria-selected', 'true')
    expect(page.locator('.student_plans [aria-current]')).to_have_text('02')
    expect(page.locator('.plan_students .empty')).to_be_visible()
    page.click('.student_plans >> text=01')
    expect(page.locator('#plan_students_title')).to_contain_text('plan 01')
    page.click('.import_students summary')
    review = page.locator('.import_students [type="submit"]')
    expect(review).to_be_disabled()
    page.set_input_files('#plan_students_file', { 'name': 'students.csv', 'mimeType': 'text/csv',
        'buffer': FILE.encode() })
    review.click()
    expect(page.locator('.student .import_state')).to_have_text(['New', 'New'])
    page.click('.actions .confirm')
    expect(page.locator('.student_plans [aria-current]')).to_have_text('01')
    expect(page.locator('#courses_table .student .label')).to_have_text(['<b>Luis</b> Solís',
        'Ana Mora'])
    expect(page.locator('.student_plans .plan[data-state="former"] .student_count')) \
        .to_have_text('2')

@pytest.mark.browser_errors
def test_change_students(page: Page, professor, unit_id):
    """ The name of a student opens the form that corrects them, whose errors show in their fields,
    or that removes them after asking. The search stays, unless it hides who changed """
    for code, name in (('B1', 'Ana Mora'), ('B2', 'Luis Solís'), ('C3', 'Eva Vega')):
        support.add_plan_student(app, 2, code, name)
    log_in(page, professor)
    page.goto(f'/unit/{unit_id}#students')
    search = page.locator('#plan_students_search')
    rows = page.locator('#courses_table tbody tr:visible')
    search.fill('solis b2')
    expect(rows).to_have_count(1)
    assert right_edge(page.locator('.plan_students .search')) \
        == right_edge(page.locator('#courses_frame'))
    search.fill('nobody')
    expect(page.locator('#courses_empty')).to_be_visible()
    search.fill('mora')
    rows.locator('.open_form').click()
    form = page.locator('.floating_form')
    expect(form.locator('[name="student_code"]')).to_be_focused()
    expect(form.locator('[name="email"]')).to_have_value('b1@example.com')
    form.locator('[name="student_code"]').fill('b2')
    form.locator('[type="submit"]').click()
    wait_for(page, 'document.querySelector(".floating_form [name=student_code]")'
        '.validationMessage !== ""')
    form.locator('[name="student_code"]').fill('b10')
    form.locator('[name="fullname"]').fill('Ana <i>Rojas</i>')
    form.locator('[type="submit"]').click()
    # The search does not find the new name, so all of them show
    expect(form).to_have_count(0)
    expect(search).to_have_value('')
    expect(rows.locator('.student .label')).to_have_text(['Ana <i>Rojas</i>', 'Eva Vega',
        'Luis Solís'])
    expect(rows.locator('.open_form').first).to_be_focused()
    questions = answer_confirmations(page)
    rows.nth(1).locator('.open_form').click()
    form.locator('.delete').click()
    expect(rows).to_have_count(3)
    form.locator('.delete').click()
    expect(rows.locator('.student .label')).to_have_text(['Ana <i>Rojas</i>', 'Luis Solís'])
    assert len(questions) == 2 and 'Remove Eva Vega from the study plan?' in questions[0]
    expect(page.locator('.student_plans [data-state="current"] .student_count')).to_have_text('2')

def test_students_without_grades(page: Page, make_user, unit_id):
    """ Who heads the institution, but not the unit, gets the list of the students without their
    grades (#255), which the search filters, and whose names open the same form """
    rector = make_user('rector', roles=('staff',))
    with app.app_context():
        AcademicUnit.find(1).head_id = rector.id
        db.session.commit()
    for code, name in (('B1', 'Ana Mora'), ('B2', 'Luis Solís'), ('C3', 'Eva Vega')):
        support.add_plan_student(app, 2, code, name)
    log_in(page, rector)
    page.goto(f'/unit/{unit_id}#students')
    expect(page.locator('#courses_table')).to_have_count(0)
    rows = page.locator('#plan_students_table tbody tr:visible')
    expect(rows).to_have_count(3)
    search = page.locator('#plan_students_search')
    search.fill('nobody')
    expect(page.locator('#plan_students_empty')).to_be_visible()
    expect(page.locator('#plan_students_table')).to_be_hidden()
    search.fill('solis b2')
    expect(rows).to_have_count(1)
    assert right_edge(page.locator('.plan_students .search')) \
        == right_edge(page.locator('.plan_students .table_frame'))
    rows.locator('.open_form').click()
    form = page.locator('.floating_form')
    expect(form.locator('[name="email"]')).to_have_value('b2@example.com')
    form.locator('[name="fullname"]').fill('Luis Rojas')
    form.locator('[type="submit"]').click()
    expect(form).to_have_count(0)
    # The search does not find the new name, so all of them show
    expect(rows).to_have_count(3)
    expect(rows.locator('.open_form', has_text='Luis Rojas')).to_be_focused()
    answer_confirmations(page)
    rows.locator('.open_form', has_text='Luis Rojas').click()
    for _ in range(2):
        form.locator('.delete').click()
    expect(rows).to_have_count(2)

@pytest.mark.parametrize('width', [360, 1200])
@pytest.mark.parametrize('is_head', [True, False])
def test_width(page: Page, professor, make_user, unit_id, width, is_head): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The tables, with the grades and without them, and the form fit in the window of a phone """
    if not is_head:
        with app.app_context():
            AcademicUnit.find(unit_id).head_id = make_user('director', roles=('staff',)).id
            AcademicUnit.find(1).head_id = professor.id
            db.session.commit()
    support.add_plan_student(app, 2, 'B80001', 'María Fernanda Rodríguez Villalobos',
        email='maria.fernanda.rodriguez.villalobos@ucr.ac.cr')
    log_in(page, professor)
    page.set_viewport_size({ 'width': width, 'height': 700 })
    page.goto(f'/unit/{unit_id}#students')
    page.locator('.student .open_form').click()
    box = page.locator('.floating_form').bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= width
    page.keyboard.press('Escape')
    assert page.evaluate('document.documentElement.scrollWidth') <= width
