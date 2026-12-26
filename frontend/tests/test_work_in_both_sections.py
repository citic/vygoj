""" What a student who takes an indefinite section and the one of a term at once solves in the
section that they see also counts in the other one (#244), if both grade it the same and the
material is open there: the runs and saves of problems, the answers to the questions of pages, what
their pages tell about it, and the requests of the page of a section that the student left in
another tab. The sections that they take and see are in test_sections_at_once.py. See "Work in both
sections" in design/readme.adoc """
import datetime
import json
import re

import pytest
from sqlalchemy.exc import OperationalError

import conftest
import support
import vyg
from test_page_questions import (QUIZ, answer, commit_page, needs_asciidoctor, options,
    question_html)
from test_page_surveys import SURVEY
from test_problems import SOLUTION, age_runs, run
from test_saves import last_commit_message, save
from courses.course_section import CourseSection
from courses.section_deadline import SectionDeadline
from courses.student_deadline import StudentDeadline
from db import db
from pages import page_controller
from pages.answer import Answer
from problems.submission import shared_languages
from repos.git_repo import GitError
from repos.student_repo import StudentRepo
from users import Progress

app = conftest.app
OPEN_CODE, TERM_CODE = support.OPEN_CODE, support.TERM_CODE
PROBLEM_URL, QUIZ_URL = '/problem/CI0112/sum', '/page/CI0112/quiz'

@pytest.fixture(name='backend', autouse=True)
def fixture_backend(backend):
    """ The fake backend answers the runs of every test """
    return backend

def moment(minutes: int) -> datetime.datetime:
    """ Return the moment some minutes from now """
    return (vyg.TsvLog.now() + datetime.timedelta(minutes=minutes)).replace(second=0,
        microsecond=0)

def set_dates(section_id: int, start: int = None, finish: int = None, material: str = 'intro'):
    """ Set when the material opens and closes in the section, in minutes from now, or always open
    without them """
    dates = { field: None if minutes is None else moment(minutes)
        for field, minutes in (('start', start), ('deadline', finish)) }
    with app.app_context():
        SectionDeadline.store(section_id, { material: dates })

def take_both(client, student, course_repo, files: dict, removed: tuple = ()) -> tuple:
    """ Enroll the student in the open section, which shows the last commit of the repo, and in the
    one of the term, which shows a new one with the files, and log them in. Return their ids """
    opened = support.add_section(app, **support.OPEN_SECTION)
    course_repo.commit(files, removed)
    current = support.add_section(app, **support.TERM_SECTION)
    for section_id in (opened, current):
        support.enroll(app, student, section_id)
    client.login(student)
    return opened, current

def grades(student, name: str = 'sum') -> dict:
    """ Return the grades of the student in the problem or page, by the code of their section """
    with app.app_context():
        return { code: round(grade, 2) for code, grade in db.session.execute(
            db.select(Progress.section_code, Progress.grade).filter_by(user_id=student.id,
                evaluation=name)) }

def answers(question: str = None) -> list:
    """ Return the answers stored, as (section code, question, attempt, value, score), only the
    ones of the question if given """
    with app.app_context():
        rows = db.session.execute(db.select(Answer.section_code, Answer.question, Answer.attempt,
            Answer.value, Answer.score).order_by(Answer.id))
        return [tuple(row) for row in rows if question in (None, row.question)]

def notice(client, url: str = PROBLEM_URL) -> str:
    """ Return the text of the page of the URL about the other section, or an empty text """
    page = client.get(url)
    assert page.status_code == 200
    # The minified pages omit the end tags of the paragraph and of the item
    match = re.search(r'<ul class="message_log other_section">.*?<p>(.*?)</ul>', page.text,
        re.DOTALL)
    return re.sub(r'<[^>]*>', '', match[1]).strip() if match else ''

def versions(client) -> int:
    """ Return the number of versions of the solution in C of the student in the section that they
    see """
    return len(client.get(f'{PROBLEM_URL}/versions?language=C').get_json())

def fail(submission: dict) -> dict:
    """ Answer a run that failed every test case """
    result = support.passed_result(submission)
    for test in result['results']:
        test['status'] = vyg.Status.WRONG.value
    return result

# Problems -----------------------------------------------------------------------------------------

def test_run_in_both_sections(client, student, both_sections, backend, log_events):
    """ A run is judged once, and its solution and grade go to both sections. The log keeps one
    event, with the code of the other section """
    client.login(student)
    assert notice(client) == 'What you solve here also counts in section 900.'
    assert run(client).status_code == 200
    assert len(backend.submissions) == 1
    assert grades(student) == { OPEN_CODE: 100, TERM_CODE: 100 }
    event, = log_events('run_new')
    assert event['section_code'] == TERM_CODE
    assert event['data']['shared_section_code'] == OPEN_CODE
    assert versions(client) == 1
    client.post(f'/section/{both_sections[0]}/enter')
    assert notice(client) == 'What you solve here also counts in section 001.'
    versions_there = client.get(f'{PROBLEM_URL}/versions?language=C').get_json()
    files = client.get(f'{PROBLEM_URL}/versions/{versions_there[0][0]}?language=C')
    assert files.get_json() == SOLUTION
    # The last run counts in both, also from the other section, and also if it fails
    backend.answer = fail
    age_runs()
    assert run(client).status_code == 200
    assert grades(student) == { OPEN_CODE: 0, TERM_CODE: 0 }

def test_save_in_both_sections(client, student, both_sections, backend, log_events):
    """ A save commits the solution and the test cases to the branches of both sections """
    assert both_sections
    client.login(student)
    tests = [{ 'stdin': '7 8', 'stdout': '15\n' }]
    assert save(client, tests=tests).get_json() == { 'saved': True }
    assert not backend.submissions and not grades(student)
    for code in (OPEN_CODE, TERM_CODE):
        assert last_commit_message(student.username, code).startswith(f'CI0112/{code}/intro/sum')
        with app.app_context():
            assert StudentRepo(student.username).read_tests('CI0112', code, 'sum')
    data = log_events('save')[0]['data']
    assert data['shared_section_code'] == OPEN_CODE and data['new_version'] is True
    assert save(client, tests=tests).get_json() == { 'saved': False }

def test_failed_copy_of_a_solution(client, student, both_sections, monkeypatch):
    """ A run goes on when git cannot save its solution in the other section """
    assert both_sections
    save_run = StudentRepo.save_run
    def save_only_here(repo, problem, section_code, *args):
        if section_code == OPEN_CODE:
            raise GitError('no space')
        return save_run(repo, problem, section_code, *args)
    monkeypatch.setattr(StudentRepo, 'save_run', save_only_here)
    client.login(student)
    assert run(client).status_code == 200
    assert versions(client) == 1
    assert grades(student) == { OPEN_CODE: 100, TERM_CODE: 100 }

@pytest.mark.parametrize('files, shared', [
    # A new statement or initial code does not change what the judge gets
    ({ 'intro/sum/problem.md': '# Sum\n\nAdd two numbers.\n',
        'intro/sum/initial/solution.c': '// Add\n' }, True),
    # A test case, its points, and a limit do
    ({ 'intro/sum/tests/output001.txt': '4\n' }, False),
    ({ 'intro/sum/vygoj.json': '{"tests": {"002": {"hidden": true, "points": 5}}}' }, False),
    ({ 'intro/sum/vygoj.json': json.dumps({ 'max_duration': 1.5,
        'tests': { '002': { 'hidden': True, 'points': 2 } } }) }, False),
    ({ 'intro/sum/vygoj.json': json.dumps({ 'max_solution_tests': 3,
        'tests': { '002': { 'hidden': True, 'points': 2 } } }) }, False)],
    ids=['statement', 'output', 'points', 'limit', 'solution_tests'])
def test_versions_of_a_problem(client, student, course_repo, files, shared):
    """ A run counts in the other section, though it shows another commit, only while the judge
    gets the same problem from both """
    take_both(client, student, course_repo, files)
    assert notice(client) == ('What you solve here also counts in section 900.' if shared
        else 'What you solve here does not count in section 900, where this problem is judged in '
            'another way.')
    assert run(client).status_code == 200
    assert set(grades(student)) == ({ OPEN_CODE, TERM_CODE } if shared else { TERM_CODE })

def test_languages_of_both_sections(client, student, course_repo):
    """ The solutions count in the other section only in the languages that it enables """
    def config(*languages) -> dict:
        return { 'intro/sum/vygoj.json': json.dumps({ 'languages': languages }) }
    course_repo.commit(config('c', 'py'))
    opened, _ = take_both(client, student, course_repo, config('c'))
    assert notice(client) == 'What you solve here also counts in section 900.'
    client.post(f'/section/{opened}/enter')
    assert notice(client) == ('What you solve here also counts in section 001, but only in these '
        'languages: C.')
    python = { 'language': 'Python', 'files': { 'solution.py': 'print(3)\n' } }
    assert run(client, **python).status_code == 200
    assert grades(student) == { OPEN_CODE: 100 }
    age_runs()
    assert run(client).status_code == 200
    assert grades(student) == { OPEN_CODE: 100, TERM_CODE: 100 }

def without_sum(status: str = None) -> dict:
    """ Return the files of the sample course without the problem sum, or with the given status """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    contents = catalog['progra1']['contents'][0]['contents']
    if status:
        contents[0]['status'] = status
    else:
        del contents[0]
    return { 'vygoj.json': json.dumps(catalog) }

@pytest.mark.parametrize('files', [without_sum(), without_sum('draft')], ids=['missing', 'draft'])
def test_problems_of_one_section(client, student, course_repo, files):
    """ A run counts only in its section if the other one does not have the problem. A draft reads
    the same as a missing one, so students do not find it out """
    opened, _ = take_both(client, student, course_repo, files)
    client.post(f'/section/{opened}/enter')
    assert notice(client) == ('What you solve here does not count in section 001, whose contents '
        'do not include it.')
    assert run(client).status_code == 200
    assert grades(student) == { OPEN_CODE: 100 }

def test_archived_section_takes_no_work(client, student, both_sections, backend):
    """ An archived section takes nothing of what the student solves in the other one, and nothing
    is solved in it, though the other one is open (#96) """
    opened, current = both_sections
    client.login(student)
    with app.app_context():
        db.session.get(CourseSection, opened).archive_date = datetime.date.today()
        db.session.commit()
    assert notice(client) == ('What you solve here does not count in section 900, which is '
        'archived.')
    assert run(client).status_code == save(client).status_code == 200
    assert grades(student) == { TERM_CODE: 100 }
    client.post(f'/section/{opened}/enter')
    assert not notice(client)
    assert run(client).get_json() == { 'error': 'The section is archived.' }
    assert len(backend.submissions) == 1 and grades(student) == { TERM_CODE: 100 }
    client.post(f'/section/{current}/enter')
    assert notice(client)

@pytest.mark.parametrize('dates, text', [
    ((30, None), 'What you solve here does not count in section 900 yet. It opens there:'),
    ((None, -30), 'What you solve here does not count in section 900. Its deadline there was:')])
def test_dates_of_the_other_section(client, student, both_sections, dates, text):
    """ Each section applies its own dates: a run counts in the other one only while the problem is
    open there, also for the students with an extension there """
    opened, _ = both_sections
    set_dates(opened, *dates)
    client.login(student)
    assert notice(client).startswith(text)
    assert run(client).status_code == 200
    assert save(client).status_code == 200
    assert grades(student) == { TERM_CODE: 100 }
    if dates[1]:
        with app.app_context():
            StudentDeadline.store(opened, student.id, {
                'intro': { 'start': None, 'deadline': moment(60) } })
        assert notice(client) == 'What you solve here also counts in section 900.'
        age_runs()
        assert run(client, files={ 'solution.c': 'int main() {}' }).status_code == 200
        assert grades(student) == { OPEN_CODE: 100, TERM_CODE: 100 }

def test_other_section_ended(client, student, both_sections):
    """ Nothing counts in the section of a term after its lessons, but its student goes on in the
    open one """
    opened, current = both_sections
    with app.app_context():
        db.session.get(CourseSection, current).end_date = (datetime.date.today()
            - datetime.timedelta(days=2))
        db.session.commit()
    client.login(student)
    client.post(f'/section/{opened}/enter')
    assert notice(client) == ('What you solve here does not count in section 001, whose lessons '
        'ended.')
    assert run(client).status_code == 200
    assert grades(student) == { OPEN_CODE: 100 }

def test_repeated_run_after_it_opens(client, student, both_sections, backend, log_events):
    """ The same code run again once the problem opens in the other section is not judged again,
    but its solution and grade go there, once """
    opened, _ = both_sections
    set_dates(opened, start=30)
    client.login(student)
    assert run(client).status_code == 200
    assert 'shared_section_code' not in log_events('run_new')[0]['data']
    set_dates(opened)
    for _ in range(2):
        assert run(client).status_code == 200
    assert len(backend.submissions) == 1
    assert grades(student) == { OPEN_CODE: 100, TERM_CODE: 100 }
    assert [event['data']['shared_section_code'] for event in log_events('run_repeated')] == [
        OPEN_CODE] * 2
    client.post(f'/section/{opened}/enter')
    assert versions(client) == 1

def test_one_section_shares_nothing(client, student, professor, course_repo, log_events):
    """ The student of a section, and the professor of the course, get no notice, and their runs
    count once """
    assert course_repo
    support.enroll(app, student, support.add_section(app, **support.TERM_SECTION))
    for user in (student, professor):
        client.login(user)
        assert not notice(client)
        assert run(client).status_code == 200
        assert len(grades(user)) == 1
        assert 'shared_section_code' not in log_events('run_new')[-1]['data']

def test_page_of_a_section_left_in_another_tab(client, student, both_sections, backend):
    """ The runs and saves of the page of a section that the student left in another tab are
    rejected, instead of going to the section that they see now """
    client.login(student)
    page = client.get(PROBLEM_URL).text
    assert re.search(rf'data-section-code="?{TERM_CODE}"?', page)
    header = { 'X-Section-Code': TERM_CODE }
    message = { 'language': 'C', 'files': SOLUTION }
    client.post(f'/section/{both_sections[0]}/enter')
    for action in ('run', 'save'):
        response = client.post_json(PROBLEM_URL, { 'action': action, **message }, headers=header)
        assert response.status_code == 409
        assert 'You entered another section' in response.get_json()['error']
    assert not backend.submissions and not grades(student) and versions(client) == 0
    client.post(f'/section/{both_sections[1]}/enter')
    response = client.post_json(PROBLEM_URL, { 'action': 'run', **message }, headers=header)
    assert response.status_code == 200

def test_shared_languages():
    """ Two versions of a problem share the languages enabled in both, if they are judged the
    same """
    def problem(**fields) -> vyg.Problem:
        return vyg.Problem({ 'name': 'sum', 'languages': ['C', 'Python'],
            'tests': [{ 'stdin': '1 2', 'stdout': '3' }], **fields }, None)
    with app.app_context():
        assert shared_languages(problem(), problem()) == ['C', 'Python']
        assert shared_languages(problem(), problem(statement='Other')) == ['C', 'Python']
        assert shared_languages(problem(languages=['C++', 'C']), problem()) == ['C']
        assert not shared_languages(problem(languages=['Java']), problem())
        assert not shared_languages(problem(), problem(tests=[]))
        assert not shared_languages(problem(), problem(min_solution_tests=1))

# Pages --------------------------------------------------------------------------------------------

# The quiz with another right answer in the question rewind, and the question second renamed
OTHER_QUIZ = QUIZ.replace('- (x) rewind\n- ( ) ftell', '- ( ) rewind\n- (x) ftell')

def take_quizzes(client, student, course_repo, text: str = QUIZ) -> tuple:
    """ Enroll the student in the open section, which has the quiz, and in the one of the term,
    which has it with the given text, and log them in. Return their ids """
    commit_page(course_repo, 'quiz', QUIZ)
    return take_both(client, student, course_repo, { 'intro/_lessons/quiz.adoc': text })

@needs_asciidoctor
def test_answer_in_both_sections(client, student, course_repo, log_events):
    """ An answer is stored and graded in both sections, and the log keeps one event with the code
    of the other section """
    opened, _ = take_quizzes(client, student, course_repo)
    assert notice(client, QUIZ_URL) == 'What you solve here also counts in section 900.'
    response = answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    assert response.status_code == 200
    assert answers() == [(TERM_CODE, 'cursor_count', 1, '2', 1.0),
        (OPEN_CODE, 'cursor_count', 1, '2', 1.0)]
    assert grades(student, 'quiz') == { OPEN_CODE: 40, TERM_CODE: 40 }
    event, = log_events('answer')
    assert event['section_code'] == TERM_CODE
    assert event['data']['shared_section_code'] == OPEN_CODE
    client.post(f'/section/{opened}/enter')
    html = question_html(client.get(QUIZ_URL).text, 'cursor_count')
    assert re.search('data-status="?solved', html)

@needs_asciidoctor
def test_questions_that_differ(client, student, course_repo, log_events):
    """ The questions are compared one by one: only the ones graded the same count in both """
    take_quizzes(client, student, course_repo, OTHER_QUIZ)
    assert notice(client, QUIZ_URL) == ('What you answer here also counts in section 900, except '
        'the questions that are different there or that you already finished there.')
    answer(client, 'rewind', { 'function': 'ftell', 'header': 'stdio.h' })
    assert { code for code, *_ in answers('rewind') } == { TERM_CODE }
    assert 'shared_section_code' not in log_events('answer')[0]['data']
    answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    assert [code for code, *_ in answers('cursor_count')] == [TERM_CODE, OPEN_CODE]

@needs_asciidoctor
def test_attempts_of_each_section(client, student, course_repo):
    """ Each section grades an answer with its own attempts: the second one of the open section is
    the first one of the term. An option that already failed there takes no attempt of it """
    opened, current = take_quizzes(client, student, course_repo)
    set_dates(current, start=30)
    client.post(f'/section/{opened}/enter')
    assert 'does not count in section 001 yet' in notice(client, QUIZ_URL)
    answer(client, 'cursor_count', { 'cursor_count': 'One' })
    set_dates(current)
    client.post(f'/section/{current}/enter')
    answer(client, 'cursor_count', { 'cursor_count': 'One' })
    assert [(code, attempt) for code, _, attempt, *_ in answers()] == [(OPEN_CODE, 1),
        (TERM_CODE, 1)]
    answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    assert [(code, attempt, score) for code, _, attempt, _, score in answers()[2:]] == [
        (TERM_CODE, 2, 1.0), (OPEN_CODE, 2, 1.0)]

@needs_asciidoctor
def test_questions_finished_in_the_other_section(client, student, course_repo):
    """ A question that the student finished in the open section before the page opened in the one
    of the term is answered again in the latter, and changes nothing in the former """
    opened, current = take_quizzes(client, student, course_repo)
    set_dates(current, start=30)
    client.post(f'/section/{opened}/enter')
    answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    set_dates(current)
    client.post(f'/section/{current}/enter')
    assert 'already finished there' in notice(client, QUIZ_URL)
    answer(client, 'cursor_count', { 'cursor_count': 'One' })
    assert answers() == [(OPEN_CODE, 'cursor_count', 1, '2', 1.0),
        (TERM_CODE, 'cursor_count', 1, '1', 0.0)]
    assert grades(student, 'quiz') == { OPEN_CODE: 40, TERM_CODE: 0 }

@needs_asciidoctor
def test_failed_copy_of_an_answer(client, student, course_repo, monkeypatch, log_events):
    """ An error of the database in the other section does not lose the answer of the student """
    take_quizzes(client, student, course_repo)
    store_attempt = page_controller.store_attempt
    def store_only_here(questions, section_code, *args):
        if section_code == OPEN_CODE:
            raise OperationalError('insert', {}, Exception('the database is down'))
        return store_attempt(questions, section_code, *args)
    monkeypatch.setattr(page_controller, 'store_attempt', store_only_here)
    assert answer(client, 'cursor_count', { 'cursor_count': 'Two' }).status_code == 200
    assert [code for code, *_ in answers()] == [TERM_CODE]
    assert 'shared_section_code' not in log_events('answer')[0]['data']

@needs_asciidoctor
@pytest.mark.parametrize('anonymous_first', [True, False])
def test_anonymous_surveys_stay_anonymous(client, student, course_repo, anonymous_first,
        log_events):
    """ The answer to an anonymous survey never goes to a section where it is not anonymous, nor
    the other way around, but one that is anonymous in both counts in both """
    named = SURVEY.replace('%survey%anonymous', '%survey')
    commit_page(course_repo, 'survey', SURVEY if anonymous_first else named)
    take_both(client, student, course_repo, {
        'intro/_lessons/survey.adoc': named if anonymous_first else SURVEY })
    url = '/page/CI0112/survey'
    def answer_question(name: str, text: str):
        shown = options(question_html(client.get(url).text, name), name)
        response = client.post(f'{url}/answer', data={ 'question': name,
            f'answer:{name}': shown[text] }, headers={ 'Accept': 'application/json' })
        assert response.status_code == 200
    answer_question('stress', 'Much')
    assert [code for code, *_ in answers()] == [TERM_CODE]
    answer_question('pace', 'Right')
    assert [code for code, *_ in answers('pace')] == [TERM_CODE, OPEN_CODE]
    assert ['shared_section_code' in event['data'] for event in log_events('answer')] == [False,
        True]

@needs_asciidoctor
@pytest.mark.parametrize('script', [True, False])
def test_answer_of_a_section_left_in_another_tab(client, student, course_repo, script):
    """ The answers of the page of a section that the student left in another tab are rejected: the
    script gets an error, and a form without scripts goes to the page of the course """
    opened, _ = take_quizzes(client, student, course_repo)
    html = question_html(client.get(QUIZ_URL).text, 'cursor_count')
    assert re.search(rf'name="?section_code"? value="?{TERM_CODE}"?', html)
    client.post(f'/section/{opened}/enter')
    response = client.post(f'{QUIZ_URL}/answer', data={ 'question': 'cursor_count',
        'section_code': TERM_CODE, 'answer:cursor_count': '1' },
        headers={ 'Accept': 'application/json' } if script else {})
    if script:
        assert response.status_code == 409
        assert 'You entered another section' in response.get_json()['error']
    else:
        assert response.status_code == 303 and response.location.endswith('/course/CI0112')
        assert any('You entered another section' in text for _, text in client.flashes())
    assert not answers()

@needs_asciidoctor
def test_page_without_open_questions(client, student, course_repo):
    """ A page whose questions take no more answers, and a page without questions, say nothing about
    the other section """
    take_quizzes(client, student, course_repo)
    assert not notice(client, '/page/CI0112/cursors')
    for name, values in (('cursor_count', { 'cursor_count': 'Two' }),
            ('rewind', { 'function': 'rewind', 'header': 'stdio.h' })):
        answer(client, name, values)
    last = 'first' if question_html(client.get(QUIZ_URL).text, 'first') else 'second'
    answer(client, last, { last: 'Yes' })
    assert not notice(client, QUIZ_URL)
