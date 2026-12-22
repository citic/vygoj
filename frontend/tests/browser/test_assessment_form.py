""" The form of the assessment schemes of a section in a browser (#229), in the Assessment tab of
its page (assessment.js, fieldset-toggles.js): the rows of the components added, duplicated, and
removed, and their totals, the nested schemes, the fieldsets that collapse, and the schemes of
other sections. The rubrics and scales of the form are in test_rubrics.py, and the server side in
test_courses.py and test_nested_schemes.py """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from courses.course_section import CourseSection
from db import db

app = conftest.app

def test_assessment_scheme_of_a_section(page: Page, assessment):
    """ The Assessment tab of the settings of a section adds a component of tasks below a row with
    its (+), and removes it with its (−), numbering the rows; it sums the tasks and the weights, red
    while they are not 100, and enables Apply while the form is valid and changed. Apply comes back
    to the tab """
    form, section_id = assessment
    expect(form).to_be_visible()
    apply = form.locator('.actions [type="submit"]')
    scheme = form.locator('fieldset.components')
    weights, tasks = scheme.locator('tfoot .weight_total'), scheme.locator('tfoot .task_total')
    rows = scheme.locator('.components_table tbody tr')
    # 2 problems with points and 3 concepts
    expect(tasks).to_have_text('5')
    expect(weights).to_have_text('100')
    expect(apply).to_be_disabled()
    expect(rows.nth(0).locator('button')).to_have_count(0)
    rows.nth(1).locator('button.add').click()
    expect(rows.locator('.position')).to_have_text(['1', '2', '3'])
    expect(page.locator('#components-2-name')).to_be_focused()
    page.fill('#components-2-name', 'Quizzes')
    page.fill('#components-2-task_count', '4')
    expect(page.locator('#components-2-counted')).to_have_attribute('max', '4')
    expect(tasks).to_have_text('9')
    page.fill('#components-2-weight', '20')
    expect(weights).to_have_text('120')
    expect(weights).to_have_attribute('data-status', 'invalid')
    expect(apply).to_be_disabled()
    page.fill('#components-0-weight', '20')
    expect(weights).to_have_attribute('data-status', 'valid')
    expect(apply).to_be_enabled()
    # A row added in the middle moves the next ones down, with their fields
    rows.nth(1).locator('button.add').click()
    expect(page.locator('#components-3-name')).to_have_value('Quizzes')
    expect(apply).to_be_disabled()
    rows.nth(2).locator('button.remove').click()
    expect(rows.locator('.position')).to_have_text(['1', '2', '3'])
    expect(page.locator('#components-2-name')).to_have_value('Quizzes')
    page.fill('#components-1-weight', '0')
    page.fill('#components-0-weight', '80')
    with page.expect_navigation():
        apply.click()
    assert page.url.endswith(f'/section/{section_id}#assessment')
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    expect(page.locator('#components-2-name')).to_have_value('Quizzes')
    with app.app_context():
        values = db.session.get(CourseSection, section_id).assessment_scheme.values()
    assert [(row['kind'], row['name'], row['weight']) for row in values['components']] == [
        ('activities', None, 80), ('concepts', None, 0), ('tasks', 'Quizzes', 20)]

def name_scheme(section_id: int, name: str) -> int:
    """ Give the name to the assessment scheme of the section, and return its id """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        scheme.name = name
        db.session.commit()
        return scheme.id

def test_nested_assessment_scheme(page: Page, professor, course_repo):
    """ Create a scheme in the breakdown of a component of the Assessment tab adds a nested scheme
    at the end, titled by the component, whose tasks the row of the component counts, read only;
    its name is checked while the professor types it, and names its option. Remove removes a new
    nested scheme, and Apply stores the tree """
    assert course_repo
    name_scheme(support.add_section(app, number=2), 'Taken')
    section_id = support.add_section(app)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#assessment')
    form = page.locator('#assessment_form')
    root = form.locator('fieldset.components')
    rows = root.locator('.components_table tbody tr')
    apply = form.locator('.actions [type="submit"]')
    rows.nth(1).locator('button.add').click()
    page.fill('#components-2-name', 'Projects')
    page.select_option('#components-2-breakdown', 'new')
    nested = form.locator('fieldset.scheme[data-ref="n1"]')
    expect(nested.locator('legend .title')).to_have_text('Scheme of Projects')
    expect(page.locator('#breakdowns-0-name')).to_be_focused()
    expect(page.locator('#components-2-task_count')).to_be_hidden()
    hint = nested.locator('.name_hint')
    page.fill('#breakdowns-0-name', 'taken')
    expect(hint).to_have_text('Another assessment scheme has this name.')
    expect(hint).to_have_attribute('data-status', 'invalid')
    page.fill('#breakdowns-0-name', 'P2pr27a')
    expect(hint).to_have_attribute('data-status', 'valid')
    expect(page.locator('#components-2-breakdown option[value="n1"]')).to_have_text('P2pr27a')
    expect(nested.locator('legend .title')).to_have_text('Scheme of P2pr27a')
    page.fill('#breakdowns-0-components-0-name', 'Project 1')
    page.fill('#breakdowns-0-components-0-task_count', '1')
    page.fill('#breakdowns-0-components-0-weight', '40')
    nested.locator('tbody tr button.add').click()
    page.fill('#breakdowns-0-components-1-name', 'Project 2')
    page.fill('#breakdowns-0-components-1-task_count', '2')
    page.fill('#breakdowns-0-components-1-weight', '60')
    # 2 problems with points and 3 concepts, and the 3 tasks of the nested scheme
    expect(rows.nth(2).locator('.task_count output')).to_have_text('3')
    expect(root.locator('tfoot .task_total')).to_have_text('8')
    expect(nested.locator('tfoot .weight_total')).to_have_attribute('data-status', 'valid')
    page.fill('#components-0-weight', '30')
    page.fill('#components-1-weight', '50')
    page.fill('#components-2-weight', '20')
    expect(apply).to_be_enabled()
    with page.expect_navigation():
        apply.click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        projects = scheme.components[2]
        assert (projects.kind, projects.name, projects.breakdown.name) == (
            'scheme', 'Projects', 'P2pr27a')
        assert [(row.name, row.task_count, row.weight)
            for row in projects.breakdown.components] == [('Project 1', 1, 40),
                ('Project 2', 2, 60)]
    expect(page.locator('#breakdowns-0-name')).to_have_value('P2pr27a')
    expect(rows.nth(2).locator('.task_count output')).to_have_text('3')

def test_duplicate_a_component(page: Page, assessment):
    """ The duplicate button of a component that the professor added adds a copy of it below its
    row, without its name, which takes the focus, nor its description; the copy of a component of
    a scheme, which breaks down only one component, takes the direct grade """
    form, _ = assessment
    rows = form.locator('fieldset.components tbody tr')
    expect(rows.nth(1).locator('button.duplicate')).to_have_count(0)
    rows.nth(1).locator('button.add').click()
    for name, value in (('name', 'Quizzes'), ('task_count', '6'), ('counted', '5'),
            ('description', 'Every week'), ('weight', '15')):
        page.fill(f'#components-2-{name}', value)
    page.select_option('#components-2-breakdown', label='Mediation')
    rows.nth(2).locator('button.duplicate').click()
    expect(rows).to_have_count(4)
    expect(page.locator('#components-3-name')).to_be_focused()
    scale = page.locator('#components-2-breakdown').input_value()
    for name, value in (('name', ''), ('task_count', '6'), ('counted', '5'),
            ('description', ''), ('weight', '15'), ('breakdown', scale)):
        expect(page.locator(f'#components-3-{name}')).to_have_value(value)
    page.select_option('#components-3-breakdown', 'new')
    rows.nth(3).locator('button.duplicate').click()
    expect(page.locator('#components-4-breakdown')).to_have_value('')
    expect(page.locator('#components-4-weight')).to_have_value('15')
    expect(page.locator('#components-4-task_count')).to_be_visible()

def test_collapsed_fieldsets(page: Page, assessment):
    """ The titles of the fieldsets of the Assessment tab collapse and expand them, and the browser
    keeps their states; the rubric and the scale of VygOJ come collapsed. A collapsed fieldset
    marks its fields that are not valid, and sends its fields """
    form, _ = assessment
    root, rubric, scale = (form.locator(f'fieldset.{name}')
        for name in ('components', 'rubric', 'scale'))
    for fieldset in (rubric, scale):
        expect(fieldset.locator('legend .toggle')).to_have_attribute('aria-expanded', 'false')
        expect(fieldset.locator('table')).to_be_hidden()
    rubric.locator('legend .title').click()
    expect(rubric.locator('table')).to_be_visible()
    page.fill('#components-0-weight', '50')
    root.locator('legend .toggle').click()
    expect(root.locator('table')).to_be_hidden()
    assert root.evaluate('(fieldset) => fieldset.matches(":invalid")')
    page.reload()
    expect(root.locator('table')).to_be_hidden()
    expect(rubric.locator('table')).to_be_visible()
    expect(scale.locator('table')).to_be_hidden()
    root.locator('legend .toggle').click()
    page.fill('#components-0-weight', '50')
    page.fill('#components-1-weight', '50')
    root.locator('legend .toggle').click()
    with page.expect_navigation():
        form.locator('.actions [type="submit"]').click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    expect(page.locator('#components-0-weight')).to_have_value('50')

def test_removal_of_a_nested_scheme(page: Page, assessment):
    """ Remove removes a new nested scheme and its option from the breakdowns, and the component
    that it broke down goes back to the score of each task """
    form, _ = assessment
    form.locator('fieldset.components tbody tr').nth(1).locator('button.add').click()
    page.fill('#components-2-name', 'Labs')
    page.select_option('#components-2-breakdown', 'new')
    nested = form.locator('fieldset.scheme[data-ref="n1"]')
    expect(nested.locator('legend .title')).to_have_text('Scheme of Labs')
    expect(page.locator('#breakdowns-0-components-0-breakdown option[value="n1"]')).to_have_count(0)
    form.locator('fieldset.components tbody tr').nth(2).locator('button.add').click()
    expect(page.locator('#components-3-breakdown option[value="n1"]')).to_have_text(
        'Scheme of Labs')
    nested.locator('legend .remove_scheme').click()
    expect(nested).to_have_count(0)
    expect(page.locator('#components-2-breakdown')).to_have_value('')
    expect(page.locator('#components-2-task_count')).to_be_visible()
    expect(form.locator('td.breakdown option[value="n1"]')).to_have_count(0)

def test_scheme_of_another_section(page: Page, professor, course_repo):
    """ The selector of the Assessment tab shows a scheme with a name of another section read only,
    which Apply makes the scheme of the section after a confirmation; then the section shows it
    read only, with Copy, which makes it a new scheme of the section, without name, that Apply
    stores """
    assert course_repo
    other = support.add_section(app, number=2)
    shared = name_scheme(other, 'Progra2-27a')
    section_id = support.add_section(app)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#assessment')
    with page.expect_navigation():
        page.select_option('#scheme_select', str(shared))
    assert f'scheme={shared}' in page.url
    root = page.locator('#assessment_form fieldset.components')
    weight = page.locator('#components-0-weight')
    expect(weight).to_be_disabled()
    expect(root.locator('.users_note')).to_have_count(0)
    page.once('dialog', lambda dialog: dialog.accept())
    with page.expect_navigation():
        page.locator('#scheme_use [type="submit"]').click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    expect(weight).to_be_disabled()
    expect(root.locator('.owner_note')).to_contain_text('CI0112, section 002')
    apply = page.locator('#assessment_form .actions [type="submit"]')
    expect(apply).to_be_disabled()
    root.locator('legend .copy').click()
    expect(weight).to_be_enabled()
    expect(root.locator('.owner_note')).to_have_count(0)
    expect(page.locator('#scheme_name')).to_be_focused()
    expect(page.locator('#scheme_name')).to_have_value('')
    page.fill('#scheme_name', 'Mine')
    expect(apply).to_be_enabled()
    with page.expect_navigation():
        apply.click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        assert (scheme.name, scheme.owner_section_id) == ('Mine', section_id)
        assert db.session.get(CourseSection, other).assessment_scheme_id == shared
