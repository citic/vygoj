""" Problems that are not finished, with status: draft in their configuration file or in their entry
of the catalog (#209): the students of a section do not see them nor run them, while the professor
of the course and administrators do, and they do not count in the points nor the progress of the
course. See "Drafts" in design/readme.adoc """
import copy
import json
import re

import pytest

import conftest
import support
from test_courses import SECTION, store_grade
from test_problems import age_runs, fetch, run, runs
from courses.material_points import material_value

app = conftest.app
DRAFT = json.dumps({ 'status': 'draft' })
# The problem echo of the sample course is a draft
DRAFT_ECHO = { 'intro/echo/info.json': DRAFT }
# The problem picture, which has an image and points, is a draft
DRAFT_PICTURE = { 'intro/picture/info.json': DRAFT }

def catalog_status(problem: int, status) -> dict:
    """ Return the files of the sample catalog with the status in the entry of a problem of its
    section, by its position """
    catalog = copy.deepcopy(support.SAMPLE_CATALOG)
    catalog['progra1']['contents'][0]['contents'][problem]['status'] = status
    return { 'vygoj.json': json.dumps(catalog) }

def study(client, student) -> int:
    """ Enroll the student in a new section of the last version of the sample course, logged in.
    Return the id of the section """
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    return section_id

def names(response) -> list:
    """ Return the problems and pages of the contents of a course page, as their rows show them """
    return re.findall(r'<a href="?/(?:problem|page)/[^>]*>([^<]*)</a>', response.text)

@pytest.mark.parametrize('files', [DRAFT_ECHO, catalog_status(1, 'draft')])
def test_contents_of_a_student(client, student, course_repo, files):
    """ The contents of the course leave out a draft, of its configuration file or of its entry in
    the catalog, and the other materials keep the numbers that the professor sees """
    course_repo.commit(files)
    study(client, student)
    response = client.get('/course/CI0112')
    assert names(response) == ['1.1 Sum of two numbers', '1.3 Picture', '1.4 cursors']
    assert 'Echo' not in response.text and 'Draft' not in response.text

@pytest.mark.parametrize('username', ['professor', 'admin'])
def test_contents_of_the_professor(client, course_repo, request, username):
    """ The professor of the course and administrators see the draft with a mark, and they may open
    and run it """
    course_repo.commit(DRAFT_ECHO)
    client.login(request.getfixturevalue(username))
    response = client.get('/course/CI0112')
    assert '1.2 Echo' in names(response)
    assert re.findall(r'<small class="?draft"?[^>]*>([^<]*)</small>', response.text) == ['Draft']
    page = client.get('/problem/CI0112/echo')
    assert page.status_code == 200 and 'This problem is a draft' in page.text
    assert 'This problem is a draft' not in client.get('/problem/CI0112/sum').text
    assert fetch(client, 'echo')['status'] == 'draft' and 'status' not in fetch(client)

def test_professor_runs_a_draft(client, professor, course_repo, backend):
    """ The professor runs a draft as any other problem, to finish it. The backend does not get its
    status """
    assert backend
    course_repo.commit(DRAFT_PICTURE)
    client.login(professor)
    assert run(client, 'picture').status_code == 200
    assert len(runs()) == 1 and 'status' not in json.dumps(backend.submissions[0]['problem'])

def test_routes_of_a_student(client, student, course_repo, backend, log_events):
    """ Every route of a draft answers 404 to a student, who neither runs nor saves a solution """
    assert backend
    course_repo.commit(DRAFT_PICTURE)
    study(client, student)
    url = '/problem/CI0112/picture'
    for path in ('', '/info', '/files/img/a.png', '/versions?language=C',
            f'/versions/{"0" * 40}?language=C', '/tests'):
        assert client.get(url + path).status_code == 404, path
    for action in ('fetch_problem', 'lang_server', 'run', 'save'):
        response = client.post_json(url, { 'action': action, 'language': 'C',
            'files': { 'solution.c': 'int main() {}\n' } })
        assert response.status_code == 404, action
    assert not runs() and not backend.submissions and not log_events('run_new', 'save', 'info')

def test_links_between_materials(client, student, professor, course_repo):
    """ The links of a problem and of a page to the materials before and after them skip a draft
    for a student, and keep their numbers, but not for the professor """
    course_repo.commit(DRAFT_PICTURE)
    study(client, student)
    problem, page = '/problem/CI0112/echo', '/page/CI0112/cursors'
    assert '1.4 cursors' in client.get(problem).text
    assert '1.3 Picture' not in client.get(problem).text
    assert '1.2 Echo' in client.get(page).text and 'Picture' not in client.get(page).text
    client.login(professor)
    assert '1.3 Picture' in client.get(problem).text and '1.3 Picture' in client.get(page).text

def test_points_and_progress(client, student, professor, course_repo):
    """ A draft has no points and weighs nothing, for students and the professor, also with a
    weight of its own, and a grade earned before it was a draft counts again once it is ready """
    course_repo.commit({ 'intro/picture/info.json': json.dumps({ 'status': 'draft',
        'weight': 9 }) })
    section_id = study(client, student)
    store_grade(student, 'picture', 100)
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '3', '0', '', '0/3']
    client.login(professor)
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '3', '0', '', '', '0/3']
    assert support.cells(page, 'weight') == []
    # The page of the section leaves the draft out of the table of the exercises
    assert 'Picture' not in client.get(f'/section/{section_id}').text
    course_repo.commit({}, removed=('intro/picture/info.json',))
    client.post(f'/section/{section_id}/update')
    assert 'Picture' in client.get(f'/section/{section_id}').text
    client.login(student)
    assert support.cells(client.get('/course/CI0112'), 'points')[-1] == '1/4'

def test_value_of_a_draft():
    """ A draft has no points nor weight, whatever its test cases and its weight """
    assert material_value(3, 5, True) == (0, 0, True, (), '', False)

def test_loaded_draft(client, professor, course_repo):
    """ The contents tell a draft also when the worker loaded it before, with its files """
    course_repo.commit(DRAFT_PICTURE)
    client.login(professor)
    assert client.get('/problem/CI0112/picture').status_code == 200
    assert support.cells(client.get('/course/CI0112'), 'points')[-1] == '0/3'

def test_review_of_a_draft(client, student, professor, course_repo, backend):
    """ The review of a student shows the course as the student sees it: a problem that they
    solved is 404 after it became a draft in their section """
    assert backend
    section_id = study(client, student)
    assert run(client, 'picture').status_code == 200
    age_runs()
    url = f'/section/{section_id}/student/{student.id}/problem'
    client.login(professor)
    assert client.get(f'{url}/picture').status_code == 200
    course_repo.commit(DRAFT_PICTURE)
    # The section shows its version until its professor updates it
    assert client.get(f'{url}/picture').status_code == 200
    client.post(f'/section/{section_id}/update')
    assert client.get(f'{url}/picture').status_code == 404
    assert client.get(f'{url}/picture/tests').status_code == 404
    assert '1.3 Picture' not in client.get(f'{url}/echo').text

def test_drafts_of_a_section(client, professor, course_repo):
    """ The professor who chooses the repo of a section, or updates it, is told the drafts of the
    version that it takes, without a confirmation, and nothing if it has none """
    def warnings() -> list:
        """ Return the warnings of the next page, which shows them """
        messages = [text for category, text in client.flashes() if category == 'warning']
        client.get('/')
        return messages
    client.login(professor)
    for section_id, files in ((1, {}), (2, DRAFT_ECHO)):
        course_repo.commit({ 'new.txt': str(section_id), **files })
        assert not warnings()
        support.add_section(app, number=section_id)
        support.take_repo(app, section_id)
        assert client.post(f'/section/{section_id}', data={ **SECTION,
            'course_id': '1' }).status_code == 302
    assert warnings() == ['This version of CI0112 has a problem that is a draft, which the students'
        ' do not see: echo.']
    course_repo.commit(DRAFT_PICTURE)
    assert client.post('/section/1/update').status_code == 302
    assert warnings() == ['This version of CI0112 has 2 problems that are drafts, which the'
        ' students do not see: echo, picture.']

@pytest.mark.parametrize('status', ['Draft', 'ready', True, None, ['draft']])
def test_invalid_status(client, professor, course_repo, status):
    """ A status that is not draft is ignored with a warning for the professor, in the
    configuration file and in the catalog, so the problem is not a draft """
    course_repo.commit({ 'intro/echo/info.json': json.dumps({ 'status': status }),
        **catalog_status(2, status) })
    client.login(professor)
    assert 'class="draft"' not in client.get('/course/CI0112').text.replace('class=draft',
        'class="draft"')
    kind = 'must be "draft", or left out when the problem is finished'
    for problem in ('echo', 'picture'):
        text = client.get(f'/problem/CI0112/{problem}').text.replace('&#34;', '"')
        assert 'ignored the field status' in text and kind in text, problem
