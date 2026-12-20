""" Review of a student of a section by its professor (src/courses/student_review.py): who may
review whom, the problem page with the solution of the student, its versions and test cases, the
runs of the professor, which save nothing, and the page of a course with the answers of the
student, read only, with the answer keys. The table of the progress of a section and the pages in a
browser are in browser/test_review.py """
import re
import shutil

import pytest

import conftest
import support
from test_page_questions import QUIZ, answer, commit_page, question_html
from test_problems import SOLUTION, age_runs, run, runs
from db import db
from pages.answer import Answer
from pages.fields import NumberField, TextField
from users import Progress

app = conftest.app
needs_asciidoctor = pytest.mark.skipif(not shutil.which('asciidoctor'),
    reason='asciidoctor is not installed')

# A solution that the professor writes in the review, which differs from the one of the student
EXPERIMENT = { 'solution.c': 'int main() { return 1; }\n' }

def review_url(section_id: int, user_id: int, material: str = 'sum', kind: str = 'problem') -> str:
    """ Return the URL of the review of the material of the sample course for the user """
    return f'/section/{section_id}/student/{user_id}/{kind}/{material}'

def section_with_run(client, student) -> int:
    """ Enroll the student in a new section of the sample course, where they run a solution of
    sum, logged in, and return the id of the section. The next run need not wait """
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    assert run(client).status_code == 200
    age_runs()
    return section_id

def section_with_answer(client, course_repo, student) -> int:
    """ Add the quiz page to the sample course, and enroll the student in a new section, where
    they answer its question of the cursors wrong, logged in. Return the id of the section """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    assert answer(client, 'cursor_count', { 'cursor_count': 'One' }).status_code == 200
    return section_id

@pytest.fixture(name='reviewed')
def fixture_reviewed(client, professor, student, course_repo, backend) -> str:
    """ The student enrolled in a section of the sample course, who ran a solution of sum, and
    its professor logged in. Return the URL of the review of sum for the student """
    assert course_repo and backend
    section_id = section_with_run(client, student)
    client.login(professor)
    return review_url(section_id, student.id)

def grades() -> list:
    """ Return the grades of the database, as (user id, evaluation, grade) """
    with app.app_context():
        return sorted(tuple(row) for row in db.session.execute(db.select(Progress.user_id,
            Progress.evaluation, Progress.grade)))

def test_review_of_a_problem(client, reviewed, student, log_events):
    """ The professor sees the problem page with the solution of the student: its language, its
    grade, its versions and their files, and its test cases, from the repo of the student. The
    visit is logged with the id of the student """
    response = client.get(reviewed)
    assert response.status_code == 200
    text = response.text
    assert re.search(r'data-review(=""|\s|>)', text) and re.search(r'data-language="?C"?', text)
    assert 'Solution of Ann in Section 001' in text
    assert re.search(r'<output id="?grade"?[^>]*>100%</output>', text)
    versions = client.get(f'{reviewed}/versions?language=C').get_json()
    assert len(versions) == 1
    assert client.get(f'{reviewed}/versions/{versions[0][0]}?language=C').get_json() == SOLUTION
    assert client.get(f'{reviewed}/tests').get_json() == []
    # The professor has no solutions of their own
    assert client.get('/problem/CI0112/sum/versions?language=C').get_json() == []
    visit = log_events('visit')[-1]
    assert (visit['section_code'], visit['material'], visit['data']) == ('2026b00001', 'sum',
        { 'review_user_id': student.id })

def run_experiment(client, url: str):
    """ Run the experiment of the professor in the review of the given URL """
    response = client.post_json(url, { 'action': 'run', 'language': 'C', 'files': EXPERIMENT })
    assert response.status_code == 200, response.text

def test_runs_of_a_review_save_nothing(client, reviewed, student, backend):
    """ The professor runs a changed solution of the student: the backend judges it, but neither
    the repo of the student nor the one of the professor get a version, and no grade changes """
    before = grades()
    run_experiment(client, reviewed)
    assert backend.submissions[-1]['solution']['files'] == EXPERIMENT
    assert grades() == before == [(student.id, 'sum', 100)]
    assert len(client.get(f'{reviewed}/versions?language=C').get_json()) == 1
    assert client.get('/problem/CI0112/sum/versions?language=C').get_json() == []

def test_reviews_do_not_save(client, reviewed, log_events):
    """ The review has no Save button, and its saves are rejected: neither the repo of the student
    nor the one of the professor get a version """
    assert 'save_button' not in client.get(reviewed).text
    response = client.post_json(reviewed, { 'action': 'save', 'language': 'C',
        'files': EXPERIMENT })
    assert response.status_code == 403
    assert len(client.get(f'{reviewed}/versions?language=C').get_json()) == 1
    assert client.get('/problem/CI0112/sum/versions?language=C').get_json() == []
    assert not log_events('save')

def test_runs_of_a_review_are_logged(client, reviewed, professor, student, log_events):
    """ The run of the professor in a review counts in their limits, and the log keeps it as
    theirs, in the section of the student, with the id of the student and its code """
    run_experiment(client, reviewed)
    event = log_events('run_new')[-1]
    assert (event['user'], event['section_code']) == ('prof', '2026b00001')
    data = event['data']
    assert data['review_user_id'] == student.id and 'student_commit' not in data
    assert data['src'][0]['name'] == 'solution.c' and 'unsaved' not in data
    assert runs()[-1].user_id == professor.id

def test_who_may_review(client, reviewed, make_user, student, admin):
    """ Only the professor of the course reviews the students of its sections: other professors,
    administrators, and the student get 403, anonymous visitors log in first, and a student who is
    not enrolled in the section, an unknown section, or a material that the course does not have
    of that kind get 404 """
    section_id, user_id = re.findall(r'\d+', reviewed)[:2]
    assert client.get(reviewed).status_code == 200
    assert client.get(review_url(section_id, user_id, 'cursors', 'page')).status_code == 200
    for url in (review_url(section_id, user_id, 'nothing'),
            review_url(section_id, user_id, 'cursors'),
            review_url(section_id, user_id, 'sum', 'page'),
            review_url(int(section_id) + 1, user_id)):
        assert client.get(url).status_code == 404, url
    outsider = make_user('bob')
    other_section = support.add_section(app, number=2)
    moved = make_user('carl')
    support.enroll(app, moved, other_section)
    for user in (outsider, moved):
        assert client.get(review_url(section_id, user.id)).status_code == 404
    for user in (make_user('pat', roles=('professor',)), admin, student):
        client.login(user)
        assert client.get(reviewed).status_code == 403
        assert client.get(f'{reviewed}/versions?language=C').status_code == 403
        assert client.post_json(reviewed, { 'action': 'run', 'language': 'C',
            'files': EXPERIMENT }).status_code == 403
    client.logout()
    assert client.get(reviewed).status_code == 302
    assert client.get(f'{reviewed}/tests').status_code == 404

def test_links_of_a_review(client, reviewed):
    """ The links at the end of the problem go to the reviews of the materials before and after it
    for the same student, and back to the progress of the section """
    section_id, user_id = re.findall(r'\d+', reviewed)[:2]
    text = client.get(reviewed).text
    assert re.search(rf'href="?{review_url(section_id, user_id, "echo")}"? rel="?next', text)
    assert re.search(rf'href="?/section/{section_id}#activities"?', text)
    assert 'Return to the progress of the section' in text

@needs_asciidoctor
def test_review_of_a_page(client, professor, student, course_repo):
    """ The professor sees the answers of the student in a page, read only, without the button
    that answers, and with the answer keys of every question, which the page shows with a button.
    The review takes no answers """
    section_id = section_with_answer(client, course_repo, student)
    client.login(professor)
    url = review_url(section_id, student.id, 'quiz', 'page')
    response = client.get(url)
    assert response.status_code == 200
    text = response.text
    assert 'Answers of Ann in Section 001, read only.' in text
    assert re.search(r'id="?answer_keys', text)
    html = question_html(text, 'cursor_count')
    assert html and 'Answer</button>' not in html and 'attempt left' in html
    assert re.search(r'data-status="?wrong"?', html)
    assert all(' disabled' in tag for tag in re.findall(r'<input type="?radio"?[^>]*>', html))
    # The key marks the right option, also in the bank that hides its answers
    assert len(re.findall(r'class="?key ', text)) == 4
    # Neither its URL nor one below it takes answers
    for target in (url, f'{url}/answer'):
        assert client.post(target, data={ 'question': 'cursor_count' }).status_code == 405
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(Answer)) == 1

def test_keys_of_fields():
    """ The answer key of a field tells every right value to the professor: the ranges of a
    number, and the texts of a text, with their similarity if it is less than 100%, and whether
    uppercase and lowercase differ """
    assert NumberField(['4:5', '8']).key() == '[4, 5] ∪ {8}'
    assert TextField(['rewind', 'fseek'], 0.8).key() == 'rewind | fseek (80%)'
    assert TextField(['Rewind'], case_sensitive=True).key() == 'Rewind (Aa)'
    assert TextField(['rewind']).key() == 'rewind'
