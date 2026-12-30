""" The stored grade of each student in each section (#256, src/courses/course_grade.py): after each
request that changes it, the one of the table is the one that the pages calculate, it survives the
deletion of the section or of the repo of its course, and make grades stores all of them again. See
"Final grades" in design/readme.adoc """
import json
import re
import threading

import pytest

import conftest
import support
from test_activity_log import manage_command
from test_courses import apply_assessment, task_row
from test_page_questions import QUIZ, answer, needs_asciidoctor
from test_problems import age_runs, run
from test_section_repository import CODE, FORM, fixture_shown, fixture_teaching
from test_task_grades import fixture_tasks_page
from test_work_in_both_sections import fail, take_quizzes
from courses.course_controller import CourseController
from courses.course_grade import CourseGrade, rebuild, store_grades
from courses.course_section import CourseSection, Enrollment
from courses.section_average import student_grades
from db import db
from users import Progress

app = conftest.app
# Fixtures of other files
assert fixture_shown and fixture_teaching and fixture_tasks_page

def stored() -> dict:
    """ Return the stored grades, as {(user id, section id, or its code once deleted): grade}, after
    checking that each one of a section that exists is the one that its pages show """
    with app.app_context():
        rows = { (row.user_id, row.section_id or row.section_code): row.grade
            for row in db.session.scalars(db.select(CourseGrade)) }
        for section in db.session.scalars(db.select(CourseSection)).all():
            user_ids = db.session.scalars(db.select(Enrollment.user_id)
                .filter_by(section_id=section.id)).all()
            course = CourseController.section_course(section)
            for user_id, grade in student_grades(section, course, user_ids).items():
                assert rows.get((user_id, section.id)) == (pytest.approx(grade['value'])
                    if grade['level'] != 'unattempted' else None)
        return rows

def add_progress(user, code: str = support.TERM_CODE, grade: float = 80):
    """ Store a grade of the user in a problem of the section of the code, behind the back of the
    requests """
    with app.app_context():
        db.session.add(Progress(user_id=user.id, course=support.SAMPLE_COURSE, section_code=code,
            evaluation='sum', grade=grade))
        db.session.commit()

@pytest.fixture(name='section_id')
def fixture_section_id(student, course_repo) -> int:
    """ The section of the term, of code TERM_CODE, with the student """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    return section_id

# Requests that change a grade ---------------------------------------------------------------------

def test_runs(client, student, section_id, backend):
    """ A run stores the grade of the student in their section, with a copy of the data of the
    section, and the next one replaces it. Without attempts there is none """
    client.login(student)
    assert client.get('/course/CI0112').status_code == 200
    assert not stored()
    assert run(client).status_code == 200
    first = stored()[student.id, section_id]
    assert first > 0
    with app.app_context():
        row = db.session.scalar(db.select(CourseGrade))
        section = db.session.get(CourseSection, section_id)
        assert (row.course_name, row.section_code, row.year, row.term, row.start_date) == ('CI0112',
            support.TERM_CODE, 2026, 'I', section.start_date)
        assert row.course_title == CourseController.section_course(section).title != ''
    backend.answer = fail
    age_runs()
    assert run(client, files={ 'solution.c': 'int main() { return 1; }' }).status_code == 200
    # A failed attempt is a 0, not the lack of a grade
    assert stored() == { (student.id, section_id): 0 }

def test_run_in_both_sections(client, student, both_sections, backend):
    """ A run counts in the two sections that the student takes at once """
    assert backend
    client.login(student)
    assert run(client).status_code == 200
    assert stored().keys() == { (student.id, section_id) for section_id in both_sections }

@needs_asciidoctor
def test_answers(client, student, course_repo):
    """ The answers of a page change the grade of both sections too """
    take_quizzes(client, student, course_repo, QUIZ)
    assert answer(client, 'cursor_count', { 'cursor_count': 'Two' }).status_code == 200
    assert len(stored()) == 2 and all(stored().values())

def test_professors_have_no_grade(client, professor, section_id, backend):
    """ The runs of the professor, who is not a student of the section, store no grade """
    assert section_id and backend
    client.login(professor)
    assert run(client).status_code == 200
    assert not stored()

def test_concepts_and_tasks(client, tasks_page, student):
    """ The professor changes the grade with the concepts and the tasks. Once they delete the only
    score, the student has no grade """
    page, component_id = tasks_page
    task_url = f'{page}/task/{component_id}/1'
    assert client.post_json(task_url, { 'score': 80 }).status_code == 200
    first = stored()[student.id, 1]
    assert client.post_json(f'{page}/concept/addition',
        { 'criteria': [3, 3, 3] }).status_code == 200
    assert stored()[student.id, 1] > first > 0
    assert client.post_json(f'{page}/concept/addition',
        { 'criteria': [None, None, None] }).status_code == 200
    assert client.post_json(task_url, { 'student_notes': 'Well done' }).status_code == 200
    assert client.post_json(task_url, { 'score': None }).status_code == 200
    assert not stored()

def test_assessment_schemes(client, professor, student, make_user, section_id):
    """ A change of the scheme changes the grades of all the students of the section """
    other = make_user('other')
    support.enroll(app, other, section_id)
    add_progress(student)
    add_progress(other, grade=40)
    client.login(professor)
    weights = { 'components-0-weight': '100', 'components-1-weight': '0' }
    assert apply_assessment(client, section_id, **weights).status_code == 302
    first = stored()
    assert len(first) == 2
    weights['components-0-weight'] = '50'
    assert apply_assessment(client, section_id, task_row(2, 'Quizzes', 2, 50),
        **weights).status_code == 302
    assert { key: pytest.approx(2 * grade) for key, grade in stored().items() } == first

def test_new_version_of_the_course(client, professor, student, course_repo, section_id):
    """ The update of the section to a version whose problems weigh something else changes the
    grades """
    add_progress(student)
    with app.app_context():
        assert store_grades(section_id)
    first = stored()[student.id, section_id]
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'weight': 100 }) })
    client.login(professor)
    assert client.post(f'/section/{section_id}/update',
        data={ 'confirm': '1' }).status_code == 302
    assert stored()[student.id, section_id] > first

def test_another_repo(shown, student):
    """ The professor who leaves the repo of the section leaves the grades of its exercises too, and
    they come back with it """
    add_progress(student, CODE)
    with app.app_context():
        assert store_grades(1)
    grades = stored()
    assert grades.keys() == { (student.id, 1) }
    assert shown.post('/section/1', data={ **FORM, 'course_id': '',
        'confirm': '1' }).status_code == 302
    assert not stored()
    assert shown.post('/section/1', data={ **FORM, 'course_id': '1',
        'confirm': '1' }).status_code == 302
    assert stored() == grades

# Students and sections that leave -----------------------------------------------------------------

def test_withdrawals(client, student, professor, section_id, backend):
    """ Who withdraws keeps the grade, for when they come back """
    assert backend
    client.login(student)
    run(client)
    grades = stored()
    client.login(professor)
    assert client.post(f'/section/{section_id}/student/{student.id}/withdraw').status_code == 302
    assert stored() == grades != {}

def test_deleted_professors(client, student, course_repo, admin, section_id):
    """ The sections that a professor offers by themself are deleted with them, but not the grades
    of their students, who took the course anyway. The ones of a deleted student are """
    add_progress(student)
    with app.app_context():
        assert store_grades(section_id)
    grade = stored()[student.id, section_id]
    client.login(admin)
    assert client.post(f'/admin/users/{course_repo.professor.id}/delete').status_code == 302
    assert stored() == { (student.id, support.TERM_CODE): grade }
    with app.app_context():
        assert rebuild() == (0, [])
    assert len(stored()) == 1
    assert client.post(f'/admin/users/{student.id}/delete').status_code == 302
    assert not stored()

def test_sections_that_lose_their_repo(shown, student, professor, admin):
    """ The section of an offer stays without the repo of a deleted professor, and its students keep
    the last grade that they had with it, also after make grades """
    add_progress(student, CODE)
    with app.app_context():
        assert store_grades(1)
    grade = stored()[student.id, 1]
    assert grade > 0
    shown.login(admin)
    assert shown.post(f'/admin/users/{professor.id}/delete').status_code == 302
    with app.app_context():
        assert db.session.get(CourseSection, 1).course is None
        rebuild()
        assert db.session.execute(db.select(CourseGrade.section_id, CourseGrade.grade)).all() == [
            (1, grade)]

def test_deleted_sections(client, student, professor, both_sections, backend):
    """ A section is deleted with its grades, since its work is also in the other section """
    assert backend
    client.login(student)
    run(client)
    assert len(stored()) == 2
    client.login(professor)
    assert client.post(f'/section/{both_sections[1]}/delete').status_code == 302
    assert stored().keys() == { (student.id, both_sections[0]) }

# All the grades again -----------------------------------------------------------------------------

def test_make_grades(student, section_id, data_folder):
    """ The command stores the grades of the sections that had none, and corrects the others """
    add_progress(student)
    process = manage_command(data_folder, 'grades')
    assert process.returncode == 0, process.stderr
    assert 'grades of the students of 1 sections stored' in process.stdout
    grades = stored()
    assert grades.keys() == { (student.id, section_id) }
    with app.app_context():
        db.session.execute(db.update(CourseGrade).values(grade=1))
        db.session.commit()
        assert rebuild() == (1, [])
    assert stored() == grades

def test_courses_that_are_not_loaded(student, section_id, monkeypatch):
    """ The grades of a section stay if its course cannot be loaded, and the command tells it """
    add_progress(student)
    with app.app_context():
        assert store_grades(section_id)
    grades = stored()
    with monkeypatch.context() as patch:
        patch.setattr(CourseController, 'section_course', lambda section: None)
        with app.app_context():
            assert not store_grades(section_id)
            assert rebuild() == (1, [f'CI0112 {support.TERM_CODE}'])
    assert stored() == grades

def test_changes_at_once(student, section_id):
    """ Two requests that change the grade of a student calculate it one after the other, so the
    last one reads the work of both """
    def store():
        with app.app_context():
            store_grades(section_id, [student.id])
    with app.app_context():
        # The first request locks the student while it calculates
        db.session.execute(db.select(Enrollment.id).with_for_update(key_share=True)).all()
        second = threading.Thread(target=store)
        second.start()
        second.join(0.5)
        assert second.is_alive()
        db.session.add(Progress(user_id=student.id, course='CI0112',
            section_code=support.TERM_CODE, evaluation='sum', grade=100))
        db.session.commit()
        second.join(10)
        assert not second.is_alive()
    assert stored()[student.id, section_id] > 0

def test_grades_are_not_in_the_log(client, student, section_id, backend, log_events):
    """ The log has the grade of the run, not one more event for the one of the section """
    assert section_id and backend
    client.login(student)
    run(client)
    assert not [event for event in log_events() if re.search('grade', event['event'])]
