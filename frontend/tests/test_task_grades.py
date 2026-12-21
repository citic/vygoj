""" Grades of the tasks of the components of tasks of the assessment scheme of a section (#229,
src/courses/task_grade.py, student_tasks.py, and section_student.py): the grade of a component, the
average of the best tasks that count of a student, and the fields of a change, checked; the Others
tab of the page of a student, whose scores and notes save themselves, and the task_grade event,
without the text of the notes; the grade of the student in the section with them; the Others tab
of the page of the section (src/courses/section_progress.py) and of the course page, read only;
and the rules of the form of the scheme that keep the grades (src/courses/assessment_form.py). The
pages in a browser are in browser/test_task_grades.py """
import html
import re

import pytest

import conftest
import support
from test_courses import apply_assessment, section_progress, task_row
from test_pages import check_page
from courses.concept_assessment import MAX_NOTES_LENGTH
from courses.course_section import CourseSection
from courses.task_grade import TaskGrade, best_tasks, check_task_fields
from db import db

app = conftest.app

# Grades of components -----------------------------------------------------------------------------

def test_best_tasks():
    """ The grade of a component averages its best tasks that count, all of them without counted,
    a task without score counting 0; the earlier ones of equal scores count, and the others are
    dropped. A component without tasks has no grade """
    scores = { 1: 80, 2: None, 3: 100, 4: 80 }
    assert best_tasks(scores, 4, 2) == (90, { 2, 4 })
    assert best_tasks(scores, 4, None) == (65, set())
    assert best_tasks(scores, 4, 4) == (65, set())
    assert best_tasks({}, 3, 2) == (0, { 3 })
    assert best_tasks({ 2: 50 }, 3, 1) == (50, { 1, 3 })
    # Scores of tasks beyond the number of tasks, kept after it went down, do not count
    assert best_tasks({ 1: 60, 5: 100 }, 2, None) == (30, set())
    assert best_tasks(scores, 0, None) == (None, set())

@pytest.mark.parametrize('body, fields', [
    ({ 'score': 80 }, { 'score': 80.0 }),
    ({ 'score': 85.456 }, { 'score': 85.46 }),
    ({ 'score': 0 }, { 'score': 0.0 }),
    ({ 'score': 100, 'student_notes': '' }, { 'score': 100.0, 'student_notes': '' }),
    ({ 'score': None }, { 'score': None }),
    ({ 'student_notes': 'Good' }, { 'student_notes': 'Good' }),
    ({ 'student_notes': 'x' * MAX_NOTES_LENGTH }, { 'student_notes': 'x' * MAX_NOTES_LENGTH }),
    ({ 'professor_notes': 'Copied?' }, { 'professor_notes': 'Copied?' }),
    ({ 'score': 50, 'professor_notes': '' }, { 'score': 50.0, 'professor_notes': '' })])
def test_fields_of_a_task_grade(body, fields):
    """ A change of the grade of a task has a score from 0 to 100, rounded to two decimals, or
    None to clear it, and the notes for the student and for the professor """
    assert check_task_fields(body) == fields

@pytest.mark.parametrize('body', [None, [], 'score', {}, { 'other': 1 },
    { 'score': 80, 'other': 1 }, { 'score': True }, { 'score': '80' }, { 'score': -1 },
    { 'score': 100.01 }, { 'score': float('nan') }, { 'score': float('inf') },
    { 'student_notes': 3 }, { 'student_notes': None }, { 'student_notes': 'a\0b' },
    { 'student_notes': 'x' * (MAX_NOTES_LENGTH + 1) }, { 'professor_notes': 1 },
    { 'professor_notes': None }, { 'professor_notes': 'a\0b' },
    { 'professor_notes': 'x' * (MAX_NOTES_LENGTH + 1) }])
def test_invalid_fields_of_a_task_grade(body):
    """ A change that is not an object with some of the fields, or with values out of their
    types or ranges, is rejected """
    with pytest.raises(ValueError):
        check_task_fields(body)

# Page of a student --------------------------------------------------------------------------------

def add_component(section_id: int, name: str = 'Quizzes', task_count: int = 4,
        counted: int | None = 3, weight: int = 20) -> int:
    """ Add a component of tasks to the assessment scheme of the section, after the ones of the
    catalog, which weigh what is left (30% the activities). Return its id """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        values = scheme.values()
        values['components'][0]['weight'] = 30
        values['components'][1]['weight'] = 70 - weight
        values['components'].append({ 'component_id': None, 'kind': 'tasks', 'name': name,
            'task_count': task_count, 'counted': counted, 'description': 'Short quizzes',
            'weight': weight })
        scheme.update(values)
        db.session.commit()
        return scheme.components[-1].id

@pytest.fixture(name='tasks_page')
def fixture_tasks_page(client, professor, student, course_repo) -> tuple:
    """ The student enrolled in a section of the sample course, whose scheme has a component of 4
    tasks, the best 3 of which count, weighing 20%, and its professor logged in. Return the URL of
    the page of the student and the id of the component """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(professor)
    return f'/section/{section_id}/student/{student.id}', add_component(section_id)

def task_grades() -> list:
    """ Return the grades of the tasks of the database as (task number, score, notes, whether it
    has a grader), in the order of the numbers """
    with app.app_context():
        return [(row.task_number, row.score, row.student_notes, row.grader_id is not None)
            for row in db.session.scalars(db.select(TaskGrade).order_by(TaskGrade.task_number))]

def test_page_of_a_student_with_tasks(client, tasks_page):
    """ The page of a student has the tabs Concepts and Others when the scheme of the section has
    components of tasks: the Others tab has a section per component, with its weight, the tasks
    that count, its description, and a row per task, with a field for its score and its notes for
    the student and for the professor """
    student_page, component_id = tasks_page
    response = check_page(client, student_page)
    assert re.search(r'<tab-control class="?student_tabs', response.text)
    assert re.search(r'id="?others"? role="?tabpanel"?[^>]*data-csrf-token=', response.text)
    assert re.search(rf'data-component="?tasks2"? data-component-id="?{component_id}"? '
        rf'data-name="?Quizzes"? data-url="?{student_page}/task/{component_id}"?', response.text)
    assert 'The best 3 of its 4 tasks count.' in response.text
    assert 'Short quizzes' in response.text
    assert len(re.findall(r'<input type="?number"? name="?score"?', response.text)) == 4
    assert len(re.findall(r'aria-label="?Notes for the student of task', response.text)) == 4
    assert len(re.findall(r'<textarea name="?professor_notes"? [^>]*aria-label="?Notes for the'
        r' professor of task', response.text)) == 4
    assert '/js/section/task-grades.js' in response.text

def test_page_of_a_student_without_tasks(client, professor, student, course_repo):
    """ Without components of tasks, the page of a student has only its concepts, without tabs """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    add_component(section_id, task_count=0, counted=None, weight=0)
    client.login(professor)
    page = client.get(f'/section/{section_id}/student/{student.id}').text
    assert 'student_tabs' not in page and 'task-grades.js' not in page
    assert re.search(r'<h3>Concepts</h3>', page)

def test_saves_of_task_grades(client, tasks_page, student, log_events):
    """ Each change of the grade of a task is answered with the task, the grade of its component
    and the tasks that do not count, and the grade of the student in the section. The log keeps the
    score after each change and whether the notes changed, never their text, and a change that
    changes nothing is neither stored nor logged """
    student_page, component_id = tasks_page
    url = f'{student_page}/task/{component_id}'
    key = str(component_id)
    answer = client.post_json(f'{url}/1', { 'score': 80 }).get_json()
    assert answer['task']['score'] == 80 and answer['task']['view']['text'] == '80'
    assert answer['components'] == { key: { 'grade': { 'text': '26.67', 'level': 'failed' },
        'dropped': [4] } }
    assert answer['grade']['text'] == '5'
    assert answer['grade']['components']['tasks2'] == { 'text': '27', 'level': 'failed' }
    assert answer['grade']['names'] == { 'tasks2': 'Quizzes' }
    answer = client.post_json(f'{url}/4', { 'score': 90 }).get_json()
    assert answer['components'][key]['grade']['text'] == '56.67'
    assert answer['components'][key]['dropped'] == [3]
    answer = client.post_json(f'{url}/2', { 'student_notes': 'Good work' }).get_json()
    assert answer['task']['student_notes'] == 'Good work' and answer['task']['score'] is None
    assert client.post_json(f'{url}/2', { 'student_notes': 'Good work' }).status_code == 200
    assert client.post_json(f'{url}/3', { 'score': None }).status_code == 200
    answer = client.post_json(f'{url}/1', { 'score': None }).get_json()
    assert answer['components'][key]['grade']['text'] == '30.00'
    assert task_grades() == [(1, None, '', True), (2, None, 'Good work', True),
        (4, 90, '', True)]
    # The notes for the professor alone keep a grade too
    answer = client.post_json(f'{url}/3', { 'professor_notes': 'Asked for more time' }).get_json()
    assert answer['task']['professor_notes'] == 'Asked for more time'
    events = log_events('task_grade')
    assert len(events) == 5
    assert events[4]['data']['notes'] == ['professor_notes']
    assert 'Asked for more time' not in str(log_events())
    assert events[0]['data'] == { 'assessed_user_id': student.id, 'component_id': component_id,
        'task_number': 1, 'score': 80, 'notes': [] }
    assert events[2]['data']['notes'] == ['student_notes'] and events[2]['data']['score'] is None
    assert (events[0]['course'], events[0]['section_code']) == ('CI0112', '2026b00001')
    assert 'Good work' not in str(log_events())
    page = client.get(student_page).text
    assert 'Good work</textarea>' in page and 'Asked for more time</textarea>' in page
    assert re.search(r'name="?score"? [^>]*value="?90"?', page)
    assert re.search(r'<tr class="?task"? data-task="?3"? data-dropped', page)

def test_invalid_task_grades(client, tasks_page):
    """ A change with invalid fields gets 400 with its reason, and a task out of the component, a
    component of the catalog, or a component of another section get 404 """
    student_page, component_id = tasks_page
    url = f'{student_page}/task/{component_id}'
    for body in ({ 'score': 101 }, { 'score': '80' }, {}, { 'grader_id': 1 }, [1]):
        response = client.post_json(f'{url}/1', body)
        assert response.status_code == 400, body
        assert response.get_json()['error'] == 'The values of the grade are not valid.'
    assert client.post(f'{url}/1', data='{', content_type='application/json').status_code == 400
    with app.app_context():
        scheme = db.session.get(CourseSection, int(student_page.split('/')[2])).assessment_scheme
        catalog_id = scheme.components[0].id
    other_section = support.add_section(app, number=2)
    other_id = add_component(other_section)
    for path in (f'{url}/0', f'{url}/5', f'{student_page}/task/{catalog_id}/1',
            f'{student_page}/task/{other_id}/1', f'{student_page}/task/999999/1'):
        assert client.post_json(path, { 'score': 50 }).status_code == 404, path
    assert not task_grades()

def test_who_may_grade_tasks(client, tasks_page, make_user, student, admin):
    """ Only the professor of the course grades the tasks of its students: other professors,
    administrators, and the student get 403 """
    student_page, component_id = tasks_page
    url = f'{student_page}/task/{component_id}/1'
    for user in (make_user('pat', roles=('professor',)), admin, student):
        client.login(user)
        assert client.post_json(url, { 'score': 100 }).status_code == 403
    client.logout()
    assert client.post_json(url, { 'score': 100 }).status_code != 200
    assert not task_grades()

# Grades in other pages ----------------------------------------------------------------------------

def test_tasks_in_the_course_page(client, tasks_page, student, professor):
    """ The student sees the grades of their tasks in the Others tab of the course page, read
    only, with the notes for them and the tasks that do not count crossed out, and the component
    in their grade in the section. The professor of the course, without a section, has no Others
    tab """
    student_page, component_id = tasks_page
    url = f'{student_page}/task/{component_id}'
    client.post_json(f'{url}/1', { 'score': 85.5, 'student_notes': 'Good work\nKeep it up',
        'professor_notes': 'Private remark' })
    client.post_json(f'{url}/2', { 'score': 60 })
    client.post_json(f'{url}/3', { 'score': 70 })
    client.post_json(f'{url}/4', { 'score': 40 })
    client.login(student)
    response = check_page(client, f'/course/{support.SAMPLE_COURSE}')
    assert re.search(r'id="?others_tab"?', response.text)
    assert re.search(r'<section id="?others"? class="?course_tasks', response.text)
    assert 'name="score"' not in response.text and 'name=score' not in response.text
    assert support.cells(response, 'score') == ['85.5', '60', '70', '40']
    assert re.search(r'<td class="?student_notes"?><p>Good work(</p>)?<p>Keep it up',
        response.text)
    assert re.search(r'<tr class="?task"? data-task="?4"? data-dropped', response.text)
    assert 'Private remark' not in response.text and 'professor_notes' not in response.text
    # The best 3: (85.5 + 70 + 60) / 3
    assert support.cells(response, 'grade') == ['71.83%']
    assert re.search(r'<dd class="?component"? data-component="?tasks2"?>Quizzes \(20%\): '
        r'<data value="?72"?', response.text)
    client.login(professor)
    assert 'others_tab' not in client.get(f'/course/{support.SAMPLE_COURSE}').text

def test_others_tab_of_the_section_page(client, tasks_page, student):
    """ The Others tab of the page of a section has the components of tasks and their tasks, and
    the scores of its students, without the tasks that have only notes """
    student_page, component_id = tasks_page
    url = f'{student_page}/task/{component_id}'
    client.post_json(f'{url}/2', { 'score': 75 })
    client.post_json(f'{url}/3', { 'student_notes': 'Missing' })
    response = check_page(client, student_page.split('/student/')[0])
    assert re.search(r'id="?others_tab"?', response.text)
    progress = section_progress(response, 'others')
    assert progress['contents'] == [
        { 'name': 'tasks2', 'title': 'Quizzes', 'number': '3', 'type': 'component', 'level': 1,
            'weight': 20, 'counted': 3 },
        *({ 'name': f'{component_id}.{task}', 'title': f'Quizzes {task}', 'number': f'3.{task}',
            'type': 'task', 'level': 2 } for task in range(1, 5))]
    assert [row['grades'] for row in progress['students']] == [{ f'{component_id}.2': 75 }]
    assert progress['students'][0]['id'] == student.id

def test_section_page_without_tasks(teaching_section):
    """ Without components of tasks, the page of a section has no Others tab """
    client, section_id = teaching_section
    assert 'others_tab' not in client.get(f'/section/{section_id}').text

@pytest.fixture(name='teaching_section')
def fixture_teaching_section(client, professor, course_repo) -> tuple:
    """ A section of the sample course, whose professor is logged in. Return the client and the id
    of the section """
    assert course_repo
    client.login(professor)
    return client, support.add_section(app)

# Changes of the scheme ----------------------------------------------------------------------------

def scheme_form(component_id: int, name: str = 'Quizzes', task_count=4, counted=3,
        weight: int = 20) -> dict:
    """ Return the row of the component of tasks of the fixture in the form of the scheme, with the
    given fields """
    return task_row(2, name, task_count, weight, counted=counted, component_id=component_id)

def apply_row(client, section_id: int, row: dict = None, **fields):
    """ Send the form of the scheme of the section with the given row of the component of tasks,
    or without it, the activities weighing 30% and the concepts what is left """
    weight = int(row['components-2-weight']) if row else 0
    return apply_assessment(client, section_id, *([row] if row else []),
        **{ 'components-0-weight': '30', 'components-1-weight': str(70 - weight), **fields })

def component_values(section_id: int) -> list:
    """ Return the components of tasks of the scheme of the section as (name, task count,
    counted, weight) """
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        return [(component.name, component.task_count, component.counted, component.weight)
            for component in scheme.components if component.kind == 'tasks']

def test_graded_components_keep_their_grades(client, tasks_page):
    """ A component whose tasks have grades (a score or notes) cannot be removed, nor have fewer
    tasks than its last graded one, nor count fewer of its best tasks, also when all of them
    counted; its weight, its name, and more tasks may change. The form disables the (−) of the
    component and sets the least number of its tasks """
    student_page, component_id = tasks_page
    section_id = int(student_page.split('/')[2])
    client.post_json(f'{student_page}/task/{component_id}/3', { 'student_notes': 'Late' })
    page = client.get(f'/section/{section_id}').text
    assert re.search(r'<span class="?remove_lock"? title="?The component has grades: it cannot be'
        r' removed.?"? data-locked><button [^>]*title="?The component has grades: it cannot be'
        r' removed.?"? '
        r'aria-label="?Remove the component"? data-graded disabled', page)
    for name in ('task_count', 'counted'):
        field = re.search(rf'<input [^>]*name="?components-2-{name}"?[^>]*>', page)[0]
        assert re.search(r' min="?3"?[ >]', field), field
    for row, error in ((None, 'The component Quizzes has grades: it cannot be removed.'),
            (scheme_form(component_id, task_count=2, counted=''),
                'Task 3 has grades: the component needs at least 3 tasks.'),
            (scheme_form(component_id, counted=2),
                'The tasks of the component have grades: at least 3 of them must count.')):
        response = apply_row(client, section_id, row)
        assert response.status_code == 200
        assert html.escape(error) in response.text
        assert component_values(section_id) == [('Quizzes', 4, 3, 20)]
    response = apply_row(client, section_id, scheme_form(component_id, task_count=6,
        counted='', weight=10, name='Tests'))
    assert response.status_code == 302
    assert component_values(section_id) == [('Tests', 6, None, 10)]
    # All of its 6 tasks counted, so 5 cannot count now
    response = apply_row(client, section_id, scheme_form(component_id, task_count=6,
        counted=5, weight=10, name='Tests'))
    assert 'at least 6 of them must count.' in response.text
    # With all of them counting, the number of tasks goes down to the last graded one
    response = apply_row(client, section_id, scheme_form(component_id, task_count=3,
        counted='', weight=10, name='Tests'))
    assert response.status_code == 302
    assert component_values(section_id) == [('Tests', 3, None, 10)]

def test_components_without_grades_change_freely(client, tasks_page):
    """ A component without grades in its tasks has fewer tasks, counts fewer, or is removed """
    student_page, _ = tasks_page
    section_id = int(student_page.split('/')[2])
    page = client.get(f'/section/{section_id}').text
    assert not re.search(r'aria-label="?Remove the component"? disabled', page)
    response = apply_row(client, section_id, scheme_form(tasks_page[1], task_count=2,
        counted=1))
    assert response.status_code == 302
    assert component_values(section_id) == [('Quizzes', 2, 1, 20)]
    assert apply_row(client, section_id).status_code == 302
    assert component_values(section_id) == []
