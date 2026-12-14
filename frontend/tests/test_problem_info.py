""" The information of a problem for the side panel of the problem page and of the course contents
(#206): the HTML fragment of /problem/<course>/<problem>/info with its facts and test cases, who
gets it, its values checked and escaped, and the backend, which never gets it. The panel in a
browser is in browser/test_side_panel.py. See "Information of problems" in design/readme.adoc """
import json
import re

import pytest

import conftest
import support
from test_problems import run

app = conftest.app

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

# Configuration of the problem sum with its information (#206): its second test case is hidden
INFO = { 'authors': ['Ada Lovelace', '<b>Grace</b>'], 'concepts': ['sums', 'input'],
    'creation_date': '2026-12-05', 'recommended_time': '0h 30m 0s',
    'average_time': '0h 45m 0s', 'minSolutionTests': 1, 'solutionTestPoints': 2,
    'tests': { 'default': { 'difficulty': 'easy' }, '002': { 'hidden': True, 'points': 4,
        'difficulty': 'hard', 'description': 'Large <numbers>' } } }

def shares(page: str) -> list:
    """ Return the shares of the most points of the bars of the information of a problem """
    return re.findall(r'data-share="?([\d.]+)', page)

def test_problem_information(teaching, course_repo, log_events):
    """ The information of a problem is a fragment of HTML for the side panel, with its facts
    escaped, and a row per test case, and one for the ones that students must write, with the
    share of the most points for their bars, their difficulty, and their description. Opening it is
    an info event """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps(INFO) })
    response = teaching.get('/problem/CI0112/sum/info')
    assert response.status_code == 200 and response.mimetype == 'text/html'
    page = response.text
    assert '<html' not in page and 'data-panel-title="Problem information"' in page
    assert support.cells(response, 'authors', 'dd') == ['Ada Lovelace, <b>Grace</b>']
    assert '<b>' not in page
    assert re.search(r'<time datetime="?2026-12-05"?>December 5, 2026</time>', page)
    assert support.cells(response, 'concepts', 'dd') == ['sums, input']
    assert support.cells(response, 'recommended_time', 'dd') == ['0h 30m 0s']
    assert support.cells(response, 'average_time', 'dd') == ['0h 45m 0s']
    assert support.cells(response, 'number', 'th')[1:] == ['1', '2 visibility_off', 'Yours: 1']
    assert support.cells(response, 'description') == ['', 'Large <numbers>', '']
    assert '<numbers>' not in page
    assert shares(page) == ['25', '100', '50']
    assert re.findall(r'<li data-difficulty="?(\w+)', page) == ['easy', 'hard']
    assert [event['material'] for event in log_events('info')] == ['sum']

def test_problem_information_without_descriptions(teaching):
    """ The table of test cases has a column of descriptions only when one has a description, and
    a problem without information nor test cases says so """
    page = teaching.get('/problem/CI0112/sum/info').text
    assert not re.search('class="?(description|legend|facts)', page)
    assert shares(page) == ['50', '100']
    page = teaching.get('/problem/CI0112/echo/info').text
    assert 'This problem has no information yet.' in page and '<table' not in page

def test_problem_information_skips_invalid_values(teaching, course_repo):
    """ Invalid information of the configuration file is skipped with warnings for the professor,
    and invalid values of the catalog of the course are not shown """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'authors': 'Ada',
        'creation_date': '2026-02-31', 'tests': { 'default': { 'difficulty': 'trivial' } } }) })
    page = teaching.get('/problem/CI0112/sum').text
    assert page.count('ignored the field') == 3
    page = teaching.get('/problem/CI0112/sum/info').text
    assert not re.search('class="?facts|data-difficulty', page)
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'].append({ 'type': 'problem', 'name': 'other',
        'folder': 'echo', 'authors': 'Ada', 'creation_date': 'yesterday',
        'tests': [{ 'stdout': '1', 'points': 'many', 'difficulty': 'trivial',
            'description': ['not', 'a', 'text'] }] })
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    response = teaching.get('/problem/CI0112/other/info')
    assert response.status_code == 200 and shares(response.text) == ['0']
    assert not re.search('class="?(facts|description)|data-difficulty', response.text)

def test_problem_information_of_others(client, student, course_repo):
    """ Only the users who see a problem get its information: others and visitors get 404, as for
    problems that do not exist, without the login page, which a fragment cannot be """
    assert course_repo
    assert client.get('/problem/CI0112/sum/info').status_code == 404
    client.login(student)
    assert client.get('/problem/CI0112/sum/info').status_code == 404
    support.enroll(app, student, support.add_section(app, year=2026, term='II', number=2))
    assert client.get('/problem/CI0112/sum/info').status_code == 200
    assert client.get('/problem/CI0112/missing/info').status_code == 404
    assert client.get('/problem/CI0112/intro/info').status_code == 404

def test_backend_gets_no_information(teaching, backend, course_repo):
    """ The information of the test cases stays in the frontend """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps(INFO) })
    assert run(teaching).status_code == 200
    problem = backend.submissions[0]['problem']
    assert not set(problem) & {'authors', 'concepts', 'creation_date', 'recommended_time',
        'average_time'}
    assert all('difficulty' not in test and 'description' not in test for test in problem['tests'])
