""" Surveys of the pages of courses (src/pages/): banks of questions with the survey option, which
have no right answers, points, nor marks, and which students answer once; their results for the
professor of the course (survey_results.py), with the answers of each student, or only their
totals in an anonymous survey; and the warnings of their mistakes. The page and the helpers of
answers are the ones of test_page_questions.py """
import re

import pytest

import conftest
import support
from test_page_questions import (commit_page, needs_asciidoctor, options, question_html,
    stored_answers)
from test_pages import check_page
from courses.course_section import NO_SECTION_CODE
from db import db
from pages.survey_results import ANONYMOUS_MIN_ANSWERS
from users import Progress

app = conftest.app

# A lesson with a survey of a single choice with an explanation of an option, a matrix of a scale,
# and a multiple selection, and an anonymous survey of a single choice
SURVEY = '''= Survey

[questions%survey]
.Your opinion
****
[[pace]]
How is the pace of the course?

- ( ) Slow
- ( ) Right
+
[feedback]
Thanks: we will keep it.
- ( ) Fast

[[topics]]
How much did you like each topic?

- ( ) Little
- ( ) Much

[items]
- Arrays [[arrays]]
- Threads [[threads]]

[[tools]]
Which tools do you use?

- [ ] git [[git]]
- [ ] gdb [[gdb]]
****

[questions%survey%anonymous]
****
[[stress]]
How stressed do you feel?

- ( ) Little
- ( ) Much
****
'''
SURVEY_URL = '/page/CI0112/survey'

@pytest.fixture(name='survey')
def fixture_survey(client, student, course_repo) -> int:
    """ The sample course with the page survey, and the student enrolled in a section that shows
    it, logged in. Return the id of the section """
    commit_page(course_repo, 'survey', SURVEY)
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    return section_id

def answer_survey(client, question: str, values: dict):
    """ Send the answer of the user to the question of the survey, with the values of its items by
    the text of their options (or the given values), as the script of the page sends it """
    page = client.get(SURVEY_URL).text
    shown = { name: options(question_html(page, question), name).get(text, text)
        for name, text in values.items() }
    return client.post(f'{SURVEY_URL}/answer', data={ 'question': question,
        **{ f'answer:{name}': value for name, value in shown.items() } },
        headers={ 'Accept': 'application/json' })

def answer_all(client, stress: str = 'Much'):
    """ Answer every question of the survey, with the given answer to the anonymous one """
    answer_survey(client, 'pace', { 'pace': 'Right' })
    answer_survey(client, 'topics', { 'arrays': '2', 'threads': '1' })
    answer_survey(client, 'tools', { 'git': '1', 'gdb': '2' })
    answer_survey(client, 'stress', { 'stress': stress })

def results_html(page: str) -> list:
    """ Return the HTML of the results of each survey of the page, in order """
    starts = [match.start() for match in re.finditer(r'<section class="?survey_results"?', page)]
    ends = [*starts[1:], len(page)]
    return [page[start:end] for start, end in zip(starts, ends)]

def totals(html: str) -> list:
    """ Return the tables of totals in the HTML of results, each one as a list of its rows, the
    counts of each option or category """
    return [[[int(count) for count in re.findall(r'<td>(\d+)', row)]
            for row in body.split('<tr>')[1:]]
        for body in re.findall(r'<table class="?data_table totals"?>.*?<tbody>(.*?)</tbody>', html,
            re.DOTALL)]

# Answers ------------------------------------------------------------------------------------------

@needs_asciidoctor
def test_answers_of_surveys(client, student, survey, log_events):
    """ A question of a survey has no points nor attempts, and the student answers it once,
    without marks: it shows their answer, and the explanation of the option that they chose. A
    page of surveys only has no points, nor grade """
    assert survey
    page = client.get(SURVEY_URL).text
    assert 'points' not in page and 'attempt' not in page
    response = answer_survey(client, 'pace', { 'pace': 'Right' })
    assert response.status_code == 200
    html = response.get_json()['html']
    assert 'data-status="answered"' in html and 'Thank you for your answer.' in html
    assert re.search(r'<li>\s*<label><input [^>]*checked disabled>Right', html)
    assert 'Thanks: we will keep it.' in html and 'data-status="right"' not in html
    assert 'points' not in html and 'attempt' not in html
    assert response.get_json()['page_points'] == '0/0 points'
    html = answer_survey(client, 'topics', { 'arrays': '2', 'threads': '1' }).get_json()['html']
    assert 'data-status="answered"' in html and 'right_count' not in html
    assert re.search(r'name="answer:arrays" value="2" required checked disabled>', html)
    assert not re.search(r'<t[rd] data-status', html)
    answer_survey(client, 'tools', { 'git': '1', 'gdb': '2' })
    response = answer_survey(client, 'pace', { 'pace': 'Fast' })
    assert response.status_code == 409
    assert stored_answers() == [('pace', 'pace', 1, '2', 0), ('topics', 'arrays', 1, '2', 0),
        ('topics', 'threads', 1, '1', 0), ('tools', 'git', 1, '1', 0), ('tools', 'gdb', 1, '2', 0)]
    with app.app_context():
        assert not db.session.scalars(db.select(Progress).filter_by(user_id=student.id)).all()
    assert 'data-status=answered' in question_html(client.get(SURVEY_URL).text, 'pace')
    assert log_events('answer')[0]['data']['values'] == { 'pace': '2' }

@needs_asciidoctor
def test_answers_of_anonymous_surveys(client, survey, log_events):
    """ The answers of an anonymous survey are stored for the totals of the professor, but the
    activity log does not keep them, so they cannot be told from it """
    assert survey
    response = answer_survey(client, 'stress', { 'stress': 'Much' })
    assert response.status_code == 200
    assert 'data-status="answered"' in response.get_json()['html']
    assert stored_answers() == [('stress', 'stress', 1, '2', 0)]
    data = log_events('answer')[0]['data']
    assert data['question'] == 'stress' and 'values' not in data and 'scores' not in data

# Results ------------------------------------------------------------------------------------------

@needs_asciidoctor
def test_results_of_surveys(client, professor, make_user, survey):
    """ The professor sees the results of each survey below its questions: how many students
    answered each question, how many chose each option or category, and what each student
    answered, but only the totals of an anonymous survey, from ANONYMOUS_MIN_ANSWERS answers.
    Their own answers do not count, and students do not see the results """
    other = make_user('bob')
    support.enroll(app, other, survey)
    answer_all(client)
    assert 'survey_results' not in client.get(SURVEY_URL).text
    client.login(professor)
    answer_all(client, stress='Little')
    named, anonymous = results_html(client.get(SURVEY_URL).text)
    assert 'Results of the survey' in named and 'Results of the anonymous survey' in anonymous
    assert re.search(r'<code>pace</code>: 1 answer<', named)
    assert totals(named) == [[[0, 1, 0]], [[0, 1], [1, 0]], [[1, 0], [0, 1]]]
    assert re.search(r'<th scope="?row"?>a\. Arrays', named)
    students = re.findall(r'<tr><th scope="?row"?>(\w+)(?:</th>)?<td>(\w+)', named)
    assert students == [('Ann', '2026b00001')] * 3 and 'Prof' not in named
    assert re.search(r'<td>Much(</td>)?<td>Little', named)
    assert re.search(r'<td>Yes(</td>)?<td>No', named)
    assert f'shown from {ANONYMOUS_MIN_ANSWERS} answers' in anonymous and not totals(anonymous)
    assert '1 answer' in anonymous and NO_SECTION_CODE not in anonymous
    client.login(other)
    answer_all(client, stress='Little')
    client.login(professor)
    named, anonymous = results_html(client.get(SURVEY_URL).text)
    assert re.search(r'<code>pace</code>: 2 answers<', named)
    assert totals(named)[0] == [[0, 2, 0]] and 'Bob' in named
    assert totals(anonymous) == [[[1, 1]]] and 'shown from' not in anonymous
    for text in ('Ann', 'Bob', '2026b00001', 'student_answers'):
        assert text not in anonymous, text
    for language in ('en', 'es'):
        check_page(client, SURVEY_URL, headers={ 'Accept-Language': language })

# Warnings -----------------------------------------------------------------------------------------

SURVEY_MISTAKES = '''= Survey mistakes

[questions%survey%hide_answers,points=2]
****
[[right_option]]
A right option?

- (x) A
- ( ) B

[[right_category]]
A right category?

- ( ) A
- ( ) B

[items]
- (1) C

[[checked]]
A checked item?

- [x] A
- [ ] B

[[field]]
A field? number:[1]

[[good]]
A good one?

- ( ) A
- ( ) B
****

[questions%anonymous]
****
[[not_survey]]
Not a survey?

- (x) A
- ( ) B
****
'''

@needs_asciidoctor
def test_warnings_of_surveys(client, professor, course_repo):
    """ The questions of surveys with right answers or fields are left out with a warning for the
    professor, and so are the points, attempts, and hidden answers of a survey, and the anonymous
    option out of a survey """
    commit_page(course_repo, 'mistakes', SURVEY_MISTAKES)
    client.login(professor)
    page = client.get('/page/CI0112/mistakes').text
    expected = ['The bank of questions 1 is a survey: it has no points nor answers to hide',
        'The question right_option was left out: the questions of surveys have no right answers',
        'The question right_category was left out: the questions of surveys have no right',
        'The question checked was left out: the questions of surveys have no right answers',
        'The question field was left out: surveys have no fields',
        'The bank of questions 2: ignored the option anonymous, which only surveys take']
    for warning in expected:
        assert warning in page, warning
    assert question_html(page, 'good') and question_html(page, 'not_survey')
    assert re.search(r'id="?page_points"?[^>]*>0/1 points<', page)
