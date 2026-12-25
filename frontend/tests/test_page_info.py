""" The information of a page of a course for the side panel of the course contents: the HTML
fragment of /page/<course>/<page>/info with its concepts, points, and number of questions, and who
gets it (src/pages/page_info.py). The panel in a browser is in browser/test_side_panel.py, and the
one of the problems in test_problem_info.py """
import html
import json
import re

import pytest

import conftest
import support
from test_material_dates import FUTURE, commit_dates
from test_page_questions import QUIZ, commit_page, needs_asciidoctor
from test_page_surveys import SURVEY

app = conftest.app
FACTS = ('concepts', 'points', 'questions', 'survey_questions')

def facts(response) -> dict:
    """ Return the facts of the information of a page that it shows, {class: text} """
    assert response.status_code == 200 and response.mimetype == 'text/html'
    shown = { name: support.cells(response, name, 'dd') for name in FACTS }
    return { name: texts[0] for name, texts in shown.items() if texts }

def panel_title(response) -> str:
    """ Return the title that the fragment gives to the side panel """
    return re.search(r'data-panel-title="([^"]*)"', response.text)[1]

@needs_asciidoctor
def test_page_information(client, professor, course_repo, log_events):
    """ The information of a page is a fragment of HTML with its concepts, its points, and the
    questions that each student gets, not all the ones of its banks, with the ones of surveys
    apart, and never their texts. Opening it is an info event """
    survey = SURVEY.partition('\n')[2]
    commit_page(course_repo, 'quiz', QUIZ.replace('= Quiz\n',
        '= Quiz <b>\n:concepts: cursor, seeking\n', 1) + survey)
    client.login(professor)
    response = client.get('/page/CI0112/quiz/info')
    # Two questions of 2 points, and one of the two questions of 1 point. The icon of the warning:
    # the concept map of the sample course lacks the second concept
    assert facts(response) == { 'concepts': 'warning Cursor, seeking', 'points': '5',
        'questions': '3', 'survey_questions': '4' }
    title = re.search('<h3>(.*?)</h3>', response.text)[1]
    assert html.unescape(title) == 'Quiz <b>' and '<b>' not in response.text
    assert '<html' not in response.text
    assert panel_title(response) == 'Page information'
    assert not re.search('cursors may a file|rewind|feedback|Thanks', response.text)
    assert [(event['material'], event['type'], event['section_code'])
        for event in log_events('info')] == [('quiz', 'page', '0000x00000')]

def test_page_without_information(client, professor, course_repo):
    """ A page without concepts nor questions says so, and the title tells what it plays, in the
    language of the user """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    contents = catalog['progra1']['contents'][0]['contents']
    contents += [{ 'type': 'page', 'file': '_lessons/text.md', 'title': 'A <text>' },
        { 'type': 'page', 'file': '_lessons/talk.md', 'concepts': ['output'] }]
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), 'intro/_lessons/text.md': 'Text\n',
        'intro/_lessons/talk.md': '# Talk\n\n<audio src="talk.mp3"></audio>\n',
        'intro/_lessons/talk.mp3': 'fake audio' })
    client.login(professor)
    response = client.get('/page/CI0112/text/info')
    assert facts(response) == {} and 'This page has no information yet.' in response.text
    assert '<text>' not in response.text and panel_title(response) == 'Page information'
    response = client.get('/page/CI0112/talk/info', headers={ 'Accept-Language': 'es' })
    assert facts(response) == { 'concepts': 'Output' }
    assert panel_title(response) == 'Información del audio'

def test_page_information_of_others(client, student, course_repo):
    """ Only the users who see a page get its information: others and visitors get 404, as for
    pages that do not exist, and for problems """
    assert course_repo
    assert client.get('/page/CI0112/cursors/info').status_code == 404
    client.login(student)
    assert client.get('/page/CI0112/cursors/info').status_code == 404
    support.enroll(app, student, support.add_section(app))
    assert client.get('/page/CI0112/cursors/info').status_code == 200
    for name in ('missing', 'sum', 'intro'):
        assert client.get(f'/page/CI0112/{name}/info').status_code == 404

@pytest.mark.usefixtures('professor')
def test_information_of_an_unopened_page(client, student, course_repo, log_events):
    """ The students get no information of a page that has not opened """
    commit_dates(course_repo, { 'cursors': { 'start': 3 } })
    support.enroll(app, student, support.add_section(app, **FUTURE))
    client.login(student)
    assert client.get('/page/CI0112/cursors/info').status_code == 403
    assert not log_events('info')
