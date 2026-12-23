""" The two views of a course that its professor switches in its header (#214): the one of its
students, the page of the course (course.html), and the one of the professor, the page of a section
(section.html), whose header has the average of the grades of its students
(src/courses/section_average.py). The header is in templates/course_header.html """
import re

import pytest
import sqlalchemy

import conftest
import support
from test_material_dates import FUTURE, PAST
from test_pages import check_page
from test_task_grades import add_component
from courses.concept_assessment import ConceptAssessment, now
from courses.course_section import CourseSection
from courses.section_grade import EXERCISE_WEIGHTS, average_summary
from courses.task_grade import TaskGrade
from db import db
from users import Progress, User

app = conftest.app
COURSE = support.SAMPLE_COURSE

def view(response) -> tuple | None:
    """ Return the view that the header of the page names, the text of its button, and the URL that
    it opens, or None without the button """
    match = re.search(r'<p class="?view_name"?>([^<]*)</p>\s*<a class="[^"]*view_button"? '
        r'href="?([^" >]*)"?>(.*?)</a>', response.text, re.DOTALL)
    if not match:
        assert 'view_button' not in response.text
        return None
    return match[1], re.sub(r'<span.*?</span>', '', match[3]).strip(), match[2]

def grade(response) -> tuple:
    """ Return the text and the level of the grade of the header of the page, and the ones of each
    component, as {key: (text, level)} """
    total = re.search(r'id="?course_grade"? data-grade-level="?(\w+)"?>([^<]*)<', response.text)
    components = re.findall(r'data-component="?(\w+)"?>[^<]*<data [^>]*data-grade-level="?(\w+)"?>'
        r'([^<]*)<', response.text[total.end():].partition('</header>')[0])
    return total[2], total[1], { key: (text, level) for key, level, text in components }

def add_grades(user, section_code: str = '2026b00001', **grades):
    """ Store the grades of the user in the materials of the course, in the section of the code """
    with app.app_context():
        db.session.add_all(Progress(user_id=user.id, course=COURSE, section_code=section_code,
            evaluation=name, grade=value) for name, value in grades.items())
        db.session.commit()

# Average of the grades ----------------------------------------------------------------------------

def test_average_of_the_students():
    """ The students who attempted nothing do not count in the average, and the ones who attempted
    nothing of a component do not count in the one of that component """
    nothing = { 'exercises': 0.0, 'concepts': 0.0 }
    average = average_summary([
        ({ 'exercises': 100.0, 'concepts': 50.0 }, { 'exercises': True, 'concepts': True }),
        ({ 'exercises': 50.0, 'concepts': 0.0 }, { 'exercises': True, 'concepts': False }),
        (nothing, { 'exercises': False, 'concepts': False })], nothing)
    # The average of 70 (100 x 40% + 50 x 60%) and 20 (50 x 40%), not the one of the components
    assert average['value'] == pytest.approx(45)
    assert (average['text'], average['level']) == ('45', 'failed')
    assert { key: view['text'] for key, view in average['components'].items() } \
        == { 'exercises': '75', 'concepts': '50' }
    assert average['weights'] == { 'exercises': '40', 'concepts': '60' }

@pytest.mark.parametrize('students', [[], [({ 'exercises': 0.0, 'concepts': None },
    { 'exercises': False, 'concepts': False })]])
def test_average_without_attempts(students):
    """ The average is a gray 0 while no student attempted anything, and the component that the
    course does not have is not in it """
    average = average_summary(students, { 'exercises': 0.0, 'concepts': None }, EXERCISE_WEIGHTS)
    assert (average['value'], average['text'], average['level']) == (0, '0', 'unattempted')
    assert list(average['components']) == ['exercises']

def test_average_of_failed_attempts():
    """ The students whose attempts earned nothing count: their average is a red 0 """
    average = average_summary([({ 'exercises': 0.0 }, { 'exercises': True })],
        { 'exercises': 0.0 }, EXERCISE_WEIGHTS)
    assert (average['text'], average['level']) == ('0', 'failed')

# Header of the views ------------------------------------------------------------------------------

def test_professor_switches_the_view(client, professor, course_repo):
    """ Both views have the header of the course, which names the view and the section, and its
    button opens the other view of the same section. The last version of the course opens the
    newest section """
    assert course_repo
    first = support.add_section(app, **PAST)
    newest = support.add_section(app, **{ **FUTURE, 'year': 2027, 'term': 'I' })
    client.login(professor)
    for section_id, label in ((first, '001'), (newest, '002')):
        student_view, professor_view = f'/course/{COURSE}?section={section_id}', \
            f'/section/{section_id}'
        response = check_page(client, student_view)
        assert view(response) == (f'Student view · {label}', 'Switch to the professor view',
            professor_view)
        response = check_page(client, professor_view)
        assert view(response) == (f'Professor view · {label}', 'Switch to the student view',
            student_view)
        assert re.search(r'<header class="?summary"?>.*?<h2[^>]*>Programming I</h2>.*?</header>',
            response.text, re.DOTALL)
        assert re.search(r'<dt>Average</dt>', response.text)
    response = client.get(f'/course/{COURSE}')
    assert view(response) == ('Student view · Last version', 'Switch to the professor view',
        f'/section/{newest}')

def test_views_in_spanish(client, professor, course_repo):
    """ The header names the views in the language of the user """
    assert course_repo
    section_id = support.add_section(app)
    client.login(professor)
    headers = { 'Accept-Language': 'es' }
    assert view(client.get(f'/course/{COURSE}?section={section_id}', headers=headers))[:2] \
        == ('Vista de estudiante · 001', 'Cambiar a vista de docente')
    assert view(client.get(f'/section/{section_id}', headers=headers))[:2] \
        == ('Vista de docente · 001', 'Cambiar a vista de estudiante')

def test_who_switches_the_view(client, professor, admin, student, course_repo):
    """ Only the professor of a course with sections has the button: its students, the
    administrators, and who is not a professor anymore cannot open the page of a section """
    assert course_repo
    client.login(professor)
    assert view(client.get(f'/course/{COURSE}')) is None
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    for user in (student, admin):
        client.logout()
        client.login(user)
        response = client.get(f'/course/{COURSE}?section={section_id}')
        assert response.status_code == 200 and view(response) is None
        assert client.get(f'/section/{section_id}').status_code == 403
    client.logout()
    client.login(professor)
    assert view(client.get(f'/course/{COURSE}'))
    with app.app_context():
        db.session.get(User, professor.id).roles = ['student']
        db.session.commit()
    assert view(client.get(f'/course/{COURSE}')) is None
    assert client.get(f'/section/{section_id}').status_code == 403

def test_section_of_a_course_that_cannot_be_read(client, professor, course_repo, monkeypatch):
    """ The page of a section whose version of the course cannot be read has no header, but its
    settings still open """
    assert course_repo
    section_id = support.add_section(app)
    client.login(professor)
    monkeypatch.setattr('courses.course_controller.CourseController.load_course',
        lambda *_args: None)
    response = client.get(f'/section/{section_id}')
    assert response.status_code == 200 and view(response) is None
    assert not re.search(r'class="?summary', response.text) and 'section_form' in response.text

def test_average_of_a_section(client, professor, student, make_user, course_repo):
    """ The header of the page of a section has the average of the grades that its students see,
    with the ones of its components, without the student who attempted nothing nor the grades of
    other sections """
    assert course_repo
    section_id = support.add_section(app)
    bob, zoe, eve = (make_user(name) for name in ('bob', 'zoe', 'eve'))
    client.login(professor)
    assert grade(client.get(f'/section/{section_id}')) == ('0%', 'unattempted',
        { 'exercises': ('0%', 'unattempted'), 'concepts': ('0%', 'unattempted') })
    quizzes = add_component(section_id)
    for user in (student, bob, zoe):
        support.enroll(app, user, section_id)
    add_grades(student, sum=100, picture=100)
    add_grades(bob, sum=100)
    add_grades(zoe, '2025b00001', sum=100)
    add_grades(eve, sum=10)
    with app.app_context():
        db.session.add_all([ConceptAssessment(user_id=student.id, course=COURSE,
            section_code='2026b00001', concept_code='addition', created=now(), updated=now(),
            criterion_values=[3, 3, 3])] + [TaskGrade(component_id=quizzes, user_id=student.id,
            course=COURSE, section_code='2026b00001', task_number=number, score=90,
            updated=now()) for number in (1, 2, 3)])
        db.session.commit()
    average = grade(client.get(f'/section/{section_id}'))
    client.logout()
    # The grades that the students see in the header of their view
    grades = []
    for user in (student, bob, zoe):
        client.login(user)
        grades.append(grade(client.get(f'/course/{COURSE}')))
        client.logout()
    assert [text for text, _, _ in grades][1:] == ['23%', '0%']
    assert grades[2][1] == 'unattempted'
    totals = [int(text.rstrip('%')) for text, _, _ in grades[:2]]
    assert int(average[0].rstrip('%')) == pytest.approx(sum(totals) / 2, abs=1)
    # 100 and 75 of the exercises, and the only ones of the concepts and of the quizzes
    assert average[2]['exercises'][0] == '88%'
    assert average[2]['concepts'] == grades[0][2]['concepts']
    assert average[2][next(key for key in average[2] if key.startswith('tasks'))] \
        == ('90%', 'passed')

def test_queries_do_not_grow_with_the_students(client, professor, make_user, course_repo):
    """ The page of a section loads the grades of every student at once """
    assert course_repo
    section_id = support.add_section(app)
    add_component(section_id)
    client.login(professor)
    def queries() -> int:
        """ Return the number of statements that the page runs """
        statements = []
        def count(*args):
            statements.append(args[2])
        with app.app_context():
            engine = db.engine
        sqlalchemy.event.listen(engine, 'before_cursor_execute', count)
        try:
            assert client.get(f'/section/{section_id}').status_code == 200
        finally:
            sqlalchemy.event.remove(engine, 'before_cursor_execute', count)
        return len(statements)
    def enroll(name: str):
        """ Enroll a new student with a grade """
        user = make_user(name)
        support.enroll(app, user, section_id)
        add_grades(user, sum=80)
    enroll('user1')
    queries() # The first request may load what the worker keeps
    few = queries()
    for number in range(2, 7):
        enroll(f'user{number}')
    assert queries() == few

def test_average_keeps_the_scheme(client, professor, student, course_repo):
    """ The page of a section computes its average without changing its assessment scheme """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    def scheme() -> dict:
        """ Return the values of the scheme of the section """
        with app.app_context():
            return db.session.get(CourseSection, section_id).assessment_scheme.values()
    before = scheme()
    client.login(professor)
    assert client.get(f'/section/{section_id}').status_code == 200
    assert scheme() == before
