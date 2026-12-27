""" Grades: each run of a problem with points grades it with the percentage of its points that it
earned, by the points of the passed test cases of the problem, and of the test cases that the
problem requires of the user, and the problem page shows the grade of the user, in the color of
its level, as every grade and progress. See "Grades and progress" in design/readme.adoc """
import json
import re

import pytest

import conftest
import support
from test_problems import age_runs, run
from courses.course_section import NO_SECTION_CODE
from courses.material_points import grade_level, material_value, some_attempted
from db import db
from users import Progress

app = conftest.app

@pytest.mark.parametrize('value, level', [(0, 'failed'), (57.49, 'failed'), (57.5, 'borderline'),
    (67.49, 'borderline'), (67.5, 'passed'), (99.99, 'passed'), (100, 'complete'),
    (100.5, 'complete')])
def test_grade_levels(value, level):
    """ Grades take the color of their level: failed below 57.5, borderline below 67.5, passed
    below 100, and complete from 100, also when a grade near 100 shows 100 rounded """
    assert grade_level(value) == level

def test_value_of_a_material():
    """ A material weighs its weight, or else its points, and nothing without points, whatever its
    weight; a weight of 0 leaves it out of the grade, with its points """
    assert material_value(3.0, None) == (3, 3, False, (), '', False)
    assert material_value(3, 0.5) == (3, 0.5, False, (), '', False)
    assert material_value(3, 0) == (3, 0, False, (), '', False)
    assert material_value(0, 5) == (0, 0, False, (), '', False)
    assert material_value(-2, None) == (-2, 0, False, (), '', False)

def test_progress_of_nothing_attempted():
    """ A progress where the student attempted none of the materials that weigh something, which
    have no grade, is unattempted (gray), not a failure, while a 0 of an attempt is a failure """
    weights = { 'sum': 3, 'echo': 0 }
    assert not some_attempted({}, weights) and not some_attempted({ 'echo': 100 }, weights)
    assert some_attempted({ 'sum': 0 }, weights)
    assert grade_level(0, attempted=False) == 'unattempted'
    assert grade_level(0) == 'failed'

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

@pytest.mark.parametrize('statuses, grade', [
    (('passed', 'wrong'), 100 / 3),
    (('wrong', 'passed'), 200 / 3),
])
def test_grade_weighs_the_points_of_passed_test_cases(teaching, backend, statuses, grade):
    """ The grade is the percentage of the points of the problem that its passed test cases
    earned: the first test case of sum has 1 point, and the second one 2 """
    backend.answer = lambda submission: { 'status': 'wrong', 'results': [
        { 'status': status } for status in statuses] }
    run(teaching)
    with app.app_context():
        assert db.session.scalar(db.select(Progress.grade)) == pytest.approx(grade)

def test_test_cases_of_users_do_not_count_in_the_grade(teaching, backend):
    """ The grade counts the test cases of the problem only """
    backend.answer = lambda submission: { 'results': [{ 'status': 'passed' },
        { 'status': 'passed' }, { 'status': 'wrong' }] }
    run(teaching, tests=[{ 'stdin': '1', 'stdout': '2' }])
    with app.app_context():
        assert db.session.scalar(db.select(Progress.grade)) == 100

def grade_of_run(client, **fields) -> float:
    """ Return the grade of the problem sum that a run with the given fields stored """
    assert run(client, **fields).status_code == 200
    with app.app_context():
        return db.session.scalar(db.select(Progress.grade))

def test_required_test_cases_of_users(teaching, backend, course_repo):
    """ A problem may require test cases of its students, whose points add to the ones of the
    problem: sum has 2 and 4 points, and requires 2 test cases of 2 points (its default), 10 in
    all. Each one that fails takes off the points of one, and the ones without expected output do
    not count. A run repeated after a change of them is graded again """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'min_solution_tests': 2,
        'tests': { 'default': { 'points': 2 }, '002': { 'hidden': True, 'points': 4 } } }) })
    page = teaching.get('/problem/CI0112/sum').text
    assert 'Write at least 2 test cases of yours' in page
    assert re.search(r'id="?total_points"?>10<', page)
    backend.answer = lambda submission: { 'results': [{ 'status': status }
        for status in ('passed', 'passed', 'passed', 'wrong', 'wrong')] }
    tests = [{ 'stdin': '7 8', 'stdout': '15\n' }, { 'stdin': '1 1', 'stdout': '3\n' },
        { 'stdin': 'only run' }]
    assert grade_of_run(teaching, tests=tests) == 80
    assert support.cells(teaching.get('/course/CI0112'), 'points') == ['', '10', '0', '1', '',
        '8/11']
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'min_solution_tests': 1,
        'tests': { 'default': { 'points': 2 }, '002': { 'hidden': True, 'points': 4 } } }) })
    age_runs()
    assert grade_of_run(teaching, tests=tests) == 75
    assert len(backend.submissions) == 2

def shown_grade(client, problem: str = 'sum') -> tuple | None:
    """ Return the grade next to the Run button of the page of the problem of the sample course
    as (text, whether it is hidden, its level), or None if the page has none """
    page = client.get(f'/problem/CI0112/{problem}').text
    match = re.search(r'<output ([^>]*id="?grade"?[^>]*)>(.*?)</output>', page)
    level = match and re.search(r'data-grade-level="?(\w+)', match[1])
    return match and (match[2], bool(re.search(r'\shidden\b', match[1])), level and level[1])

def test_grade_in_the_problem_page(teaching, backend, course_repo):
    """ The problem page shows the grade of the user next to the Run button, rounded half up as
    the course page shows it, after their first run, in the color of its level: sum has 5 and 3
    points, so a run that passes the first test case earns 62.5%, shown as 63%, borderline. Only
    the full grade is complete. Problems without points have no grade """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({
        'tests': { 'default': { 'points': 5 }, '002': { 'hidden': True, 'points': 3 } } }) })
    assert shown_grade(teaching) == ('0%', True, 'failed')
    backend.answer = lambda submission: { 'points': 5, 'results': [{ 'status': 'passed' },
        { 'status': 'wrong' }] }
    assert grade_of_run(teaching) == 62.5
    assert shown_grade(teaching) == ('63%', False, 'borderline')
    backend.answer = support.passed_result
    age_runs()
    assert grade_of_run(teaching, files={ 'solution.c': '// passes\n' }) == 100
    assert shown_grade(teaching) == ('100%', False, 'complete')
    assert shown_grade(teaching, 'echo') is None

def test_grades_are_kept_in_the_section_of_the_user(client, student, backend, course_repo):
    """ A run grades the problem in the section of the student, and the problem page, the course
    page, and the card of the course in the home page show only the grades of that section: their
    grades of another section of the course, or without enrollment, do not count (#95). Passing
    the first test case of sum earns 1 of its 3 points, 1 of the 4 points of the course, whose
    25% weighs 40% in the grade of the card """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    with app.app_context():
        db.session.add_all(Progress(user_id=student.id, course='CI0112', section_code=code,
            evaluation='sum', grade=100) for code in ('2025b00001', NO_SECTION_CODE))
        db.session.commit()
    client.login(student)
    assert shown_grade(client) == ('0%', True, 'failed')
    backend.answer = lambda submission: { 'status': 'wrong', 'results': [
        { 'status': 'passed' }, { 'status': 'wrong' }] }
    assert run(client).status_code == 200
    assert shown_grade(client) == ('33%', False, 'failed')
    with app.app_context():
        grades = dict(db.session.execute(db.select(Progress.section_code, Progress.grade)).all())
    assert grades == { '2025b00001': 100, NO_SECTION_CODE: 100, '2026b00001': pytest.approx(
        100 / 3) }
    assert re.search(r'id="?course_points"?[^>]*>1/4<', client.get('/course/CI0112').text)
    assert '>10%<' in support.course_lists(client.get('/'))['enrolled_courses']
