""" Named and nested assessment schemes (#229, src/courses/assessment_form.py and scheme_tree.py):
the components of a scheme broken down by nested schemes, which the form of the scheme of a section
makes and changes at once, with their names, checked while the professor types them; the rules of
the tree (no scheme inside itself, nor twice, nor too deep) and of the grades of its tasks; the
grades of the tasks of nested schemes in the pages of the student, the section, and the course;
and the schemes with a name that other sections use, read only, copy, or choose. The form in a
browser is in browser/test_page_behavior.py """
import re

import pytest

import conftest
import support
from test_courses import apply_assessment, section_progress, task_row
from test_pages import check_page
from test_task_grades import task_grades
from courses.assessment_scheme import AssessmentScheme
from courses.course_section import CourseSection
from db import db

app = conftest.app

# The weights of the components of the catalog beside a component of 20%
CATALOG_WEIGHTS = { 'components-0-weight': '30', 'components-1-weight': '50' }
# The nested scheme of the projects: two projects of a task each, which weigh 40% and 60%
PROJECTS = [{ 'name': 'Project 1', 'task_count': 1, 'weight': 40 },
    { 'name': 'Project 2', 'task_count': 1, 'weight': 60 }]

def breakdown(index: int, ref: str, rows: list, name: str = '', **fields) -> dict:
    """ Return the fields of a nested scheme in the form of the schemes, at the given index, with
    the given rows ({field: value}) and fields """
    values = { 'ref': ref, 'name': name, 'description': '', **fields }
    data = { f'breakdowns-{index}-{field}': str(value) for field, value in values.items() }
    for position, row in enumerate(rows):
        row = { 'component_id': '', 'task_count': '', 'counted': '', 'breakdown': '',
            'description': '', **row }
        data.update({ f'breakdowns-{index}-components-{position}-{field}': str(value)
            for field, value in row.items() })
    return data

def projects_row(breakdown_ref: str = 'n1', **fields) -> dict:
    """ Return the row of the component Projects of the scheme of the section, broken down by the
    scheme of the ref, weighing 20% """
    return task_row(2, 'Projects', '', 20, breakdown=breakdown_ref, **fields)

def apply_projects(client, section_id: int, nested_name: str = 'P2pr27a', **fields):
    """ Send the form of the schemes of the section with the component Projects broken down by a
    new nested scheme of the given name (PROJECTS), and the given fields """
    return apply_assessment(client, section_id, projects_row(),
        breakdown(0, 'n1', PROJECTS, nested_name), **{ **CATALOG_WEIGHTS, **fields })

def tree(section_id: int) -> list:
    """ Return the schemes of the tree of the scheme of the section as (id, name, nested, owner
    section id, [(kind, name, task count, weight, breakdown id)]), in the order of the tree """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        return [(nested.id, nested.name, nested.nested, nested.owner_section_id,
            [(component.kind, component.name, component.task_count, component.weight,
                component.breakdown_id) for component in nested.components])
            for nested, _ in scheme.walk()]

@pytest.fixture(name='teaching_section')
def fixture_teaching_section(client, professor, course_repo) -> tuple:
    """ A section of the sample course, whose professor is logged in. Return the client and the id
    of the section """
    assert course_repo
    client.login(professor)
    return client, support.add_section(app)

# Nested schemes -----------------------------------------------------------------------------------

def test_nested_scheme(teaching_section, log_events):
    """ A component broken down by a new nested scheme makes it, with its name, owned by the
    section; the page shows it in a fieldset of its own, named by the component, with the tasks of
    its tree in the row of the component, and the activity log keeps the tree """
    client, section_id = teaching_section
    response = apply_projects(client, section_id, 'P2pr27a', name='Progra2-27a')
    assert response.status_code == 302
    root, nested = tree(section_id)
    assert root[1:4] == ('Progra2-27a', False, section_id)
    assert root[4][2] == ('scheme', 'Projects', None, 20, nested[0])
    assert nested[1:] == ('P2pr27a', True, section_id, [('tasks', 'Project 1', 1, 40, None),
        ('tasks', 'Project 2', 1, 60, None)])
    after = log_events('assessment_apply')[0]['data']['after']['schemes']
    assert [values['name'] for values in after] == ['Progra2-27a', 'P2pr27a']
    page = check_page(client, f'/section/{section_id}').text
    assert re.search(rf'<fieldset class="?scheme"? data-ref="?s{nested[0]}"? data-depth="?1"?>'
        r'\s*<legend><button [^>]*title="?Used by: Projects"?><span class="?title"?>Scheme of '
        r'[^<]+</span></button>', page)
    assert re.search(r'name="?breakdowns-0-name"?[^>]*value="?P2pr27a"?', page)
    assert re.search(rf'<option value="?s{nested[0]}"? data-task-total="?2"? selected>P2pr27a',
        page)
    assert re.search(r'<output class="?task_total"?>2</output>', page)
    # Applying the same values changes nothing
    rows = [{ **row, 'component_id': component_id }
        for row, component_id in zip(PROJECTS, component_ids(nested[0]))]
    response = apply_assessment(client, section_id,
        projects_row(f's{nested[0]}', component_id=component_ids(root[0])[2]),
        breakdown(0, f's{nested[0]}', rows, 'P2pr27a'), name='Progra2-27a', **CATALOG_WEIGHTS)
    assert response.status_code == 302 and len(log_events('assessment_apply')) == 1

def component_ids(scheme_id: int) -> list:
    """ Return the ids of the components of the scheme of the given id """
    with app.app_context():
        return [component.id for component
            in db.session.get(AssessmentScheme, scheme_id).components]

@pytest.mark.parametrize('rows, fields, error', [
    # The weights of a nested scheme sum 100
    ((breakdown(0, 'n1', [PROJECTS[0], { **PROJECTS[1], 'weight': 50 }]),), {},
        'The weights of the components must sum 100%.'),
    # Names are unique without regard to case
    ((breakdown(0, 'n1', PROJECTS, 'P2PR27A'), breakdown(1, 'n2', PROJECTS, 'p2pr27a'),
        task_row(3, 'Labs', '', 0, breakdown='n2')), {},
        'Another assessment scheme has this name.'),
    ((breakdown(0, 'n1', PROJECTS),), { 'components-2-breakdown': 's99999' },
        'Choose a breakdown of the list.'),
    ((breakdown(0, 'n1', PROJECTS),), { 'components-2-breakdown': 'scheme' },
        'Choose a breakdown of the list.'),
    ((breakdown(0, 'n1', [{ **PROJECTS[0], 'breakdown': 'n1' }, PROJECTS[1]]),), {},
        'A scheme cannot break down a component of itself.'),
    ((breakdown(0, 'n1', [{ **PROJECTS[0], 'breakdown': 'n2' }, PROJECTS[1]]),
        breakdown(1, 'n2', [{ 'name': 'Back', 'weight': 100, 'breakdown': 'n1' }])), {},
        'A scheme cannot break down a component of itself, nor of a scheme that breaks down'
        ' one of its components.'),
    ((breakdown(0, 'n1', [{ 'name': 'Two', 'weight': 100, 'breakdown': 'n2' }]),
        breakdown(1, 'n2', [{ 'name': 'Three', 'weight': 100, 'breakdown': 'n3' }]),
        breakdown(2, 'n3', [{ 'name': 'Four', 'weight': 100, 'breakdown': 'n4' }]),
        breakdown(3, 'n4', PROJECTS)), {},
        'Schemes nest at most 3 levels below the scheme of the section.'),
    # A nested scheme breaks down one component of a tree
    ((breakdown(0, 'n1', PROJECTS), task_row(3, 'Labs', '', 0, breakdown='n1')), {},
        'A nested scheme breaks down only one component of a tree, since its tasks have the'
        ' same grades.'),
    ((breakdown(0, 'n0', PROJECTS),), {}, 'This scheme is read only: copy it to change it.'),
])
def test_errors_of_nested_schemes(teaching_section, rows, fields, error):
    """ The form of the schemes is shown again with the errors of its nested schemes and of their
    tree, and nothing changes. The fields replace the ones of the rows """
    client, section_id = teaching_section
    before = tree(section_id)
    response = apply_assessment(client, section_id, projects_row(), *rows, fields,
        **CATALOG_WEIGHTS)
    assert response.status_code == 200
    assert error in response.text.replace('&#39;', "'")
    assert tree(section_id) == before

def test_unused_schemes_without_name_are_deleted(teaching_section):
    """ A nested scheme without name that no component uses anymore is deleted; one with a name
    stays, so other sections may use it """
    client, section_id = teaching_section
    apply_projects(client, section_id, '')
    nested = tree(section_id)[1][0]
    projects = component_ids(tree(section_id)[0][0])[2]
    apply_assessment(client, section_id,
        task_row(2, 'Projects', 2, 20, component_id=projects, breakdown=''), **CATALOG_WEIGHTS)
    assert tree(section_id)[0][4][2] == ('tasks', 'Projects', 2, 20, None)
    with app.app_context():
        assert db.session.get(AssessmentScheme, nested) is None
    apply_projects(client, section_id, 'Kept')
    nested = tree(section_id)[1][0]
    apply_assessment(client, section_id, task_row(2, 'Projects', 2, 20), **CATALOG_WEIGHTS)
    with app.app_context():
        assert db.session.get(AssessmentScheme, nested).name == 'Kept'

def test_name_of_a_scheme(teaching_section, client, student):
    """ The page asks whether a name is free while the professor types it: not the one of
    another scheme, without regard to case, but the one of the scheme itself, and no longer than
    the limit. Only the professor of the section asks """
    client, section_id = teaching_section
    apply_projects(client, section_id, 'P2pr27a')
    nested = tree(section_id)[1][0]
    url = f'/section/{section_id}/assessment/name'
    assert client.get(url, query_string={ 'name': ' p2PR27a ' }).get_json() == {
        'available': False, 'error': 'Another assessment scheme has this name.' }
    assert client.get(url, query_string={ 'name': 'P2pr27a', 'ref': f's{nested}' }).get_json()[
        'available']
    assert client.get(url, query_string={ 'name': 'Other' }).get_json()['available']
    assert client.get(url, query_string={ 'name': '' }).get_json()['available']
    assert not client.get(url, query_string={ 'name': 'x' * 61 }).get_json()['available']
    client.login(student)
    assert client.get(url, query_string={ 'name': 'Other' }).status_code == 403

# Grades of nested tasks ---------------------------------------------------------------------------

@pytest.fixture(name='projects_page')
def fixture_projects_page(client, professor, student, course_repo) -> tuple:
    """ The student enrolled in a section of the sample course, whose component Projects is broken
    down by two projects of a task each, and its professor logged in. Return the id of the
    section, the URL of the page of the student, and the ids of the components Projects, Project
    1, and Project 2 """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(professor)
    apply_projects(client, section_id)
    root, nested = tree(section_id)
    return (section_id, f'/section/{section_id}/student/{student.id}',
        component_ids(root[0])[2], *component_ids(nested[0]))

def test_grades_of_nested_tasks(client, projects_page, student, professor):
    """ A grade of a task of a nested scheme is answered with the grades of its component and of
    the component that it breaks down, weighed by the weights of the nested scheme, and the grade
    of the student in the section weighs that one. The pages show the components of the nested
    scheme inside the one that it breaks down """
    section_id, student_page, projects, first, second = projects_page
    answer = client.post_json(f'{student_page}/task/{first}/1', { 'score': 80 }).get_json()
    assert answer['components'] == {
        str(first): { 'grade': { 'text': '80.00', 'level': 'passed' }, 'dropped': [] },
        str(projects): { 'grade': { 'text': '32.00', 'level': 'failed' }, 'dropped': [] } }
    assert answer['grade']['components']['scheme2'] == { 'text': '32', 'level': 'failed' }
    assert answer['grade']['names'] == { 'scheme2': 'Projects' }
    assert client.post_json(f'{student_page}/task/{projects}/1', { 'score': 80 }).status_code \
        == 404
    page = check_page(client, student_page).text
    assert re.search(rf'<section class="?task_component"? data-kind="?scheme"? '
        rf'data-component="?scheme2"? data-component-id="?{projects}"?', page)
    assert re.search(r'<h4>Project 1 <small class="?component_weight"?>\(40%\)', page)
    assert re.search(r'<p class="?component_grade"?>Grade: <span class="?grade"? '
        r'data-grade-level="?failed"?>32.00%', page)
    contents = section_progress(check_page(client, f'/section/{section_id}'), 'others')[
        'contents']
    assert [(row['name'], row['number'], row['level']) for row in contents] == [
        ('scheme2', '3', 1), (f'component{first}', '3.1', 2), (f'{first}.1', '3.1.1', 3),
        (f'component{second}', '3.2', 2), (f'{second}.1', '3.2.1', 3)]
    client.login(student)
    page = check_page(client, '/course/CI0112').text
    assert re.search(r'<h4>Project 2 <small class="?component_weight"?>\(60%\)', page)
    client.login(professor)

def test_graded_nested_components_keep_their_grades(client, projects_page):
    """ A component of a nested scheme with grades is not removed, nor changes its breakdown, nor
    leaves the tree of the section, which keeps the scheme that has it """
    section_id, student_page, projects, first, second = projects_page
    client.post_json(f'{student_page}/task/{first}/1', { 'score': 80 })
    nested = tree(section_id)[1][0]
    kept = { **projects_row(f's{nested}', component_id=projects), **CATALOG_WEIGHTS }
    rows = [{ **PROJECTS[0], 'component_id': first }, { **PROJECTS[1], 'component_id': second }]
    before = tree(section_id)
    response = apply_assessment(client, section_id,
        breakdown(0, f's{nested}', [{ **rows[1], 'weight': 100 }], 'P2pr27a'), **kept)
    assert 'The component Project 1 has grades: it cannot be removed.' in response.text
    response = apply_assessment(client, section_id, breakdown(0, f's{nested}',
        [{ **rows[0], 'breakdown': 'n2' }, rows[1]], 'P2pr27a'),
        breakdown(1, 'n2', [{ 'name': 'Part', 'task_count': 1, 'weight': 100 }]), **kept)
    assert 'The component has graded tasks already: its breakdown cannot change.' in (
        response.text.replace('&#39;', "'"))
    response = apply_assessment(client, section_id,
        task_row(2, 'Projects', 2, 20, component_id=projects, breakdown=''), **CATALOG_WEIGHTS)
    assert 'The component Project 1 has grades: it cannot be removed.' in response.text
    assert tree(section_id) == before
    assert task_grades() == [(1, 80, '', True)]

def test_locked_breakdowns(client, projects_page):
    """ The page locks the breakdowns of the components with grades in their trees, and the
    browser does not send them: the components keep theirs, also below a new row """
    section_id, student_page, projects, first, second = projects_page
    client.post_json(f'{student_page}/task/{first}/1', { 'score': 80 })
    nested = tree(section_id)[1][0]
    page = client.get(f'/section/{section_id}').text
    for name in ('components-2-breakdown', 'breakdowns-0-components-0-breakdown'):
        assert re.search(r'<td class="?breakdown"? title="?The component has graded tasks'
            rf' already: its breakdown cannot change.?"? data-locked>\s*<select name="?{name}"?'
            r'[^>]* disabled>', page)
    assert re.search(r'<select name="?breakdowns-0-components-1-breakdown"? [^>]*'
        r'aria-label="?Breakdown"?>', page)
    row = { key.replace('components-2-', 'components-3-'): value
        for key, value in projects_row(component_id=projects).items()
        if not key.endswith('breakdown') }
    rows = [{ **PROJECTS[0], 'component_id': first }, { **PROJECTS[1], 'component_id': second }]
    response = apply_assessment(client, section_id, task_row(2, 'Labs', 1, 0), row,
        breakdown(0, f's{nested}', rows, 'P2pr27a'), **CATALOG_WEIGHTS)
    assert response.status_code == 302
    assert [component[1:] for component in tree(section_id)[0][4][2:]] == [
        ('Labs', 1, 0, None), ('Projects', None, 20, nested)]

# Schemes of other sections ------------------------------------------------------------------------

@pytest.fixture(name='shared_scheme')
def fixture_shared_scheme(teaching_section) -> tuple:
    """ Two sections of the sample course, the first one with a scheme named Progra2-27a, whose
    Projects are broken down by the nested scheme P2pr27a, which the second section uses. Return
    the client, the ids of the sections, and the ids of both schemes """
    client, first = teaching_section
    second = support.add_section(app, number=2)
    apply_projects(client, first, 'P2pr27a', name='Progra2-27a')
    root, nested = [scheme[0] for scheme in tree(first)]
    response = client.post(f'/section/{second}/assessment/use', data={ 'scheme_id': root })
    assert response.status_code == 302
    return client, first, second, root, nested

def test_schemes_of_other_sections(shared_scheme, log_events):
    """ A section uses the scheme with a name of another section of the professor, which shows
    read only in its page, with Copy, and which only the section that owns it changes: its page
    tells the other sections that use it, and so does Apply """
    client, first, second, root, nested = shared_scheme
    with app.app_context():
        assert db.session.get(CourseSection, second).assessment_scheme_id == root
    assert log_events('assessment_apply')[-1]['data']['section_id'] == second
    page = check_page(client, f'/section/{second}').text
    assert re.search(rf'<fieldset class="?scheme components"? data-ref="?s{root}"? '
        r'data-depth="?0"? disabled>', page)
    assert 'Read only: it is the scheme of CI0112, section 001. Copy it to change it.' in page
    assert re.search(r'class="?copy small quiet neutral', page)
    page = client.get(f'/section/{first}').text
    assert 'Other sections use it, so its changes apply to them too: CI0112, section 002.' in page
    # The section that owns it changes it, also for the other one
    ids = component_ids(root)
    response = apply_assessment(client, first, projects_row(f's{nested}', component_id=ids[2]),
        name='Progra2-27a', **{ 'components-0-weight': '20', 'components-1-weight': '60' })
    assert response.status_code == 302
    assert ('warning', 'The changes also apply to the sections that use the same schemes, whose'
        ' students must agree to them too: CI0112, section 002.') in client.flashes()
    # The other section cannot change it
    response = apply_assessment(client, second, projects_row(f's{nested}', component_id=ids[2]),
        ref=f's{root}', **CATALOG_WEIGHTS)
    assert 'This scheme is read only: copy it to change it.' in response.text
    assert tree(second)[0][4][0][3] == 20

def test_copy_of_a_scheme(shared_scheme):
    """ Copy makes the scheme of another section a new scheme of the section, which keeps the
    nested schemes of the original; a copy of a nested scheme takes its place in the components
    that the section changes """
    client, first, second, root, nested = shared_scheme
    response = apply_assessment(client, second, projects_row(f's{nested}'), ref='n0',
        name='Mine', **CATALOG_WEIGHTS)
    assert response.status_code == 302
    copy = tree(second)
    assert copy[0][0] != root and copy[0][1:4] == ('Mine', False, second)
    assert copy[1][0] == nested and copy[1][3] == first
    response = apply_assessment(client, second, projects_row('n1',
        component_id=component_ids(copy[0][0])[2]), breakdown(0, 'n1', PROJECTS, 'Ours'),
        name='Mine', ref=f's{copy[0][0]}', **CATALOG_WEIGHTS)
    assert response.status_code == 302
    assert tree(second)[1][1:4] == ('Ours', True, second)
    assert tree(first)[1][0] == nested

def test_preview_of_a_scheme(shared_scheme):
    """ The page of a section shows a scheme with a name of the professor that the URL chooses,
    read only, with Apply, which makes the section use it; another id is not shown """
    client, first, _, root, nested = shared_scheme
    third = support.add_section(app, number=3)
    page = client.get(f'/section/{third}', query_string={ 'scheme': root }).text
    assert re.search(r'<form method="?post"? id="?scheme_use"?', page)
    assert re.search(rf'<fieldset class="?scheme components"? data-ref="?s{root}"? '
        r'data-depth="?0"? disabled>', page)
    assert re.search(rf'<fieldset class="?scheme"? data-ref="?s{nested}"? data-depth="?1"? '
        'disabled>', page)
    assert re.search(rf'name="?shown"? type="?hidden"? value="?{root}"?', page)
    page = client.get(f'/section/{third}', query_string={ 'scheme': 99999 }).text
    assert 'id="scheme_use"' not in page and 'id=scheme_use' not in page
    assert client.get(f'/section/{third}', query_string={ 'scheme': first }).status_code == 200

def test_choice_of_a_scheme_keeps_grades(client, projects_page):
    """ A section does not use another scheme that leaves out the components with grades of its
    tasks, nor one that is not a scheme with a name of the professor """
    section_id, student_page, _, first, _ = projects_page
    client.post_json(f'{student_page}/task/{first}/1', { 'score': 80 })
    other = support.add_section(app, number=2)
    apply_assessment(client, other, name='Plain')
    plain = tree(other)[0][0]
    response = client.post(f'/section/{section_id}/assessment/use', data={ 'scheme_id': plain })
    assert response.status_code == 302 and 'scheme=' in response.location
    assert ('error', 'The component Project 1 has grades: it cannot be removed.') in (
        client.flashes())
    assert tree(section_id)[0][1] is None
    nested = tree(section_id)[1][0]
    assert client.post(f'/section/{other}/assessment/use',
        data={ 'scheme_id': nested }).status_code == 400

def test_deletion_of_the_professor(shared_scheme, admin, professor):
    """ Deleting the professor keeps their sections, whose units need them, with the schemes that
    they share, also the ones that break down components of other schemes """
    client, *_ = shared_scheme
    counts = [support.count(app, model) for model in (AssessmentScheme, CourseSection)]
    client.login(admin)
    assert client.post(f'/admin/users/{professor.id}/delete').status_code == 302
    assert [support.count(app, model) for model in (AssessmentScheme, CourseSection)] == counts
