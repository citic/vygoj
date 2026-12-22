""" Rubrics and scales of levels (#229, src/courses/rubric.py and rubric_form.py): the grade of a
task from the values of the criteria of a rubric, in discrete and continuous scales, or from the
value of a scale; the rubrics and scales that the form of the schemes of a section makes and
changes, with their rules, names, and owners; the grades of the tasks of a component with a rubric
or a scale, in the pages of the student for the professor and in the course page, with the
descriptors of its levels; and the lock of the rubrics and scales that graded tasks, which only
change their names and descriptions. The form in a browser is in browser/test_rubrics.py """
import re

import pytest

import conftest
import support
from test_courses import apply_assessment, task_row
from test_nested_schemes import CATALOG_WEIGHTS
from test_pages import check_page
from courses.course_section import CourseSection
from courses.rubric import (CONTINUOUS, DISCRETE, Rubric, RubricCriterion, Scale, ScaleLevel,
    check_number)
from courses.task_grade import component_fields
from db import db

app = conftest.app

# The levels of the help that a student needed, a discrete scale, and the bands of a final grade,
# a continuous one, as (name, value)
HELP = [('Not yet', 0), ('Much help', 1), ('Little help', 2), ('Without help', 3)]
BANDS = [('Insufficient', 0), ('Deficient', 57.5), ('Sufficient', 67.5), ('Good', 72.5),
    ('Very good', 82.5), ('Excellent', 92.5)]
# The criteria of the rubric of the labs, with the scale of the help (ln1)
CRITERIA = [{ 'name': 'Explains', 'weight': 30, 'scale': 'ln1' },
    { 'name': 'Applies', 'weight': 40, 'scale': 'ln1', 'description': 'Uses it in a lab' },
    { 'name': 'Transfers', 'weight': 30, 'scale': 'ln1' }]

def scale_of(kind: str, levels: list) -> Scale:
    """ Return a scale of the given kind and levels ((name, value)), not stored """
    return Scale(kind=kind, levels=[ScaleLevel(position=position, name=name, value=value,
        description='') for position, (name, value) in enumerate(levels)])

def rubric_of(weights: list, scale: Scale) -> Rubric:
    """ Return a rubric of criteria of the given weights with the given scale, not stored """
    return Rubric(criteria=[RubricCriterion(position=position, name=f'C{position}', weight=weight,
        scale=scale) for position, weight in enumerate(weights)])

# Grades with rubrics ------------------------------------------------------------------------------

def test_values_of_scales():
    """ A discrete scale takes the values of its levels, whose fraction is their share of the top
    level, and a continuous one any value from 0 to 100, whose level is the highest one whose
    minimum it reaches """
    with app.app_context():
        help_scale = scale_of(DISCRETE, HELP)
        assert help_scale.check_value(2) == 2.0 and help_scale.fraction(2) == pytest.approx(2 / 3)
        assert help_scale.level_of(3).name == 'Without help' and help_scale.level_of(None) is None
        for value in (1.5, 4, -1, True, '2', None, float('nan')):
            with pytest.raises(ValueError):
                help_scale.check_value(value)
        bands = scale_of(CONTINUOUS, BANDS)
        assert bands.check_value(70.123) == 70.12 and bands.fraction(70) == 0.7
        assert [bands.level_of(value).name for value in (0, 57.4, 57.5, 72.5, 100)] == [
            'Insufficient', 'Insufficient', 'Deficient', 'Good', 'Excellent']
        with pytest.raises(ValueError):
            bands.check_value(100.5)
        assert check_number(100) == 100.0

def test_scores_of_rubrics():
    """ The score of a task is the sum of the weights of the criteria × their fractions, a
    criterion without value counting 0, or None without values """
    with app.app_context():
        rubric = rubric_of([30, 40, 30], scale_of(DISCRETE, HELP))
        assert rubric.score([3, 3, 3]) == 100 and rubric.score([0, 0, 0]) == 0
        assert rubric.score([3, 2, None]) == 56.67
        assert rubric.score([None, None, None]) is None and rubric.score(None) is None
        assert rubric.check_values([3, None, 1]) == [3.0, None, 1.0]
        for values in ([3, 2], [3, 2, 1, 0], 'x', [3, 2, 1.5]):
            with pytest.raises(ValueError):
                rubric.check_values(values)
        assert rubric_of([100], scale_of(CONTINUOUS, BANDS)).score([72.456]) == 72.46

def add_rubric_component(section_id: int, kind: str = DISCRETE, levels: list = None,
        criteria: list = None) -> int:
    """ Add a component Labs of 3 tasks weighing 20% to the scheme of the section, after the ones
    of the catalog (30% and 50%), graded with a rubric Lab rubric of the given criteria (CRITERIA,
    without their scales) in a scale Help of the given kind and levels (HELP), both of the section.
    Return the id of the component """
    return add_labs(section_id, kind, levels, criteria=CRITERIA if criteria is None else criteria)

def add_scale_component(section_id: int, kind: str = DISCRETE, levels: list = None) -> int:
    """ Add a component Labs as add_rubric_component() does, graded with the scale Help of the
    given kind and levels (HELP) of the section. Return the id of the component """
    return add_labs(section_id, kind, levels)

def add_labs(section_id: int, kind: str, levels: list | None, criteria: list = None) -> int:
    """ Add a component Labs of 3 tasks weighing 20% to the scheme of the section, after the ones
    of the catalog (30% and 50%), graded with a scale Help of the given kind and levels (HELP) of
    the section, or with a rubric Lab rubric of the given criteria in that scale. Return the id of
    the component """
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        owner = { 'course_id': section.course_id, 'owner_section_id': section_id }
        scale = scale_of(kind, HELP if levels is None else levels)
        scale.course_id, scale.owner_section_id, scale.name = (*owner.values(), 'Help')
        for level in scale.levels:
            level.description = f'{level.name} descriptor'
        breakdown = { 'rubric': None, 'scale': scale }
        if criteria is not None:
            breakdown = { 'scale': None, 'rubric': Rubric(name='Lab rubric', description='',
                **owner, criteria=[RubricCriterion(position=position, name=row['name'],
                weight=row['weight'], description=row.get('description', ''), scale=scale)
                for position, row in enumerate(criteria)]) }
        scheme = section.assessment_scheme
        values = scheme.values()
        values['components'][0]['weight'] = 30
        values['components'][1]['weight'] = 50
        values['components'].append({ 'component_id': None, 'kind': 'tasks', 'name': 'Labs',
            'task_count': 3, 'counted': None, 'description': '', 'weight': 20, **breakdown })
        scheme.update(values)
        db.session.commit()
        return scheme.components[-1].id

class Component:
    """ A component of tasks, with a rubric, a scale, or neither """
    def __init__(self, rubric, scale=None):
        self.rubric = rubric
        self.scale = scale

def test_fields_of_tasks_with_rubrics():
    """ A task with a rubric takes the values of its criteria and computes its score, and one
    without a rubric takes its score """
    with app.app_context():
        rubric = rubric_of([50, 50], scale_of(DISCRETE, HELP))
        assert component_fields(Component(rubric), { 'criteria': [3, None] }) == {
            'criterion_values': [3.0, None], 'score': 50.0 }
        assert component_fields(Component(rubric), { 'criteria': [None, None],
            'student_notes': 'x' }) == { 'criterion_values': None, 'score': None,
            'student_notes': 'x' }
        assert component_fields(Component(None), { 'score': 80 }) == { 'score': 80 }
        for component, fields in ((Component(rubric), { 'score': 80 }),
                (Component(None), { 'criteria': [1] })):
            with pytest.raises(ValueError):
                component_fields(component, fields)

def test_fields_of_tasks_with_scales():
    """ A task with a scale takes its value and computes its score: the share of the top level of a
    discrete scale, or the value of a continuous one; it takes no score nor criteria """
    with app.app_context():
        help_scale, bands = scale_of(DISCRETE, HELP), scale_of(CONTINUOUS, BANDS)
        assert component_fields(Component(None, help_scale), { 'scale_value': 2 }) == {
            'scale_value': 2.0, 'score': 66.67 }
        assert component_fields(Component(None, bands), { 'scale_value': 75.555 }) == {
            'scale_value': 75.56, 'score': 75.56 }
        assert component_fields(Component(None, bands), { 'scale_value': None }) == {
            'scale_value': None, 'score': None }
        for component, fields in ((Component(None, help_scale), { 'scale_value': 1.5 }),
                (Component(None, help_scale), { 'score': 80 }),
                (Component(None, help_scale), { 'criteria': [1] }),
                (Component(None, bands), { 'scale_value': 100.5 }),
                (Component(None, None), { 'scale_value': 1 }),
                (Component(rubric_of([100], help_scale)), { 'scale_value': 1 })):
            with pytest.raises(ValueError):
                component_fields(component, fields)

# Form of the schemes ------------------------------------------------------------------------------

def rubric_fields(index: int, ref: str, criteria: list, name: str = '', **fields) -> dict:
    """ Return the fields of a rubric in the form of the schemes, at the given index, with the
    given criteria ({field: value}) and fields """
    values = { 'ref': ref, 'name': name, 'description': '', **fields }
    data = { f'rubrics-{index}-{field}': str(value) for field, value in values.items() }
    for position, row in enumerate(criteria):
        data.update({ f'rubrics-{index}-criteria-{position}-{field}': str(value)
            for field, value in { 'description': '', **row }.items() })
    return data

def scale_fields(index: int, ref: str, levels: list, name: str = '', continuous: bool = False,
        **fields) -> dict:
    """ Return the fields of a scale in the form of the schemes, at the given index, with the given
    levels ((name, value)) and fields, continuous with its box checked """
    values = { 'ref': ref, 'name': name, 'description': '', **fields }
    if continuous:
        values['continuous'] = 'y'
    data = { f'scales-{index}-{field}': str(value) for field, value in values.items() }
    for position, (level, value) in enumerate(levels):
        data.update({ f'scales-{index}-levels-{position}-name': level,
            f'scales-{index}-levels-{position}-value': str(value),
            f'scales-{index}-levels-{position}-description': f'{level} descriptor' })
    return data

def apply_rubric(client, section_id: int, criteria: list = None, levels: list = None,
        names: tuple = ('Lab rubric', 'Help'), **fields):
    """ Send the form of the schemes of the section with a component Labs of 3 tasks graded with
    a new rubric of the given criteria (CRITERIA), with a new scale of the given levels (HELP),
    with the given names of the rubric and of the scale, and the given fields, which replace the
    ones of the form """
    data = { **task_row(2, 'Labs', 3, 20, breakdown='rn1'),
        **rubric_fields(0, 'rn1', CRITERIA if criteria is None else criteria, names[0]),
        **scale_fields(0, 'ln1', HELP if levels is None else levels, names[1]),
        **CATALOG_WEIGHTS }
    return apply_assessment(client, section_id, { **data, **fields })

def labs(section_id: int):
    """ Return the component Labs of the scheme of the section, its rubric as (id, name, owner
    section id, [(name, weight, scale id)]), and its scales as [(id, name, kind, [(name,
    value)])] """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        component = next((component for component in scheme.components
            if component.name == 'Labs'), None)
        rubric = component and component.rubric
        if rubric is None:
            return component and component.id, None, []
        return component.id, (rubric.id, rubric.name, rubric.owner_section_id,
            [(criterion.name, criterion.weight, criterion.scale_id)
                for criterion in rubric.criteria]), [(scale.id, scale.name, scale.kind,
            [(level.name, level.value) for level in scale.levels]) for scale in rubric.scales()]

def counts() -> tuple:
    """ Return the number of rubrics and of scales of the database, without the ones of VygOJ """
    with app.app_context():
        return tuple(db.session.query(model).filter(model.course_id.is_not(None)).count()
            for model in (Rubric, Scale))

@pytest.fixture(name='teaching_section')
def fixture_teaching_section(client, professor, course_repo) -> tuple:
    """ A section of the sample course, whose professor is logged in. Return the client and the id
    of the section """
    assert course_repo
    client.login(professor)
    return client, support.add_section(app)

def test_rubric_of_a_component(teaching_section, log_events):
    """ A component of tasks graded with a new rubric makes it, with its criteria and the new scale
    of their levels, owned by the section; the page shows them in fieldsets of their own, after
    the schemes, and the activity log keeps them """
    client, section_id = teaching_section
    assert apply_rubric(client, section_id).status_code == 302
    _, rubric, scales = labs(section_id)
    scale_id = scales[0][0]
    assert rubric[1:] == ('Lab rubric', section_id, [('Explains', 30, scale_id),
        ('Applies', 40, scale_id), ('Transfers', 30, scale_id)])
    assert scales == [(scale_id, 'Help', DISCRETE, HELP)]
    after = log_events('assessment_apply')[0]['data']['after']
    assert after['schemes'][0]['components'][2]['rubric_id'] == rubric[0]
    assert [values['name'] for values in after['rubrics']] == ['Lab rubric']
    assert after['scales'][0]['levels'][1] == { 'name': 'Much help', 'value': 1,
        'description': 'Much help descriptor' }
    text = check_page(client, f'/section/{section_id}').text
    assert re.search(rf'<option value="?r{rubric[0]}"? selected>Lab rubric</option>', text)
    assert re.search(rf'<fieldset class="?rubric"? data-ref="?r{rubric[0]}"?>', text)
    assert re.search(rf'<fieldset class="?scale"? data-ref="?l{scale_id}"? data-kind="?discrete',
        text)
    assert re.search(r'name="?rubrics-0-criteria-1-description"?[^>]*>Uses it in a lab', text)
    assert re.search(rf'<option value="?l{scale_id}"? selected>Help</option>', text)
    assert re.search(r'name="?scales-0-levels-3-value"?[^>]*value="?3"?', text)

def test_continuous_scales(teaching_section):
    """ A continuous scale starts at 0, and the values of its levels are their minimums """
    client, section_id = teaching_section
    response = apply_rubric(client, section_id, [{ 'name': 'Grade', 'weight': 100,
        'scale': 'ln1' }], BANDS, **{ 'scales-0-continuous': 'y' })
    assert response.status_code == 302
    assert labs(section_id)[2][0][2:] == (CONTINUOUS, BANDS)
    text = check_page(client, f'/section/{section_id}').text
    assert re.search(r'<fieldset class="?scale"? data-ref="?l\d+"? data-kind="?continuous', text)
    assert re.search(r'<input checked[^>]* name="?scales-0-continuous"? type="?checkbox', text)
    response = apply_rubric(client, section_id, [{ 'name': 'Grade', 'weight': 100,
        'scale': 'ln1' }], [('Low', 10), ('High', 60)], ('Other', 'Other'),
        **{ 'scales-0-continuous': 'y' })
    assert response.status_code == 200
    assert 'The first level of a continuous scale starts at 0.' in response.text

@pytest.mark.parametrize('fields, error', [
    ({ 'rubrics-0-criteria-2-weight': '20' }, 'The weights of the criteria must sum 100%.'),
    ({ 'rubrics-0-criteria-2-name': 'explains' }, 'Another criterion has this name.'),
    ({ 'rubrics-0-criteria-2-name': '' }, 'Write the name of the criterion.'),
    ({ 'rubrics-0-criteria-2-scale': 'l999999' }, 'Choose a scale of the list.'),
    ({ 'rubrics-0-criteria-2-scale': 'ln2' }, 'Choose a scale of the list.'),
    ({ 'rubrics-0-criteria-2-scale': 'x' }, 'Choose a scale of the list.'),
    ({ 'components-2-breakdown': 'r999999' }, 'Choose a breakdown of the list.'),
    ({ 'components-2-breakdown': 'rn2' }, 'Choose a breakdown of the list.'),
    ({ 'scales-0-levels-2-value': '1' }, 'The value of a level must be higher than the one of the'
        ' level before it.'),
    ({ 'scales-0-levels-2-value': '101' }, 'Number must be between 0 and 100.'),
    ({ 'scales-0-levels-2-name': 'much help' }, 'Another level has this name.'),
    ({ 'rubrics-0-ref': 'r999999' }, 'Copy the rubric or scale of another section to change it.'),
    ({ 'scales-0-ref': 'rn1' }, 'Copy the rubric or scale of another section to change it.'),
    ({ 'rubrics-0-name': 'x' * 61 }, 'Field cannot be longer than 60 characters.'),
])
def test_errors_of_rubrics(teaching_section, fields, error):
    """ The errors of a rubric or of a scale show in the form again, and nothing changes """
    client, section_id = teaching_section
    response = apply_rubric(client, section_id, **fields)
    assert response.status_code == 200
    assert error in response.text
    assert counts() == (0, 0) and labs(section_id)[0] is None

def test_rows_of_rubrics_and_scales(teaching_section):
    """ A rubric has at least a criterion, and a scale at least two levels """
    client, section_id = teaching_section
    response = apply_rubric(client, section_id, criteria=[], levels=[('Only', 0)],
        **{ 'scales-0-levels-0-name': 'Only' })
    assert response.status_code == 200
    assert 'A rubric has at least one criterion.' in response.text
    assert 'A scale has at least 2 levels.' in response.text

def test_names_of_rubrics_and_scales(teaching_section):
    """ The names of rubrics and of scales are unique without regard to case, each kind apart, and
    checked while the professor types them """
    client, section_id = teaching_section
    assert apply_rubric(client, section_id).status_code == 302
    _, rubric, scales = labs(section_id)
    other = support.add_section(app, number=2)
    response = apply_rubric(client, other, names=('LAB RUBRIC', 'help'))
    assert response.status_code == 200
    assert 'Another rubric has this name.' in response.text
    assert 'Another scale has this name.' in response.text
    url = f'/section/{section_id}/assessment/name'
    for name, ref, available in (('lab rubric', 'rn2', False), ('lab rubric', f'r{rubric[0]}',
            True), ('Help', 'ln3', False), ('Help', f'l{scales[0][0]}', True),
            ('Lab rubric', 'ln3', True), ('Help', 'n1', True)):
        answer = client.get(url, query_string={ 'name': name, 'ref': ref }).get_json()
        assert answer['available'] is available, (name, ref)
    answer = client.get(url, query_string={ 'name': 'Lab rubric', 'ref': 'rn9' }).get_json()
    assert answer == { 'available': False, 'error': 'Another rubric has this name.' }

def test_unused_rubrics_are_deleted(teaching_section):
    """ A rubric and a scale without name that no component uses anymore are deleted, and the ones
    with a name stay """
    client, section_id = teaching_section
    assert apply_rubric(client, section_id, names=('', '')).status_code == 302
    assert counts() == (1, 1)
    component_id = labs(section_id)[0]
    assert apply_assessment(client, section_id, task_row(2, 'Labs', 3, 20, breakdown='',
        component_id=component_id), **CATALOG_WEIGHTS).status_code == 302
    assert counts() == (0, 0) and labs(section_id)[1] is None
    assert apply_rubric(client, section_id).status_code == 302
    assert apply_assessment(client, section_id, task_row(2, 'Labs', 3, 20, breakdown='',
        component_id=labs(section_id)[0]), **CATALOG_WEIGHTS).status_code == 302
    assert counts() == (1, 1)

def test_rubrics_of_other_sections(teaching_section):
    """ A rubric with a name of another section of the professor may grade a component, read only:
    the page shows it with Copy, and a request that changes it is rejected """
    client, section_id = teaching_section
    assert apply_rubric(client, section_id).status_code == 302
    _, rubric, scales = labs(section_id)
    other = support.add_section(app, number=2)
    response = apply_assessment(client, other, task_row(2, 'Labs', 3, 20,
        breakdown=f'r{rubric[0]}'), **CATALOG_WEIGHTS)
    assert response.status_code == 302
    assert labs(other)[1] == rubric
    text = check_page(client, f'/section/{other}').text
    assert re.search(rf'<fieldset class="?rubric"? data-ref="?r{rubric[0]}"? disabled>', text)
    assert 'Read only: it is the rubric of CI0112, section 001. Copy it to change it.' in text
    assert re.search(rf'<fieldset class="?scale"? data-ref="?l{scales[0][0]}"?[^>]* disabled>',
        text)
    response = apply_assessment(client, other, task_row(2, 'Labs', 3, 20,
        breakdown=f'r{rubric[0]}', component_id=labs(other)[0]),
        rubric_fields(0, f'r{rubric[0]}', CRITERIA, 'Changed'), **CATALOG_WEIGHTS)
    assert response.status_code == 200
    assert 'Copy the rubric or scale of another section to change it.' in response.text
    text = check_page(client, f'/section/{section_id}').text
    assert 'Other sections use it, so its changes apply to them too: CI0112, section 002.' in text

# Grades of tasks with rubrics ---------------------------------------------------------------------

@pytest.fixture(name='rubric_page')
def fixture_rubric_page(teaching_section, student) -> tuple:
    """ The student enrolled in a section whose component Labs is graded with the rubric of the
    labs. Return the client, the id of the section, the URL of the tasks of the component in the
    page of the student, and the id of the component """
    client, section_id = teaching_section
    support.enroll(app, student, section_id)
    assert apply_rubric(client, section_id).status_code == 302
    component_id = labs(section_id)[0]
    return client, section_id, f'/section/{section_id}/student/{student.id}/task/{component_id}', \
        component_id

def test_grades_with_a_rubric(rubric_page, student, log_events):
    """ The professor grades each criterion of a task of a component with a rubric, and the server
    computes its score, answered with the levels of the criteria; the log keeps the values """
    client, section_id, url, component_id = rubric_page
    answer = client.post_json(f'{url}/1', { 'criteria': [3, 2, None] }).get_json()
    assert answer['task']['score'] == 56.67
    assert answer['task']['criteria'] == [{ 'value': 3, 'text': '3', 'level': 'Without help' },
        { 'value': 2, 'text': '2', 'level': 'Little help' },
        { 'value': None, 'text': '', 'level': '' }]
    assert answer['components'][str(component_id)]['grade']['text'] == '18.89'
    event = log_events('task_grade')[0]['data']
    assert event['criteria'] == [3, 2, None] and event['score'] == 56.67
    for body in ({ 'score': 50 }, { 'criteria': [1.5, 0, 0] }, { 'criteria': [3, 2] },
            { 'criteria': [3, 2, 4] }, { 'criteria': ['3', 2, 1] }):
        assert client.post_json(f'{url}/2', body).status_code == 400, body
    answer = client.post_json(f'{url}/1', { 'criteria': [None, None, None] }).get_json()
    assert answer['task']['score'] is None
    assert log_events('task_grade')[1]['data']['criteria'] is None
    page = check_page(client, f'/section/{section_id}/student/{student.id}').text
    assert re.search(r'<th scope="?col"? class="?criterion"? title="?Uses it in a lab"?>Applies '
        r'<small class="?criterion_weight"?>\(40%\)', page)
    assert len(re.findall(r'<select name="?criterion"?', page)) == 9
    assert re.search(r'<details class="?rubric"?>\s*<summary><h(\d)>Rubric: Lab rubric</h\1>',
        page)

def test_rubric_in_the_course_page(rubric_page, student):
    """ The student reads the levels of the criteria of their tasks, the score, and the rubric with
    the descriptors of its levels, never the notes for the professor """
    client, _, url, _ = rubric_page
    client.post_json(f'{url}/1', { 'criteria': [3, 2, 1], 'professor_notes': 'Private' })
    client.login(student)
    text = check_page(client, f'/course/{support.SAMPLE_COURSE}').text
    assert re.search(r'<td class="?criterion"?>Without help</td>\s*<td class="?criterion"?>Little'
        r' help</td>\s*<td class="?criterion"?>Much help</td>\s*<td class="?score"?'
        r' data-grade-level="?\w+"?>66.67</td>', text)
    assert 'Rubric: Lab rubric' in text and 'Little help descriptor' in text
    assert 'Uses it in a lab' in text and 'Private' not in text

def test_locked_rubrics(rubric_page):
    """ A rubric that graded a task keeps its criteria, and its scale its levels, whatever a request
    sends: only their names and descriptions change, the page shows their rows read only with
    Copy, and the component keeps its rubric """
    client, section_id, url, component_id = rubric_page
    client.post_json(f'{url}/1', { 'criteria': [3, 2, 1] })
    _, rubric, scales = labs(section_id)
    rubric_id, scale_id = rubric[0], scales[0][0]
    fields = { 'components-2-breakdown': f'r{rubric_id}', 'components-2-component_id':
        str(component_id), 'rubrics-0-ref': f'r{rubric_id}', 'scales-0-ref': f'l{scale_id}',
        'rubrics-0-criteria-0-weight': '50', 'rubrics-0-criteria-1-weight': '20',
        'scales-0-levels-3-value': '4', 'scales-0-continuous': 'y' }
    response = apply_rubric(client, section_id, names=('Labs 2027', 'Help 2027'),
        **fields)
    assert response.status_code == 302
    _, rubric_after, scales_after = labs(section_id)
    assert rubric_after == (rubric_id, 'Labs 2027', section_id, rubric[3])
    assert scales_after == [(scale_id, 'Help 2027', DISCRETE, HELP)]
    text = check_page(client, f'/section/{section_id}').text
    assert re.search(rf'<fieldset class="?rubric"? data-ref="?r{rubric_id}"? data-locked>', text)
    assert 'It graded tasks or concepts already, so only its name and description change.' in text
    assert re.search(r'<input [^>]*disabled[^>]* name="?rubrics-0-criteria-0-weight"?', text)
    assert re.search(r'<input [^>]*disabled[^>]* name="?scales-0-levels-0-value"?', text)
    response = apply_assessment(client, section_id, task_row(2, 'Labs', 3, 20, breakdown='',
        component_id=component_id), **CATALOG_WEIGHTS)
    assert response.status_code == 200
    assert 'The component has graded tasks already: its breakdown cannot change.' in response.text

# Components graded with a scale -------------------------------------------------------------------

def apply_scale(client, section_id: int, levels: list = None, name: str = 'Help',
        continuous: bool = False, **fields):
    """ Send the form of the schemes of the section with a component Labs of 3 tasks graded with a
    new scale of the given levels (HELP), name, and kind, and the given fields, which replace the
    ones of the form """
    data = { **task_row(2, 'Labs', 3, 20, breakdown='ln1'),
        **scale_fields(0, 'ln1', HELP if levels is None else levels, name, continuous),
        **CATALOG_WEIGHTS }
    return apply_assessment(client, section_id, { **data, **fields })

def labs_scale(section_id: int) -> tuple:
    """ Return the id of the component Labs of the scheme of the section, and its scale as (id,
    name, kind, [(name, value)]), or None """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        component = next(component for component in scheme.components
            if component.name == 'Labs')
        scale = component.scale
        return component.id, scale and (scale.id, scale.name, scale.kind,
            [(level.name, level.value) for level in scale.levels])

def test_scale_of_a_component(teaching_section, log_events):
    """ A component of tasks graded with a new scale makes it, owned by the section: the breakdown
    chooses it among the grading scales, before the rubrics and the assessment schemes, and its
    fieldset follows the schemes; the activity log keeps it """
    client, section_id = teaching_section
    assert apply_scale(client, section_id).status_code == 302
    _, scale = labs_scale(section_id)
    assert scale[1:] == ('Help', DISCRETE, HELP)
    after = log_events('assessment_apply')[0]['data']['after']
    assert after['schemes'][0]['components'][2]['scale_id'] == scale[0]
    assert after['schemes'][0]['components'][2]['rubric_id'] is None
    assert [values['name'] for values in after['scales']] == ['Help']
    text = check_page(client, f'/section/{section_id}').text
    assert re.search(rf'<option value(?:="?"?)?>Direct grade</option>\s*<optgroup label="?Grading '
        rf'scales"? class="?scales"?>\s*<option value="?l{scale[0]}"? selected>Help</option>\s*'
        r'<option value="?l\d+"?>Mediation</option>\s*<option value="?new_scale"? '
        r'class="?create"?>Create a scale</option>\s*</optgroup>\s*'
        r'<optgroup label="?Rubrics"?', text)
    assert re.search(r'<optgroup label="?Assessment schemes"? class="?schemes"?>', text)
    assert 'Nested schemes' not in text
    assert re.search(rf'<fieldset class="?scale"? data-ref="?l{scale[0]}"? data-kind="?discrete"?>'
        r'\s*<legend><button [^>]*title="?Used by: Labs"?><span class="?title"?>Scale of Help'
        r'</span></button>', text)

@pytest.mark.parametrize('fields, error', [
    ({ 'components-2-breakdown': 'l999999' }, 'Choose a breakdown of the list.'),
    ({ 'components-2-breakdown': 'ln2' }, 'Choose a breakdown of the list.'),
    ({ 'components-2-breakdown': 'lx' }, 'Choose a breakdown of the list.'),
    ({ 'scales-0-levels-1-value': '0' }, 'The value of a level must be higher than the one of the'
        ' level before it.'),
])
def test_errors_of_scales_of_components(teaching_section, fields, error):
    """ A breakdown takes only the scales of the list, and the errors of its scale show in the form
    again, and nothing changes """
    client, section_id = teaching_section
    response = apply_scale(client, section_id, **fields)
    assert response.status_code == 200
    assert error in response.text
    assert counts() == (0, 0)

def test_scales_of_components_are_shared(teaching_section):
    """ A scale without name that no component nor criterion uses anymore is deleted; one with a
    name of another section of the professor may grade a component, read only, and the page tells
    the users of the scale """
    client, section_id = teaching_section
    assert apply_scale(client, section_id, name='').status_code == 302
    assert counts() == (0, 1)
    component_id = labs_scale(section_id)[0]
    assert apply_assessment(client, section_id, task_row(2, 'Labs', 3, 20, breakdown='',
        component_id=component_id), **CATALOG_WEIGHTS).status_code == 302
    assert counts() == (0, 0) and labs_scale(section_id)[1] is None
    assert apply_scale(client, section_id).status_code == 302
    scale = labs_scale(section_id)[1]
    other = support.add_section(app, number=2)
    response = apply_assessment(client, other, task_row(2, 'Labs', 3, 20,
        breakdown=f'l{scale[0]}'), **CATALOG_WEIGHTS)
    assert response.status_code == 302
    assert labs_scale(other)[1] == scale
    text = check_page(client, f'/section/{other}').text
    assert re.search(rf'<fieldset class="?scale"? data-ref="?l{scale[0]}"?[^>]* disabled>', text)
    assert 'Read only: it is the scale of CI0112, section 001. Copy it to change it.' in text
    text = check_page(client, f'/section/{section_id}').text
    assert 'Other sections use it, so its changes apply to them too: CI0112, section 002.' in text

@pytest.fixture(name='scale_page')
def fixture_scale_page(teaching_section, student, request) -> tuple:
    """ The student enrolled in a section whose component Labs is graded with the scale Help, or
    with the bands of a final grade, continuous, with the parameter continuous. Return the client,
    the id of the section, the URL of the tasks of the component in the page of the student, and
    the id of the component """
    client, section_id = teaching_section
    support.enroll(app, student, section_id)
    continuous = getattr(request, 'param', False)
    assert apply_scale(client, section_id, BANDS if continuous else HELP,
        continuous=continuous).status_code == 302
    component_id = labs_scale(section_id)[0]
    return client, section_id, f'/section/{section_id}/student/{student.id}/task/{component_id}', \
        component_id

def test_grades_with_a_discrete_scale(scale_page, student, log_events):
    """ The professor chooses the level of a task of a component with a discrete scale, and the
    server computes its score, the share of the top level, read only in the page; the log keeps
    the value """
    client, section_id, url, component_id = scale_page
    answer = client.post_json(f'{url}/1', { 'scale_value': 2 }).get_json()
    assert answer['task']['score'] == 66.67
    assert answer['task']['scale_value'] == { 'value': 2, 'text': '2', 'level': 'Little help' }
    assert answer['components'][str(component_id)]['grade']['text'] == '22.22'
    event = log_events('task_grade')[0]['data']
    assert event['scale_value'] == 2 and event['score'] == 66.67 and 'criteria' not in event
    for body in ({ 'score': 50 }, { 'scale_value': 1.5 }, { 'scale_value': '2' },
            { 'criteria': [1] }, { 'scale_value': 4 }):
        assert client.post_json(f'{url}/2', body).status_code == 400, body
    page = check_page(client, f'/section/{section_id}/student/{student.id}').text
    assert re.search(r'<th scope="?col"? class="?scale_level"?>Level</th>\s*<th scope="?col"? '
        r'class="?score"?>Score</th>', page)
    assert len(re.findall(r'<td class="?scale_level"?><select name="?scale_value"?', page)) == 3
    assert re.search(r'<option value="?2"? title="?Little help descriptor"? selected>Little help '
        r'\(2\)</option>', page)
    assert re.search(r'<td class="?score"? data-grade-level="?\w+"?>66.67</td>', page)
    assert re.search(r'<details class="?rubric"?>\s*<summary><h(\d)>Scale: Help</h\1>', page)
    answer = client.post_json(f'{url}/1', { 'scale_value': None }).get_json()
    assert answer['task']['score'] is None and answer['task']['scale_value']['level'] == ''
    assert log_events('task_grade')[1]['data']['scale_value'] is None

@pytest.mark.parametrize('scale_page', [True], indirect=True)
def test_grades_with_a_continuous_scale(scale_page, student):
    """ The professor chooses the level of a task of a component with a continuous scale and types
    its value, which is its score; the field of the value of a task without value is disabled """
    client, section_id, url, _ = scale_page
    answer = client.post_json(f'{url}/1', { 'scale_value': 75.256 }).get_json()
    assert answer['task']['score'] == 75.26
    assert answer['task']['scale_value'] == { 'value': 75.26, 'text': '75.26', 'level': 'Good' }
    assert client.post_json(f'{url}/2', { 'scale_value': 101 }).status_code == 400
    page = check_page(client, f'/section/{section_id}/student/{student.id}').text
    assert len(re.findall(r'<td class="?scale_level"?><select name="?scale_level"?', page)) == 3
    assert re.search(r'<option value="?72.5"?[^>]* selected>Good</option>', page)
    assert re.search(r'<td class="?score"?><input [^>]*name="?scale_value"?[^>]*value="?75.26"?',
        page)
    fields = re.findall(r'<td class="?score"?>(<input [^>]*name="?scale_value"?[^>]*>)', page)
    assert ['disabled' in field for field in fields] == [False, True, True]

def test_scale_in_the_course_page(scale_page, student):
    """ The student reads the level and the score of their tasks, and the scale with the
    descriptors of its levels """
    client, _, url, _ = scale_page
    client.post_json(f'{url}/1', { 'scale_value': 3, 'professor_notes': 'Private' })
    client.login(student)
    text = check_page(client, f'/course/{support.SAMPLE_COURSE}').text
    assert re.search(r'<td class="?scale_level"?>Without help</td>\s*<td class="?score"?'
        r' data-grade-level="?\w+"?>100</td>', text)
    assert 'Scale: Help' in text and 'Little help descriptor' in text and 'Private' not in text

def test_locked_scales_of_components(scale_page):
    """ A scale that graded a task of a component keeps its levels and its kind, whatever a request
    sends, and the component keeps its breakdown """
    client, section_id, url, component_id = scale_page
    client.post_json(f'{url}/1', { 'scale_value': 1 })
    scale = labs_scale(section_id)[1]
    response = apply_scale(client, section_id, name='Help 2027', **{
        'components-2-breakdown': f'l{scale[0]}', 'components-2-component_id': str(component_id),
        'scales-0-ref': f'l{scale[0]}', 'scales-0-levels-3-value': '4',
        'scales-0-continuous': 'y' })
    assert response.status_code == 302
    assert labs_scale(section_id)[1] == (scale[0], 'Help 2027', DISCRETE, HELP)
    text = check_page(client, f'/section/{section_id}').text
    assert re.search(rf'<fieldset class="?scale"? data-ref="?l{scale[0]}"?[^>]* data-locked>', text)
    response = apply_assessment(client, section_id, task_row(2, 'Labs', 3, 20, breakdown='',
        component_id=component_id), **CATALOG_WEIGHTS)
    assert response.status_code == 200
    assert 'The component has graded tasks already: its breakdown cannot change.' in response.text
