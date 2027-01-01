""" The content of the outlines of the courses (outlines/outline_content.py, #262): the values that
each field takes, which are the ones that the schema outline.schema.json accepts, and what the head
of the unit should review: what an outline lacks, and the contents and objectives that are not
related. See "Course outlines" in design/readme.adoc """
import os

import pytest

import conftest
from check_repo import SCHEMAS, VALIDATORS
from test_schemas import validation_errors
from degrees.plan_course import MAX_COURSE_NAME_LENGTH, MAX_CREDITS, MAX_PLAN_COURSES, MAX_TERMS
from degrees.plan_emphasis import MAX_EMPHASES
from outlines import outline_content
from outlines.curriculum_file import (FILE_FIELDS, MAX_INCLUDES, NOTE_FIELDS, PLAN_FIELDS,
    CurriculumFile)
from outlines.outline_content import (HOUR_KINDS, MAX_DESCRIPTION_LENGTH, MAX_HOURS,
    MAX_OBJECTIVE_LENGTH, MAX_OBJECTIVES, MAX_REFERENCE_LENGTH, MAX_REFERENCES, OUTLINE_FIELDS,
    outline_warnings, read_content)
from problems.problem_config import MAX_WEIGHT

app = conftest.app
EXAMPLE = os.path.join(os.path.dirname(conftest.SOURCE_FOLDER), 'static', 'examples',
    'curriculum.yaml')
LOCALES = ['es', 'en']
SCHEMA, VALIDATOR = SCHEMAS['outline'], VALIDATORS['outline']
TEXT = { 'es': 'Un texto', 'en': 'A text' }

VALID_FIELDS = [
    ('hours', { 'theory': 3, 'practice': 0, 'laboratory': 1.5 }),
    ('hours', { 'theory': MAX_HOURS }),
    ('description', TEXT), ('description', 'x' * MAX_DESCRIPTION_LENGTH),
    ('general_objective', TEXT), ('general_objective', 'x' * MAX_OBJECTIVE_LENGTH),
    ('objectives', { 'reuse': TEXT, 'test-1': 'Probar' }), ('references', [TEXT, 'Un libro']),
    ('references', ['x' * MAX_REFERENCE_LENGTH] * MAX_REFERENCES),
    ('objectives', { f'o{number}': 'x' for number in range(MAX_OBJECTIVES) }),
    ('concept_map', { 'io': { 'objectives': ['reuse'], 'concepts': { 'stdin': TEXT } } }),
    ('reassess_weight', 0), ('reassess_weight', 0.5), ('reassess_weight', MAX_WEIGHT)]
INVALID_FIELDS = [
    ('hours', 5), ('hours', {}), ('hours', { 'theory': -1 }),
    ('hours', { 'theory': MAX_HOURS + 1 }),
    ('hours', { 'theory': '3' }), ('hours', { 'theory': True }), ('hours', { 'homework': 3 }),
    ('description', ' '), ('description', 5), ('description', {}), ('description', ['a']),
    ('description', 'x' * (MAX_DESCRIPTION_LENGTH + 1)), ('description', { 'spanish': 'Texto' }),
    ('general_objective', { 'es': 'x' * (MAX_OBJECTIVE_LENGTH + 1) }),
    ('objectives', ['Reutilizar']), ('objectives', { 'a b': 'Reutilizar' }),
    ('objectives', { 'reuse': None }),
    ('objectives', { f'o{number}': 'x' for number in range(MAX_OBJECTIVES + 1) }),
    ('references', 'Un libro'), ('references', ['']), ('references', ['x'] * (MAX_REFERENCES + 1)),
    ('references', ['x' * (MAX_REFERENCE_LENGTH + 1)]), ('concept_map', ['io'])]

@pytest.fixture(name='request_context')
def fixture_request_context():
    """ A request, whose language is the one of the texts """
    with app.test_request_context():
        yield

@pytest.mark.parametrize('field, value', VALID_FIELDS)
def test_valid_fields(field, value):
    """ The judge and the schema accept the value, which is kept as it is """
    assert read_content({ field: value }, LOCALES) == ({ 'locales': LOCALES, field: value }, [])
    course = { 'code': 'CI-0113', field: value }
    assert not validation_errors(VALIDATOR, course)

@pytest.mark.usefixtures('request_context')
@pytest.mark.parametrize('field, value', INVALID_FIELDS)
def test_invalid_fields(field, value):
    """ The judge and the schema refuse the value, with an error that names the field """
    content, errors = read_content({ field: value, 'code': 'CI-0113' }, LOCALES)
    assert not content and len(errors) == 1
    assert errors[0].startswith(f'{OUTLINE_FIELDS[field]}: ')
    assert not VALIDATOR.is_valid({ 'code': 'CI-0113', field: value })

def test_course_without_outline():
    """ A course with only its place in the plan has no outline """
    assert read_content({ 'code': 'CI-0113', 'credits': 4, 'hours': None }, LOCALES) == ({}, [])

def test_schemas():
    """ The schemas have the fields and the limits of the judge """
    properties, definitions = SCHEMA['properties'], SCHEMA['$defs']
    assert set(properties) == { *PLAN_FIELDS, *OUTLINE_FIELDS, *NOTE_FIELDS }
    assert set(OUTLINE_FIELDS) == set(outline_content.CHECKS)
    assert set(properties['hours']['properties']) == set(HOUR_KINDS)
    assert definitions['hours']['maximum'] == MAX_HOURS
    assert properties['name']['maxLength'] == MAX_COURSE_NAME_LENGTH
    assert properties['credits']['maximum'] == MAX_CREDITS
    assert properties['term']['oneOf'][0]['maximum'] == MAX_TERMS
    assert properties['emphases']['oneOf'][0]['maxItems'] == MAX_EMPHASES
    assert properties['objectives']['maxProperties'] == MAX_OBJECTIVES
    assert properties['references']['maxItems'] == MAX_REFERENCES
    assert properties['reassess_weight']['maximum'] == MAX_WEIGHT
    for name, length in (('description', MAX_DESCRIPTION_LENGTH),
            ('objective', MAX_OBJECTIVE_LENGTH), ('reference', MAX_REFERENCE_LENGTH)):
        assert definitions[f'{name}_text']['maxLength'] == length
    curriculum = SCHEMAS['curriculum']['properties']
    assert set(curriculum) == { *FILE_FIELDS, *NOTE_FIELDS }
    assert curriculum['courses']['maxItems'] == MAX_PLAN_COURSES
    assert MAX_INCLUDES == 2 * MAX_PLAN_COURSES

def test_example():
    """ The example that the page of the unit offers is valid, and its outline lacks nothing """
    with open(EXAMPLE, encoding='utf-8') as file:
        curriculum = CurriculumFile.of_text(file.read())
    for entry in curriculum.courses:
        assert not validation_errors(VALIDATOR, entry.data) and not entry.errors
    content, errors = read_content(curriculum.courses[-1].data, curriculum.locales)
    assert set(content) == { 'locales', *OUTLINE_FIELDS } and not errors
    assert not outline_warnings(content, 'es')

def warnings(concept_map: dict, **fields) -> list:
    """ Return the warnings of an outline that lacks nothing with the concept map """
    content = { 'locales': LOCALES, 'hours': { 'theory': 3 }, 'description': 'Un curso',
        'general_objective': 'Programar', 'references': ['Un libro'],
        'objectives': { 'reuse': { 'es': 'Reutilizar', 'en': 'Reuse' }, 'test': 'Probar' },
        'concept_map': concept_map, **fields }
    return outline_warnings(content, 'es')

@pytest.mark.usefixtures('request_context')
def test_related_contents_and_objectives():
    """ A topic contributes to its objectives, or else to the ones of the topic that contains it,
    and one that only contains others contributes with them """
    leaf = { 'concepts': { 'a': 'A' } }
    assert not warnings({ 'io': { 'objectives': ['reuse', 'test'], **leaf } })
    assert not warnings({ 'io': { 'objectives': ['reuse', 'test'], 'topics': { 'files': leaf } } })
    assert not warnings({ 'io': { 'topics': { 'files': { **leaf, 'objectives': ['reuse'] },
        'pipes': { 'objectives': ['test'] } } } })

@pytest.mark.usefixtures('request_context')
@pytest.mark.parametrize('concept_map, texts', [
    ({ 'io': { 'name': { 'es': 'Entrada' }, 'concepts': { 'a': 'A' } },
        'all': { 'objectives': ['reuse', 'test'] } }, ['no specific objective: Entrada']),
    ({ 'io': { 'objectives': ['reuse'] } }, ['contribute to them: Probar']),
    ({ 'io': { 'objectives': ['test'] } }, ['contribute to them: Reutilizar']),
    ({ 'io': { 'objectives': ['reuse', 'test', 'other'] } }, ['does not have: other']),
    # An empty list is not the one of the topic that contains it
    ({ 'io': { 'objectives': ['reuse', 'test'], 'topics': { 'files': { 'objectives': [] } } } },
        ['no specific objective: files']),
    ({ 'io': { 'objectives': 'reuse' } }, ['ignored the field objectives of io',
        'no specific objective: io', 'contribute to them: Reutilizar; Probar'])])
def test_coverage_warnings(concept_map, texts):
    """ The warnings name the topics and objectives in the language of the user """
    found = warnings(concept_map)
    assert len(found) == len(texts) and all(text in warning
        for text, warning in zip(texts, found))

@pytest.mark.usefixtures('request_context')
def test_missing_fields():
    """ The fields that an outline lacks are a warning, without the ones of the relations between
    them """
    assert outline_warnings({ 'locales': [], 'hours': { 'theory': 3 } }, 'en') == [
        'The outline lacks: Description, General objective, Specific objectives, Contents,'
        ' References.']
    assert warnings(None) == ['The outline lacks: Contents.']
