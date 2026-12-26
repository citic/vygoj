""" The schemas of tools/schemas/, which editors and the validators of course repos use, must agree
with the fields that the judge checks: the schema of the configuration file of a problem with
PROBLEM_FIELDS and TEST_FIELDS of problems/problem_config.py, and the schemas of the catalog of a
course repo and of its courses with the fields that courses and sections set for their problems
(vyg.INHERITED_FIELDS and vyg.INHERITED_TEST_FIELDS), the names of materials, and the paths of
the included files (include_path() of courses/course_config.py), and the schema of concept maps with
courses/concept_map.py. The judge does not read the schemas (see tools/schemas/readme.adoc) """
import ast
import copy
import json
import os

import jsonschema
import pytest
from referencing import Registry, Resource

import conftest
import support
import vyg
from courses import concept_map
from courses.course_config import include_path
from courses.repo_course import check_course_defaults
from problems.integer_ranges import MAX_LENGTH, IntegerRanges
from problems.problem_config import (DIFFICULTIES, ENTRY_FIELDS, IGNORED_FIELDS,
    MAX_DESCRIPTION_LENGTH, MAX_INFO_ITEMS, MAX_INFO_TEXT_LENGTH, MAX_WEIGHT, PROBLEM_FIELDS,
    TEST_FIELDS)
from repos.student_repo import NAME_PATTERN

ROOT_FOLDER = os.path.dirname(os.path.dirname(conftest.SOURCE_FOLDER))
SCHEMAS_FOLDER = os.path.join(ROOT_FOLDER, 'tools', 'schemas')
BACKEND_LANGUAGE = os.path.join(ROOT_FOLDER, 'backend', 'src', 'language.py')
# Descriptions of the fields that the judge ignores start with these texts: the metadata, which
# other tools use, and the fields that the judge will use, with their issue
IGNORED = ('Metadata:', 'Pending (')

def load_schema(name: str) -> dict:
    """ Return the schema of tools/schemas/ with the name, e.g. problem """
    with open(os.path.join(SCHEMAS_FOLDER, f'{name}.schema.json'), encoding='utf-8') as file:
        return json.load(file)

SCHEMAS = { name: load_schema(name) for name in ('problem', 'course', 'concepts', 'catalog') }
SCHEMA, COURSE_SCHEMA, MAP_SCHEMA = (SCHEMAS[name] for name in ('problem', 'course', 'concepts'))
# The schemas refer to each other by URLs relative to their $id, which validators resolve from
# the schemas that they have, without downloading them
REGISTRY = Registry().with_resources((schema['$id'], Resource.from_contents(schema))
    for schema in SCHEMAS.values())
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)
COURSE_VALIDATOR = jsonschema.Draft202012Validator(COURSE_SCHEMA, registry=REGISTRY)
MAP_VALIDATOR = jsonschema.Draft202012Validator(MAP_SCHEMA, registry=REGISTRY)
CATALOG_VALIDATOR = jsonschema.Draft202012Validator(SCHEMAS['catalog'], registry=REGISTRY)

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

def schema_references(schema: dict) -> list:
    """ Return the $ref of the schema and of the schemas inside it """
    references, pending = [], [schema]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            references += [value['$ref']] if '$ref' in value else []
            pending += value.values()
        elif isinstance(value, list):
            pending += value
    return references

def course_with(*contents, **fields) -> dict:
    """ Return the entry of a course in the catalog with the contents and fields """
    return { 'type': 'course', 'name': 'CI0117', 'contents': list(contents), **fields }

def validation_errors(validator: jsonschema.Draft202012Validator, value) -> list:
    """ Return the messages of the errors of the value """
    return [error.message for error in validator.iter_errors(value)]

@pytest.mark.parametrize('name', SCHEMAS)
def test_schema_is_valid(name):
    """ The schemas follow JSON Schema 2020-12 """
    jsonschema.Draft202012Validator.check_schema(SCHEMAS[name])

@pytest.mark.parametrize('name', SCHEMAS)
def test_references(name):
    """ Every $ref of the schemas finds its schema: Unresolvable fails the test otherwise """
    schema = SCHEMAS[name]
    resolver = REGISTRY.resolver(base_uri=schema['$id'])
    for reference in schema_references(schema):
        resolver.lookup(reference)

def test_problem_fields():
    """ The schema has the fields of a problem that the judge checks, and no other besides the
    metadata and the pending fields, which the judge ignores without a warning """
    fields = judge_fields(SCHEMA['properties'])
    assert fields == set(PROBLEM_FIELDS) | {'tests'}
    assert set(SCHEMA['properties']) - fields == set(IGNORED_FIELDS)

def test_test_fields():
    """ The schema has the fields of a test case that the judge checks, and no other: the judge
    warns about them """
    assert set(SCHEMA['$defs']['test']['properties']) == set(TEST_FIELDS)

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

def test_weights():
    """ The schema bounds the weight of a problem, which the ones of problems and pages in the
    catalog refer to, as the judge """
    weight = SCHEMA['properties']['weight']
    assert (weight['minimum'], weight['maximum']) == (0, MAX_WEIGHT)
    for material in ('problem', 'page'):
        assert COURSE_SCHEMA['$defs'][material]['properties']['weight']['$ref'].endswith(
            '#/properties/weight')

def test_information():
    """ The schema bounds the information of a problem and of its test cases as the judge, and
    has the difficulties that it accepts (#206) """
    names = SCHEMA['$defs']['names']
    assert names['maxItems'] == MAX_INFO_ITEMS
    assert names['items']['maxLength'] == MAX_INFO_TEXT_LENGTH
    # Concepts are codes of the concept map of the course, which the judge checks against it
    codes = SCHEMA['$defs']['concept_codes']
    assert codes['maxItems'] == MAX_INFO_ITEMS
    assert codes['items']['pattern'] == f'^{NAME_PATTERN.pattern}$'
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
    { 'concepts': ['nested loops'] },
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

def test_fields_of_courses():
    """ Courses, sections, and the entries of problems in the catalog set the fields that problems
    take from them (#220), and courses and sections set tests too: only its default, with the
    fields of test cases that problems take """
    definitions = COURSE_SCHEMA['$defs']
    assert set(definitions['problem_fields']['properties']) == set(vyg.INHERITED_FIELDS)
    assert set(definitions['default_tests']['properties']) == {'default'}
    assert set(definitions['default_test']['properties']) == set(vyg.INHERITED_TEST_FIELDS)
    for material in (COURSE_SCHEMA, definitions['section']):
        assert material['properties']['tests'] == { '$ref': '#/$defs/default_tests' }
    # The judge reads a list of complete test cases there, which leaves out the course
    assert 'tests' not in definitions['problem']['properties']

def test_names_of_materials():
    """ The names of courses and of their materials are the ones that the judge accepts """
    assert COURSE_SCHEMA['$defs']['name']['pattern'] == f'^{NAME_PATTERN.pattern}$'

def test_concept_maps():
    """ The schema bounds the concept map and the locales of a course as the judge (#228) """
    definitions = MAP_SCHEMA['$defs']
    assert definitions['codes']['maxItems'] == concept_map.MAX_RELATIONS
    assert MAP_SCHEMA['propertyNames']['allOf'][1] == {
        'not': { 'const': concept_map.INCLUDE_KEY } }
    assert definitions['map_name']['maxLength'] == concept_map.MAX_NAME_LENGTH
    assert definitions['definition']['maxLength'] == concept_map.MAX_DEFINITION_LENGTH
    assert definitions['synonym_list']['maxItems'] == concept_map.MAX_SYNONYMS
    assert COURSE_SCHEMA['$defs']['locale']['pattern'] == (
        f'^{concept_map.LANGUAGE_PATTERN.pattern}$')
    assert COURSE_SCHEMA['properties']['locales']['maxItems'] == concept_map.MAX_LANGUAGES
    assert definitions['localized_name']['oneOf'][1]['maxProperties'] == concept_map.MAX_LANGUAGES
    long_form = definitions['concept']['oneOf'][2]['properties']
    assert definitions['weight']['maximum'] == MAX_WEIGHT
    assert COURSE_SCHEMA['properties']['reassess_weight']['maximum'] == MAX_WEIGHT
    assert COURSE_SCHEMA['$defs']['requisites']['maxItems'] == MAX_INFO_ITEMS
    assert set(long_form) == set(concept_map.CONCEPT_FIELDS)
    assert set(definitions['topic']['properties']) == set(concept_map.TOPIC_FIELDS)
    assert set(definitions['reassessed']['properties']) == set(concept_map.REASSESS_FIELDS)

def test_valid_concept_maps():
    """ The schema accepts a concept map in its file, also one that reassesses the concepts of
    another one, with every form of them, and the judge takes them without warnings """
    again = { 'files': { 'reassess': ['fopen', { 'stdin': None }, { 'printf': { 'weight': 0.5,
        'is_a': ['fopen'], 'depends_on': ['fprintf'], 'notes': ['With files'], 'todo': 'Test' } }],
        'concepts': { 'fprintf': { 'depends_on': ['stdout'] } } } }
    for value in (CONCEPT_MAP, again):
        assert MAP_VALIDATOR.is_valid(value), validation_errors(MAP_VALIDATOR, value)
    first = support.read_concept_map(CONCEPT_MAP)
    second = support.read_concept_map(again, requisites=[first])
    assert not first.warnings and not second.warnings
    assert list(second.concepts) == ['fopen', 'stdin', 'printf', 'fprintf']

# A concept map with every form of its topics, concepts, and texts
CONCEPT_MAP = {
    'basics': None,
    'io': { 'name': { 'es': 'Datos y entrada/salida', 'en': 'Data and input/output' },
        'todo': 'Review', 'concepts': {
            'variable': None,
            'stdin': 'Standard input',
            'stdout': { 'es': 'Salida estándar', 'en': 'Standard output' },
            'printf': { 'name': 'printf', 'definition': { 'en': 'Writes formatted text' },
                'synonyms': { 'es': ['imprimir'], 'en': ['print'] }, 'weight': 2,
                'depends_on': ['stdout', 'variable'], 'notes': ['Also puts'] },
            'scanf': { 'weight': 0.5, 'synonyms': ['read'] } },
        'topics': { 'files': { 'concepts': { 'fopen': { 'is_a': ['stdin'] } } } } } }

VALID_COURSES = [
    support.SAMPLE_CATALOG['progra1'],
    course_with({ 'type': 'problem', 'folder': 'sum', 'concepts': ['stdin', 'printf'] },
        { 'type': 'page', 'file': 'io.adoc', 'concepts': ['stdout'] }, concept_map=CONCEPT_MAP),
    course_with(concept_map={}),
    course_with(locales=['es', 'en'], concept_map=CONCEPT_MAP),
    course_with({ 'type': 'section', 'folder': '5.1-concurrency', 'tools': ['helgrind', 'lint'],
        'min_threads': 2, 'contents': [{ 'type': 'problem', 'folder': 'philosophers' }] },
        tools=['lint'], tests={ 'default': { 'points': 10 } }),
    course_with({ 'type': '_section', 'folder': 'old' }, { 'type': '_problem', 'folder': 'draft' },
        { 'type': '_page', 'file': 'notes.md' }),
    course_with({ 'type': 'problem', 'folder': 'sum', 'name': 'c_sum', 'role': 'example',
        'hist': '23b', 'dest': '2.1_objects', 'given': ['analysis', 'data'], 'todo': 'Add tests' },
        { 'type': 'problem', 'folder': 'max', 'role': 'exam', 'hist': ['23b', '24a'],
        'notes': ['Solved in class'], 'todo': ['Review', 'Translate'] }, todo='Review'),
    course_with({ 'type': 'section', 'folder': 'week1', 'start': 1, 'finish': '1 wed',
        'overdue_policy': 'half', 'notes': ['First week'], 'contents': [
            { 'type': 'problem', 'folder': 'sum', 'weight': 2, 'status': 'draft',
                'max_duration': 2.0, 'tools': 'asan lint', 'max_solution_tests': 0 },
            { 'type': 'page', 'file': 'intro.adoc', 'start': 2, 'weight': 0.5,
                'description': 'Week 2' }] }, time_unit='week', duration=16),
    course_with({ 'type': 'section', 'folder': 'week1', 'media_url': 'week1', 'contents': [
        { 'type': 'page', 'file': 'intro.adoc', 'media_url': '../intro/' },
        { 'type': 'problem', 'folder': 'sum', 'media_url': 'https://a.example.org' }] },
        media_url='https://media.example.edu/progra1/'),
    course_with(tests={ 'default': None }, authors=['Ada Lovelace'], banner='img/banner.png',
        image='/img/logo2.svg', languages=['C++', 'java'], description='Concurrency'),
]

@pytest.mark.parametrize('course', VALID_COURSES)
def test_valid_courses(course):
    """ Courses with the fields of the judge, the pending ones, and the metadata are valid, also in
    a catalog, and the judge takes them without warnings """
    assert COURSE_VALIDATOR.is_valid(course), validation_errors(COURSE_VALIDATOR, course)
    assert CATALOG_VALIDATOR.is_valid({ 'concurrency': course })
    assert not check_course_defaults(copy.deepcopy(course))
    courses = support.linked_courses({ 'concurrency': course })
    assert not courses[course['name']].get_warnings()

@pytest.mark.parametrize('course', [
    { 'type': 'course', 'contents': [] },
    { 'name': 'CI0117', 'contents': [] },
    course_with(name='CI 0117'),
    course_with(titel='Concurrency'),
    course_with(tools=['asa']),
    course_with(max_duration='2s'),
    course_with(tests={ 'default': { 'stdin': '1\n' } }),
    course_with(tests={ 'default': { 'difficulty': 'easy' } }),
    course_with(tests=[{ 'stdin': '1\n', 'stdout': '1\n' }]),
    course_with({ 'folder': 'sum' }),
    course_with({ 'type': 'video', 'file': 'cursor.mp4' }),
    course_with({ 'type': 'course', 'name': 'CI0118' }),
    course_with({ 'type': 'section', 'folder': 5 }),
    course_with({ 'type': 'section', 'folder': 'week1', 'tests': { '004': { 'points': 2 } } }),
    course_with({ 'type': 'section', 'folder': 'week1', 'image': 'week1.png' }),
    course_with({ 'type': 'problem', 'name': 'sum' }),
    course_with({ 'type': 'problem', 'folder': 'sum', 'statement': 'Add two numbers' }),
    course_with({ 'type': 'problem', 'folder': 'sum', 'tests': { 'default': { 'points': 2 } } }),
    course_with({ 'type': 'problem', 'folder': 'sum', 'initial': ['data'] }),
    course_with({ 'type': 'problem', 'folder': 'sum', 'name': 'sum two' }),
    course_with({ 'type': 'page', 'name': 'intro' }),
    course_with({ 'type': 'page', 'file': 'intro.adoc', 'max_duration': 2.0 }),
    course_with({ 'type': 'page', 'file': 'intro.adoc', 'concepts': 'stdin' }),
    course_with({ 'type': 'section', 'folder': 'week1', 'time_unit': 'day' }),
    course_with(start=1),
    course_with(media_url='progra1'),
    course_with(media_url='http://media.example.edu/'),
    course_with({ 'type': 'section', 'folder': 'week1', 'media_url': '' }),
    course_with(locales='es'),
    course_with(locales=[]),
    course_with(locales=['es', 'es']),
    course_with(locales=['spa']),
    course_with(concept_map=[]),
    course_with(concept_map={ 'loops': { 'concept': { 'loop': 'Loop' } } }),
    course_with(concept_map={ 'include': 'courses/concepts.txt' }),
    course_with(concept_map={ 'include': 'courses/concepts.yaml', 'loops': None }),
    course_with(prerequisites='progra1'),
    course_with(prerequisites=['progra1', 'progra1']),
    course_with(corequisites={ 'progra1': 'courses/progra1-concepts.yaml' }),
    course_with(reassess_weight=-1),
])
def test_invalid_courses(course):
    """ Courses without type or name, with unknown fields, typos, values of other types, or
    materials without type, folder, or file, or with fields of other materials are not valid """
    assert not COURSE_VALIDATOR.is_valid(course)
    assert not CATALOG_VALIDATOR.is_valid({ 'concurrency': course })

@pytest.mark.parametrize('value', [
    [],
    { 'include': 'courses/concepts.yaml' },
    { 'nested loops': None },
    { 'loops': 'Loops' },
    { 'loops': { 'relations': [] } },
    *({ 'loops': { 'concepts': concepts } } for concepts in (['loop'], { 'for loop': 'For' },
        { 'loop': 5 }, { 'loop': { 'Spanish': 'Ciclo' } },
        { 'loop': { 'name': 'Loop', 'es': 'Ciclo' } }, { 'loop': { 'weight': -1 } },
        { 'loop': { 'is_a': 'cycle' } }, { 'loop': { 'depends_on': [5] } },
        { 'loop': { 'part_of': ['cycle'] } })),
    *({ 'loops': { 'reassess': items } } for items in ('loop', { 'loop': None }, [5], [['loop']],
        [{}], [{ 'loop': None, 'weight': 2 }], [{ 'loop': 0.5 }], [{ 'loop': { 'weight': '1' } }],
        [{ 'loop': { 'name': 'Loop' } }], [{ 'loop': { 'is_a': 'cycle' } }])),
])
def test_invalid_concept_maps(value):
    """ The schema refuses the same mistakes of a concept map, alone in its file or in its course,
    about which the judge warns the professor. The concepts that it reassesses exist """
    assert not MAP_VALIDATOR.is_valid(value)
    # The include of a map takes its place in its course, where it is valid
    if 'include' not in value:
        assert not COURSE_VALIDATOR.is_valid(course_with(concept_map=value))
    other = support.read_concept_map({ 'other': { 'concepts': { 'loop': None } } })
    assert support.read_concept_map(value, requisites=[other]).warnings

@pytest.mark.parametrize('media_url', ['week1', 'week1/', 'a', '../week 1', 'week1 ', ' week1',
    '/progra1', 'día/1:30', 'https://media.example.edu', 'https://media.example.edu/a b/',
    'x' * 230, 'x' * 256, '', None, 5, 'http://media.example.edu/', '//media.example.edu/',
    'ftp://a.b/', 'a:b', 'week1?x=1', 'week1#x', 'a\\b', 'https:week1',
    'https://media.example.edu:8443/', 'https://ann@media.example.edu/',
    'https://media.example.edu\\@evil.com/'])
def test_media_urls(media_url):
    """ The schema and the judge accept the same values of media_url in a section """
    def in_course(value) -> dict:
        return course_with({ 'type': 'section', 'folder': 'week1', 'media_url': value },
            media_url='https://a.example.edu')
    accepted = not check_course_defaults(in_course(media_url))
    assert COURSE_VALIDATOR.is_valid(in_course(media_url)) == accepted

# Times of a course, valid and not valid
TIMES = (1, 1000, '1 mon', '10 tue', '4 wed', '16 thu', '999 fri', '1000 sat', '2 sun', 0, -1, 4.5,
    1001, '4', '0 wed', '04 wed', '1001 wed', '4.5 wed', '4 Wed', '4 wednesday', '4  wed', '4wed',
    ' 4 wed', '4 wed ', '\u0664 wed', 'wed', '2027-03-15', '', None, True, [4], { 'week': 4 })

@pytest.mark.parametrize('material_type', ['course', 'section', 'problem', 'page'])
@pytest.mark.parametrize('field, values', [
    ('start', TIMES), ('finish', TIMES),
    ('duration', (1, 16, 1000, 0, 7.5, 1001, '16', '4 wed', 'semester', None, True)),
    ('time_unit', ('week', 'day', 'month', 'Week', '', None, 7, ['week'])),
    ('credits', (0, 4, 4.5, 100, -1, 100.5, '4', None, True, [4])),
    ('overdue_policy', ('hidden', 'disabled', 'half', 'closed', '', None, False))])
def test_dates(material_type, field, values):
    """ The schema and the judge accept the same dates and credits in the entries of the catalog,
    and the schema has them in the same materials as the judge """
    properties = (COURSE_SCHEMA if material_type == 'course'
        else COURSE_SCHEMA['$defs'][material_type])['properties']
    assert (field in properties) == (field in ENTRY_FIELDS[material_type])
    path = { 'file': 'sum.adoc' } if material_type == 'page' else { 'folder': 'sum' }
    for value in values if field in properties else ():
        course = (course_with(**{ field: value }) if material_type == 'course'
            else course_with({ 'type': material_type, **path, field: value }))
        valid = COURSE_VALIDATOR.is_valid(course)
        # It removes the values that are not valid from the course
        assert valid == (not check_course_defaults(course)), value

@pytest.mark.parametrize('catalog', [
    {},
    support.SAMPLE_CATALOG,
    { 'progra1': { 'include': 'courses/progra1.yaml' }, 'progra2': { 'include': 'progra2.json' },
        'concurrency': course_with(prerequisites=['progra2'], corequisites=[], reassess_weight=0.5,
            concept_map={ 'include': 'courses/concurrency-concepts.yaml' }) },
])
def test_valid_catalogs(catalog):
    """ Catalogs with courses written in them or included from their files are valid """
    assert CATALOG_VALIDATOR.is_valid(catalog), validation_errors(CATALOG_VALIDATOR, catalog)

@pytest.mark.parametrize('course', [
    'courses/progra1.yaml',
    { 'include': 'courses/progra1.yaml', 'name': 'CI0112' },
    { 'include': ['courses/progra1.yaml'] },
    { 'include': 'courses/progra1.yaml', 'type': 'course' },
    { 'type': 'course', 'name': 'CI0112', 'contents': [], 'include': 'courses/progra1.yaml' },
])
def test_invalid_catalogs(course):
    """ A course of the catalog is an object, and an included one has only its include, a text """
    assert not CATALOG_VALIDATOR.is_valid({ 'progra1': course })

@pytest.mark.parametrize('path, valid', [
    ('courses/progra1.yaml', True),
    ('progra1.json', True),
    ('courses/2026/progra1.yaml', True),
    ('courses/..yaml', True),
    ('../progra1.yaml', False),
    ('courses/../../progra1.yaml', False),
    ('courses/../progra1.yaml', False),
    ('/courses/progra1.yaml', False),
    ('..', False),
    ('', False),
    ('.yaml', False),
    ('courses/progra1.yml', False),
    ('courses/progra1.txt', False),
    ('courses/progra1.yaml/', False),
    ('courses/progra1\0.yaml', False),
    ('courses/progra1\n.yaml', False),
])
def test_include_paths(path, valid):
    """ The schema accepts only paths of included files that the judge accepts, and refuses some
    that it accepts, which may be written in a simpler way (courses/../progra1.yaml) """
    assert CATALOG_VALIDATOR.is_valid({ 'progra1': { 'include': path } }) == valid
    assert COURSE_VALIDATOR.is_valid(course_with(concept_map={ 'include': path })) == valid
    if valid:
        assert include_path({ 'include': path }) == path
