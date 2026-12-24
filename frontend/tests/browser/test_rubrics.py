""" Rubrics and scales of levels in a browser (#229): in the Assessment tab of the page of a
section, Create a rubric in the breakdown of a component adds a new rubric before the scales,
titled by the component, and Create a scale in a criterion or in a breakdown a new scale at the
end, titled by the criterion or the component, continuous with its box checked; their rows are
added and removed with (+) and (−), the weights of the criteria sum 100, the options take the
names, Remove removes a new one, and Apply stores them, after the rubric and the scale of VygOJ,
which assess the concepts of the course; the last weight of a table is invalid
while they do not, and each one keeps its own error (form-tables.js). A rubric that graded tasks
shows its criteria read only, with Copy. In the Others tab of the page of a student, the
professor chooses the level of each criterion of a task, or of the scale of the task, and the
score follows; a continuous scale opens the field of the value in the range of the level, which
is not saved while it is out of that range. The server side is in test_rubrics.py """
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from test_rubrics import (BANDS, CONTINUOUS, add_rubric_component, add_scale_component, labs,
    labs_scale)
from browser.helpers import log_in

app = conftest.app

def fill_row(row: Locator, **fields):
    """ Fill the fields of a row of a table ({class of its cell: value}) """
    for name, value in fields.items():
        row.locator(f'td.{name} :is(input, textarea)').fill(str(value))

def test_create_a_rubric_and_a_scale(page: Page, assessment):
    """ Create a rubric in a breakdown adds the rubric, titled by its component, and Create a scale
    in a criterion adds the scale, titled by the criterion, which another criterion chooses by its
    name; Apply stores both, owned by the section """
    form, section_id = assessment
    rows = form.locator('fieldset.components .components_table tbody tr')
    rows.nth(1).locator('button.add').click()
    page.fill('#components-2-name', 'Labs')
    page.fill('#components-2-task_count', '3')
    page.select_option('#components-2-breakdown', 'new_rubric')
    rubric = form.locator('fieldset.rubric[data-ref="rn1"]')
    expect(rubric.locator('legend .title')).to_have_text('Rubric of Labs')
    expect(page.locator('#rubrics-1-name')).to_be_focused()
    page.fill('#rubrics-1-name', 'Lab rubric')
    expect(page.locator('#components-2-breakdown option[value="rn1"]')).to_have_text('Lab rubric')
    # Its name titles it once it has one
    expect(rubric.locator('legend .title')).to_have_text('Rubric of Lab rubric')
    criteria = rubric.locator('tbody tr')
    fill_row(criteria.nth(0), name='Explains', weight=40)
    criteria.nth(0).locator('button.add').click()
    expect(page.locator('#rubrics-1-criteria-1-name')).to_be_focused()
    fill_row(criteria.nth(1), name='Applies', weight=50)
    weight_total = rubric.locator('tfoot .weight_total')
    expect(weight_total).to_have_text('90')
    expect(weight_total).to_have_attribute('data-status', 'invalid')
    page.fill('#rubrics-1-criteria-1-weight', '60')
    expect(weight_total).to_have_attribute('data-status', 'valid')
    page.select_option('#rubrics-1-criteria-0-scale', 'new_scale')
    scale = form.locator('fieldset.scale[data-ref="ln1"]')
    expect(scale.locator('legend .title')).to_have_text('Scale of Explains')
    expect(page.locator('#scales-1-name')).to_be_focused()
    page.fill('#scales-1-name', 'Help')
    levels = scale.locator('tbody tr')
    fill_row(levels.nth(0), name='Not yet', description='Does not try it yet')
    fill_row(levels.nth(1), name='Much help')
    levels.nth(1).locator('button.add').click()
    fill_row(levels.nth(2), name='Without help', value=2)
    page.select_option('#rubrics-1-criteria-1-scale', 'ln1')
    expect(scale.locator('legend .title')).to_have_text('Scale of Help')
    expect(scale.locator('legend .toggle')).to_have_attribute('title', 'Used by: Explains, Applies')
    page.fill('#components-0-weight', '30')
    page.fill('#components-1-weight', '50')
    page.fill('#components-2-weight', '20')
    apply = form.locator('.actions [type="submit"]')
    expect(apply).to_be_enabled()
    with page.expect_navigation():
        apply.click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    _, stored, scales = labs(section_id)
    scale_id = scales[0][0]
    assert stored[1:] == ('Lab rubric', section_id, [('Explains', 40, scale_id),
        ('Applies', 60, scale_id)])
    assert scales == [(scale_id, 'Help', 'discrete', [('Not yet', 0), ('Much help', 1),
        ('Without help', 2)])]
    expect(page.locator(f'fieldset.rubric[data-ref="r{stored[0]}"] legend .title')).to_have_text(
        'Rubric of Lab rubric')

def test_create_a_scale_in_a_breakdown(page: Page, assessment):
    """ Create a scale in the breakdown of a component adds a scale at the end, titled by the
    component, discrete until its box is checked, when its first level starts at 0; Apply stores
    it, continuous """
    form, section_id = assessment
    form.locator('fieldset.components tbody tr').nth(1).locator('button.add').click()
    page.fill('#components-2-name', 'Labs')
    page.fill('#components-2-task_count', '3')
    page.select_option('#components-2-breakdown', 'new_scale')
    scale = form.locator('fieldset.scale[data-ref="ln1"]')
    expect(scale.locator('legend .title')).to_have_text('Scale of Labs')
    expect(scale).to_have_attribute('data-kind', 'discrete')
    expect(page.locator('#scales-1-name')).to_be_focused()
    page.fill('#scales-1-name', 'Bands')
    expect(page.locator('#components-2-breakdown option[value="ln1"]')).to_have_text('Bands')
    page.check('#scales-1-continuous')
    expect(scale).to_have_attribute('data-kind', 'continuous')
    expect(page.locator('#scales-1-levels-0-value')).to_have_attribute('max', '0')
    levels = scale.locator('tbody tr')
    fill_row(levels.nth(0), name='Fails', value=0)
    fill_row(levels.nth(1), name='Passes', value=70)
    page.fill('#components-0-weight', '30')
    page.fill('#components-1-weight', '50')
    page.fill('#components-2-weight', '20')
    with page.expect_navigation():
        form.locator('.actions [type="submit"]').click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')
    scale_id, *stored = labs_scale(section_id)[1]
    assert stored == ['Bands', CONTINUOUS, [('Fails', 0), ('Passes', 70)]]
    expect(page.locator('#components-2-breakdown')).to_have_value(f'l{scale_id}')
    scale = form.locator(f'fieldset.scale[data-ref="l{scale_id}"]')
    expect(scale.locator('.scale_kind input')).to_be_checked()

def test_remove_a_new_rubric(page: Page, assessment):
    """ Remove removes a new rubric, and its component goes back to the direct grade; a criterion
    keeps one row, and a scale two """
    form, _ = assessment
    form.locator('fieldset.components tbody tr').nth(1).locator('button.add').click()
    page.select_option('#components-2-breakdown', 'new_rubric')
    rubric = form.locator('fieldset.rubric[data-ref="rn1"]')
    expect(rubric.locator('tbody button.remove')).to_be_disabled()
    page.select_option('#rubrics-1-criteria-0-scale', 'new_scale')
    scale = form.locator('fieldset.scale[data-ref="ln1"]')
    expect(scale.locator('tbody tr')).to_have_count(2)
    expect(scale.locator('tbody button.remove').first).to_be_disabled()
    scale.locator('legend .remove_item').click()
    expect(scale).to_have_count(0)
    expect(page.locator('#rubrics-1-criteria-0-scale')).to_have_value('')
    rubric.locator('legend .remove_item').click()
    expect(rubric).to_have_count(0)
    expect(page.locator('#components-2-breakdown')).to_have_value('')
    expect(page.locator('#components-2-breakdown option[value="rn1"]')).to_have_count(0)

def test_copy_of_the_rubric_of_the_concepts(page: Page, assessment):
    """ The concepts are assessed with the rubric of VygOJ, whose Copy gives them an editable one,
    with its scale; Remove goes back to it """
    form, _ = assessment
    select = page.locator('#components-1-breakdown')
    builtin = select.input_value()
    expect(select.locator('option:checked')).to_have_text('Dynamic assessment')
    expect(select.locator('optgroup')).to_have_count(1)
    form.locator(f'fieldset.rubric[data-ref="{builtin}"] legend .copy').click()
    expect(select).to_have_value('rn1')
    rubric = form.locator('fieldset.rubric[data-ref="rn1"]')
    expect(rubric.locator('legend .title')).to_have_text('Rubric of Concepts')
    # The one of VygOJ is collapsed, and its copy is not
    expect(rubric.locator('table')).to_be_visible()
    # Without name, the first use titles the scale, and how many more
    rubric.locator('tbody select').nth(0).select_option('new_scale')
    rubric.locator('tbody select').nth(1).select_option('ln1')
    expect(form.locator('fieldset.scale[data-ref="ln1"] legend .title')).to_have_text(
        'Scale of Explains +1')
    rubric.locator('legend .remove_item').click()
    expect(select).to_have_value(builtin)

def test_concepts_with_another_rubric(page: Page, assessment, student):
    """ With another rubric for the concepts, the values that the professor types are the ones of
    its scales: a whole value of a discrete scale moves to the next field, and a value that is not
    in the scale of its criterion is invalid and is not saved. The rubric locks then """
    form, section_id = assessment
    support.enroll(app, student, section_id)
    apply_points_and_bands(page, form)
    page.goto(f'/section/{section_id}/student/{student.id}#concepts')
    check_typed_values(page, page.locator('tr[data-concept="addition"]'))
    page.goto(f'/section/{section_id}#assessment')
    expect(page.locator('#components-1-breakdown')).to_be_disabled()

def apply_points_and_bands(page: Page, form: Locator):
    """ Apply a new rubric for the concepts, with a criterion in a discrete scale of 0, 1, and 10
    points and another one in a continuous scale, 50% each """
    page.select_option('#components-1-breakdown', 'new_rubric')
    rows = form.locator('fieldset.rubric[data-ref="rn1"] tbody tr')
    rows.nth(0).locator('button.add').click()
    fill_row(rows.nth(0), name='Knows', weight=50)
    fill_row(rows.nth(1), name='Uses', weight=50)
    rows.nth(0).locator('td.scale select').select_option('new_scale')
    points = form.locator('fieldset.scale[data-ref="ln1"]')
    for index, (name, value) in enumerate((('None', 0), ('Some', 1), ('All', 10))):
        if index == 2:
            points.locator('tbody tr').nth(1).locator('button.add').click()
        fill_row(points.locator('tbody tr').nth(index), name=name, value=value)
    rows.nth(1).locator('td.scale select').select_option('new_scale')
    bands = form.locator('fieldset.scale[data-ref="ln2"]')
    bands.locator('.scale_kind input').check()
    fill_row(bands.locator('tbody tr').nth(0), name='Fails', value=0)
    fill_row(bands.locator('tbody tr').nth(1), name='Passes', value=70)
    with page.expect_navigation():
        form.locator('.actions [type="submit"]').click()
    expect(page.locator('.flash_messages:not(#session_ended)')).to_contain_text('applied')

def check_typed_values(page: Page, row: Locator):
    """ Type values in the row of a concept with the rubric of apply_points_and_bands() """
    knows, uses = (row.locator('[name="criterion"]').nth(index) for index in range(2))
    knows.click()
    page.keyboard.type('5')
    expect(knows).to_have_js_property('validationMessage', 'Type one of these values: 0, 1, 10.')
    expect(knows).to_be_focused()
    knows.fill('')
    page.keyboard.type('10')
    expect(uses).to_be_focused()
    page.keyboard.type('70.5')
    expect(uses).to_be_focused()
    page.keyboard.press('Tab')
    # 50% of 100, and 50% of 70.5
    expect(row.locator('.achievement')).to_have_text('85%')
    knows.fill('7')
    uses.fill('80')
    uses.press('Tab')
    # The value out of the scale sends the saved one
    expect(row.locator('.achievement')).to_have_text('90%')
    expect(page.locator('#save_status')).to_have_text('Saved')
    page.reload()
    expect(knows).to_have_value('10')
    expect(uses).to_have_value('80')

def test_weight_of_a_component_without_tasks(page: Page, assessment):
    """ A component without tasks that weighs is invalid, also the last one while the weights sum
    100, and so is the last weight while they do not sum 100, but not the one that was the last
    one before a component was added below it """
    form, _ = assessment
    rows = form.locator('fieldset.components .components_table tbody tr')
    rows.nth(1).locator('button.add').click()
    page.fill('#components-2-name', 'Projects')
    page.fill('#components-2-task_count', '0')
    page.fill('#components-0-weight', '30')
    page.fill('#components-1-weight', '50')
    page.fill('#components-2-weight', '20')
    expect(form.locator('fieldset.components tfoot .weight_total')).to_have_attribute(
        'data-status', 'valid')
    weight = page.locator('#components-2-weight')
    expect(weight).to_have_js_property('validationMessage',
        'A component without assessment tasks must weigh nothing.')
    expect(form.locator('.actions [type="submit"]')).to_be_disabled()
    page.fill('#components-2-task_count', '2')
    expect(weight).to_have_js_property('validationMessage', '')
    page.fill('#components-2-weight', '10')
    expect(weight).to_have_js_property('validationMessage',
        'The weights of the components must sum 100%.')
    rows.nth(2).locator('button.add').click()
    expect(weight).to_have_js_property('validationMessage', '')

def test_copy_of_a_locked_rubric(page: Page, assessment, student):
    """ A rubric that graded tasks shows its criteria read only with Copy, which adds an editable
    copy after it, without name """
    form, section_id = assessment
    support.enroll(app, student, section_id)
    add_rubric_component(section_id)
    rubric_id = labs(section_id)[1][0]
    page.goto(f'/section/{section_id}/student/{student.id}#others')
    criterion(page, 1, 0).select_option('3')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    page.goto(f'/section/{section_id}#assessment')
    locked = form.locator(f'fieldset.rubric[data-ref="r{rubric_id}"]')
    expect(locked).to_have_attribute('data-locked', '')
    expect(locked.locator('#rubrics-1-criteria-0-weight')).to_be_disabled()
    expect(page.locator('#components-2-breakdown')).to_be_disabled()
    locked.locator('legend .copy').click()
    copy = form.locator('fieldset.rubric[data-ref="rn1"]')
    expect(copy.locator('#rubrics-2-name')).to_be_focused()
    expect(copy.locator('#rubrics-2-name')).to_have_value('')
    expect(copy.locator('#rubrics-2-criteria-0-weight')).to_be_enabled()
    expect(copy.locator('.locked_note')).to_have_count(0)
    expect(page.locator('#components-2-breakdown')).to_have_value(f'r{rubric_id}')

def criterion(page: Page, task: int, index: int, name: str = 'criterion') -> Locator:
    """ Return the field of the criterion of the given index of the task of the given number: its
    value, or the list of its levels in a continuous scale (criterion_level) """
    return page.locator(f'#others tr.task[data-task="{task}"] [name="{name}"]').nth(index)

def student_page(page: Page, professor, student, add_component, *args) -> Locator:
    """ Open the Others tab of the page of the student in a section of the sample course whose
    component Labs is added by the given function with the given arguments, as its professor.
    Return the row of the second task """
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    add_component(section_id, *args)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}#others')
    return page.locator('#others tr.task[data-task="2"]')

def test_grade_with_a_rubric(page: Page, professor, student, course_repo):
    """ The professor chooses the level of each criterion of a task, which saves itself, and the
    score and the grade of the component follow; the rubric shows its descriptors """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    add_rubric_component(section_id)
    log_in(page, professor)
    page.goto(f'/section/{section_id}/student/{student.id}#others')
    row = page.locator('#others tr.task[data-task="1"]')
    criterion(page, 1, 0).select_option('3')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    expect(row.locator('td.score')).to_have_text('30')
    criterion(page, 1, 1).select_option('2')
    expect(row.locator('td.score')).to_have_text('56.67')
    expect(page.locator('#others tfoot .grade')).to_have_text('18.89%')
    page.reload()
    expect(criterion(page, 1, 1)).to_have_value('2')
    details = page.locator('#others details.rubric')
    details.locator('summary').click()
    expect(details).to_contain_text('Little help descriptor')

def test_criterion_with_a_continuous_scale(page: Page, professor, student, course_repo):
    """ The professor chooses the level of a criterion in a continuous scale, which opens the field
    of its value with the range of the level; a value out of that range is invalid and not saved
    until the professor chooses its level """
    assert course_repo
    row = student_page(page, professor, student, add_rubric_component, CONTINUOUS, BANDS,
        [{ 'name': 'Grade', 'weight': 100 }])
    field = criterion(page, 2, 0)
    expect(field).to_be_disabled()
    criterion(page, 2, 0, 'criterion_level').select_option(label='Good')
    expect(field).to_be_enabled()
    expect(field).to_have_attribute('placeholder', '[72.5, 82.5[')
    field.fill('90')
    field.press('Tab')
    expect(field).to_have_js_property('validationMessage',
        'Type a value in [72.5, 82.5[, or choose its level.')
    criterion(page, 2, 0, 'criterion_level').select_option(label='Excellent')
    expect(field).to_have_attribute('placeholder', '[92.5, 100]')
    expect(field).to_have_js_property('validationMessage',
        'Type a value in [92.5, 100], or choose its level.')
    expect(row.locator('td.date')).to_have_text('')
    criterion(page, 2, 0, 'criterion_level').select_option(label='Very good')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    expect(row.locator('td.score')).to_have_text('90')
    page.reload()
    expect(criterion(page, 2, 0, 'criterion_level').locator('option:checked')).to_have_text(
        'Very good')
    expect(criterion(page, 2, 0)).to_have_value('90')

def test_grade_with_a_discrete_scale(page: Page, professor, student, course_repo):
    """ The professor chooses the level of a task of a component with a discrete scale, which saves
    itself, and the server computes its score, read only """
    assert course_repo
    row = student_page(page, professor, student, add_scale_component)
    row.locator('select[name="scale_value"]').select_option('2')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    expect(row.locator('td.score')).to_have_text('66.67')
    expect(row.locator('td.score input')).to_have_count(0)
    expect(page.locator('#others tfoot .grade')).to_have_text('22.22%')

def test_grade_with_a_continuous_scale(page: Page, professor, student, course_repo):
    """ The professor chooses the level of a task of a component with a continuous scale, which
    opens the field of its score with the range of the level, red while the value is out of it,
    and saved when it is in it; no level clears it """
    assert course_repo
    row = student_page(page, professor, student, add_scale_component, CONTINUOUS, BANDS)
    level, field = row.locator('select[name="scale_level"]'), row.locator('[name="scale_value"]')
    expect(field).to_be_disabled()
    level.select_option(label='Good')
    expect(field).to_have_attribute('placeholder', '[72.5, 82.5[')
    field.fill('85')
    assert field.evaluate('(field) => field.matches(":invalid")')
    field.press('Tab')
    expect(row.locator('td.date')).to_have_text('')
    field.fill('80')
    field.press('Tab')
    expect(page.locator('#task_save_status')).to_have_text('Saved')
    expect(page.locator('#others tfoot .grade')).to_have_text('26.67%')
    level.select_option('')
    expect(field).to_be_disabled()
    expect(field).to_have_value('')
    expect(page.locator('#others tfoot .grade')).to_have_text('0.00%')
