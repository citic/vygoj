""" Questions of the pages of courses (src/pages/): the banks of questions read from AsciiDoc
(questions_block.rb and question_reader.py), the questions drawn for each student and the order of
their options, the grading of their answers and the grade of the page, and the warnings of the
mistakes of the professor """
import json
import re
import shutil

import pytest

import conftest
import support
import vyg
from test_pages import check_page
from courses.course_section import NO_SECTION_CODE
from db import db
from pages.answer import Answer
from pages.question_reader import place_banks, split_output
from pages.questions import PageQuestions
from users import Progress

app = conftest.app
needs_asciidoctor = pytest.mark.skipif(not shutil.which('asciidoctor'),
    reason='asciidoctor is not installed')

# A lesson with two banks of questions: the first one with 2 questions of 2 points, 2 attempts
# each, and its options shuffled; the second one with 2 questions of 1 point, 1 attempt each, of
# which each student gets one, without revealing its answer. The page weighs 5 points
QUIZ = '''= Quiz

Before the questions.

[questions%shuffle,points=2,attempts=2]
.About cursors
****
Answer these questions.

[[cursor_count]]
How many cursors may a file have at most?

- ( ) One
+
[feedback]
A file may be opened to read and write at once.
- (x) Two
- ( ) Any number

[feedback]
A file has a cursor for reading and another for writing.

[[rewind]]
Which function moves the cursor to the start, and where is it declared?

[name=function]
- (x) rewind
- ( ) ftell

[name=header]
- ( ) math.h
- (x) stdio.h
****

Between the banks.

[questions%hide_answers,choose=1]
****
[[first]]
Is this the first question?

- (x) Yes
- ( ) No

[[second]]
Is this the second question?

- (x) Yes
- ( ) No
****

After the banks.
'''
QUIZ_URL = '/page/CI0112/quiz'
ANSWER_URL = f'{QUIZ_URL}/answer'

def commit_page(course_repo, name: str, text: str):
    """ Commit the sample course with a page of the given name and AsciiDoc text after its
    materials """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'].append({ 'type': 'page',
        'file': f'_lessons/{name}.adoc' })
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), f'intro/_lessons/{name}.adoc': text })

@pytest.fixture(name='quiz')
def fixture_quiz(client, student, course_repo) -> int:
    """ The sample course with the page quiz, and the student enrolled in a section that shows
    it, logged in. Return the id of the section """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    return section_id

def question_html(text: str, name: str) -> str:
    """ Return the HTML of the question of the given name in the page or fragment, which may be
    minified, or an empty text if it has none """
    match = re.search(rf'<question-form id="?question_{name}"?.*?</question-form>', text,
        re.DOTALL)
    return match[0] if match else ''

def options(html: str, variable: str) -> dict:
    """ Return the options of the single choice of the given variable in the HTML of a question,
    as {text: value}, the value of the position where the page shows each one """
    return { text: value for value, text in re.findall(rf'name="?answer:{variable}"? '
        rf'value="?(\d+)"?[^>]*>\s*([^<]*?)\s*</label>', html) }

def answer(client, question: str, values: dict, script: bool = True):
    """ Send the answer of the user to the question of the quiz, with the values of its variables
    by the text of their options (or the given values), as the script of the page sends it, or
    as its form without script """
    page = client.get(QUIZ_URL).text
    shown = { name: options(question_html(page, question), name).get(text, text)
        for name, text in values.items() }
    return client.post(ANSWER_URL, data={ 'question': question,
        **{ f'answer:{name}': value for name, value in shown.items() } },
        headers={ 'Accept': 'application/json' } if script else {})

def stored_answers() -> list:
    """ Return the answers stored, as (question, variable, attempt, value, score), in order """
    with app.app_context():
        return [tuple(row) for row in db.session.execute(db.select(Answer.question,
            Answer.variable, Answer.attempt, Answer.value, Answer.score)
            .order_by(Answer.id))]

def quiz_grade(student) -> float | None:
    """ Return the grade of the student in the quiz """
    with app.app_context():
        return db.session.scalar(db.select(Progress.grade).filter_by(user_id=student.id,
            evaluation='quiz'))

# Page with questions ------------------------------------------------------------------------------

@needs_asciidoctor
def test_questions_of_a_page(client, quiz):
    """ A page shows its banks of questions where its file has them, with their titles and
    introductions, and the questions drawn for the student: all the ones of the first bank,
    numbered, and one of the second one, without number. Its options have no answer keys nor
    explanations, and the HTML follows the rules of the templates in every language """
    assert quiz
    page = client.get(QUIZ_URL).text
    texts = ['Before the questions.', 'About cursors', 'Answer these questions.',
        'How many cursors', 'Which function', 'Between the banks.', 'After the banks.']
    positions = [page.find(text) for text in texts]
    assert -1 not in positions and positions == sorted(positions)
    assert sorted(options(question_html(page, 'cursor_count'), 'cursor_count')) == [
        'Any number', 'One', 'Two']
    assert sorted(options(question_html(page, 'rewind'), 'header')) == ['math.h', 'stdio.h']
    assert bool(question_html(page, 'first')) != bool(question_html(page, 'second'))
    assert len(re.findall(r'<ol class="?questions"?>', page)) == 1
    for text in ('A file may be opened', 'A file has a cursor', '(x)', '( )', 'data-status=right',
            'data-status="right"', 'data-status=answer', 'data-status="answer"'):
        assert text not in page, text
    assert re.search(r'id="?page_points"?[^>]*>0/5 points<', page)
    for language in ('en', 'es'):
        check_page(client, QUIZ_URL, headers={ 'Accept-Language': language })

@needs_asciidoctor
def test_points_of_pages_in_the_course(client, student, quiz):
    """ The course page shows the points of a page with questions and the progress of the
    student, and a page without questions has no points """
    assert quiz
    course = client.get('/course/CI0112')
    assert support.cells(course, 'points') == ['', '3', '0', '1', '', '5']
    assert re.search(r'id="?course_points"?>0/9 points<', course.text)
    answer(client, 'first', { 'first': 'Yes' })
    answer(client, 'second', { 'second': 'Yes' })
    assert quiz_grade(student) == 20
    course = client.get('/course/CI0112').text
    assert re.search(r'data-material="?quiz"? data-points="?5"? data-grade="?20.0"?', course)

def test_answer_keys_are_never_serialized():
    """ The answer keys and explanations of a question are private: to_json() leaves them out """
    question = vyg.Question({ 'type': 'question', 'name': 'q' }, None)
    question.add_choice('q', [{ 'html': 'One', 'blocks': '' }, { 'html': 'Two', 'blocks': '' }],
        2, ['<p>Not one</p>', ''])
    question.set_feedback('<p>Two cursors</p>')
    text = vyg.to_json(question)
    assert 'Two' in text and 'Not one' not in text and 'Two cursors' not in text
    assert '_answers' not in text and 'right' not in text
    assert question.right_value('q') == 2 and question.option_feedback('q', 1) == '<p>Not one</p>'

# Answers ------------------------------------------------------------------------------------------

@needs_asciidoctor
def test_wrong_and_right_answers(client, student, quiz, log_events):
    """ A wrong option is marked and disabled, with its explanation, and the question keeps its
    other attempts. The right one in the second attempt earns half of the points of the question,
    closes it, and shows its explanation. The answers are stored by the position of the options
    in the page, whatever their order for the student, and the grade of the page too """
    assert quiz
    response = answer(client, 'cursor_count', { 'cursor_count': 'One' })
    assert response.status_code == 200
    html = response.get_json()['html']
    assert re.search(r'<li data-status="wrong">\s*<label><input [^>]*disabled>One', html)
    assert 'aria-label="Wrong"' in html and 'A file may be opened' in html
    assert 'A file has a cursor' not in html and '1 attempt left' in html
    assert '0/2 points' in html and response.get_json()['page_points'] == '0/5 points'
    response = answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    html = response.get_json()['html']
    assert 'data-status="solved"' in html and '<fieldset class="choice"' in html
    assert re.search(r'<fieldset [^>]*disabled>', html)
    assert re.search(r'<li data-status="right">\s*<label><input [^>]*checked disabled>Two', html)
    assert 'A file has a cursor for reading' in html and 'attempt' not in html
    assert '1/2 points' in html and response.get_json()['page_points'] == '1/5 points'
    assert stored_answers() == [('cursor_count', 'cursor_count', 1, '1', 0),
        ('cursor_count', 'cursor_count', 2, '2', 1)]
    with app.app_context():
        assert set(db.session.scalars(db.select(Answer.section_code))) == {'2026b00001'}
    assert quiz_grade(student) == 20
    response = answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    assert response.status_code == 409
    assert response.get_json()['error'] == 'This question takes no more answers.'
    events = log_events('answer')
    assert len(events) == 2
    assert (events[1]['course'], events[1]['material'], events[1]['type']) == ('CI0112', 'quiz',
        'page')
    data = events[1]['data']
    assert data['question'] == 'cursor_count' and data['attempt'] == 2
    assert data['values'] == { 'cursor_count': '2' } and data['scores'] == { 'cursor_count': 1 }
    assert data['section_code'] == '2026b00001' and data['grade'] == 20
    assert len(data['course_commit']) == 40
    # The student sees the same when they come back
    page = question_html(client.get(QUIZ_URL).text, 'cursor_count')
    assert 'data-status=solved' in page and 'A file has a cursor' in page

@needs_asciidoctor
def test_answers_are_revealed_after_the_last_attempt(client, student, quiz):
    """ A question whose attempts run out without the right answer closes with no points, and
    shows its right option and its explanation, unless its bank hides the answers """
    assert quiz
    answer(client, 'cursor_count', { 'cursor_count': 'One' })
    html = answer(client, 'cursor_count', { 'cursor_count': 'Any number' }).get_json()['html']
    assert 'data-status="closed"' in html and 'A file has a cursor for reading' in html
    assert re.search(r'<li data-status="answer">\s*<label><input [^>]*disabled>Two', html)
    assert re.search(r'<li data-status="wrong">\s*<label><input [^>]*checked disabled>Any', html)
    assert '0/2 points' in html
    drawn = 'first' if question_html(client.get(QUIZ_URL).text, 'first') else 'second'
    html = answer(client, drawn, { drawn: 'No' }).get_json()['html']
    assert 'data-status="closed"' in html and 'data-status="answer"' not in html
    assert quiz_grade(student) == 0

@needs_asciidoctor
def test_questions_of_several_variables(client, quiz):
    """ The score of an attempt is the average of its variables. A variable answered right is
    locked, and keeps its value in the next attempts """
    assert quiz
    response = answer(client, 'rewind', { 'function': 'rewind', 'header': 'math.h' })
    html = response.get_json()['html']
    assert '1/2 points' in html and '1 attempt left' in html
    function, header = re.findall(r'<fieldset class="choice"[^>]*>', html)
    assert 'disabled' in function and 'disabled' not in header
    # The locked variable keeps its right value, whatever the request sends
    response = client.post(ANSWER_URL, data={ 'question': 'rewind', 'answer:function': '9',
        'answer:header': options(html, 'header')['stdio.h'] },
        headers={ 'Accept': 'application/json' })
    assert response.status_code == 200
    assert 'data-status="solved"' in response.get_json()['html']
    assert stored_answers() == [('rewind', 'function', 1, '1', 1), ('rewind', 'header', 1, '1', 0),
        ('rewind', 'function', 2, '1', 1), ('rewind', 'header', 2, '2', 1)]

@needs_asciidoctor
def test_answers_without_scripts(client, quiz):
    """ Without scripts, the form of a question posts, and the server sends the page again at the
    question, or with a message if the answer was not valid """
    assert quiz
    response = answer(client, 'cursor_count', { 'cursor_count': 'One' }, script=False)
    assert response.status_code == 303
    assert response.headers['Location'].endswith(f'{QUIZ_URL}#question_cursor_count')
    response = answer(client, 'cursor_count', { 'cursor_count': 'One' }, script=False)
    assert response.status_code == 303 and response.headers['Location'].endswith(QUIZ_URL)
    assert ('warning', 'Choose an option of each question.') in client.flashes()
    assert len(stored_answers()) == 1

@needs_asciidoctor
def test_invalid_answers(client, quiz, monkeypatch):
    """ Answers to questions that are not drawn for the student, without a valid option, with an
    option that failed, or to a closed question are refused without storing them. Two requests of
    the same attempt store it once """
    assert quiz
    page = client.get(QUIZ_URL).text
    undrawn = 'second' if question_html(page, 'first') else 'first'
    for question in ('missing', undrawn, ''):
        response = client.post(ANSWER_URL, data={ 'question': question,
            f'answer:{question}': '1' }, headers={ 'Accept': 'application/json' })
        assert response.status_code == 404, question
        assert response.get_json()['error'] == 'This question is not in the page.'
    for value in (None, '', '0', '4', '1.0', 'x', '01', '99999999'):
        data = { 'question': 'cursor_count' } | ({ 'answer:cursor_count': value } if value is not
            None else {})
        response = client.post(ANSWER_URL, data=data, headers={ 'Accept': 'application/json' })
        assert response.status_code == 400, value
        assert response.get_json()['error'] == 'Choose an option of each question.'
    response = answer(client, 'rewind', { 'function': 'rewind' })
    assert response.status_code == 400
    assert not stored_answers()
    answer(client, 'cursor_count', { 'cursor_count': 'One' })
    assert answer(client, 'cursor_count', { 'cursor_count': 'One' }).status_code == 400
    # Another request stored the attempt between the load of the answers and their storage
    monkeypatch.setattr(Answer, 'load', lambda *_args: {})
    response = answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    assert response.status_code == 409
    assert 'already answered' in response.get_json()['error']
    assert len(stored_answers()) == 1

@needs_asciidoctor
def test_answers_of_each_section(client, professor, quiz):
    """ The professor answers outside a section, apart from their students """
    assert quiz
    answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    client.login(professor)
    html = question_html(client.get(QUIZ_URL).text, 'cursor_count')
    assert 'data-status=open' in html
    answer(client, 'cursor_count', { 'cursor_count': 'Two' })
    with app.app_context():
        assert sorted(db.session.scalars(db.select(Answer.section_code))) == [NO_SECTION_CODE,
            '2026b00001']

# Draw ---------------------------------------------------------------------------------------------

def sample_page(choose: int, shuffle: bool = False) -> vyg.Page:
    """ Return a page of a course with a bank of four questions of a single choice of three
    options each, of which each student gets the given number """
    course = vyg.Course({ 'type': 'course', 'name': 'C', 'contents': [
        { 'type': 'page', 'name': 'p', 'file': 'p.adoc' }] }, '')
    page = course.contents[0]
    bank = vyg.QuestionBank({ 'choose': choose, 'shuffle': shuffle })
    for name in ('q1', 'q2', 'q3', 'q4'):
        question = vyg.Question({ 'type': 'question', 'name': name }, None)
        question.add_choice(name, [{ 'html': text, 'blocks': '' } for text in 'abc'], 1,
            ['', '', ''])
        bank.questions.append(question)
    page.banks = [bank]
    return page

def test_draw_of_questions():
    """ Each student gets the questions drawn for them, the same ones in each visit, in the order
    of the bank: the ones that they answered first, so a change of the bank keeps them """
    page = sample_page(2)
    draws = { username: [question.name for question in PageQuestions(page, username, {}).drawn[0]]
        for username in (f'user{number}' for number in range(30)) }
    assert all(len(names) == 2 and names == sorted(names) for names in draws.values())
    assert len({ tuple(names) for names in draws.values() }) > 1
    assert draws['user1'] == [question.name for question in
        PageQuestions(page, 'user1', {}).drawn[0]]
    answers = { 'q4': { 1: { 'q4': ('2', 0) } }, 'q3': { 1: { 'q3': ('1', 1) } } }
    assert [question.name for question in PageQuestions(page, 'user1', answers).drawn[0]] == [
        'q3', 'q4']
    page.banks[0].choose = 1
    assert [question.name for question in PageQuestions(page, 'user1',
        { 'q2': answers['q4'] }).drawn[0]] == ['q2']

def test_order_of_the_options():
    """ The options of a bank that shuffles them have an order for each student, the same in
    each visit, and answers come back to the position of each option in the page """
    page = sample_page(4, shuffle=True)
    orders = set()
    for number in range(30):
        questions = PageQuestions(page, f'user{number}', {})
        question = page.banks[0].questions[0]
        order = questions.option_order(question, 'q1')
        assert sorted(order) == [1, 2, 3] and order == questions.option_order(question, 'q1')
        assert [questions.parse_value(question, 'q1', str(shown)) for shown in (1, 2, 3)] == [
            str(position) for position in order]
        orders.add(tuple(order))
    assert len(orders) > 1
    page.banks[0].shuffle = False
    questions = PageQuestions(page, 'user1', {})
    question = page.banks[0].questions[0]
    assert questions.option_order(question, 'q1') == [1, 2, 3]
    for text in ('0', '4', '', ' 1', '1 ', '+1', 'x', None, ['1']):
        assert questions.parse_value(question, 'q1', text) is None, text

def test_grades_of_attempts():
    """ The attempt i with score s earns s × P / i, and a question earns its best attempt, so a
    worse retry never lowers it """
    page = sample_page(4)
    page.banks[0].points = 3
    page.banks[0].attempts = 3
    answers = { 'q1': { 1: { 'q1': ('2', 0) }, 2: { 'q1': ('1', 1) } },
        'q2': { 1: { 'q2': ('1', 1) } }, 'q3': { 1: { 'q3': ('2', 0) }, 2: { 'q3': ('3', 0) },
            3: { 'q3': ('1', 1) } }, 'q4': { 1: { 'renamed': ('1', 1) } } }
    questions = PageQuestions(page, 'user1', answers)
    grades = [questions.state(question).grade() for question in page.banks[0].questions]
    assert grades == [1.5, 3, 1, 0]
    assert questions.earned_points() == 5.5 and questions.grade() == pytest.approx(100 * 5.5 / 12)
    states = [questions.state(question) for question in page.banks[0].questions]
    assert [state.closed() for state in states] == [True, True, True, False]
    assert states[3].used() == 1 and states[3].wrong['q4'] == set()

# Reading of the banks -----------------------------------------------------------------------------

def test_output_of_the_extension():
    """ The output of asciidoctor with questions_block.rb starts with the questions in JSON
    between two lines with the token, and its HTML has a mark where each bank goes. Banks left
    out and repeated marks are removed, and HTML without token has no banks """
    token = 'a' * 32
    assert split_output(f'{token}\n{{"banks":[]}}\n{token}\n<p>x</p>\n') == (token,
        '{"banks":[]}', '<p>x</p>\n')
    for output in ('', '<p>x</p>', f'{token}\n{{}}\n{"b" * 32}\n<p>x</p>', f'{token}\n{{}}',
            f'{"A" * 32}\n{{}}\n{"A" * 32}\n'):
        with pytest.raises(ValueError):
            split_output(output)
    banks = ['bank0', None, 'bank2']
    content = f'<p>a</p>{token}-bank-0<p>b</p>{token}-bank-1<p>c</p>{token}-bank-2{token}-bank-0'
    assert place_banks(content, token, banks) == (['<p>a</p>', '<p>b</p><p>c</p>', ''],
        ['bank0', 'bank2'])
    assert place_banks(f'<p>x-bank-0</p>{token}-bank-7', token, banks) == (
        ['<p>x-bank-0</p>'], [])
    assert place_banks('<p>x-bank-0</p>', '', banks) == (['<p>x-bank-0</p>'], [])

MISTAKES = '''= Mistakes

[questions,choose=5,points=-1,attempts=50]
****
Without id.

- (x) Yes

[[bad.id]]
A bad id?

- (x) Yes

[[good]]
Good?

- (x) Yes
- ( ) No

[[good]]
Repeated?

- (x) Yes

[#pointed,points=3]
Its own points?

- (x) Yes
- ( ) No

[[unnamed]]
Several lists without names?

- (x) A

Or else:

- (x) B

[[bad_name]]
A bad name?

[name=a.b]
- (x) A

[[same]]
Repeated names?

[name=a]
- (x) A

[name=a]
- (x) B

[[unmarked]]
Unmarked?

- (x) A
- B

[[two_right]]
Two right options?

- (x) A
- (x) B

[[none_right]]
No right option?

- ( ) A

[[nothing]]
Nothing to answer.

[questions]
*****
[[nested]]
Nested?

- (x) A
*****
****

[questions,attempts=0]
****
Only an introduction.
****
'''

@needs_asciidoctor
def test_warnings_of_questions(client, professor, student, course_repo):
    """ The mistakes of the questions of a page become warnings for its professor, and leave the
    questions with mistakes out of their banks """
    commit_page(course_repo, 'mistakes', MISTAKES)
    support.enroll(app, student, support.add_section(app))
    client.login(professor)
    page = client.get('/page/CI0112/mistakes').text
    expected = ['Removed the banks of questions inside other banks (1)',
        'The bank of questions 1: ignored points=-1, which must be a number more than 0',
        'The bank of questions 1: ignored attempts=50, which must be an integer from 1 to 10',
        'The question bad.id was left out: its id must have up to 64 letters',
        'The question good was left out: another question of the page has its id',
        'The question pointed: ignored its points, which its bank sets',
        'The question unnamed was left out: it has several lists of options, so each one needs',
        'The question bad_name was left out: the name a.b of a list of options',
        'The question same was left out: it has several lists of options named a',
        'The question unmarked was left out: every option of its list must start with',
        'The question two_right was left out: each list of options must have exactly one',
        'The question none_right was left out: each list of options must have exactly one',
        'The question nothing was left out: it has nothing to answer',
        'The bank of questions 1 chooses 5 questions, but it has 2 valid ones',
        'The bank of questions 2: ignored attempts=0, which must be an integer from 1 to 10',
        'The bank of questions 2 has no valid questions, so it was left out']
    for warning in expected:
        assert warning in page, warning
    assert 'Without id.' in page and 'Only an introduction.' not in page
    assert question_html(page, 'good') and question_html(page, 'pointed')
    assert not question_html(page, 'nested') and 'Nested?' not in page
    assert re.search(r'id="?page_points"?[^>]*>0/2 points<', page)
    client.login(student)
    page = client.get('/page/CI0112/mistakes').text
    assert 'Good?' in page and 'Removed the banks' not in page
