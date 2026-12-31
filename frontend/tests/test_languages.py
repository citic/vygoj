""" The programming languages of the problems (#210): every language of VygOJ, unless the course
(its entries in the catalog) or the configuration file of the problem restrict them, or the ones
that both have. A problem that has none in common with its course is kept from the students as a
draft, and its professor is told why. See "Languages of a problem" in design/readme.adoc """
import copy
import json
import re

import pytest

import conftest
import support
import vyg
from test_courses import SECTION
from test_problems import age_runs, fetch, run
from test_work_in_both_sections import notice, take_both
from courses.repo_course import parse_courses

app = conftest.app
ALL = list(vyg.LANGUAGE_EXTENSIONS.values())
MARK = 'No common language'
MESSAGE = 'without languages in common with the course, which the students do not see: '

def catalog(course=None, problem=None) -> dict:
    """ Return the sample catalog whose course and problem sum, in its first section, have the given
    languages, or none """
    content = copy.deepcopy(support.SAMPLE_CATALOG)
    entry = content['progra1']
    for material, languages in ((entry, course), (entry['contents'][0]['contents'][0], problem)):
        material.pop('languages', None)
        if languages is not None:
            material['languages'] = languages
    return content

def files(course=None, problem=None, own=None) -> dict:
    """ Return the files of the sample course with the languages of the course, of the entry of the
    problem sum, and of its configuration file, or without them """
    config = json.loads(support.SAMPLE_FILES['intro/sum/vygoj.json'])
    if own is not None:
        config['languages'] = own
    return { 'vygoj.json': json.dumps(catalog(course, problem)),
        'intro/sum/vygoj.json': json.dumps(config) }

# The course asks for Java, and the problem sum has test cases for C++
CONFLICT = files(['java'], own=['cpp'])

def marks(response) -> list:
    """ Return the marks of the drafts in the contents of a course page """
    return re.findall(r'<small class="?draft"?[^>]*>([^<]*)</small>', response.text)

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

@pytest.mark.parametrize('case', [
    # Nobody restricts them, though the problem has initial code only for C
    ({}, ALL),
    ({ 'own': [] }, ALL),
    # Only the problem, or only the course
    ({ 'own': ['py', 'c'] }, ['Python', 'C']),
    ({ 'course': ['java', 'py'] }, ['Java', 'Python']),
    # Both: the ones in common, in the order of the course
    ({ 'course': ['java', 'py', 'c'], 'own': ['c', 'C++', 'python'] }, ['Python', 'C']),
    # The entry of the problem replaces the languages of its course
    ({ 'course': ['java'], 'problem': ['cpp'] }, ['C++']),
    ({ 'course': ['java'], 'problem': ['cpp'], 'own': ['cpp', 'c'] }, ['C++']),
    # None in common: the ones of the problem, for its professor
    ({ 'course': ['java'], 'own': ['cpp', 'c'] }, ['C++', 'C']),
    # The names that VygOJ does not have restrict nothing
    ({ 'own': ['rust'] }, ALL),
])
def test_languages_of_a_problem(teaching, course_repo, case):
    """ A problem has every language that its course and its configuration file allow """
    languages, expected = case
    course_repo.commit(files(**languages))
    problem = fetch(teaching)
    assert problem['languages'] == expected
    # Each language has initial code, the default one if the problem has none
    assert set(problem['initial_code_for']) == set(expected)

def test_runs_in_every_language(teaching, course_repo, backend):
    """ The runs of a problem that nobody restricts are saved in each language that VygOJ runs """
    course_repo.commit(files())
    languages = fetch(teaching, 'echo')['languages']
    assert languages == ALL and set(languages) <= set(vyg.SOLUTION_EXTENSIONS)
    for language in languages:
        extension = vyg.EXTENSION_LANGUAGES[language]
        for code in ('// first', '// second'):
            age_runs()
            response = run(teaching, 'echo', language, { f'main.{extension}': code })
            assert response.status_code == 200, (language, response.text)
    assert backend.submissions

def test_conflict_for_the_students(client, student, professor, course_repo, backend, # pylint: disable=too-many-arguments,too-many-positional-arguments
        log_events):
    """ The students of a section neither see nor run a problem whose languages are not the ones
    of the course, until its professor fixes it and updates the section """
    course_repo.commit(CONFLICT)
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    page = client.get('/course/CI0112')
    assert 'Sum of two numbers' not in page.text and '1.2 Echo' in page.text
    assert not marks(page) and MARK not in page.text
    # Only the points of the problem picture
    assert support.cells(page, 'points')[-1] == '0/1'
    for path in ('', '/info', '/tests'):
        assert client.get(f'/problem/CI0112/sum{path}').status_code == 404, path
    for language in ('C++', 'Java'):
        assert run(client, language=language).status_code == 404
    assert not backend.submissions and not log_events('run_new')
    # The problem works in Java too
    course_repo.commit(files(['java'], own=['cpp', 'java']))
    client.login(professor)
    assert client.post(f'/section/{section_id}/update').status_code == 302
    client.login(student)
    assert fetch(client)['languages'] == ['Java']
    assert support.cells(client.get('/course/CI0112'), 'points')[-1] == '0/4'

def test_conflict_for_the_professor(teaching, course_repo, backend):
    """ The professor sees a mark in the contents, the reason in the page of the problem, and runs
    it in its languages """
    course_repo.commit(CONFLICT)
    assert marks(teaching.get('/course/CI0112')) == [MARK]
    page = teaching.get('/problem/CI0112/sum').text
    assert 'its languages (C++) and the ones of the course (Java) have none in common' in page
    assert 'This problem is a draft' not in page
    assert run(teaching, language='C++', files={ 'solution.cpp': 'int main() {}\n' }
        ).status_code == 200
    assert backend.submissions[0]['problem']['languages'] == ['C++']
    assert run(teaching, language='Java').status_code == 400
    # Also in the contents of a worker that loaded the problem before
    assert marks(teaching.get('/course/CI0112')) == [MARK]
    course_repo.commit(files(['java'], problem=['cpp'], own=['cpp']))
    assert not marks(teaching.get('/course/CI0112'))
    assert 'none in common' not in teaching.get('/problem/CI0112/sum').text

def test_conflict_for_an_administrator(client, admin, course_repo):
    """ An administrator sees the problem as a draft, without the reason, which is for its
    professor """
    course_repo.commit(CONFLICT)
    client.login(admin)
    page = client.get('/course/CI0112')
    assert marks(page) == ['Draft'] and MARK not in page.text
    page = client.get('/problem/CI0112/sum').text
    assert 'The students of the sections do not see this problem.' in page
    assert 'none in common' not in page

def test_draft_with_a_conflict(teaching, course_repo):
    """ A draft whose languages are not the ones of the course tells both in its page """
    contents = files(['java'], own=['cpp'])
    config = { **json.loads(contents['intro/sum/vygoj.json']), 'status': 'draft' }
    course_repo.commit({ **contents, 'intro/sum/vygoj.json': json.dumps(config) })
    page = teaching.get('/problem/CI0112/sum').text
    assert 'This problem is a draft' in page and 'none in common' in page
    assert marks(teaching.get('/course/CI0112')) == [MARK]

def test_conflict_in_the_other_section(client, student, course_repo):
    """ What a student solves in a section does not count in the other one where the problem has no
    languages of the course, which reads as a version without it """
    opened, _ = take_both(client, student, course_repo, CONFLICT)
    client.post(f'/section/{opened}/enter')
    conflict = notice(client)
    assert conflict and 'also counts' not in conflict and 'language' not in conflict

def test_message_of_the_sections(teaching, course_repo):
    """ The professor who chooses the repo of a section, or updates it, is told the problems that
    its students do not see for their languages, apart from the drafts """
    def warnings() -> list:
        """ Return the warnings of the next page, which shows them """
        messages = [text for category, text in teaching.flashes() if category == 'warning']
        teaching.get('/')
        return messages
    for section_id, contents in ((1, {}), (2, CONFLICT)):
        course_repo.commit({ 'new.txt': str(section_id), **contents })
        assert not warnings()
        support.add_section(app, number=section_id)
        support.take_repo(app, section_id)
        assert teaching.post(f'/section/{section_id}', data={ **SECTION,
            'course_id': '1' }).status_code == 302
    assert warnings() == [f'This version of CI0112 has a problem {MESSAGE}sum.']
    course_repo.commit({ 'intro/echo/info.json': json.dumps({ 'status': 'draft' }),
        'intro/picture/info.json': json.dumps({ 'languages': ['c'] }) })
    assert teaching.post('/section/1/update').status_code == 302
    assert warnings() == ['This version of CI0112 has a problem that is a draft, which the students'
        ' do not see: echo.', f'This version of CI0112 has 2 problems {MESSAGE}sum, picture.']

def test_invalid_languages_of_the_catalog():
    """ The languages of the entries of a course, its sections, and its problems that are not a list
    of texts are removed, and the names that VygOJ does not have ignored, with a warning """
    content = catalog(['jav', 'c'], problem=None)
    section = content['progra1']['contents'][0]
    section['languages'] = 'java'
    section['contents'][0]['languages'] = None
    section['contents'][1]['languages'] = ['rust', 'go']
    courses, invalid = parse_courses(content, '/repo')
    assert invalid == 0
    course = courses['CI0112']
    def found(name: str) -> tuple:
        """ Return the languages and the warnings of a material of the course """
        material = course.find_symbol(name) if name else course
        return material.languages, material.get_warnings()
    assert found('') == (['C'], [('unknown_entry_languages', { 'material': 'CI0112',
        'languages': 'jav' })])
    assert found('intro') == (['C'], [('invalid_default', { 'material': 'intro',
        'field': 'languages', 'kind': 'texts' })])
    assert found('sum') == (['C'], [('invalid_entry_field', { 'material': 'sum',
        'field': 'languages', 'kind': 'texts' })])
    assert found('echo') == (['C'], [('unknown_entry_languages', { 'material': 'echo',
        'languages': 'rust, go' })])
    assert found('picture') == (['C'], [])

def test_warning_of_the_catalog(client, professor, student, course_repo):
    """ The problems of a course tell its professor, and nobody else, the names of its languages
    that VygOJ does not have, which would enable all of them """
    course_repo.commit(files(['jav']))
    client.login(professor)
    warning = 'ignored the languages jav of CI0112, which VygOJ does not have'
    assert warning in client.get('/problem/CI0112/sum').text
    assert fetch(client)['languages'] == ALL
    support.enroll(app, student, support.add_section(app))
    client.login(student)
    assert warning not in client.get('/problem/CI0112/sum').text
