""" The two views of a course that its professor switches in its header (#214): the one of its
students, the page of the course (course.html), and the one of the professor, the page of a section
(section.html), whose header has the average of the grades of its students
(src/courses/section_average.py). The header is in templates/course_header.html """
import html
import json
import re
from urllib.parse import parse_qsl, urlsplit

import pytest
import sqlalchemy

import conftest
import support
from test_material_dates import FUTURE, PAST, commit_dates
from test_pages import check_page
from test_task_grades import add_component
from courses.concept_assessment import ConceptAssessment, now
from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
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

def view_name(response) -> str | None:
    """ Return the view that the header of the page names, also without the button, or None """
    match = re.search(r'<p class="?view_name"?>([^<]*)</p>', response.text)
    return match and match[1]

def facts(response) -> list:
    """ Return the texts of the code of the section and of the version of the course """
    match = re.search(r'<ul class="?version_facts"?>(.*?)</ul>', response.text, re.DOTALL)
    return [' '.join(re.sub(r'<form.*?</form>|<[^>]+>', '', fact, flags=re.DOTALL).split())
        for fact in re.findall(r'<li[^>]*>(.*?)</li>', match[1], re.DOTALL)] if match else []

def choices(response) -> list:
    """ Return the buttons below the header, as (label, URL, chosen) """
    match = re.search(r'<nav class="?section_choice"?.*?</nav>', response.text, re.DOTALL)
    return [(label, re.search(r'href="?([^" >]*)', attributes)[1], 'aria-current' in attributes)
        for attributes, label in re.findall(r'<a ([^>]*)>([^<]+)</a>', match[0])] if match else []

def last_commit() -> str:
    """ Return the short commit of the last pull of the course """
    with app.app_context():
        return RepoCourse.named(COURSE)[0].commit[:7]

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
    """ Both views have the header of the course, which names the view and the section, with its
    code and its version of the course, and its button opens the other view of the same section.
    The course without section has only its version: both views are of a section """
    assert course_repo
    first = support.add_section(app, **PAST)
    newest = support.add_section(app, **{ **FUTURE, 'year': 2027, 'term': 'I' })
    client.login(professor)
    for section_id, label in ((first, '001'), (newest, '002')):
        student_view, professor_view = f'/course/{COURSE}?section={section_id}', \
            f'/section/{section_id}'
        response = check_page(client, student_view)
        code = { '001': '2026b00001', '002': '2027a00002' }[label]
        assert view(response) == (f'Student view • Section {label}',
            'Switch to the professor view', professor_view)
        assert facts(response) == [f'Code: {code}', f'Version {last_commit()}']
        response = check_page(client, professor_view)
        assert view(response) == (f'Professor view • Section {label}',
            'Switch to the student view', student_view)
        assert facts(response) == [f'Code: {code}', f'Version {last_commit()}']
        assert re.search(r'<header class="?summary"?>.*?<h2[^>]*>.*?</span> Programming I</h2>'
            '.*?</header>', response.text, re.DOTALL)
        # The header has the data of the section, so the page has no title of its own
        assert 'Section 00' not in ''.join(re.findall(r'<h2.*?</h2>', response.text, re.DOTALL))
    response = check_page(client, f'/course/{COURSE}')
    assert view(response) is None and view_name(response) == 'Course'
    assert facts(response) == [f'Version {last_commit()}']

def test_professor_chooses_a_section(client, professor, course_repo):
    """ The buttons below the header open the course, or the other sections in the same view. A
    course without sections has none, and one that the repo does not have anymore only its
    sections """
    assert course_repo
    client.login(professor)
    response = client.get(f'/course/{COURSE}')
    assert not choices(response) and view_name(response) is None
    first = support.add_section(app, **PAST)
    second = support.add_section(app, **FUTURE)
    course = ('Course', f'/course/{COURSE}')
    def student_view(section_id: int) -> str:
        return f'/course/{COURSE}?section={section_id}'
    assert choices(client.get(f'/course/{COURSE}')) == [(*course, True),
        ('001', student_view(first), False), ('002', student_view(second), False)]
    assert choices(client.get(student_view(second))) == [(*course, False),
        ('001', student_view(first), False), ('002', student_view(second), True)]
    assert choices(client.get(f'/section/{first}')) == [(*course, False),
        ('001', f'/section/{first}', True), ('002', f'/section/{second}', False)]
    with app.app_context():
        RepoCourse.named(COURSE)[0].hidden = True
        db.session.commit()
    assert [label for label, _, _ in choices(client.get(f'/section/{first}'))] == ['001', '002']

def test_update_in_the_header(client, professor, course_repo):
    """ The header of the page of a section updates it when the repo has a newer version of the
    course, and the view of its students does not """
    section_id = support.add_section(app)
    old = last_commit()
    client.login(professor)
    update = f'/section/{section_id}/update'
    assert update not in client.get(f'/section/{section_id}').text
    commit_dates(course_repo, { 'intro': { 'finish': 6 } })
    assert last_commit() != old
    response = check_page(client, f'/section/{section_id}')
    assert facts(response) == ['Code: 2026b00001', f'Version {old}']
    header = re.search(r'<header class="?summary"?>.*?</header>', response.text, re.DOTALL)[0]
    assert update in header
    response = client.get(f'/course/{COURSE}?section={section_id}')
    assert facts(response) == ['Code: 2026b00001', f'Version {old}'] and update not in response.text
    assert facts(client.get(f'/course/{COURSE}')) == [f'Version {last_commit()}']

def test_students_in_the_title_of_the_average(client, professor, student, make_user, course_repo):
    """ The title of the average has the number of students of the section, also of the ones who
    attempted nothing """
    assert course_repo
    section_id = support.add_section(app)
    client.login(professor)
    def title(language: str) -> str:
        response = client.get(f'/section/{section_id}', headers={ 'Accept-Language': language })
        return re.search(r'<dl class="?total"?[^>]*>\s*<dt>([^<]*)</dt>', response.text)[1]
    assert title('en') == 'Average of 0 students'
    support.enroll(app, student, section_id)
    assert (title('en'), title('es')) == ('Average of 1 student', 'Promedio de 1 estudiante')
    support.enroll(app, make_user('bob'), section_id)
    assert (title('en'), title('es')) == ('Average of 2 students', 'Promedio de 2 estudiantes')

def test_views_in_spanish(client, professor, course_repo):
    """ The header names the views in the language of the user """
    assert course_repo
    section_id = support.add_section(app)
    client.login(professor)
    headers = { 'Accept-Language': 'es' }
    assert view(client.get(f'/course/{COURSE}?section={section_id}', headers=headers))[:2] \
        == ('Vista de estudiante • Grupo 001', 'Cambiar a vista docente')
    assert view(client.get(f'/section/{section_id}', headers=headers))[:2] \
        == ('Vista docente • Grupo 001', 'Cambiar a vista de estudiante')

def hrefs(response, path: str) -> set:
    """ Return the links of the page whose path starts with the given one, unescaped """
    return { html.unescape(url) for url in re.findall(r'(?:href|data-panel-url)="?([^" >]*)',
        response.text) if url.startswith(path) }

def test_links_keep_the_chosen_section(client, professor, admin, course_repo):
    """ The problems and pages opened from a section come back to it: the breadcrumbs, Return to
    the course, the materials before and after them, and their concepts. The ones opened from the
    course without section come back to it """
    course_repo.commit({ 'intro/echo/vygoj.json': json.dumps({ 'concepts': ['output'] }) })
    section_id = support.add_section(app)
    course, materials = f'/course/{COURSE}', ('/problem/', '/page/')
    for user in (professor, admin):
        client.login(user)
        for query in (f'?section={section_id}', ''):
            end = query.replace('?', '&')
            response = check_page(client, f'{course}{query}')
            assert { f'/problem/{COURSE}/{name}{query}' for name in ('sum', 'echo', 'picture') } \
                | { f'/page/{COURSE}/cursors{query}', f'/problem/{COURSE}/echo/info{query}',
                    f'/page/{COURSE}/cursors/info{query}' } \
                <= hrefs(response, materials)
            response = check_page(client, f'/problem/{COURSE}/echo{query}')
            assert hrefs(response, f'{course}') == { f'{course}{query}', f'{course}{query}#echo' }
            assert hrefs(response, materials) == { f'/problem/{COURSE}/{name}{query}'
                for name in ('sum', 'echo', 'picture', 'echo/info') }
            response = client.get(f'/problem/{COURSE}/echo/info{query}')
            link, = hrefs(response, course)
            assert dict(parse_qsl(urlsplit(link).query)) == { 'q': 'concept:output',
                **dict(parse_qsl(end)) }
            response = check_page(client, f'/page/{COURSE}/cursors{query}')
            assert hrefs(response, course) == { f'{course}{query}', f'{course}{query}#cursors' }
            assert f'/problem/{COURSE}/picture{query}' in hrefs(response, materials)
        client.logout()

def test_sections_that_the_links_ignore(client, professor, student, course_repo):
    """ The links do not keep a section that the course does not have, nor the one that a student
    writes in the URL """
    assert course_repo
    section_id, other = support.add_section(app), support.add_section(app, **FUTURE)
    support.enroll(app, student, section_id)
    course = f'/course/{COURSE}'
    client.login(professor)
    for value in ('999', '0', '-1', 'x', '99999999999999999999', '', '"><b>'):
        response = client.get(f'/problem/{COURSE}/sum', query_string={ 'section': value })
        assert response.status_code == 200
        assert hrefs(response, course) == { course, f'{course}#sum' }, value
    with app.app_context():
        # The section of another course of the same professor
        section = db.session.get(CourseSection, other)
        foreign = RepoCourse(name='CI9999', repo_id=section.course.repo_id,
            commit=section.course.commit)
        db.session.add(foreign)
        db.session.flush()
        section.course = foreign
        db.session.commit()
    response = client.get(f'/problem/{COURSE}/sum?section={other}')
    assert hrefs(response, course) == { course, f'{course}#sum' }
    client.logout()
    client.login(student)
    for url in (f'/problem/{COURSE}/sum', f'/page/{COURSE}/cursors', course):
        assert 'section=' not in ''.join(hrefs(client.get(f'{url}?section={section_id}'), '/')), url

def test_who_switches_the_view(client, professor, admin, student, course_repo):
    """ Only the professor of a course with sections has the button: its students, the
    administrators, and who is not a professor anymore cannot open the page of a section. The
    administrators choose a section too, and its students see neither the view nor the buttons """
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
        assert view_name(response) == (None if user is student else 'Student view • Section 001')
        assert [label for label, _, _ in choices(response)] == ([] if user is student
            else ['Course', '001'])
        assert client.get(f'/section/{section_id}').status_code == 403
    client.logout()
    client.login(professor)
    assert view(client.get(f'/course/{COURSE}?section={section_id}'))
    with app.app_context():
        db.session.get(User, professor.id).roles = ['student']
        db.session.commit()
    assert view(client.get(f'/course/{COURSE}?section={section_id}')) is None
    assert client.get(f'/section/{section_id}').status_code == 403

def test_section_of_a_course_that_cannot_be_read(client, professor, course_repo, monkeypatch):
    """ The page of a section whose version of the course cannot be read has no header, but its
    title, its data, and its settings """
    assert course_repo
    section_id = support.add_section(app)
    client.login(professor)
    monkeypatch.setattr('courses.course_controller.CourseController.load_course',
        lambda *_args: None)
    response = client.get(f'/section/{section_id}')
    assert response.status_code == 200 and view(response) is None
    assert not re.search(r'class="?summary', response.text) and 'section_form' in response.text
    assert '<h2>Section 001 of CI0112</h2>' in response.text
    assert facts(response) == ['Code: 2026b00001', f'Version {last_commit()}']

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
