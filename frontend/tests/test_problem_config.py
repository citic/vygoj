""" The configuration file of a problem folder (problems/problem_config.py): the fields that it
skips and the warnings that the professor gets, the fields that VygOJ does not have, the
information of the problem, and the evaluations where it was given and the courses that it suits
(#211). See "Problem configuration" in design/readme.adoc """
import html
import json
import math

import pytest

import conftest
import support
import vyg
from test_problems import fetch
from problems.problem_config import (IGNORED_FIELDS, MAX_INFO_ITEMS, MAX_INFO_TEXT_LENGTH,
    ProblemConfig)

app = conftest.app

def test_skips_invalid_values():
    """ Values of the wrong type are skipped with a warning, and the others are used """
    config = ProblemConfig(None)
    config.filename = 'vygoj.json'
    fields = config.interpret({ 'title': 'Sum', 'max_duration': 'long', 'min_duration': math.nan,
        'name': 'other', 'tools': ['helgrind', 'lint'], 'languages': ['c', 'rust'],
        'notes': ['ignored'], 'tests': { 'default': { 'points': 2 },
        '004': { 'hidden': True, 'points': 10**7 }, 'x': {}, '5': 'not an object' } })
    assert fields == { 'title': 'Sum', 'tools': 'helgrind lint' }
    assert config.languages == ['C']
    assert config.test_fields('4') == { 'points': 2, 'hidden': True }
    codes = sorted(code for code, _ in config.warnings)
    assert codes == ['fixed_field', 'invalid_field', 'invalid_field', 'invalid_test',
        'invalid_test_field', 'invalid_test_key', 'unknown_languages']

def test_unknown_fields():
    """ The fields that VygOJ does not have, e.g. maxDuration instead of max_duration, are ignored
    with a warning that names them all, and so are the ones of the test cases, each name once. The
    metadata and the fields that the judge will use have no warning (#46) """
    config = ProblemConfig(None)
    config.filename = 'info.yaml'
    fields = config.interpret({ 'title': 'Sum', 'maxDuration': 2, 'autors': ['Ada Lovelace'],
        **{ field: ['ignored'] for field in IGNORED_FIELDS },
        'tests': { 'default': { 'points': 2, 'descr': 'Two' }, '004': { 'descr': 'Four',
            'minThreads': 2 } } })
    assert fields == { 'title': 'Sum' }
    assert config.test_fields('4') == { 'points': 2 }
    assert config.warnings == [
        ('unknown_fields', { 'file': 'info.yaml', 'fields': 'maxDuration, autors' }),
        ('unknown_test_fields', { 'file': 'info.yaml', 'fields': 'descr, minThreads' })]

def test_many_unknown_fields():
    """ The warning of the unknown fields is bounded, whatever a file has """
    config = ProblemConfig(None)
    config.interpret({ f'{number:03}{"x" * 500}': number for number in range(500) })
    assert [code for code, _ in config.warnings] == ['unknown_fields']
    names = config.warnings[0][1]['fields'].split(', ')
    assert len(names) == MAX_INFO_ITEMS + 1 and names[-1] == '...'
    assert all(len(name) <= MAX_INFO_TEXT_LENGTH for name in names)

def test_list_of_tests():
    """ A list of complete test cases replaces the files of the tests folder """
    config = ProblemConfig(None)
    fields = config.interpret({ 'tests': [{ 'stdin': '1', 'stdout': '1', 'points': 3,
        'notes': 'ignored' }, 'not an object'] })
    assert fields == { 'tests': [{ 'stdin': '1', 'stdout': '1', 'points': 3 }] }

def test_information():
    """ The information of a problem and of its test cases is checked as the fields of the judge
    (#206): lists of up to 32 texts of up to 120 characters that are not blank, dates that exist,
    times as hours, minutes, and seconds, the three difficulties, and descriptions of up to 500
    characters """
    config = ProblemConfig(None)
    valid = { 'authors': ['Ada Lovelace', 'x' * 120], 'concepts': ['loops'] * 32,
        'creation_date': '2024-02-29', 'recommended_time': '1h 30m 0s',
        'average_time': '9999h 5m 59s' }
    fields = config.interpret({ **valid, 'tests': { 'default': { 'difficulty': 'hard',
        'description': 'd' * 500 } } })
    assert fields == valid and not config.warnings
    assert config.test_fields('1') == { 'difficulty': 'hard', 'description': 'd' * 500 }
    config = ProblemConfig(None)
    fields = config.interpret({ 'authors': 'Ada Lovelace', 'concepts': ['loops'] * 33,
        'creation_date': '2026-02-31', 'recommended_time': '90 minutes',
        'average_time': '10000h 0m 0s', 'tests': { 'default': { 'difficulty': 'trivial',
        'description': 'd' * 501 } } })
    assert not fields and not config.test_fields('1')
    assert [params['field'] for _, params in config.warnings] == ['authors', 'concepts',
        'creation_date', 'recommended_time', 'average_time', 'difficulty', 'description']
    for authors in (['x' * 121], ['  '], [3]):
        config = ProblemConfig(None)
        assert not config.interpret({ 'authors': authors }) and len(config.warnings) == 1

def test_solution_test_cases():
    """ The fields of the test cases of the users are integers from 0, and points more than 0.
    A problem keeps a most of 0 from its configuration file, which compares none of them, and
    reads a missing one as the limit of the judge (None). The file replaces the values of the
    problem with its own, also with 0, and keeps the ones that it does not set """
    config = ProblemConfig(None)
    assert config.interpret({ 'min_solution_tests': 2, 'max_solution_tests': 5,
        'solution_test_points': 0.5 }) == { 'min_solution_tests': 2, 'max_solution_tests': 5,
        'solution_test_points': 0.5 }
    assert not config.interpret({ 'min_solution_tests': -1, 'max_solution_tests': -1,
        'solution_test_points': 0 })
    assert [params['kind'] for _, params in config.warnings] == ['count', 'count',
        'positive_points']
    problem = vyg.Problem({ 'max_solution_tests': 5, 'min_threads': 2 }, None)
    problem.merge(config.interpret({ 'max_solution_tests': 0, 'min_threads': 0 }))
    assert (problem.max_solution_tests, problem.min_threads) == (0, 0)
    problem.merge({})
    assert problem.max_solution_tests == 0
    assert vyg.Problem({}, None).max_solution_tests is None

def test_unknown_fields_in_the_problem_page(client, professor, course_repo):
    """ The page of a problem tells its professor the fields of its configuration file and of its
    test cases that VygOJ does not have, but not its metadata """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'maxDuration': 2,
        'notes': ['Review'], 'tests': { 'default': { 'descr': 'Two numbers' } } }) })
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    warnings = page.split('config_warnings')[1].split('</aside>')[0]
    assert 'ignored the fields maxDuration, which VygOJ' in warnings
    assert 'ignored the fields descr of its test cases' in warnings
    assert 'notes' not in warnings

# Evaluations where a problem was given, and courses that it suits (#211) --------------------------

GIVEN = 'This problem was already given in'
OTHER_COURSES = 'This problem is recommended for other courses'

def use(course_repo, **fields):
    """ Set the fields of the configuration file of the problem sum of the sample course """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps(fields) })

def test_usage():
    """ The evaluations and courses of a problem are lists of texts, as its authors, which stay out
    of its fields, which the students get. A wrong value is skipped with a warning """
    config = ProblemConfig(None)
    usage = { 'courses': ['progra2', 'CI0117'], 'exposed': ['Progra1-26b-Exam01'] }
    assert config.interpret({ 'title': 'Sum', **usage }) == { 'title': 'Sum' }
    assert config.usage == usage and not config.warnings
    config = ProblemConfig(None)
    assert not config.interpret({ 'courses': 'progra2', 'exposed': ['Exam'] * 33 })
    assert not config.usage
    assert [(code, params['field'], params['kind']) for code, params in config.warnings] == [
        ('invalid_field', 'courses', 'names'), ('invalid_field', 'exposed', 'names')]

def test_warns_about_the_evaluations_of_a_problem(client, professor, course_repo):
    """ The page of a problem tells its professor the evaluations where it was given, escaped, and
    a problem without them has no warning """
    use(course_repo, exposed=['Progra1-26b-Exam01', '<b>Exam02</b>'])
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    assert f'{GIVEN} Progra1-26b-Exam01, <b>Exam02</b>, so students' in html.unescape(page)
    assert '<b>Exam02' not in page and OTHER_COURSES not in page
    use(course_repo, exposed=[])
    assert 'config_warnings' not in client.get('/problem/CI0112/sum').text

@pytest.mark.parametrize('courses, warned', [
    (['algorithms', '<i>CI0116</i>'], True), (['progra1'], False), (['CI0116', ' ci0112 '], False),
    (['PROGRA1'], False), (['progra'], True), ([], False)])
def test_warns_about_a_course_that_the_problem_does_not_list(client, professor, course_repo,
        courses, warned):
    """ The page of a problem that lists the courses that it suits tells the professor of another
    one, which is in the list by its key in the catalog or its name, in any case. An empty list
    suits every course """
    use(course_repo, courses=courses)
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    assert (OTHER_COURSES in page) == warned == ('config_warnings' in page)
    assert '<i>CI0116' not in page
    if warned:
        assert 'add progra1 to the field courses of vygoj.json' in page

def test_only_the_professor_sees_the_usage_of_a_problem(client, student, admin, course_repo):
    """ Neither the students nor the administrators get the evaluations and courses of a problem,
    in its page, its information, nor its data """
    use(course_repo, exposed=['Exam01'], courses=['algorithms'])
    support.enroll(app, student, support.add_section(app, year=2026, term='II', number=2))
    for user in (student, admin):
        client.login(user)
        texts = [client.get('/problem/CI0112/sum').text,
            client.get('/problem/CI0112/sum/info').text, json.dumps(fetch(client))]
        assert 'Sum of two numbers' in texts[0]
        assert not any(word in text for text in texts for word in ('Exam01', 'algorithms'))
