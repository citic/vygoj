""" Assessment of the concepts of the students of a section by its professor (#228,
src/courses/concept_assessment.py and section_student.py): the fields of an assessment, the
achievement of a concept, which counts the last level of each dimension, and the grade of the
concepts of a student; the grade of a student in a section (src/courses/section_grade.py); the
page of a student with the concepts of the sample course and the grade of the student, who may
open it, the saves of its levels and notes, the lock of an assessment after its minutes without
changes, the new assessments, the assessment scheme of the section, whose rubric locks once it
assessed concepts, how to assess in the side panel,
and the activity log; the Concepts tab of the page of a section
(src/courses/section_progress.py); and the Concepts tab of the course page, read only
(src/courses/student_concepts.py). The pages in a browser are in browser/test_concept_assessment.py
"""
import datetime
import html
import json
import re

import pytest

import conftest
import support
from test_courses import section_progress
from courses.concept_assessment import (DEFAULT_SCALE, MAX_NOTES_LENGTH, AssessmentScale,
    ConceptAssessment, ConceptRecord, check_fields, concepts_grade, grade_text, now)
from courses.concept_map import read_concept_map
from courses.course_section import CourseSection
from courses.section_grade import component_weights, grade_summary, section_grade
from db import db
from users import Progress

app = conftest.app

def assessment(**levels) -> ConceptAssessment:
    """ Return an assessment of now with the given levels, without the database """
    time = now()
    return ConceptAssessment(created=time, updated=time, **levels)

# Fields and grades --------------------------------------------------------------------------------

def test_fields_of_an_assessment():
    """ A change of an assessment is an object with some of its fields: levels from 0 to 3, or
    None to clear them, and notes of up to MAX_NOTES_LENGTH characters """
    fields = { 'explains': 3, 'applies': None, 'transfers': 0, 'student_notes': 'Good',
        'professor_notes': '' }
    assert check_fields(fields) == fields
    assert check_fields({ 'student_notes': 'x' * MAX_NOTES_LENGTH })
    for body in (None, [], 'explains', {}, { 'grade': 3 }, { 'explains': 4 }, { 'explains': -1 },
            { 'explains': '3' }, { 'explains': True }, { 'explains': 2.0 },
            { 'student_notes': None }, { 'student_notes': 3 },
            { 'professor_notes': 'x' * (MAX_NOTES_LENGTH + 1) }, { 'student_notes': 'a\0b' }):
        with pytest.raises(ValueError):
            check_fields(body)

def test_achievement_of_a_concept():
    """ The achievement of a concept weighs the last level that the professor recorded in each
    dimension, also in an earlier assessment, by the weights of the dimensions (30, 40, 30): the
    last level counts, not the highest one, and a dimension without levels counts 0. A concept
    without levels has no achievement """
    assert ConceptRecord().achievement() is None
    assert ConceptRecord([assessment()]).achievement() is None
    record = ConceptRecord([assessment(explains=3, applies=2)])
    assert record.achievement() == pytest.approx(30 + 40 * 2 / 3)
    record.assessments.append(assessment(explains=1, transfers=0))
    assert record.fractions() == pytest.approx({ 'explains': 1 / 3, 'applies': 2 / 3,
        'transfers': 0 })
    assert record.achievement() == pytest.approx(10 + 40 * 2 / 3)
    levels = record.last_levels()
    assert { dimension: level for dimension, (level, _) in levels.items() } == {
        'explains': 1, 'applies': 2, 'transfers': 0 }
    assert levels['applies'][1] is record.assessments[0]
    scale = AssessmentScale(level_points=(0, 2, 3, 4),
        dimension_weights=(('explains', 1), ('applies', 1), ('transfers', 2)))
    assert record.achievement(scale) == pytest.approx(100 * (0.5 / 4 + 0.75 / 4))

def test_grade_of_the_concepts():
    """ The grade of the concepts of a student weighs the achievement of every concept of the map
    by its weight, with 0 for the ones without levels, and so each dimension; a map whose concepts
    weigh nothing gives no grade """
    concept_map = read_concept_map({ 'topics': { 'basics': { 'concepts': {
        'a': 'A', 'b': { 'name': 'B', 'weight': 3 }, 'c': { 'name': 'C', 'weight': 0 } } } } })
    records = { 'a': ConceptRecord([assessment(explains=3, applies=3, transfers=3)]),
        'c': ConceptRecord([assessment(explains=3)]) }
    grade = concepts_grade(concept_map, records, DEFAULT_SCALE)
    assert grade == pytest.approx({ 'achievement': 25, 'explains': 25, 'applies': 25,
        'transfers': 25 })
    assert concepts_grade(concept_map, {}, DEFAULT_SCALE)['achievement'] == 0
    assert concepts_grade(read_concept_map({ 'topics': { 'basics': None } }), records) is None

def test_text_of_grades():
    """ Grades are rounded half up, as the scripts of the pages do """
    assert [grade_text(2.5), grade_text(56.666, 2), grade_text(0.125, 2), grade_text(None)] == [
        '3', '56.67', '0.13', '']

def test_grade_of_a_section():
    """ The grade of a student in a section weighs the activities by 40% and the concepts by 60%;
    a component that the course does not have weighs nothing, nor a component whose weight is 0 """
    assert section_grade({ 'activities': 50, 'concepts': 100 }) == pytest.approx(80)
    assert component_weights({ 'activities': 50, 'concepts': None }) == { 'activities': 100 }
    assert section_grade({ 'activities': 50, 'concepts': None }) == pytest.approx(50)
    assert section_grade({ 'activities': None, 'concepts': 30 }) == pytest.approx(30)
    assert section_grade({ 'activities': None, 'concepts': None }) == 0
    weights = (('activities', 1), ('concepts', 0))
    assert section_grade({ 'activities': 50, 'concepts': 100 }, weights) == pytest.approx(50)

def test_summary_of_a_grade():
    """ The grade of a student in a section for the pages has the grade and weight of each
    component that counts, and is a gray 0 while the student has attempted none of them, though
    they attempted a component that weighs nothing """
    unattempted = { 'text': '0', 'level': 'unattempted' }
    assert grade_summary({ 'activities': 0, 'concepts': 80 },
        { 'activities': False, 'concepts': True }, (('activities', 100), ('concepts', 0))) == {
        'value': 0, **unattempted, 'components': { 'activities': unattempted },
        'weights': { 'activities': '100' }, 'names': {} }
    summary = grade_summary({ 'activities': 50, 'concepts': 80 },
        { 'activities': True, 'concepts': True }, (('activities', 30), ('concepts', 70)))
    assert (summary['text'], summary['weights']) == ('71', { 'activities': '30', 'concepts': '70' })

# Page of a student --------------------------------------------------------------------------------

def component_grades(response, key: str) -> list:
    """ Return the grades of the component of the given key in the grade of the student of the
    page, as texts """
    return re.findall(rf'<dd data-component="?{key}"?[^>]*>([^<]*)', response.text)

@pytest.fixture(name='student_page')
def fixture_student_page(client, professor, student, course_repo) -> str:
    """ The student enrolled in a section of the sample course, and its professor logged in.
    Return the URL of the page of the student """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(professor)
    return f'/section/{section_id}/student/{student.id}'

def assessments() -> list:
    """ Return the assessments of the database as (concept, explains, applies, transfers,
    student notes), in the order of their ids """
    with app.app_context():
        return [(row.concept_code, row.explains, row.applies, row.transfers, row.student_notes)
            for row in db.session.scalars(db.select(ConceptAssessment)
                .order_by(ConceptAssessment.id))]

def page_state(page: str, concept: str) -> dict:
    """ Return the state of the concept of the given code in the page of a student, as its row has
    it for the script of the page """
    match = re.search(rf'data-concept="?{concept}"? data-level="?\d"? data-state=(?:'
        r"""'([^']*)'|"([^"]*)")""", page)
    assert match, f'the page has no state of {concept}'
    return json.loads(html.unescape(match[1] or match[2]))

def age_assessments(minutes: int):
    """ Make the last changes of the assessments of the database older """
    with app.app_context():
        db.session.execute(db.update(ConceptAssessment).values(
            updated=ConceptAssessment.updated - datetime.timedelta(minutes=minutes)))
        db.session.commit()

def test_page_of_a_student(client, student_page, student, log_events):
    """ The page of a student shows their grade in the section, a gray 0 while they have
    attempted nothing, with the grades and weights of its parts, and the concepts of the map of the
    course in the tree of their topics, the concepts of a topic before the topics inside it, with
    their weight when it is not 1 and their definition, if any, in their title and below their name;
    the headers of the dimensions tell their levels in their title. The table of assessments is
    empty, and the visit is logged with the id of the student """
    response = client.get(student_page)
    assert response.status_code == 200
    assert re.search(r'<h2>([^<]*)</h2>', response.text)[1] == student.fullname
    assert re.search(r'data-role="?professor', response.text)
    assert re.findall(r'<tr class="?(topic|concept)"? (?:data-concept="?(\w+)"? )?'
        r'data-level="?(\d)', response.text) == [('topic', '', '1'), ('concept', 'addition', '1'),
        ('concept', 'output', '1'), ('topic', '', '2'), ('concept', 'cursor', '2')]
    assert support.cells(response, 'concept_name', 'span') == ['Addition', 'Output', 'Cursor']
    assert support.cells(response, 'topic_name', 'span') == ['Basics', 'files']
    assert support.cells(response, 'weight', 'small') == ['×2']
    assert support.cells(response, 'achievement') == ['', '', '', '0.00%']
    assert re.search(r'<td class="?achievement"? data-grade-level="?unattempted', response.text)
    assert re.search(r'<data value="?0"? data-grade-level="?unattempted"?>0%</data>', response.text)
    assert re.search(r'title="Grade in the section, which weighs Activities 40%, Concepts 60%"',
        response.text)
    assert component_grades(response, 'activities') == ['0%']
    assert component_grades(response, 'concepts') == ['0%']
    assert re.search(r'<details class="?definition"?><summary title="Adds two numbers"><span '
        r'class="?concept_name"?>Addition</span></summary><p>Adds two numbers(</p>)?</details>',
        response.text)
    assert re.search(r'<th [^>]*class="?explains"? title="Explains the concept in their own words\n'
        r'3: Achieves it without help\n2: [^"]+\n0: Does not achieve it yet">', response.text)
    event = log_events('visit')[-1]
    assert event['data'] == { 'review_user_id': student.id }
    assert event['section_code'] == '2026b00001'

def test_who_may_assess(client, student_page, make_user, student, admin):
    """ Only the professor of the course opens the page of a student of its sections and assesses
    them: other professors, administrators, and the student get 403, anonymous visitors log in
    first, and a student who is not enrolled in the section or a concept that the map does not
    have get 404 """
    section_id, user_id = re.findall(r'\d+', student_page)
    outsider = make_user('bob')
    for url in (f'/section/{section_id}/student/{outsider.id}',
            f'/section/{int(section_id) + 1}/student/{user_id}'):
        assert client.get(url).status_code == 404, url
    assert client.post_json(f'{student_page}/concept/nothing', { 'explains': 3 }).status_code == 404
    assert client.post(f'{student_page}/concept/nothing/new').status_code == 404
    for user in (make_user('pat', roles=('professor',)), admin, student):
        client.login(user)
        assert client.get(student_page).status_code == 403
        assert client.post_json(f'{student_page}/concept/addition',
            { 'explains': 3 }).status_code == 403
        assert client.post(f'{student_page}/concept/addition/new').status_code == 403
    client.logout()
    assert client.get(student_page).status_code == 302
    assert not assessments()

def test_saves_of_an_assessment(client, student_page, student, log_events):
    """ The first change of a concept opens its first assessment, and the next ones change it,
    each answered with the state of the concept and the total row; the log keeps the levels after
    each change and the names of the notes that changed, never their text, and a change that
    changes nothing is not logged """
    url = f'{student_page}/concept/addition'
    answer = client.post_json(url, { 'explains': 3 }).get_json()
    state = answer['state']
    assert (len(state['history']), state['editable'], state['can_open']) == (1, True, False)
    assert state['achievement'] == { 'text': '30', 'level': 'failed' }
    assert answer['total']['achievement']['text'] == '7.50'
    assert answer['total']['explains']['text'] == '25.00'
    assert answer['grade'] == { 'value': pytest.approx(4.5), 'text': '5', 'level': 'failed',
        'components': {
        'activities': { 'text': '0', 'level': 'unattempted' },
        'concepts': { 'text': '8', 'level': 'failed' } },
        'weights': { 'activities': '40', 'concepts': '60' }, 'names': {} }
    answer = client.post_json(url, { 'applies': 2, 'student_notes': 'Use examples' }).get_json()
    assert answer['state']['achievement']['text'] == '57'
    assert answer['state']['history'][-1]['student_notes'] == 'Use examples'
    assert client.post_json(url, { 'applies': 2 }).status_code == 200
    answer = client.post_json(url, { 'explains': None }).get_json()
    assert answer['state']['achievement']['text'] == '27'
    assert assessments() == [('addition', None, 2, None, 'Use examples')]
    events = log_events('concept_assess')
    assert len(events) == 3
    assert [event['data']['new'] for event in events] == [True, False, False]
    assert events[1]['data'] == { 'assessed_user_id': student.id, 'concept': 'addition',
        'assessment_id': state['history'][0]['id'], 'new': False, 'explains': 3, 'applies': 2,
        'transfers': None, 'notes': ['student_notes'] }
    assert (events[1]['course'], events[1]['section_code']) == ('CI0112', '2026b00001')
    assert 'Use examples' not in str(log_events())
    response = client.get(student_page)
    assert 'Use examples</textarea>' in response.text
    assert support.cells(response, 'achievement')[0] == '27%'

def test_grade_in_the_section(client, student_page, student):
    """ The grade of the student in the section weighs their progress in the activities, the same
    that the course page shows them (100 in sum, 3 of the 4 points of the course), by 40%, and the
    grade of their concepts by 60% """
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course=support.SAMPLE_COURSE,
            section_code='2026b00001', evaluation='sum', grade=100))
        db.session.commit()
    response = client.get(student_page)
    assert re.search(r'<data value="?30"? data-grade-level="?failed"?>30%</data>', response.text)
    assert component_grades(response, 'activities') == ['75%']
    answer = client.post_json(f'{student_page}/concept/addition', { 'explains': 3 }).get_json()
    assert (answer['grade']['text'], answer['grade']['components']['concepts']['text']) == (
        '35', '8')

def set_scheme(student_page: str, weights: dict = None, **values):
    """ Change the given fields of the assessment scheme of the section of the page of a student,
    and the weights of its components of the catalog ({kind: weight}) """
    with app.app_context():
        scheme = db.session.get(CourseSection, int(student_page.split('/')[2])).assessment_scheme
        current = scheme.values()
        components = [{ **row, 'weight': (weights or {}).get(row['kind'], row['weight']) }
            for row in current['components']]
        scheme.update({ **current, **values, 'components': components })
        db.session.commit()

def test_assessment_scheme_of_the_section(client, student_page):
    """ The assessment scheme of the section chooses the points of the levels and the weights of the
    dimensions in the achievement of a concept, in the page of the student and in the Concepts tab
    of the page of the section, the weights of the components of the grade, and the minutes that
    close an assessment, also for the assessments recorded before it changed: more minutes open
    them again """
    url = f'{student_page}/concept/addition'
    answer = client.post_json(url, { 'explains': 2, 'applies': 3 }).get_json()
    assert answer['state']['achievement']['text'] == '60'
    set_scheme(student_page, { 'activities': 0, 'concepts': 100 }, level1_points=0,
        level2_points=1, level3_points=2, explains_weight=50, applies_weight=50,
        transfers_weight=0)
    response = client.get(student_page)
    assert page_state(response.text, 'addition')['achievement']['text'] == '75'
    # Addition weighs 1 of the 4 of the concepts of the map, and the activities weigh nothing
    assert component_grades(response, 'concepts') == ['19%']
    assert component_grades(response, 'activities') == []
    section_page = client.get(student_page.split('/student/')[0])
    assert [row['grades'] for row in section_progress(section_page, 'concepts')['students']] == [
        { 'addition': 75 }]
    age_assessments(60)
    set_scheme(student_page, lock_minutes=30)
    assert page_state(client.get(student_page).text, 'addition')['editable'] is False
    assert client.post_json(url, { 'explains': 3 }).status_code == 409
    set_scheme(student_page, lock_minutes=90)
    state = page_state(client.get(student_page).text, 'addition')
    assert state['editable'] and 1790 < state['closes_in'] <= 1800

def test_components_of_tasks_in_the_grade(client, student_page, student):
    """ A component of tasks that the professor adds weighs in the grade of the student with its
    name, at 0 while its tasks have no grades, in the page of the student and in the course page,
    after the components of the catalog """
    set_scheme(student_page, { 'activities': 30, 'concepts': 50 })
    with app.app_context():
        scheme = db.session.get(CourseSection, int(student_page.split('/')[2])).assessment_scheme
        values = scheme.values()
        values['components'].append({ 'component_id': None, 'kind': 'tasks', 'task_count': 4,
            'counted': 3, 'name': 'Quizzes', 'description': '', 'weight': 20 })
        scheme.update(values)
        db.session.commit()
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course=support.SAMPLE_COURSE,
            section_code='2026b00001', evaluation='sum', grade=100))
        db.session.commit()
    response = client.get(student_page)
    assert re.search(r'<dt>Quizzes <small class="?component_weight"?>\(20%\)</small>(</dt>)?'
        r'<dd data-component="?tasks2"? data-grade-level="?unattempted"?>0%', response.text)
    # 75% of the activities weigh 30%
    assert re.search(r'<data value="?23"? data-grade-level="?failed"?>23%</data>', response.text)
    client.login(student)
    page = client.get(f'/course/{support.SAMPLE_COURSE}').text
    assert re.search(r'<dd class="?component"? data-component="?tasks2"?>Quizzes \(20%\): '
        r'<data value="?0"? data-grade-level="?unattempted"?>0%</data>', page)

def assessment_form(client, student_page: str) -> str:
    """ Return the form of the assessment scheme of the page of the section of the page of a
    student """
    page = client.get(student_page.split('/student/')[0]).text
    return re.search(r'<form [^>]*id="?assessment_form.*?</form>', page, re.DOTALL)[0]

def test_rubric_in_use(client, student_page):
    """ Once the section assessed a concept with a level, the weights of the dimensions and the
    points of the levels of its scheme are read only, and keep their values whatever a request
    sends; the lock minutes and the weights of the components still change """
    form = assessment_form(client, student_page)
    assert not re.search(r'name="?level3_points"?[^>]* readonly', form)
    client.post_json(f'{student_page}/concept/addition', { 'student_notes': 'Soon' })
    assert 'readonly' not in assessment_form(client, student_page)
    client.post_json(f'{student_page}/concept/addition', { 'explains': 2 })
    form = assessment_form(client, student_page)
    assert re.search(r'name="?level3_points"?[^>]* readonly', form)
    assert 'The section has assessed concepts' in form
    section_id = int(student_page.split('/')[2])
    response = client.post(f'/section/{section_id}/assessment', data={
        'components-0-weight': '20', 'components-1-weight': '80', 'explains_weight': '10',
        'applies_weight': '10', 'transfers_weight': '10', 'level0_points': '0',
        'level1_points': '9', 'level2_points': '9', 'level3_points': '9', 'lock_minutes': '45' })
    assert response.status_code == 302
    with app.app_context():
        scheme = db.session.get(CourseSection, section_id).assessment_scheme
        assert (scheme.level_points, scheme.explains_weight, scheme.lock_minutes,
            scheme.concepts_weight()) == ([0, 1, 2, 3], 30, 45, 80)

def test_how_to_assess(client, student_page, student, make_user):
    """ How to assess the concepts is not in the page of the student, but in the side panel, from
    a button in the header of each dimension: the levels with their points, the dimensions with
    their weights, the one of the button marked, and the minutes that close an assessment, from
    the assessment scheme of the section. Only the professor of the section gets it """
    page = client.get(student_page).text
    assert 'How to assess</h4>' not in page
    url = f'/section/{student_page.split("/")[2]}/scale'
    assert [re.search(rf'data-panel-url="?{url}\?dimension={dimension}"?', page) is not None
        for dimension in ('explains', 'applies', 'transfers')] == [True, True, True]
    set_scheme(student_page, level3_points=5, applies_weight=50, transfers_weight=20,
        lock_minutes=45)
    response = client.get(f'{url}?dimension=applies')
    assert response.status_code == 200 and response.mimetype == 'text/html'
    assert 'data-panel-title="How to assess"' in response.text
    assert re.search(r'<dt>3(</dt>)?<dd>Achieves it without help <small class="?points"?>'
        r'\(5 points\)', response.text)
    assert re.search(r'<dt class="?applies"? aria-current="?true"?>Applies <small class="?weight"?>'
        r'\(50%\)', response.text)
    assert response.text.count('aria-current') == 2
    assert 'An assessment closes after 45 minutes without changes' in response.text
    assert 'aria-current' not in client.get(f'{url}?dimension=grade').text
    client.login(student)
    assert client.get(url).status_code in (403, 404)
    client.login(make_user('other', roles=('professor',)))
    assert client.get(url).status_code in (403, 404)

def test_invalid_changes(client, student_page):
    """ Changes that are not fields of an assessment are rejected with 400, and save nothing """
    url = f'{student_page}/concept/addition'
    for body in ([], {}, { 'explains': 4 }, { 'explains': '3' }, { 'grade': 1 },
            { 'professor_notes': 'x' * (MAX_NOTES_LENGTH + 1) }):
        response = client.post_json(url, body)
        assert response.status_code == 400, body
        assert response.get_json()['error'] == 'The values of the assessment are not valid.'
    assert client.post(url, data='{', content_type='application/json').status_code == 400
    assert not assessments()

def test_lock_and_new_assessments(client, student_page):
    """ An assessment closes after the minutes of the scale without changes: its changes are
    answered with 409 and the state of the concept, whose [+] opens a new one, which starts empty
    and counts the levels of earlier assessments until the professor records new ones. [+] does
    not open another one while the last one is open. The state of an open assessment tells the
    seconds until it closes, which each change starts again, so the page closes it then """
    url = f'{student_page}/concept/addition'
    lock = DEFAULT_SCALE.lock_minutes * 60
    state = client.post_json(url, { 'explains': 3, 'applies': 2 }).get_json()['state']
    assert lock - 5 < state['closes_in'] <= lock
    age_assessments(DEFAULT_SCALE.lock_minutes // 2)
    state = page_state(client.get(student_page).text, 'addition')
    assert lock // 2 - 5 < state['closes_in'] <= lock // 2
    state = client.post_json(url, { 'student_notes': 'Good' }).get_json()['state']
    assert lock - 5 < state['closes_in'] <= lock
    age_assessments(DEFAULT_SCALE.lock_minutes + 1)
    response = client.post_json(url, { 'applies': 1 })
    assert response.status_code == 409
    answer = response.get_json()
    assert answer['error'] == ('The last assessment of this concept closed: press + to start a new '
        'one.')
    assert (answer['state']['editable'], answer['state']['can_open']) == (False, True)
    assert answer['state']['closes_in'] is None
    page = client.get(student_page).text
    assert re.search(r'class="?new_assessment[^>]*>add<', page)
    assert re.search(r'name="?explains"?[^>]* value="?3"?[^>]* disabled', page)
    state = client.post(f'{url}/new').get_json()['state']
    assert (len(state['history']), state['editable'], state['can_open']) == (2, True, False)
    assert {dimension: value['level'] for dimension, value in state['inherited'].items()} == {
        'explains': 3, 'applies': 2 }
    assert state['achievement']['text'] == '57'
    state = client.post_json(url, { 'explains': 1 }).get_json()['state']
    assert state['achievement']['text'] == '37'
    assert list(state['inherited']) == ['applies']
    assert len(client.post(f'{url}/new').get_json()['state']['history']) == 2
    assert assessments() == [('addition', 3, 2, None, 'Good'), ('addition', 1, None, None, '')]

# Concepts of a section ----------------------------------------------------------------------------

def test_concepts_of_a_section(client, student_page, student, make_user):
    """ The Concepts tab of the page of a section has the topics and concepts of the map of the
    course in the order of its tree, with their levels and the weights of the concepts, and the
    students of the section with the achievement of the concepts that have levels, also in an
    earlier assessment, by their code; the page of a student links back to that tab. Only the
    students of the section count, and only in their own section """
    section_page = student_page.split('/student/')[0]
    zoe = make_user('zoe', fullname='Albert Zoe')
    support.enroll(app, zoe, int(section_page.rsplit('/', 1)[1]))
    client.post_json(f'{student_page}/concept/addition', { 'explains': 3, 'applies': 2 })
    age_assessments(DEFAULT_SCALE.lock_minutes)
    client.post(f'{student_page}/concept/addition/new')
    client.post_json(f'{student_page}/concept/addition', { 'explains': 1 })
    client.post_json(f'{student_page}/concept/output', { 'student_notes': 'Soon' })
    with app.app_context():
        db.session.add(ConceptAssessment(user_id=zoe.id, course=support.SAMPLE_COURSE,
            section_code='2025b00001', concept_code='output', created=now(), updated=now(),
            explains=3))
        db.session.commit()
    response = client.get(section_page)
    assert re.search(r'id="?concepts_tab', response.text)
    progress = section_progress(response, 'concepts')
    assert progress['contents'] == [
        { 'code': 'basics', 'title': 'Basics', 'type': 'topic', 'level': 1 },
        { 'code': 'addition', 'title': 'Addition', 'type': 'concept', 'level': 2, 'weight': 1 },
        { 'code': 'output', 'title': 'Output', 'type': 'concept', 'level': 2, 'weight': 2 },
        { 'code': 'files', 'title': 'files', 'type': 'topic', 'level': 2 },
        { 'code': 'cursor', 'title': 'Cursor', 'type': 'concept', 'level': 3, 'weight': 1 }]
    assert progress['students'] == [
        { 'id': zoe.id, 'username': 'zoe', 'fullname': 'Albert Zoe', 'grades': {} },
        { 'id': student.id, 'username': student.username, 'fullname': student.fullname,
            'grades': { 'addition': 36.67 } }]
    assert re.search(rf'href="?{section_page}#concepts"?', client.get(student_page).text)

def test_section_without_concepts(client, professor, student, course_repo):
    """ The page of a section of a course without concepts has no Concepts tab, and the page of a
    student of the section links back to its Activities tab; the course page has no tabs, only its
    contents """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    del catalog['progra1']['concept_map']
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(professor)
    response = client.get(f'/section/{section_id}')
    assert re.search(r'id="?activities_tab', response.text)
    assert 'concepts_tab' not in response.text and 'data-kind="concepts"' not in response.text
    assert re.search(r'<p class="?student_count"?>Students: 1</p>', response.text)
    page = client.get(f'/section/{section_id}/student/{student.id}').text
    assert re.search(rf'href="?/section/{section_id}#activities"?', page)
    client.login(student)
    page = client.get(f'/course/{support.SAMPLE_COURSE}').text
    assert re.search(r'<table class="?contents', page)
    assert 'tab-control' not in page and 'concept_table' not in page

# Concepts in the course page ----------------------------------------------------------------------

def test_concepts_in_the_course_page(client, student_page, student, make_user):
    """ The course page of a student has the tabs Activities and Concepts: the concepts of the map
    with their assessments, read only, each one with the levels of its last assessment and the
    ones of earlier assessments that count, in gray, its achievement, and its notes for the student
    as text, a paragraph per line, with every assessment in its state for the dates of its history,
    never with the notes for the professor; and the total row. Another student of the section sees
    only their own assessments """
    url = f'{student_page}/concept/addition'
    client.post_json(url, { 'explains': 3, 'applies': 2, 'student_notes': 'Use examples\n\nAgain',
        'professor_notes': 'Shy student' })
    age_assessments(DEFAULT_SCALE.lock_minutes + 1)
    client.post(f'{url}/new')
    client.post_json(url, { 'explains': 1, 'student_notes': 'Better', 'professor_notes': 'Calm' })
    client.login(student)
    response = client.get(f'/course/{support.SAMPLE_COURSE}')
    page = response.text
    assert re.search(r'id="?activities_tab', page) and re.search(r'id="?concepts_tab', page)
    assert re.search(r'<table class="?contents', page)
    assert re.findall(r'<tr class="?(topic|concept)"? (?:data-concept="?(\w+)"? )?'
        r'data-level="?(\d)', page) == [('topic', '', '1'), ('concept', 'addition', '1'),
        ('concept', 'output', '1'), ('topic', '', '2'), ('concept', 'cursor', '2')]
    assert not re.search(r'<input [^>]*type="?number|<textarea|new_assessment', page)
    assert re.search(r'<th scope="?col"? class="?student_notes"?>Observations</th>', page)
    assert support.cells(response, 'explains')[0] == '1'
    assert re.search(r'<td class="?applies"? data-inherited-time="?[^">]+"?>2</td>', page)
    assert support.cells(response, 'transfers')[0] == ''
    assert support.cells(response, 'achievement') == ['37%', '', '', '9.17%']
    assert re.search(r'<th scope="?col"? class="?achievement"?>Achievement <data class="?total"? '
        r'value="?9.17"? data-grade-level="?failed"?>9.17%</data></th>', page)
    # The summary of the course: 0 of the activities weighs 40%, and 9.17 of the concepts 60%
    assert re.search(r'id="?course_grade"? data-grade-level="?failed"?>6%<', page)
    assert re.search(r'<td class="?student_notes"?><p>Better(</p>)?</td>', page)
    state = page_state(page, 'addition')
    assert sorted(state) == ['achievement', 'concept', 'history', 'inherited']
    assert [view['student_notes'] for view in state['history']] == ['Use examples\n\nAgain',
        'Better']
    assert not any('professor_notes' in view for view in state['history'])
    assert 'Shy student' not in page and 'Calm' not in page
    zoe = make_user('zoe')
    support.enroll(app, zoe, int(student_page.split('/')[2]))
    client.login(zoe)
    response = client.get(f'/course/{support.SAMPLE_COURSE}')
    assert support.cells(response, 'achievement') == ['', '', '', '0.00%']
    assert re.search(r'<td class="?achievement"? data-grade-level="?unattempted', response.text)
    assert 'Better' not in response.text

def test_concepts_in_the_course_page_of_its_professor(client, student_page):
    """ The professor of the course sees the concepts of its map in the course page, as its
    students do, without assessments: they assess students of sections, never themselves """
    client.post_json(f'{student_page}/concept/addition', { 'explains': 3 })
    response = client.get(f'/course/{support.SAMPLE_COURSE}')
    assert re.search(r'id="?concepts_tab', response.text)
    assert support.cells(response, 'achievement') == ['', '', '', '0.00%']
    assert page_state(response.text, 'addition')['history'] == []
