""" The schemas of tools/schemas/, which editors and the validators of course repos use, must agree
with the fields that the judge checks: the schema of the configuration file of a problem with
PROBLEM_FIELDS and TEST_FIELDS of problems/problem_config.py. The judge does not read the schemas
(see tools/schemas/readme.adoc) """
import ast
import json
import os

import jsonschema
import pytest

import conftest
import vyg
from problems.integer_ranges import MAX_LENGTH, IntegerRanges
from problems.problem_config import (DIFFICULTIES, MAX_DESCRIPTION_LENGTH, MAX_INFO_ITEMS,
    MAX_INFO_TEXT_LENGTH, PROBLEM_FIELDS, TEST_FIELDS)

ROOT_FOLDER = os.path.dirname(os.path.dirname(conftest.SOURCE_FOLDER))
PROBLEM_SCHEMA = os.path.join(ROOT_FOLDER, 'tools', 'schemas', 'problem.schema.json')
BACKEND_LANGUAGE = os.path.join(ROOT_FOLDER, 'backend', 'src', 'language.py')
# Descriptions of the fields that the judge ignores start with these texts: the metadata, which
# other tools use, and the fields that the judge will use, with their issue
IGNORED = ('Metadata:', 'Pending (')

def load_schema() -> dict:
    """ Return the schema of the configuration file of a problem """
    with open(PROBLEM_SCHEMA, encoding='utf-8') as file:
        return json.load(file)

SCHEMA = load_schema()
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)

def judge_fields(properties: dict) -> set:
    """ Return the names of the properties that are not metadata nor pending """
    return { name for name, value in properties.items()
        if not value.get('description', '').startswith(IGNORED) }

def backend_tools() -> set:
    """ Return the tools that the backend accepts: the keys of COMPILE_TOOLS and RUN_TOOLS of its
    language.py, and lint """
    with open(BACKEND_LANGUAGE, encoding='utf-8') as file:
        tree = ast.parse(file.read())
    tools = {'lint'}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in ('COMPILE_TOOLS', 'RUN_TOOLS')):
            tools.update(ast.literal_eval(node.value))
    return tools

def valid_problem(**fields) -> dict:
    """ Return a configuration of a problem with the required fields and the given ones """
    return { 'authors': ['Ada Lovelace'], 'concepts': ['loops'], 'creation_date': '2026-12-05',
        'languages': ['c', 'cpp'], **fields }

def test_schema_is_valid():
    """ The schema follows JSON Schema 2020-12 """
    jsonschema.Draft202012Validator.check_schema(SCHEMA)

def test_problem_fields():
    """ The schema has the fields of a problem that the judge checks, and no other besides the
    metadata and the pending fields """
    assert judge_fields(SCHEMA['properties']) == set(PROBLEM_FIELDS) | {'tests'}

def test_test_fields():
    """ The schema has the fields of a test case that the judge checks, and no other besides the
    metadata """
    assert judge_fields(SCHEMA['$defs']['test']['properties']) == set(TEST_FIELDS)

def test_choices():
    """ The judge accepts every option of the fields that have a few, and the schema has them all:
    the judge rejects another one """
    for field, value in SCHEMA['properties'].items():
        if field in PROBLEM_FIELDS and 'enum' in value:
            check = PROBLEM_FIELDS[field][1]
            for option in value['enum']:
                assert check(option) == option
            with pytest.raises(ValueError):
                check('other')

def test_information():
    """ The schema bounds the information of a problem and of its test cases as the judge, and
    has the difficulties that it accepts (#206) """
    names = SCHEMA['$defs']['names']
    assert names['maxItems'] == MAX_INFO_ITEMS
    assert names['items']['maxLength'] == MAX_INFO_TEXT_LENGTH
    test = SCHEMA['$defs']['test']['properties']
    assert test['description']['maxLength'] == MAX_DESCRIPTION_LENGTH
    assert test['difficulty']['enum'] == list(DIFFICULTIES)
    check = TEST_FIELDS['difficulty'][1]
    assert all(check(option) == option for option in DIFFICULTIES)

def test_points():
    """ The schema bounds the points of a test case, and of the ones that students must write,
    as the judge """
    points = SCHEMA['$defs']['test']['properties']['points']
    assert (points['minimum'], points['maximum']) == (-vyg.MAX_POINTS, vyg.MAX_POINTS)
    points = SCHEMA['properties']['solution_test_points']
    assert (points['exclusiveMinimum'], points['maximum']) == (0, vyg.MAX_POINTS)

def test_languages():
    """ The schema has the extensions and names of the languages of VygOJ that the judge accepts """
    languages = set(SCHEMA['$defs']['language']['enum'])
    assert languages == set(vyg.LANGUAGE_NAMES) | set(vyg.LANGUAGE_NAMES.values())

def test_tools():
    """ The schema has the tools that the backend accepts, as a list and as a text """
    assert set(SCHEMA['$defs']['tool']['enum']) == backend_tools()
    assert VALIDATOR.is_valid(valid_problem(tools=' '.join(sorted(backend_tools()))))

@pytest.mark.parametrize('fields', [
    {},
    { 'title': 'Dining philosophers', 'max_duration': 2.0, 'tools': 'helgrind lint',
        'allow_indeterminism': 'lines', 'min_threads': 'stdin' },
    { 'tests': { 'default': { 'points': 2, 'difficulty': 'easy' }, '004': None,
        '008': { 'points': 5, 'hidden': True, 'description': 'Empty input' } } },
    { 'tests': [{ 'stdin': '1 2\n', 'stdout': '3\n' }] },
    { 'tests': { '2,4,6,8,10:98': { 'hidden': True }, '11:': { 'points': 2 }, ' 3 : 5 ': None } },
    { 'initial_code_for': { 'c': { 'solution.c': 'int main() {}' } } },
    { 'copies': [{ 'hackerrank_id': 2025477, 'authors': ['Alan Turing'],
        'creation_date': '2025-03-27' }], 'recommended_time': '1h 30m 0s', 'todo': ['Review'],
        'exposed': ['Progra1-26b-Exam01'] },
    { 'initial': { 'Solution.java': { 'editable': '41:46' } } },
    { 'initial': { 'solution.c': { 'editable': '0,1,10:15,88,97:99' } } },
    { 'initial': { 'solution.c': { 'editable': '3, 10 : 12' } } },
    { 'min_solution_tests': 2, 'max_solution_tests': 5, 'solution_test_points': 2.5 },
    { 'min_solution_tests': 0 },
    { 'max_solution_tests': 0 },
])
def test_valid_problems(fields):
    """ Configurations with the fields of the judge and the metadata are valid """
    problem = valid_problem(**fields)
    assert VALIDATOR.is_valid(problem), [error.message for error in VALIDATOR.iter_errors(problem)]

@pytest.mark.parametrize('fields', [
    { 'autors': ['Ada Lovelace'] },
    { 'comments': ['Use notes'] },
    { 'used': ['Use exposed'] },
    { 'languages': ['rust'] },
    { 'tools': ['asa'] },
    { 'tools': 'asan lnt' },
    { 'allow_indeterminism': True },
    { 'creation_date': '2025/03/27' },
    { 'recommended_time': '90 minutes' },
    { 'hackerrank_id': 0 },
    { 'folder': 'other' },
    { 'tests': { 'leading': { 'points': 10 } } },
    { 'tests': { '2,4,': { 'hidden': True } } },
    { 'tests': { '1234567890': { 'hidden': True } } },
    { 'tests': { ':5': { 'hidden': True } } },
    { 'tests': { 'default': { 'difficulty': 'Easy' } } },
    { 'tests': { 'default': { 'descr': 'Empty' } } },
    { 'tests': { 'default': { 'points': 2_000_000 } } },
    { 'tests': [{ 'stdin': '1 2\n' }] },
    { 'concepts': [None] },
    { 'authors': ['x' * 121] },
    { 'authors': ['  '] },
    { 'concepts': ['loops'] * 33 },
    { 'recommended_time': '10000h 0m 0s' },
    { 'tests': { 'default': { 'description': 'd' * 501 } } },
    { 'initial': { 'Solution.java': { 'editable': 2506 } } },
    { 'initial': { 'Solution.java': { 'editable': ['3:5', '10:12'] } } },
    { 'initial': { 'Solution.java': { 'editable': '' } } },
    { 'initial': { 'Solution.java': { 'editable': '3,,5' } } },
    { 'initial': { 'Solution.java': { 'editable': '1:2:3' } } },
    { 'initial': { 'Solution.java': { 'editable': '-1:3' } } },
    { 'initial': { 'Solution.java': { 'readonly': '1:3' } } },
    { 'min_solution_tests': -1 },
    { 'min_solution_tests': 1.5 },
    { 'max_solution_tests': -1 },
    { 'solution_test_points': 0 },
    { 'solution_test_points': '10' },
    { 'solution': { 'tests': { 'min_cases': 2 } } },
])
def test_invalid_problems(fields):
    """ Unknown fields, typos, and values of other types or formats are not valid """
    assert not VALIDATOR.is_valid(valid_problem(**fields))

@pytest.mark.parametrize('text', ['4', '004', '2,4,10:15', '20:', ' 1 , 3 : 5 ,8: ', '', ' ',
    'default', '-1', '1:2:3', '3,,5', ':5', '1,', '1234567890', '1.5', '1,' * MAX_LENGTH + '1'])
def test_integer_ranges(text):
    """ The schema accepts the integer ranges that the judge accepts (except ranges that end
    before they start, such as 9:5, which a pattern cannot compare), and only them """
    try:
        IntegerRanges(text)
        accepted = True
    except ValueError:
        accepted = False
    ranges = jsonschema.Draft202012Validator(SCHEMA['$defs']['integer_ranges'])
    assert ranges.is_valid(text) == accepted

@pytest.mark.parametrize('field', ['authors', 'concepts', 'creation_date', 'languages'])
def test_required_fields(field):
    """ The authors, concepts, creation date, and languages of a problem are required """
    problem = valid_problem()
    del problem[field]
    assert not VALIDATOR.is_valid(problem)
