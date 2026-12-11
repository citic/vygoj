""" Matrices of the questions of pages (src/pages/): lists with the items style that share the
options of the single choice before them, their categories, and checklists, multiple selections of
the categories yes and no. Their items in unordered or ordered lists, named at their start or end,
lettered in the order of each student, the count of the items right after a failed attempt,
without marks, the last attempt that tells the right items, the marks and answers revealed when a
question closes, and the warnings of their mistakes. The page and the helpers of answers are the
ones of test_page_questions.py """
import re

import pytest

import conftest
import support
import vyg
from test_page_questions import commit_page, needs_asciidoctor, question_html, stored_answers
from test_pages import check_page
from db import db
from pages.questions import PageQuestions
from users import Progress

app = conftest.app

# A lesson with a matrix of three items that share the categories O(1) and O(n), two of them named
# by their anchors and one by its position, with an explanation, and a multiple selection (a
# checklist), in a bank of 2 attempts
MATRICES = '''= Matrices

[questions,attempts=2]
****
[[complexity]]
Which is the complexity of each operation on an array?

- ( ) O(1)
- ( ) O(n)

[items]
- (1) Read the element i [[read]]
- (2) Insert at the start
+
[feedback]
The elements move one position.
- (1) Insert at the end [[append]]

[[thread_safe]]
Which functions are thread-safe?

- [x] printf() [[printf]]
- [ ] strtok()
****
'''
MATRICES_URL = '/page/CI0112/matrices'

@pytest.fixture(name='matrices')
def fixture_matrices(client, student, course_repo):
    """ The sample course with the page matrices, and the student enrolled in a section that
    shows it, logged in """
    commit_page(course_repo, 'matrices', MATRICES)
    support.enroll(app, student, support.add_section(app))
    client.login(student)

def matrix_rows(html: str) -> list:
    """ Return the rows of the items of the matrices in the HTML of a question, which may be
    minified, as (status, letter, text, cells), the cells as (status, value, checked) """
    rows = []
    for row in re.finditer(r'<tr(?: data-status="?(\w+)"?)?>\s*<th scope="?row"?><span '
            r'class="?letter"?>(\w)\.</span> ([^<]*?)\s*(?:<aside.*?)?</th>(.*?)</tr>', html,
            re.DOTALL):
        cells = re.findall(r'<td(?: data-status="?(\w+)"?)?><label><input type="?radio"? '
            r'name="?answer:\w+"? value="?(\d+)"? required( checked)?', row[4])
        rows.append((row[1] or '', row[2], row[3], [(status, value, bool(checked))
            for status, value, checked in cells]))
    return rows

def answer_matrix(client, question: str, values: dict):
    """ Send the answer of the user to the question of the page matrices, with the position of
    the category of each item by its name, as the script of the page sends it """
    return client.post(f'{MATRICES_URL}/answer', data={ 'question': question,
        **{ f'answer:{name}': value for name, value in values.items() } },
        headers={ 'Accept': 'application/json' })

@needs_asciidoctor
def test_matrices_of_a_page(client, matrices):
    """ A matrix is a table with a row per item, lettered from a, and a column per category, and a
    multiple selection one with the categories yes and no. Neither has answer keys nor
    explanations, nor the names of their items, and the HTML follows the rules of the templates in
    every language """
    assert matrices is None
    page = client.get(MATRICES_URL).text
    complexity = question_html(page, 'complexity')
    assert re.search(r'<th scope="?col"?>O\(1\)(</th>)?<th scope="?col"?>O\(n\)', complexity)
    assert matrix_rows(complexity) == [
        ('', 'a', 'Read the element i', [('', '1', False), ('', '2', False)]),
        ('', 'b', 'Insert at the start', [('', '1', False), ('', '2', False)]),
        ('', 'c', 'Insert at the end', [('', '1', False), ('', '2', False)])]
    assert re.search(r'name="?answer:read"?.*name="?answer:2"?.*name="?answer:append"?',
        complexity, re.DOTALL)
    thread_safe = question_html(page, 'thread_safe')
    assert re.search(r'<th scope="?col"?>Yes(</th>)?<th scope="?col"?>No', thread_safe)
    assert [row[1:3] for row in matrix_rows(thread_safe)] == [('a', 'printf()'), ('b', 'strtok()')]
    for text in ('(1) Read', '(2) Insert', '[[', '[x]', 'The elements move', 'data-status=right',
            'data-status=answer', 'data-status=wrong', 'right_count'):
        assert text not in page, text
    for language in ('en', 'es'):
        check_page(client, MATRICES_URL, headers={ 'Accept-Language': language })

@needs_asciidoctor
def test_answers_of_matrices(client, matrices):
    """ A failed attempt of a matrix tells how many items are right, but not which ones, and
    locks none, so each attempt answers every item again. An item is right only if it is right in
    the last attempt. When the question closes, each item is marked, the right category of the
    wrong ones is revealed, and the explanations are shown """
    assert matrices is None
    response = answer_matrix(client, 'complexity', { 'read': '1', '2': '1', 'append': '2' })
    assert response.status_code == 200
    html = response.get_json()['html']
    assert '<p class="right_count">1 of 3 items are right.</p>' in html
    assert matrix_rows(html) == [
        ('', 'a', 'Read the element i', [('', '1', True), ('', '2', False)]),
        ('', 'b', 'Insert at the start', [('', '1', True), ('', '2', False)]),
        ('', 'c', 'Insert at the end', [('', '1', False), ('', '2', True)])]
    assert 'disabled' not in html and 'The elements move' not in html
    assert '0.33/1 points' in html and '1 attempt left' in html
    html = answer_matrix(client, 'complexity', { 'read': '2', '2': '2', 'append': '1' }).get_json(
        )['html']
    assert 'data-status="closed"' in html and 'right_count' not in html
    assert matrix_rows(html) == [
        ('wrong', 'a', 'Read the element i', [('answer', '1', False), ('wrong', '2', True)]),
        ('right', 'b', 'Insert at the start', [('', '1', False), ('right', '2', True)]),
        ('right', 'c', 'Insert at the end', [('right', '1', True), ('', '2', False)])]
    assert re.search(r'<input [^>]*name="answer:read" value="1" required disabled>', html)
    assert 'The elements move one position.' in html and '0.33/1 points' in html
    assert stored_answers() == [('complexity', 'read', 1, '1', 1), ('complexity', '2', 1, '1', 0),
        ('complexity', 'append', 1, '2', 0), ('complexity', 'read', 2, '2', 0),
        ('complexity', '2', 2, '2', 1), ('complexity', 'append', 2, '1', 1)]

@needs_asciidoctor
def test_answers_of_multiple_selections(client, student, matrices):
    """ A multiple selection is a matrix of the categories yes and no: the right items are the
    checked ones of the checklist, and the others are right with no """
    assert matrices is None
    html = answer_matrix(client, 'thread_safe', { 'printf': '2', '2': '2' }).get_json()['html']
    assert '<p class="right_count">1 of 2 items are right.</p>' in html
    html = answer_matrix(client, 'thread_safe', { 'printf': '1', '2': '2' }).get_json()['html']
    assert 'data-status="solved"' in html and '0.5/1 points' in html
    assert [row[0] for row in matrix_rows(html)] == ['right', 'right']
    with app.app_context():
        assert db.session.scalar(db.select(Progress.grade).filter_by(user_id=student.id,
            evaluation='matrices')) == 25

# A lesson with matrices of ordered items, with dots and with numbers, named at their start (before
# or after their category) or at their end, or by their position, and a checklist named at its start
ORDERED = '''= Ordered items

[questions]
****
[[dotted]]
How long does each operation of a sorted array take?

- ( ) O(log n)
- ( ) O(n)

[items]
. (1) [[find]] Find a value
. [[insert]] (2) Insert a value
. (2) Remove a value [[remove]]
. (1) Find the minimum

[[numbered]]
How long does each operation of a hash table take on average?

- ( ) O(1)
- ( ) O(n)

[items]
1. (2) List the keys in order
2. (1) [[lookup]] Look up a key

[[reentrant]]
Which functions are reentrant?

- [ ] [[asctime]] asctime()
- [x] strtok_r()
****
'''

@needs_asciidoctor
def test_ordered_items(client, student, course_repo):
    """ The items of a matrix may be an ordered list, with dots or with numbers, and their names
    may be at their start, before or after their category, or at their end, as the ones of a
    checklist """
    commit_page(course_repo, 'ordered', ORDERED)
    support.enroll(app, student, support.add_section(app))
    client.login(student)
    page = client.get('/page/CI0112/ordered').text
    assert [row[1:3] for row in matrix_rows(question_html(page, 'dotted'))] == [
        ('a', 'Find a value'), ('b', 'Insert a value'), ('c', 'Remove a value'),
        ('d', 'Find the minimum')]
    assert [row[1:3] for row in matrix_rows(question_html(page, 'numbered'))] == [
        ('a', 'List the keys in order'), ('b', 'Look up a key')]
    assert [row[1:3] for row in matrix_rows(question_html(page, 'reentrant'))] == [
        ('a', 'asctime()'), ('b', 'strtok_r()')]
    for text in ('[[', '(1) Find', '(2) Remove', '(2) List'):
        assert text not in page, text
    for question, values in (('dotted', { 'find': '1', 'insert': '2', 'remove': '2', '4': '1' }),
            ('numbered', { '1': '2', 'lookup': '1' }), ('reentrant', { 'asctime': '2', '2': '1' })):
        response = client.post('/page/CI0112/ordered/answer', data={ 'question': question,
            **{ f'answer:{name}': value for name, value in values.items() } },
            headers={ 'Accept': 'application/json' })
        assert 'data-status="solved"' in response.get_json()['html'], question

@needs_asciidoctor
def test_invalid_answers_of_matrices(client, matrices):
    """ An answer without a valid category for each item of a matrix is refused without storing
    it """
    assert matrices is None
    for values in ({ 'read': '1', '2': '1' }, { 'read': '1', '2': '1', 'append': '3' },
            { 'read': '0', '2': '1', 'append': '1' }, { 'read': 'x', '2': '1', 'append': '1' }):
        response = answer_matrix(client, 'complexity', values)
        assert response.status_code == 400, values
        assert response.get_json()['error'] == 'Choose an answer for each item.'
    assert not stored_answers()

def matrix_page(shuffle: bool) -> vyg.Page:
    """ Return a page of a course with a bank of a question with a matrix of six items and three
    categories, which shuffles them or not """
    course = vyg.Course({ 'type': 'course', 'name': 'C', 'contents': [
        { 'type': 'page', 'name': 'p', 'file': 'p.adoc' }] }, '')
    page = course.contents[0]
    bank = vyg.QuestionBank({ 'choose': 1, 'shuffle': shuffle })
    question = vyg.Question({ 'type': 'question', 'name': 'q' }, None)
    names = list('uvwxyz')
    question.add_matrix(names, [{ 'html': name, 'blocks': '' } for name in names],
        ['low', 'medium', 'high'], [1, 2, 3, 1, 2, 3], [''] * 6)
    bank.questions.append(question)
    page.banks = [bank]
    return page

def test_order_of_the_items():
    """ The items of a matrix of a bank that shuffles them have an order for each student, the
    same in each visit, lettered in that order, but its categories keep their order, e.g. the
    ones of a scale, so answers are their positions """
    page = matrix_page(shuffle=True)
    question = page.banks[0].questions[0]
    orders = set()
    for number in range(30):
        questions = PageQuestions(page, f'user{number}', {})
        view = questions.question_view(question)['parts'][0]
        assert view['categories'] == ['low', 'medium', 'high']
        names = [item['item'] for item in view['items']]
        assert sorted(names) == list('uvwxyz')
        assert [item['letter'] for item in view['items']] == list('abcdef')
        assert names == questions.item_order(question, list('uvwxyz'))
        assert [questions.parse_value(question, 'u', text) for text in ('1', '3', '4', '0')] == [
            '1', '3', None, None]
        orders.add(tuple(names))
    assert len(orders) > 1
    page = matrix_page(shuffle=False)
    questions = PageQuestions(page, 'user1', {})
    assert questions.item_order(page.banks[0].questions[0], list('uvwxyz')) == list('uvwxyz')

def test_state_of_matrices():
    """ Only the last attempt tells which items of a matrix are right, and the question is solved
    when all of them are, though the values that failed in any attempt are kept. While it is
    open, its items have no marks """
    page = matrix_page(shuffle=False)
    page.banks[0].attempts = 3
    question = page.banks[0].questions[0]
    first = { name: (str(right), 1) for name, right in zip('uvwxyz', [1, 2, 3, 1, 2, 3]) }
    first['u'] = ('2', 0)
    second = { **first, 'u': ('1', 1), 'v': ('1', 0) }
    questions = PageQuestions(page, 'user1', { 'q': { 1: first, 2: second } })
    state = questions.state(question)
    assert 'u' in state.right and 'v' not in state.right and not state.solved()
    assert state.wrong['u'] == {'2'} and state.wrong['v'] == {'1'}
    view = questions.question_view(question)['parts'][0]
    assert view['right_count'] == 5 and not view['locked']
    assert not any(item['status'] for item in view['items'])
    third = { **second, 'v': ('2', 1) }
    questions = PageQuestions(page, 'user1', { 'q': { 1: first, 2: second, 3: third } })
    assert questions.state(question).solved()
    assert questions.question_view(question)['status'] == 'solved'

MATRIX_MISTAKES = """= Matrix mistakes

[questions]
****
[[no_categories]]
Items without categories?

[items]
- (1) A

[[marked_categories]]
Categories with a right one?

- (x) A
- ( ) B

[items]
- (1) C

[[no_key]]
An item without its category?

- ( ) A
- ( ) B

[items]
- (1) C
- D

[[key_too_large]]
A category out of the matrix?

- ( ) A
- ( ) B

[items]
- (3) C

[[unchecked]]
A checklist item without box?

- [x] A
- B

[[repeated_anchor]]
Two items of the same name?

- [x] A [[a]]
- [ ] B [[a]]

[[bad_anchor]]
An item of a bad name?

- [x] A [[a.b]]

[[mixed_marks]]
Items of two marks?

- ( ) A
- ( ) B

[items]
1. (1) C
. (2) D

[[two_names]]
An item of two names?

- ( ) A
- ( ) B

[items]
. [[c]] (1) C [[d]]

[[large]]
A large matrix?

- ( ) A
- ( ) B

[items]
{large}

[[many]]
Too many items?

{many}

And:

{many}

[[good]]
A good one?

- ( ) A
- ( ) B

[items]
- (2) C
****
"""

@needs_asciidoctor
def test_warnings_of_matrices(client, professor, course_repo):
    """ The mistakes of the matrices and checklists of a page become warnings for its professor,
    and leave their questions out of their banks """
    commit_page(course_repo, 'mistakes', MATRIX_MISTAKES.replace('{large}', '- (1) x\n' * 27)
        .replace('{many}', '- [x] y\n' * 26))
    client.login(professor)
    page = client.get('/page/CI0112/mistakes').text
    expected = ['The question no_categories was left out: a list of items needs its categories',
        'The question marked_categories was left out: a list of items needs its categories',
        'The question no_key was left out: each item of its matrix must start with the position',
        'The question key_too_large was left out: each item of its matrix must start with',
        'The question unchecked was left out: every option of its list must start with ( ) or '
        '(x), and every item of a checklist with [ ] or [x]',
        'The question repeated_anchor was left out: it has several items named a',
        'The question bad_anchor was left out: the name a.b of an item must have',
        'The question mixed_marks was left out: an item of its matrix has a list inside it',
        'The question two_names was left out: an item of its matrix has several names',
        'The question large was left out: a matrix may have up to 26 items and 12 categories',
        'The question many was left out: a question may have up to 50 items']
    for warning in expected:
        assert warning in page, warning
    assert question_html(page, 'good') and page.count('<question-form') == 1
