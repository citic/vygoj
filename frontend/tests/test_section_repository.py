""" The Repository field of the settings of a section (#176), the repos that its professor chooses
from and what the change of repo asks before, and the sections without a repo: their pages, their
assessment scheme, without exercises nor concepts, and the grades of their tasks. The sections of
the offers are in test_assigned_sections.py. See "Repository of a section" in design/readme.adoc """
import datetime
import html
import json
import re
import threading

import pytest

import conftest
import support
from test_courses import apply_assessment, task_row
from test_pages import PageChecker
from courses import section_repository
from courses.concept_assessment import ConceptAssessment
from courses.course_section import CourseSection
from courses.repo_course import RepoCourse, sync_courses
from courses.section_calendar import today
from db import db
from repos.professor_repo import ProfessorRepo
from users import Progress

app = conftest.app
YEAR = support.NEXT_YEAR
CODE = f'{YEAR}a00001'
FORM = { 'duration': 'semester', 'weeks': '16', 'start_date': f'{YEAR}-03-08', 'end_date': '',
    'archive_date': '', 'modality': 'regular', 'self_enroll': 'y', 'password': '', 'cost': '0',
    'currency': 'USD', 'save': 'Save' }
# A scheme without exercises nor concepts, but for the row of quizzes that weighs all
NO_CATALOG = { 'components-0-weight': '0', 'components-1-weight': '0' }

def renamed_files(**fields) -> dict:
    """ Return the files of the sample repo with other fields in its course """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1'].update(fields)
    return { **support.SAMPLE_FILES, 'vygoj.json': json.dumps(catalog) }

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor):
    """ The professor of the section 1 of the published offer of ECCI, of CI-0112, without a repo,
    logged in """
    unit_id = support.add_school(app)
    assert unit_id
    support.add_offer(app, 1, year=YEAR, start_date=datetime.date(YEAR, 3, 8), weeks=16)
    support.add_offered_section(app, 1, 'CI-0112', [professor])
    client.login(professor)
    return client

@pytest.fixture(name='shown')
def fixture_shown(teaching, course_repo, student):
    """ The professor logged in, once the section shows their repo (course 1), with a student """
    assert course_repo
    assert teaching.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    support.enroll(app, student, 1)
    return teaching

@pytest.fixture(name='graded')
def fixture_graded(teaching, student):
    """ The professor logged in, and the section without a repo, configured, with a component of 2
    quizzes that weighs 100%, and a student. Return the URL of the page of the student and the id
    of the component """
    assert teaching.post('/section/1', data=FORM).status_code == 302
    support.enroll(app, student, 1)
    response = apply_assessment(teaching, 1, task_row(2, 'Quizzes', 2, 100), **NO_CATALOG)
    assert response.status_code == 302, response.text
    with app.app_context():
        component = CourseSection.find(1).assessment_scheme.components[-1]
        assert (component.name, component.weight) == ('Quizzes', 100)
        return f'/section/1/student/{student.id}', component.id

def shown_repo() -> tuple:
    """ Return the folder of the repo that the section 1 shows, its commit, and the weights of the
    components of its scheme """
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        return (section.course and section.course.repo.folder, section.commit,
            [part.weight for part in section.assessment_scheme.components])

def options(client) -> list:
    """ Return the options of the Repository field as (value, text) """
    field = re.search(r'<select[^>]*name="?course_id.*?</select>', client.get('/section/1').text,
        re.DOTALL)[0]
    return [(''.join(re.findall(r'value="?(\d+)', attributes)), html.unescape(text).strip())
        for attributes, text in re.findall(r'<option([^>]*)>([^<]*)', field)]

def store_grade(user, name: str, grade: float = 80):
    """ Store the grade of the student in a material of the section """
    with app.app_context():
        db.session.add(Progress(user_id=user.id, course='CI0112', section_code=CODE,
            evaluation=name, grade=grade))
        db.session.commit()

def check_page(client, url: str) -> str:
    """ Return the text of the page, once its HTML is checked """
    response = client.get(url)
    assert response.status_code == 200, (url, response.status_code)
    checker = PageChecker()
    checker.feed(response.text)
    checker.close()
    assert not checker.check(), (url, checker.check())
    return html.unescape(response.text)

# Repository field ---------------------------------------------------------------------------------

def test_choices(teaching, professor, make_user, make_repo):
    """ The professor chooses among their own repos with the code of the course, however they write
    it, never the ones of others nor the ones of other courses """
    assert options(teaching) == [('', '(No repository)')]
    make_repo(professor)
    make_repo(professor, renamed_files(name='CI-0112'), 'renamed')
    make_repo(professor, renamed_files(name='CI0113'), 'other')
    make_repo(make_user('cole', roles=('professor',)), folder='foreign')
    assert options(teaching) == [('', '(No repository)'), ('1', 'prof/courses'),
        ('2', 'prof/renamed (CI-0112)')]
    for course_id in ('3', '4', '99', 'x', '-1'):
        response = teaching.post('/section/1', data={ **FORM, 'course_id': course_id })
        assert response.status_code == 200, course_id
        assert shown_repo() == (None, None, [0, 0])

def test_choose_a_repo(teaching, course_repo, log_events):
    """ The section shows the last pull of the repo that its professor chooses, whose exercises and
    concepts weigh the defaults, and keeps its commit in the clone. The log tells it """
    assert course_repo
    assert teaching.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    folder, commit, weights = shown_repo()
    assert (folder, weights) == ('courses', [40, 60]) and commit
    with app.app_context():
        assert db.session.get(RepoCourse, 1).repo.clone().section_commits() == [commit]
    event, = log_events('section_edit')
    assert event['data']['changes']['repo'] == [None, 'prof/courses']
    assert event['data']['changes']['commit'] == [None, commit]
    page = check_page(teaching, '/section/1')
    assert re.search(r'id="?exercises_tab', page) and re.search(r'id="?concepts_tab', page)

def test_leave_the_repo(shown, log_events):
    """ A section without grades leaves its repo at once, with its commit released, and keeps the
    weights that its professor may have set """
    assert shown.post('/section/1', data={ **FORM, 'course_id': '' }).status_code == 302
    assert shown_repo()[:2] == (None, None)
    with app.app_context():
        assert db.session.get(RepoCourse, 1).repo.clone().section_commits() == []
    assert log_events('section_edit')[-1]['data']['changes']['repo'] == ['prof/courses', None]

def test_change_the_repo_of_graded_students(shown, professor, student, make_repo):
    """ The professor confirms first a repo that lacks contents where the students have grades, and
    Cancel keeps the previous one. The grades stay stored, and count again with that repo """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])['progra1']
    kept = [entry for entry in catalog['contents'][0]['contents'] if entry.get('folder') != 'sum']
    del catalog['concept_map']['basics']['concepts']['addition']
    make_repo(professor, renamed_files(concept_map=catalog['concept_map'],
        contents=[{ **catalog['contents'][0], 'contents': kept }]), 'other')
    for name in ('sum', 'echo'):
        store_grade(student, name)
    with app.app_context():
        time = datetime.datetime.now(datetime.timezone.utc)
        db.session.add(ConceptAssessment(user_id=student.id, course='CI0112', section_code=CODE,
            concept_code='addition', created=time, updated=time, criterion_values=[80, 80, 80]))
        db.session.commit()
    before = shown_repo()
    data = { **FORM, 'course_id': '2' }
    response = shown.post('/section/1', data=data)
    assert response.status_code == 200 and shown_repo() == before
    lost = re.search(r'lost_contents.*?</section>', response.text, re.DOTALL)[0]
    assert re.findall(r'<li>(.*?)</li>', lost) == ['1.1 Sum of two numbers', 'Addition']
    assert re.search(r'name="?course_id"? value="?2', response.text)
    response = shown.post('/section/1', data={ **data, 'confirm': '1', 'cancel': '1' })
    assert response.status_code == 302 and shown_repo() == before
    assert shown.post('/section/1', data={ **data, 'confirm': '1' }).status_code == 302
    assert shown_repo()[0] == 'other'
    with app.app_context():
        assert db.session.query(Progress).count() == 2
    # Nothing is lost by coming back
    assert shown.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    assert shown_repo()[0] == 'courses'

def test_leave_the_repo_of_graded_students(shown, student):
    """ Leaving the repo of a section with grades is confirmed too """
    store_grade(student, 'echo')
    response = shown.post('/section/1', data={ **FORM, 'course_id': '' })
    assert response.status_code == 200 and '1.2 Echo' in response.text
    assert shown_repo()[0] == 'courses'
    response = shown.post('/section/1', data={ **FORM, 'course_id': '', 'confirm': '1' })
    assert response.status_code == 302 and shown_repo()[0] is None

def test_repo_with_another_name(shown, professor, make_repo):
    """ A repo that names the course in another way is not for a section with students, whose work
    is stored by that name """
    make_repo(professor, renamed_files(name='CI-0112'), 'renamed')
    response = shown.post('/section/1', data={ **FORM, 'course_id': '2' })
    assert response.status_code == 200
    assert 'This repository names the course CI-0112' in html.unescape(response.text)
    assert shown_repo()[0] == 'courses'

def test_name_of_a_section_without_students(teaching, professor, make_repo):
    """ A section without students takes the name of the course of its repo """
    make_repo(professor, renamed_files(name='CI-0112'), 'renamed')
    assert teaching.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    with app.app_context():
        assert CourseSection.find(1).course_name == 'CI-0112'

def test_course_with_too_many_sections(teaching, professor, course_repo, make_repo, monkeypatch):
    """ The course of a repo has a limit of sections, which the ones of the offers of the units do
    not reach, since the units decide how many there are """
    assert course_repo
    monkeypatch.setattr(section_repository, 'MAX_SECTIONS_PER_COURSE', 0)
    assert teaching.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    assert shown_repo()[0] == 'courses'
    other = make_repo(professor, support.SAMPLE_FILES, 'others')
    section_id = support.add_section(app, repo_id=other.repo_id)
    response = teaching.post(f'/section/{section_id}', data={ **FORM, 'course_id': '1',
        'year': '2026', 'term': 'II', 'number': '1' })
    assert response.status_code == 200 and 'has too many sections' in response.text

def test_repo_that_loses_the_course_meanwhile(teaching, course_repo):
    """ A pull that takes the course from the repo while a section chooses it waits for the section,
    and hides the course instead of deleting both. Later, the course cannot be chosen """
    assert teaching and course_repo
    def sync():
        with app.app_context():
            sync_courses(db.session.get(ProfessorRepo, 1), [], 'def')
    with app.app_context():
        section, course = CourseSection.find(1), db.session.get(RepoCourse, 1)
        assert section_repository.repo_error([section], course) is None
        section_repository.show_repo(section, course, course.commit)
        pull = threading.Thread(target=sync)
        pull.start()
        # The pull waits for the lock of the course
        pull.join(0.5)
        assert pull.is_alive()
        db.session.commit()
        pull.join(10)
        assert not pull.is_alive()
    assert shown_repo()[0] == 'courses'
    with app.test_request_context():
        course = db.session.get(RepoCourse, 1)
        section = CourseSection.find(1)
        assert course.hidden
        section.course = section.commit = None
        assert 'does not have this course' in section_repository.repo_error(section, course)
        db.session.rollback()

def test_free_sections_need_a_repo(client, professor, course_repo):
    """ A section that no unit offers always has a repo """
    assert course_repo
    support.add_section(app)
    client.login(professor)
    assert options(client) == [('1', 'prof/courses')]
    assert client.post('/section/1', data={ **FORM, 'year': '2026', 'term': 'II',
        'campus_code': '', 'number': '1', 'course_id': '' }).status_code == 200
    assert shown_repo()[0] == 'courses'

def test_keep_the_repo_of_a_colleague(shown, make_user):
    """ A professor who teaches with the repo of a colleague keeps it, or chooses one of theirs """
    cole = make_user('cole', roles=('professor',))
    with app.app_context():
        db.session.get(CourseSection, 1).professor_ids = [cole.id]
        db.session.commit()
    shown.logout()
    shown.login(cole)
    assert options(shown) == [('', '(No repository)'), ('1', 'prof/courses')]
    assert shown.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    assert shown_repo()[0] == 'courses'

def test_update_without_repo(teaching):
    """ There is nothing to update in a section without a repo """
    assert teaching.post('/section/1/update').status_code == 404

# Sections without a repo --------------------------------------------------------------------------

def test_pages_without_repo(graded, client, professor, student):
    """ The pages of a section without a repo have no exercises nor concepts, but the tasks that its
    professor grades, for the professor and for the student """
    student_page, _ = graded
    page = check_page(client, '/section/1')
    assert re.findall(r'<button [^>]*id="?(\w+)_tab', page) == ['others', 'students', 'settings',
        'assessment']
    page = check_page(client, student_page)
    assert re.findall(r'<button [^>]*id="?(\w+)_tab', page) == ['others', 'profile']
    assert client.get('/section/1/signatures').status_code == 200
    assert 'CI0112' in check_page(client, f'/user/{professor.id}')
    client.logout()
    client.login(student)
    page = check_page(client, '/course/CI0112')
    assert 'Quizzes' in page and 'exercises_tab' not in page and 'concepts_tab' not in page
    assert 'Programación I' in support.course_lists(client.get('/'))['enrolled_courses']
    for path in ('/problem/CI0112/sum', '/page/CI0112/cursors'):
        assert client.get(path).status_code == 404, path

def test_grades_without_repo(graded, client, student):
    """ The grade of the student is only the one of the tasks, and the student sees it """
    student_page, component_id = graded
    for number, score in ((1, 90), (2, 70)):
        response = client.post(f'{student_page}/task/{component_id}/{number}',
            json={ 'score': score })
        assert response.status_code == 200, response.text
    page = check_page(client, '/section/1')
    assert re.search(r'<data value="?80"?', page)
    client.logout()
    client.login(student)
    assert re.search(r'id="?course_grade"?[^>]*>80%', check_page(client, '/course/CI0112'))

def test_scheme_without_repo(teaching):
    """ The exercises and concepts of a section without a repo weigh nothing, and their rows are
    hidden, but in the errors of a request that weighs them, so its own components sum 100 """
    assert teaching.post('/section/1', data=FORM).status_code == 302
    page = check_page(teaching, '/section/1')
    rows = re.findall(r'<tr class="?component"?[^>]*data-kind="?(?:exercises|concepts)[^>]*>', page)
    assert len(rows) == 2 and all(' hidden' in row for row in rows)
    parts = (task_row(2, 'Quizzes', 2, 40), task_row(3, 'Exams', 2, 60))
    for components, weights in ((parts, {}), (parts[:1], NO_CATALOG)):
        response = apply_assessment(teaching, 1, *components, **weights)
        assert response.status_code == 200 and shown_repo()[2] == [0, 0]
    response = apply_assessment(teaching, 1, *parts, **NO_CATALOG)
    assert response.status_code == 302 and shown_repo()[2] == [0, 0, 40, 60]

def test_choose_a_repo_with_a_scheme(graded, client, course_repo):
    """ A repo does not change the weights of a scheme that already weighs something """
    assert course_repo and graded
    assert client.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    assert shown_repo()[0] == 'courses' and shown_repo()[2] == [0, 0, 100]
    assert re.findall(r'<button [^>]*id="?(\w+)_tab', client.get('/section/1').text)[:3] == \
        ['exercises', 'concepts', 'others']

def test_enroll_without_repo(client, teaching, student):
    """ The students of the plan enroll by themselves in a section without a repo once it is
    configured """
    support.add_plan_student(app, 1, 'B1', 'Sam', user=student)
    with app.app_context():
        date = today().isoformat()
    assert teaching.post('/section/1', data={ **FORM, 'start_date': date }).status_code == 302
    client.logout()
    client.login(student)
    available = html.unescape(support.course_lists(client.get('/'))['available_courses'])
    assert 'Programación I' in available and '/section/1/enroll' in available
    assert client.post('/section/1/enroll').status_code == 302
    page = check_page(client, '/course/CI0112')
    assert 'has not added assessments yet' in page
