""" Saves: the Save button of the problem page commits the solution and the test cases of the user
to their student repo without running them (#223): no backend, run, nor grade; the answer tells
whether the save made a new version, the commit message has the action save, the log has the
save event without the code, and saves are checked as runs. Full repos and a low disk are in
test_repos.py, reviews in test_review.py, and the page in browser/test_problem_page.py. See
"Student repos" in design/readme.adoc """
import pytest

import conftest
import support
from test_problems import SOLUTION, run, runs
import backends
from courses.course_section import NO_SECTION_CODE
from db import db
from repos.student_repo import StudentRepo
from users import Progress

app = conftest.app

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in, who saves outside a section """
    assert course_repo
    client.login(professor)
    return client

def save(client, problem: str = 'sum', language: str = 'C', files: dict = None, **fields):
    """ Save the solution to the problem of the sample course without running it """
    return client.post_json(f'/problem/CI0112/{problem}', { 'action': 'save',
        'language': language, 'files': SOLUTION if files is None else files, **fields })

def last_commit_message(username: str, section_code: str = NO_SECTION_CODE) -> str:
    """ Return the message of the last commit of the branch of the problem sum of the sample course
    in the section of the given code in the student repo of the user """
    with app.app_context():
        return StudentRepo(username).git('log', '-1', '--format=%B',
            f'refs/heads/problems/CI0112/{section_code}/sum')

def test_save(teaching, backend, log_events):
    """ A save commits the solution and the test cases of the user to their student repo as a
    version, without running them: the backend gets nothing, and neither a run nor a grade is
    stored. The log keeps the commit, without the code """
    tests = [{ 'stdin': '7 8', 'stdout': '15\n' }]
    response = save(teaching, tests=tests)
    assert response.status_code == 200 and response.get_json() == { 'saved': True }
    assert not backend.submissions and not runs()
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(Progress)) == 0
    versions = teaching.get('/problem/CI0112/sum/versions?language=C').get_json()
    assert len(versions) == 1
    files = teaching.get(f'/problem/CI0112/sum/versions/{versions[0][0]}?language=C')
    assert files.get_json() == SOLUTION
    assert teaching.get('/problem/CI0112/sum/tests').get_json() == [{ 'args': '', 'stdin': '7 8',
        'stdout': '15\n', 'stderr': '' }]
    assert last_commit_message('prof') == 'CI0112/0000x00000/intro/sum: save\n\nFiles: solution.c'
    event = log_events('save')[0]
    assert (event['section_code'], event['material'], event['type']) == (NO_SECTION_CODE, 'sum',
        'problem')
    data = event['data']
    assert data['student_commit'] == versions[0][0] and data['new_version'] is True
    assert (data['language'], data['problem_folder']) == ('C', 'prof/courses/intro/sum')
    assert 'src' not in data and 'unsaved' not in data

def test_saves_without_changes(teaching, backend, log_events):
    """ Saving the last version again, or saving many times in a row, makes no version, and the
    answer says so. A run of the saved code is judged, without a new version either """
    assert save(teaching).get_json() == { 'saved': True }
    assert save(teaching).get_json() == { 'saved': False }
    assert log_events('save')[-1]['data']['new_version'] is False
    assert run(teaching).status_code == 200 and len(backend.submissions) == 1
    assert len(teaching.get('/problem/CI0112/sum/versions?language=C').get_json()) == 1
    assert save(teaching, files={ 'solution.c': 'int main() { return 1; }' }).get_json() == {
        'saved': True }
    assert len(teaching.get('/problem/CI0112/sum/versions?language=C').get_json()) == 2

def test_save_of_a_student(client, student, course_repo, monkeypatch, log_events):
    """ A student saves the solution in the branch of their section, also while the backends
    cannot be reached: saves never call them """
    assert course_repo
    support.enroll(app, student, support.add_section(app, year=2026, term='II', number=2))
    client.login(student)
    monkeypatch.setattr(backends.requests, 'post', None)
    monkeypatch.setattr(backends.requests, 'get', None)
    assert save(client).get_json() == { 'saved': True }
    assert len(client.get('/problem/CI0112/sum/versions?language=C').get_json()) == 1
    assert last_commit_message(student.username, '2026b00002').startswith(
        'CI0112/2026b00002/intro/sum: save')
    assert log_events('save')[0]['section_code'] == '2026b00002'

def test_visitors_cannot_save(client, backend, course_repo, data_folder):
    """ Only logged users save code, also when a robot posts the save """
    assert course_repo and backend
    assert save(client).status_code == 401
    assert not list((data_folder / 'user').glob('*/student_repo'))

@pytest.mark.parametrize('fields, error', [
    ({ 'language': 'Java' }, 'language not enabled'),
    ({ 'files': { 'solution.c': 'x' * (16 * 1024 + 1) } }, 'solution.c exceeds 16384 bytes'),
    ({ 'files': { f'f{n}.c': 'x' for n in range(33) } }, 'at most 32 files'),
])
def test_invalid_saves(teaching, backend, fields, error):
    """ Saves are checked as runs: the languages of the problem and the sizes of the solution and
    of the test cases of the user. Nothing is saved """
    response = save(teaching, **fields)
    assert response.status_code == 400 and error in response.get_json()['error']
    assert teaching.get('/problem/CI0112/sum/versions?language=C').get_json() == []
    assert not backend.submissions
