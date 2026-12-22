""" The fields that the entries of a course and of its sections in the catalog (the configuration
file of the root of a course repo) set for the problems inside them (#220): their precedence, their
checks and the warnings of the invalid ones for the professor, the default test case merged field
by field, the runs that send them to the backend, and the points of the course page. See "Fields
for the problems of a course" in design/readme.adoc """
import copy
import json

import pytest

import conftest
import support
import vyg
from test_courses import counted_points
from test_problems import run
from content.material_warnings import add_catalog_warnings
from courses.repo_course import parse_courses
from problems.problem_config import (INFO_FIELDS, INFO_TEST_FIELDS, PROBLEM_FIELDS, TEST_FIELDS,
    ProblemConfig)
from problems.problem_loader import ProblemLoader

app = conftest.app

# Most test cases that students may write in a problem
LIMIT = app.config['MAX_SOLUTION_TESTS']

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def course_entry(contents: list, **fields) -> dict:
    """ Return the entry of a course in the catalog of a repo """
    return { 'type': 'course', 'name': 'CI0112', 'contents': contents, **fields }

# Catalog ------------------------------------------------------------------------------------------

def defaults_catalog(**fields) -> dict:
    """ Return a catalog whose course, its section, and an inner section set fields for their
    problems: sum takes them all, own sets max_duration and tools in its entry, and top is only
    in the course. fields replace the ones of the course """
    return { 'c': course_entry([
        { 'type': 'problem', 'folder': 'top' },
        { 'type': 'section', 'folder': 'threads', 'tools': ['helgrind', 'lint'], 'min_threads': 2,
            'tests': { 'default': { 'hidden': True } }, 'contents': [
                { 'type': '_section', 'folder': 'inner', 'max_duration': 3,
                    'must_contain': ['pthread_create'], 'contents': [
                        { 'type': 'problem', 'folder': 'sum' },
                        { 'type': 'problem', 'folder': 'own', 'max_duration': 4, 'tools': '' },
                    ] },
            ] },
        ], **{ 'tools': 'lint', 'max_duration': 1.5, 'max_solution_tests': 5,
            'tests': { 'default': { 'points': 10 } }, **fields }) }

def test_inherited_fields_are_fields_of_problems():
    """ The fields that a course or section sets for its problems are fields of the configuration
    file of a problem and of its test cases, which check them (check_defaults()), and not the ones
    of their information """
    assert set(vyg.INHERITED_FIELDS) <= set(PROBLEM_FIELDS)
    assert set(vyg.INHERITED_TEST_FIELDS) <= set(TEST_FIELDS) - set(INFO_TEST_FIELDS)
    assert not set(vyg.INHERITED_FIELDS) & set(INFO_FIELDS)

def test_problems_take_the_fields_of_their_course_and_sections():
    """ The entries of a course and of its sections set fields for the problems inside them, the
    nearest one first: a section replaces the values of its course, a list replaces the inherited
    one whole, the entry of a problem replaces them, also with an empty value, and the fields of
    tests.default are merged field by field """
    courses, invalid = parse_courses(defaults_catalog(), '/repo')
    assert invalid == 0 and not courses['CI0112'].get_warnings()
    top, total, own = (courses['CI0112'].find_symbol(name) for name in ('top', 'sum', 'own'))
    assert (top.tools, top.max_duration, top.min_threads, top.max_solution_tests) == (
        'lint', 1.5, 0, 5)
    assert top.default_test() == { 'points': 10 }
    assert (total.tools, total.max_duration, total.min_threads, total.must_contain) == (
        'helgrind lint', 3, 2, ['pthread_create'])
    assert total.default_test() == { 'points': 10, 'hidden': True }
    assert (own.tools, own.max_duration) == ('', 4)
    assert total.is_inherited('tools') and not own.is_inherited('tools')
    assert not total.is_inherited('title') and not total.is_inherited('min_duration')
    # Each problem has its own copy of the inherited lists
    total.must_contain.append('pthread_join')
    assert own.must_contain == ['pthread_create']
    # The configuration file of a problem replaces them too, also with an empty value
    total.merge(ProblemConfig(None).interpret({ 'tools': [], 'max_duration': 5 }))
    assert (total.tools, total.max_duration, total.min_threads) == ('', 5, 2)
    assert not total.is_inherited('tools') and total.is_inherited('min_threads')
    # Two courses of a repo may share the folder of a problem, each one with its own fields
    catalog = defaults_catalog()
    catalog['d'] = course_entry([{ 'type': 'problem', 'folder': 'top' }], name='CI0113',
        tools='asan')
    courses, _ = parse_courses(catalog, '/repo')
    assert [courses[name].find_symbol('top').tools for name in ('CI0112', 'CI0113')] == [
        'lint', 'asan']

def test_invalid_fields_of_courses_and_sections_for_their_problems():
    """ The fields that a course or section sets for its problems are checked as the ones of the
    configuration file of a problem: invalid ones are skipped with a warning in the course or
    section, which the problems inside it get, from the course """
    catalog = defaults_catalog(tools=3, max_solution_tests=-1, min_threads='stdin',
        tests={ 'default': { 'points': 'ten', 'hidden': True, 'stdin': '1' }, '004': {} })
    catalog['c']['contents'][1].update(max_duration='long', tests=[{ 'stdin': '1' }])
    courses, invalid = parse_courses(catalog, '/repo')
    assert invalid == 0
    course_material = courses['CI0112']
    section = course_material.contents[1]
    assert course_material.get_warnings() == [
        ('invalid_default_tests', { 'material': 'CI0112' }),
        ('invalid_default', { 'material': 'CI0112', 'field': 'tools', 'kind': 'words' }),
        ('invalid_default', { 'material': 'CI0112', 'field': 'max_solution_tests',
            'kind': 'count' }),
        ('invalid_default', { 'material': 'CI0112', 'field': 'tests.default.points',
            'kind': 'points' }),
    ]
    assert section.get_warnings() == [
        ('invalid_default', { 'material': 'threads', 'field': 'tests', 'kind': 'default_tests' }),
        ('invalid_default', { 'material': 'threads', 'field': 'max_duration', 'kind': 'number' }),
    ]
    total = course_material.find_symbol('sum')
    assert (total.tools, total.max_duration, total.min_threads, total.max_solution_tests) == (
        'helgrind lint', 3, 2, None)
    assert course_material.find_symbol('top').tools == ''
    assert total.default_test() == { 'hidden': True }
    assert course_material.find_symbol('top').min_threads == 'stdin'
    add_catalog_warnings(total)
    assert total.get_warnings() == course_material.get_warnings() + section.get_warnings()

def test_inherited_solution_tests_are_adjusted_without_warnings():
    """ The fields of the test cases of users that a problem inherits from its course are meant
    for many problems, so the ones that it cannot use are adjusted without warnings, and its own
    ones still get them. The points of each required one are the ones of the inherited default
    test case """
    courses, _ = parse_courses({ 'c': course_entry([{ 'type': 'problem', 'folder': 'sum' },
        { 'type': 'problem', 'folder': 'own', 'min_solution_tests': 2 }],
        min_solution_tests=3, max_solution_tests=LIMIT + 1, tests={ 'default': { 'points': 4 } })
        }, '/repo')
    for name, expected, codes in (('sum', (0, LIMIT, 4), []),
            ('own', (0, LIMIT, 4), ['solution_tests_without_tests'])):
        problem = courses['CI0112'].find_symbol(name)
        config = ProblemConfig(None, problem.default_test())
        with app.app_context():
            ProblemLoader.choose_solution_tests(problem, config, False)
        assert (problem.min_solution_tests, problem.max_solution_tests,
            problem.solution_test_points) == expected
        assert [code for code, _ in config.warnings] == codes

def test_inherited_default_test_case():
    """ The default test case of the configuration file of a problem replaces the inherited one
    field by field, and the keys of test cases replace both """
    config = ProblemConfig(None, { 'points': 10, 'hidden': True })
    config.interpret({ 'tests': { 'default': { 'points': 2 }, '3': { 'hidden': False } } })
    assert config.test_fields('001') == { 'points': 2, 'hidden': True }
    assert config.test_fields('003') == { 'points': 2, 'hidden': False }
    assert ProblemConfig(None, { 'points': 10 }).test_fields('001') == { 'points': 10 }

# Pages --------------------------------------------------------------------------------------------

def commit_defaults(course_repo, course: dict, section: dict):
    """ Commit the sample catalog with the given fields for the problems of the course and of its
    section """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1'].update(course)
    catalog['progra1']['contents'][0].update(section)
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })

def test_fields_of_the_course_and_sections_for_their_problems(teaching, backend, course_repo):
    """ The course and its sections set fields for their problems in the catalog, which runs send
    to the backend, and the default test case of the configuration file of a problem replaces the
    inherited one field by field: the second test case of sum sets its own points """
    commit_defaults(course_repo, { 'max_duration': 3, 'tools': ['lint'],
        'tests': { 'default': { 'points': 10 } } }, { 'allow_indeterminism': 'lines',
        'tests': { 'default': { 'hidden': True } } })
    assert run(teaching).status_code == 200
    problem = backend.submissions[0]['problem']
    assert (problem['max_duration'], problem['tools'], problem['allow_indeterminism']) == (
        3, 'lint', 'lines')
    assert [(test['points'], test.get('hidden')) for test in problem['tests']] == [(10, True),
        (2, True)]

def test_warnings_of_the_fields_for_problems(client, professor, admin, course_repo):
    """ The fields of the catalog that a course or section sets for its problems are checked:
    the invalid ones are skipped, and the problem pages tell only the professor who owns the
    repo """
    commit_defaults(course_repo, { 'max_duration': 'long' }, { 'tests': { '004': {} } })
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    assert 'ignored the field max_duration of CI0112 for its problems' in page
    assert 'ignored the fields of tests of intro other than default' in page
    client.login(admin)
    page = client.get('/problem/CI0112/sum')
    assert page.status_code == 200 and 'ignored the field max_duration' not in page.text

# A bank of questions, whose question gives 3 points
BANK = """[questions,points=3]
****
[[cursor]]
How many cursors has a file?

- (x) One
- ( ) Two
****
"""

def weighted_catalog(course_repo, sum_weight, cursors_weight, files: dict = None):
    """ Commit the sample catalog with the given weights of the entries of the problem sum and of
    its page, and the given files """
    catalog = copy.deepcopy(support.SAMPLE_CATALOG)
    contents = catalog['progra1']['contents'][0]['contents']
    contents[0]['weight'], contents[3]['weight'] = sum_weight, cursors_weight
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), **(files or {}) })

def test_weights_of_the_materials(client, professor, course_repo):
    """ A material weighs the weight of its entry in the catalog, which the one of the
    configuration file of a problem replaces, or else its points, and nothing without points; the
    course page shows the weights only in a course that gives some """
    client.login(professor)
    assert support.cells(client.get('/course/CI0112'), 'weight') == []
    questions = support.SAMPLE_FILES['intro/_lessons/cursors.adoc']
    weighted_catalog(course_repo, 6, 5)
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '3', '0', '1', '', '0/4']
    # The page has no questions, so it weighs nothing
    assert support.cells(page, 'weight') == ['', '6', '0', '1', '', '']
    weighted_catalog(course_repo, 6, 5, { 'intro/sum/vygoj.json': json.dumps({ 'weight': 0.5 }),
        'intro/_lessons/cursors.adoc': f'{questions}\n{BANK}' })
    page = client.get('/course/CI0112')
    assert support.cells(page, 'weight') == ['', '0.5', '0', '1', '5', '']

@pytest.mark.parametrize('weight', [-1, 1001, '2', True, None, [1]])
def test_invalid_weights_of_the_catalog(client, professor, course_repo, weight):
    """ A weight that is not a number from 0 to 1000 is ignored with a warning for the professor
    in the problem and in the page, which weigh their points """
    weighted_catalog(course_repo, weight, weight)
    client.login(professor)
    assert support.cells(client.get('/course/CI0112'), 'weight') == []
    for url, name in (('/problem/CI0112/sum', 'sum'), ('/page/CI0112/cursors',
            '_lessons/cursors.adoc')):
        assert (f'ignored the field weight of {name}, which must be a number from 0 to 1000'
            in client.get(url).text), url

def test_points_with_the_fields_of_the_course(client, professor, course_repo):
    """ The course page counts the points of the problems with the fields that their course sets
    for them, as their pages load them: 10 points for each test case and for each one that
    students must write (one), which echo, without test cases, ignores without a warning """
    commit_defaults(course_repo, { 'min_solution_tests': 1,
        'tests': { 'default': { 'points': 10 } } }, {})
    client.login(professor)
    page = client.get('/course/CI0112')
    assert support.cells(page, 'points') == ['', '22', '0', '20', '', '0/42']
    points, loaded = counted_points()
    assert points == { **{ problem.name: problem.calculate_total_points()
        for problem in loaded }, 'cursors': 0 }
    assert not any(problem.get_warnings() for problem in loaded)
