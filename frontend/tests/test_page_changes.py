""" Changes of the questions of pages between the version of a course that its sections show and
the last pull (src/pages/page_changes.py), which would affect the answers that their students
gave: the warnings of the page for its professor, and the confirmation before updating a section.
The helpers of pages and answers are the ones of test_page_questions.py """
import re

import conftest
import support
import vyg
from test_page_questions import answer, commit_page, needs_asciidoctor
from test_pages import PageChecker
from courses import section_controller
from courses.course_section import CourseSection
from db import db
from pages.fields import NumberField, TextField
from pages.page_changes import question_changes

app = conftest.app

# The page in the version that the section shows: a single choice, a question of two single
# choices, a matrix with an item named by its position, a multiple selection, a number field, and
# a question that students do not answer
OLD_PAGE = '''= Changes

[questions,attempts=3]
****
[[cursor_count]]
How many cursors may a file have at most?

- ( ) One
- (x) Two
- ( ) Any number

[[rewind]]
Which function moves the cursor to the start?

- (x) rewind
- ( ) ftell

[[complexity]]
How long does each operation of a linked list take?

- ( ) O(1)
- ( ) O(n)

[items]
- (1) Insert at the start [[insert]]
- (2) Read the element i

[[thread_safe]]
Which functions are thread-safe?

- [x] printf() [[printf]]
- [ ] strtok() [[strtok]]

[[cursor]]
After writing `hola`, the cursor is at number:[8].

[[unanswered]]
Will anybody answer this one?

- (x) No
- ( ) Yes
****
'''
# The last version: the options of cursor_count reordered, rewind removed, the second item of
# complexity with another text and answer, printf removed, another answer of cursor, and the
# options of unanswered reordered
NEW_PAGE = (OLD_PAGE
    .replace('- ( ) One\n- (x) Two\n', '- (x) Two\n- ( ) One\n')
    .replace('''[[rewind]]
Which function moves the cursor to the start?

- (x) rewind
- ( ) ftell

''', '')
    .replace('- (2) Read the element i', '- (1) Insert at the end')
    .replace('- [x] printf() [[printf]]\n', '')
    .replace('number:[8]', 'number:[9]')
    .replace('- (x) No\n- ( ) Yes', '- ( ) Yes\n- (x) No'))
CHANGES_URL = '/page/CI0112/changes'

def answer_old_page(client, course_repo, student) -> int:
    """ Commit the old version of the page, add a section that shows it, where the student answers
    its questions but one, and commit the new version. Return the id of the section """
    commit_page(course_repo, 'changes', OLD_PAGE)
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    answer(client, 'cursor_count', { 'cursor_count': 'Two' }, url=CHANGES_URL)
    answer(client, 'rewind', { 'rewind': 'rewind' }, url=CHANGES_URL)
    answer(client, 'complexity', { 'insert': '1', '2': '2' }, url=CHANGES_URL)
    answer(client, 'thread_safe', { 'printf': '1', 'strtok': '2' }, url=CHANGES_URL)
    answer(client, 'cursor', { 'cursor': '8' }, url=CHANGES_URL)
    commit_page(course_repo, 'changes', NEW_PAGE)
    return section_id

def warnings(html: str) -> list:
    """ Return the texts of the warnings of the page for its professor, each one with its icon (not
    the hidden notice of a session that ended, of base.html) """
    return re.findall(r'<li data-category="?warning"?>\s*<span class="?icon"?[^>]*>warning</span>'
        r'\s*<p>([^<]*)', html)

EXPECTED_CHANGES = [
    'In section 001, the options of the item cursor_count are in another order',
    'In section 001, students answered the question rewind, which this version of the page does',
    'In section 001, the item complexity.2, named by its position, has another text',
    'In section 001, the item complexity.2 has another answer',
    'In section 001, students answered the item thread_safe.printf, which this version',
    'In section 001, the item cursor has another answer']

@needs_asciidoctor
def test_changes_of_the_page_for_the_professor(client, professor, student, course_repo):
    """ The professor sees in the last version of a page the changes of its questions from the
    version that a section shows, but only of the items that its students answered, and only of
    the sections with answers. A section that shows the last version has no changes """
    section_id = answer_old_page(client, course_repo, student)
    support.add_section(app, number=2)
    client.login(professor)
    texts = warnings(client.get(CHANGES_URL).text)
    assert len(texts) == len(EXPECTED_CHANGES)
    for expected, text in zip(EXPECTED_CHANGES, texts):
        assert text.startswith(expected), text
    client.post(f'/section/{section_id}/update', data={ 'confirm': '1' })
    assert not warnings(client.get(CHANGES_URL).text)
    client.login(student)
    assert not warnings(client.get(CHANGES_URL).text)

@needs_asciidoctor
def test_confirmation_of_the_update_of_a_section(client, professor, student, course_repo,
        monkeypatch):
    """ Before updating a section whose students answered questions that the last version
    changes, the professor sees those changes, and updates it only if they confirm it, or when
    they cannot be compared. The confirmation goes back where the update came from: the home
    page, or the page of the section (return_to) """
    section_id = answer_old_page(client, course_repo, student)
    client.login(professor)
    with app.app_context():
        old_commit = db.session.get(CourseSection, section_id).commit
    response = client.post(f'/section/{section_id}/update')
    assert response.status_code == 200
    assert 'Update section 001' in response.text and '<h3>changes</h3>' in response.text
    for warning in EXPECTED_CHANGES:
        assert warning in response.text, warning
    assert re.search(r'name="?confirm"? value="?1"?', response.text)
    assert 'return_to' not in response.text
    assert re.search(r'class="cancel button outline reject" href="?/#taught_courses', response.text)
    checker = PageChecker()
    checker.feed(response.text)
    checker.close()
    assert not checker.check(), checker.check()
    with app.app_context():
        assert db.session.get(CourseSection, section_id).commit == old_commit
    monkeypatch.setattr(section_controller, 'section_changes', lambda _section, _course: None)
    response = client.post(f'/section/{section_id}/update')
    assert response.status_code == 200 and 'could not be compared' in response.text
    response = client.post(f'/section/{section_id}/update', data={ 'return_to': 'section' })
    assert re.search(r'name="?return_to"? value="?section', response.text)
    assert re.search(rf'class="cancel button outline reject" href="?/section/{section_id}[" >]',
        response.text)
    response = client.post(f'/section/{section_id}/update', data={ 'confirm': '1',
        'return_to': 'section' })
    assert response.status_code == 302 and response.location.endswith(f'/section/{section_id}')
    assert ('success', 'Section 001 of CI0112 updated.') in client.flashes()
    with app.app_context():
        assert db.session.get(CourseSection, section_id).commit == course_repo.head()

def changes_page(options: list, right: int | None, field=None, matrix: tuple = None) -> vyg.Page:
    """ Return a page with a question q of a single choice c of the given options, with the
    right one at the given position, a field f of the given answer key, if any, and a matrix of
    the given items, as (name, text), of the categories low and high, the first one right """
    course = vyg.Course({ 'type': 'course', 'name': 'C', 'contents': [
        { 'type': 'page', 'name': 'p', 'file': 'p.adoc' }] }, '')
    page = course.contents[0]
    question = vyg.Question({ 'type': 'question', 'name': 'q' }, None)
    question.add_choice('c', [{ 'html': f'<p>{text}</p>', 'blocks': '' } for text in options],
        right, [''] * len(options))
    if field is not None:
        question.add_field('f', 'text' if isinstance(field, TextField) else 'number', field)
    items = matrix or ()
    question.add_matrix([name for name, _ in items], [{ 'html': text, 'blocks': '' }
        for _, text in items], ['low', 'high'], [1] * len(items), [''] * len(items))
    bank = vyg.QuestionBank({ 'choose': 1 })
    bank.questions.append(question)
    page.banks = [bank]
    return page

def test_changes_of_questions():
    """ The changes of the items answered from one version of a question to another: options
    reordered, with other texts, or removed, another kind, another answer, and another text of an
    item of a matrix named by its position. Texts are compared without their tags and spaces, and
    answer keys of fields by their values """
    old = changes_page(['A', 'B', 'C'], 1, NumberField(['4:5']), (('1', 'read'), ('x', 'Write')))
    answered = { 'q': {'c', 'f', '1', 'x'} }
    same = changes_page(['A ', '<em>B</em>', 'C'], 1, NumberField(['4:5']),
        (('1', 'read'), ('x', 'Overwrite')))
    assert not question_changes(old, same, answered)
    assert question_changes(old, changes_page(['C', 'A', 'B'], 2, NumberField(['4:5'])),
        answered) == [('options_reordered', { 'item': 'q.c' }), ('item_removed', { 'item': 'q.1' }),
        ('item_removed', { 'item': 'q.x' })]
    new = changes_page(['A', 'b', 'D'], 2, NumberField(['4:6']), (('1', 'write'), ('x', 'Write')))
    assert question_changes(old, new, answered) == [
        ('options_changed', { 'item': 'q.c', 'positions': '2, 3' }),
        ('answer_changed', { 'item': 'q.c' }), ('answer_changed', { 'item': 'q.f' }),
        ('item_text_changed', { 'item': 'q.1' })]
    new = changes_page(['A', 'B'], 1, TextField(['4:5']), (('1', 'read'), ('x', 'Write')))
    assert question_changes(old, new, answered) == [('options_removed', { 'item': 'q.c' }),
        ('item_kind_changed', { 'item': 'q.f' })]
    assert not question_changes(old, changes_page(['A'], 1), { 'other': {'other'} })
    page = changes_page(['A'], 1)
    page.banks[0].questions[0].name = 'renamed'
    assert question_changes(old, page, { 'q': {'c'} }) == [('question_removed',
        { 'question': 'q' })]
    assert NumberField(['4:5', '8']) == NumberField(['4:5', '8']) != NumberField(['4:5'])
    assert TextField(['a'], 0.8) == TextField(['a'], 0.8) != TextField(['a'], 0.9)
    assert TextField(['a']) != TextField(['a'], 1, True) and TextField(['a']) != NumberField(['1'])
