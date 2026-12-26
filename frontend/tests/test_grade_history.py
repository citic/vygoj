""" The history of the grades of the students (#226, src/courses/grade_history.py): what the runs,
the answers, and the scores of the tasks store in it, one grade per day, also in the other section
that a student takes at once, and how it is made again from the activity log. The charts that show
it are in test_progress_charts.py. See "Grades over time" in design/readme.adoc """
import datetime

import pytest
from sqlalchemy.exc import IntegrityError

import conftest
import support
from test_activity_log import manage_command
from test_page_questions import QUIZ, answer, needs_asciidoctor
from test_problems import age_runs, run
from test_task_grades import add_component
from test_work_in_both_sections import fail, take_quizzes
from activity_log import log_event, log_folder, read_events
from courses.course_section import NO_SECTION_CODE
from courses.grade_history import GradeHistory, StudentHistory, rebuild
from courses.section_calendar import today
from db import db

app = conftest.app
OPEN_CODE, TERM_CODE = support.OPEN_CODE, support.TERM_CODE

def stored() -> list:
    """ Return the rows of the history, as (user id, section code, the name of the problem or page,
    or the component id and the number of the task, day, grade), sorted """
    with app.app_context():
        return sorted(((row.user_id, row.section_code,
            row.evaluation or (row.component_id, row.task_number), row.day, row.grade)
            for row in db.session.scalars(db.select(GradeHistory))), key=str)

def add_grade(user, days_before: int, grade: float | None, code: str = TERM_CODE, **item):
    """ Store the grade that the user had some days before today in a problem or page (evaluation),
    or in a task (component_id and task_number) """
    with app.app_context():
        db.session.add(GradeHistory(user_id=user.id, course=support.SAMPLE_COURSE,
            section_code=code, grade=grade, **item,
            day=today() - datetime.timedelta(days=days_before)))
        db.session.commit()

def date_of_today() -> datetime.date:
    """ Return the date of today in the time zone of the sections """
    with app.app_context():
        return today()

@pytest.fixture(name='tasks_page')
def fixture_tasks_page(client, professor, student, course_repo) -> tuple:
    """ The student enrolled in a section with a component of tasks, and its professor logged in.
    Return the URL of the page of the student and the id of the component """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    client.login(professor)
    return f'/section/{section_id}/student/{student.id}', add_component(section_id)

# What the requests store --------------------------------------------------------------------------

def test_last_grade_of_each_day(client, student, course_repo, backend, log_events):
    """ The history keeps the last grade of each day, and the ones of the days before. The runs
    log it """
    assert course_repo
    support.enroll(app, student, support.add_section(app, **support.TERM_SECTION))
    add_grade(student, 3, 50, evaluation='sum')
    client.login(student)
    assert run(client).status_code == 200
    day = date_of_today()
    before = (student.id, TERM_CODE, 'sum', day - datetime.timedelta(days=3), 50)
    assert stored() == [before, (student.id, TERM_CODE, 'sum', day, 100)]
    backend.answer = fail
    age_runs()
    assert run(client, files={ 'solution.c': 'int main() { return 1; }' }).status_code == 200
    assert stored() == [before, (student.id, TERM_CODE, 'sum', day, 0)]
    assert [event['data']['grade'] for event in log_events('run_new')] == [100, 0]

def test_run_in_both_sections(client, student, both_sections, backend):
    """ The grade of a run goes to the history of both sections that the student takes at once """
    assert both_sections and backend
    client.login(student)
    assert run(client).status_code == 200
    day = date_of_today()
    assert stored() == [(student.id, OPEN_CODE, 'sum', day, 100),
        (student.id, TERM_CODE, 'sum', day, 100)]

@needs_asciidoctor
def test_answers_in_both_sections(client, student, course_repo, log_events):
    """ The answers of a page store its grade in the history of both sections, and log the one of
    each section, since their attempts may differ """
    take_quizzes(client, student, course_repo, QUIZ)
    assert answer(client, 'cursor_count', { 'cursor_count': 'Two' }).status_code == 200
    day = date_of_today()
    rows = [(student.id, OPEN_CODE, 'quiz', day, 40), (student.id, TERM_CODE, 'quiz', day, 40)]
    assert stored() == rows
    data = log_events('answer')[0]['data']
    assert (data['grade'], data['shared_grade']) == (40, 40)

def test_professors_have_no_history(client, professor, course_repo, backend, log_events):
    """ The runs of the professor, who has no section, are out of the history """
    assert course_repo and backend
    client.login(professor)
    assert run(client).status_code == 200
    assert not stored()
    assert log_events('run_new')[0]['section_code'] == NO_SECTION_CODE

def test_scores_of_tasks(client, tasks_page, student):
    """ The scores of the tasks go to the history, also when the professor clears them, but not a
    change of only the notes """
    page, component_id = tasks_page
    url, day = f'{page}/task/{component_id}/2', date_of_today()
    assert client.post_json(url, { 'student_notes': 'Good' }).status_code == 200
    assert not stored()
    for score in (80, 95.5, None):
        assert client.post_json(url, { 'score': score }).status_code == 200
        assert stored() == [(student.id, TERM_CODE, (component_id, 2), day, score)]

def test_rows_of_the_table(student, tasks_page):
    """ A row is of a problem or page, or of a task, with a grade from 0 to 100, only one per
    day """
    component_id = tasks_page[1]
    add_grade(student, 0, 10, evaluation='sum')
    add_grade(student, 0, 10, component_id=component_id, task_number=1)
    for item in ({}, { 'evaluation': 'sum', 'component_id': component_id, 'task_number': 1 },
            { 'component_id': component_id }, { 'evaluation': 'echo', 'task_number': 1 },
            { 'evaluation': 'sum' }, { 'component_id': component_id, 'task_number': 1 },
            { 'evaluation': 'echo', 'grade': 101 }, { 'evaluation': 'echo', 'grade': -1 }):
        with pytest.raises(IntegrityError):
            add_grade(student, 0, **{ 'grade': 50, **item })
    assert len(stored()) == 2

def test_deleted_users(student, make_user):
    """ Deleting a user deletes their history """
    bob = make_user('bob')
    for user in (student, bob):
        add_grade(user, 1, 70, evaluation='sum')
    with app.app_context():
        db.session.delete(db.session.get(conftest.users.User, student.id))
        db.session.commit()
    assert [row[0] for row in stored()] == [bob.id]

def test_grades_until_a_day(student, tasks_page):
    """ The grades of the past are the last ones until the end of the day, of the section of the
    student and of the components of its scheme """
    component_id = tasks_page[1]
    for days, grade in ((9, 30), (5, 80), (2, 60)):
        add_grade(student, days, grade, evaluation='sum')
        add_grade(student, days, grade + 1, component_id=component_id, task_number=2)
    add_grade(student, 20, 99, OPEN_CODE, evaluation='sum')
    with app.app_context():
        day = today()
        history = StudentHistory.of_student(student.id, support.SAMPLE_COURSE, TERM_CODE,
            [component_id])
        assert history.first_day() == day - datetime.timedelta(days=9)
        for days, grade in ((10, None), (9, 30), (6, 30), (5, 80), (0, 60)):
            assert history.until(day - datetime.timedelta(days=days)) == (({}, {})
                if grade is None else ({ 'sum': grade }, { component_id: { 2: (grade + 1,) } }))
        others = StudentHistory.of_student(student.id, support.SAMPLE_COURSE, TERM_CODE, [])
        assert others.until(day) == ({ 'sum': 60 }, {})
        assert StudentHistory([]).first_day() is None

# The log ------------------------------------------------------------------------------------------

def test_rebuild_from_the_log(client, student, tasks_page, backend, data_folder):
    """ The command makes the same history again from the log, whatever the table has """
    assert backend
    page, component_id = tasks_page
    assert client.post_json(f'{page}/task/{component_id}/1', { 'score': 80 }).status_code == 200
    client.login(student)
    assert run(client).status_code == 200
    rows = stored()
    assert len(rows) == 2
    add_grade(student, 400, 10, evaluation='sum')
    for _ in range(2):
        process = manage_command(data_folder, 'activity')
        assert process.returncode == 0, process.stderr
        assert 'history of the grades made from the log: 2 rows' in process.stdout
        assert stored() == rows

@needs_asciidoctor
def test_rebuild_of_both_sections(client, student, course_repo):
    """ The grades of both sections come back from the event of the answer """
    take_quizzes(client, student, course_repo, QUIZ)
    assert answer(client, 'cursor_count', { 'cursor_count': 'Two' }).status_code == 200
    rows = stored()
    with app.app_context():
        assert rebuild(list(read_events(log_folder()))) == len(rows) == 2
    assert stored() == rows

def test_rebuild_of_deleted_users_and_forged_logs(student, make_user, tasks_page):
    """ The grades of a deleted user are not of the one who got their username later. The log may
    be edited by hand: what is not a grade of a section, a task, or a time is skipped """
    make_user('bob')
    component_id = tasks_page[1]
    section = { 'course': support.SAMPLE_COURSE, 'section_code': TERM_CODE }
    task = { 'assessed_user_id': student.id, 'component_id': component_id, 'task_number': 1,
        'score': 70 }
    with app.app_context():
        for username in ('ann', 'nobody'):
            log_event('run_new', { 'grade': 10 }, user=username, material='sum', **section)
        log_event('user_delete', { 'username': 'ann' }, user='root')
        log_event('run_new', { 'grade': 20 }, user='ann', material='echo', **section)
        # Before the runs logged their grade, and what is not a grade
        for grade in (None, True, '50', -1, 101, float('nan')):
            log_event('run_new', { 'grade': grade }, user='ann', material='sum', **section)
        log_event('run_new', { 'grade': 50 }, user='ann', material='x' * 65, **section)
        log_event('run_new', { 'grade': 50 }, user='ann', material='sum',
            **{ **section, 'section_code': NO_SECTION_CODE })
        for change in ({}, { 'component_id': 999999 }, { 'component_id': 'x' },
                { 'task_number': 0 }, { 'task_number': 1000 }, { 'score': 'x' },
                { 'assessed_user_id': 999999 }, { 'assessed_user_id': None },
                { 'assessed_user_id': [1] }):
            log_event('task_grade', { **task, **change }, user='prof', **section)
        events = list(read_events(log_folder()))
        events += [{ **events[0], 'time': time } for time in ('', None, '2026-13-01')]
        assert rebuild(events) == 2
        day = today()
    assert stored() == [(student.id, TERM_CODE, 'echo', day, 20),
        (student.id, TERM_CODE, (component_id, 1), day, 70)]
