""" The concepts of the courses that a course requires (its prerequisites and corequisites), which
its materials cite, its concepts relate to, and its topics reassess with their own weight (#227):
the requisites found in the catalog, also through other courses, the concepts of reassess and their
weights, the relations between concepts of several maps, and the pages of a course that reassesses
concepts of another one. The maps are in files of their own, as in the example of
tools/schemas/readme.adoc. The includes that cannot be used are in test_course_includes.py. See
"Concept maps" in design/readme.adoc """
import copy
import html
import json
import re

import pytest

import conftest
import support
from support import linked_courses, read_concept_map
from test_courses import section_progress
from test_page_changes import warnings
from courses import concept_map, repo_course
from courses.course_config import CourseConfig
from courses.repo_course import parse_courses
from repos.git_tree import GitTree

app = conftest.app

# Two courses, in files of their own as their concept maps: the second one reassesses some concepts
# of the first one, with half of their weight but for one of them, and adds two of its own
PROGRA1_CONCEPTS = """
input_output:
  name: { es: Entrada y salida de datos, en: Data input/output }
  topics:
    files:
      name: { es: Archivos, en: Files }
      concepts:
        stdin: { es: Entrada estándar, en: Standard input }
        file: { es: Archivo, en: File }
        cursor: { es: Cursor, en: Cursor }
loops:
  name: { es: Ciclos, en: Loops }
  concepts:
    loop: { es: Ciclo, en: Loop }
    counter_loop:
      name: { es: Ciclo controlado por contador, en: Counter-controlled loop }
      is_a: [loop]
      weight: 3
    collection_loop:
      name: { es: Ciclo controlado por colección, en: Collection-controlled loop }
      is_a: [loop]
"""
PROGRA2_CONCEPTS = """
input_output:
  name: { es: Entrada y salida de datos, en: Data input/output }
  reassess:
    - file
    - cursor: { weight: 0.25 }
  concepts:
    unsigned_integer: { es: Entero sin signo, en: Unsigned integer }
flow_control:
  name: { es: Control de flujo, en: Flow control }
  reassess:
    - counter_loop
    - collection_loop: { depends_on: [iterator] }
generics:
  name: { es: Programación genérica, en: Generic programming }
  concepts:
    iterator: { es: Iterador, en: Iterator }
"""
PROGRA2 = """
type: course
name: CI0113
title: Programación II
locales: [es, en]
prerequisites: [progra1]
reassess_weight: 0.5
concept_map:
  include: courses/progra2-concepts.yaml
contents:
  - type: section
    folder: loops
    title: Ciclos
    contents:
      - { type: problem, folder: average, concepts: [stdin, counter_loop, iterator, curso] }
"""
FILES = {
    'vygoj.yaml': ('progra2: { include: courses/progra2.yaml }\n'
        'progra1: { include: courses/progra1.yaml }\n'),
    'courses/progra1.yaml': ('type: course\nname: CI0112\nlocales: [es, en]\n'
        'concept_map: { include: courses/progra1-concepts.yaml }\n'),
    'courses/progra1-concepts.yaml': PROGRA1_CONCEPTS,
    'courses/progra2.yaml': PROGRA2,
    'courses/progra2-concepts.yaml': PROGRA2_CONCEPTS,
    'loops/average/problem.md': '# Average\n\nWrite the average of some numbers.\n',
}

def map_of(*codes, **concepts) -> dict:
    """ Return the value of a map with a topic, all, with the concepts of the given codes, and the
    given ones with their fields """
    return { 'all': { 'concepts': { **dict.fromkeys(codes), **concepts } } }

def course_of(name: str, value: dict = None, **fields) -> dict:
    """ Return the entry of a course in the catalog with the given name, concept map, and fields """
    return { 'type': 'course', 'name': name, 'concept_map': value or map_of(name.lower()),
        **fields }

def course_maps(catalog: dict) -> dict:
    """ Return the concept maps of the courses of the catalog, by the name of their course """
    return { name: course.concept_map for name, course in linked_courses(catalog).items() }

# Reassessed concepts ------------------------------------------------------------------------------

def test_concepts_of_a_required_course(tmp_path):
    """ A course assesses the concepts that its topics reassess and the ones that it defines, in
    its own topics, with the names of the course that defines them. It knows the other concepts of
    the course that it requires, which its materials may cite, but does not assess them. The course
    that it requires may be later in the catalog, and does not change """
    repo = str(tmp_path / 'repo')
    config = CourseConfig(GitTree(repo, support.commit_files(repo, FILES)))
    courses = linked_courses(config.load(''), repo)
    assert not config.include_errors
    assert not courses['CI0112'].get_warnings() and not courses['CI0113'].get_warnings()
    concepts = courses['CI0113'].concept_map
    assert [(code, concept.topic, concept.weight) for code, concept
        in concepts.concepts.items()] == [('file', 'input_output', 0.5),
            ('cursor', 'input_output', 0.25), ('unsigned_integer', 'input_output', 1),
            ('counter_loop', 'flow_control', 0.5), ('collection_loop', 'flow_control', 0.5),
            ('iterator', 'generics', 1)]
    assert concepts.topics[0].concepts == ['file', 'cursor', 'unsigned_integer']
    assert (concepts.name('cursor', 'en'), concepts.name('stdin', 'es')) == ('Cursor',
        'Entrada estándar')
    assert [concepts.lacks(code) for code in ('stdin', 'loop', 'iterator', 'array')] == [
        False, False, False, True]
    assert concepts.similar('stdinn') == 'stdin'
    assert concepts.relations == [('counter_loop', 'is_a', 'loop'),
        ('collection_loop', 'is_a', 'loop'), ('collection_loop', 'depends_on', 'iterator')]
    first = courses['CI0112'].concept_map
    assert [(code, concept.weight) for code, concept in first.concepts.items()] == [
        ('stdin', 1), ('file', 1), ('cursor', 1), ('loop', 1), ('counter_loop', 3),
        ('collection_loop', 1)]
    assert first.concepts['cursor'].topic == 'files' and first.lacks('iterator')
    assert len(first.relations) == 2

@pytest.mark.parametrize('item, course_weight, weight', [
    ('loop', None, 1),
    ('loop', 0.5, 0.5),
    ({ 'loop': None }, 0.5, 0.5),
    ({ 'loop': {} }, 0.5, 0.5),
    ({ 'loop': { 'weight': 2 } }, 0.5, 2),
    ({ 'loop': { 'weight': 0 } }, 0.5, 0),
    ('loop', 0, 0),
])
def test_weight_of_reassessed_concepts(item, course_weight, weight):
    """ The weight of a reassessed concept is its own, or else the reassess_weight of its course,
    or else 1, never the one that it has in the course that defines it; 0 only assesses it """
    fields = {} if course_weight is None else { 'reassess_weight': course_weight }
    maps = course_maps({ 'a': course_of('A', map_of(loop={ 'weight': 5 })),
        'b': course_of('B', { 'again': { 'reassess': [item] } }, prerequisites=['a'], **fields) })
    assert maps['B'].concepts['loop'].weight == weight and not maps['B'].warnings
    assert maps['A'].concepts['loop'].weight == 5

@pytest.mark.parametrize('items, codes, reassessed', [
    ([5, 'loop'], ['invalid_reassess'], ['loop']),
    ([['loop']], ['invalid_reassess'], []),
    ([{}], ['invalid_reassess'], []),
    ([{ 'loop': None, 'weight': 2 }], ['invalid_reassess'], []),
    ([{ 'loop': 0.5 }], ['invalid_reassess'], []),
    ([{ 'loop': { 'weight': '1' } }], ['invalid_concept_map_field'], ['loop']),
    ([{ 'loop': { 'name': 'Loop' } }], ['unknown_concept_map_field'], ['loop']),
    ([{ 'loop': { 'is_a': ['cycle'] } }], ['unknown_relation_concept'], ['loop']),
    (['loop', 'loop'], ['repeated_concept'], ['loop']),
    (['own'], ['repeated_concept'], []),
    (['cycle', 'loop'], ['unknown_reassess'], ['loop']),
    ([{ 'cycle': { 'is_a': ['loop'] } }], ['unknown_reassess'], []),
])
def test_invalid_items_of_reassess(items, codes, reassessed):
    """ The items of reassess that are not a code, alone or with its fields, and the concepts that
    are repeated, that the course defines, or that no course that it requires defines are skipped
    with a warning, without the rest of the map """
    first = read_concept_map(map_of('loop'))
    second = read_concept_map({ 'again': { 'reassess': items, 'concepts': { 'own': None } } },
        requisites=[first])
    assert [code for code, _ in second.warnings] == codes
    assert list(second.concepts) == [*reassessed, 'own']

def test_warnings_of_reassess():
    """ The warnings of reassess tell the topic, and the number of the item from 1 or its code. A
    concept that two topics reassess stays in the first one """
    first = read_concept_map(map_of('loop'))
    second = read_concept_map({ 'a': { 'reassess': ['loop', 5] },
        'b': { 'reassess': ['loop', 'cycle'] } }, requisites=[first])
    assert second.warnings == [('invalid_reassess', { 'number': 2, 'place': 'a' }),
        ('repeated_concept', { 'concept': 'loop' }),
        ('unknown_reassess', { 'concept': 'cycle', 'place': 'b' })]
    assert second.concepts['loop'].topic == 'a' and second.topics[1].concepts == []

def test_limit_of_reassessed_concepts(monkeypatch):
    """ The concepts that a course reassesses and defines are up to MAX_CONCEPTS together: the
    defined ones stay, and the reassessed ones beyond the limit are ignored with a warning """
    monkeypatch.setattr(concept_map, 'MAX_CONCEPTS', 3)
    first = read_concept_map(map_of(*'abc'))
    second = read_concept_map({ 'again': { 'reassess': list('abc') }, **map_of('x', 'y') },
        requisites=[first])
    assert second.warnings == [('too_many_concepts', { 'count': 3 })]
    assert list(second.concepts) == ['a', 'x', 'y']

# Relations ----------------------------------------------------------------------------------------

def test_cycles_between_maps():
    """ The concepts of a course may make a cycle with the ones of the courses that it requires:
    only the course whose relations are in the cycle gets the warning, and a cycle inside a map is
    not told again in the courses that require it """
    first = read_concept_map(map_of('b', 'c', a={ 'depends_on': ['b'] }))
    second = read_concept_map({ 'all': { 'reassess': [{ 'b': { 'depends_on': ['x'] } }],
        'concepts': { 'x': { 'depends_on': ['a'] } } } }, requisites=[first])
    assert second.warnings == [('relation_cycle', { 'type': 'depends_on', 'concepts': 'a, b, x' })]
    assert not first.warnings
    looped = read_concept_map(map_of(a={ 'depends_on': ['b'] }, b={ 'depends_on': ['a'] }))
    assert len(looped.warnings) == 1
    third = read_concept_map(map_of(x={ 'depends_on': ['a'] }), requisites=[looped])
    assert not third.warnings and len(third.relations) == 3

# Requisites ---------------------------------------------------------------------------------------

def test_requisites_through_other_courses():
    """ A course knows the concepts of the courses that it requires, and the ones of the courses
    that these require, the nearest ones first, but not the ones of the courses that require it """
    catalog = { 'd': course_of('D', prerequisites=['c'], corequisites=['b']),
        'a': course_of('A'), 'b': course_of('B', prerequisites=['a']),
        'c': course_of('C', prerequisites=['a']) }
    maps = course_maps(catalog)
    assert { name: list(value.known) for name, value in maps.items() } == {
        'A': ['a'], 'B': ['b', 'a'], 'C': ['c', 'a'], 'D': ['d', 'c', 'b', 'a'] }
    assert { name: list(value.concepts) for name, value in maps.items() } == {
        'A': ['a'], 'B': ['b'], 'C': ['c'], 'D': ['d'] }
    assert not any(value.warnings for value in maps.values())

def test_mutual_corequisites():
    """ Two courses may be corequisites of each other, and each one reassess and relate to the
    concepts of the other one """
    catalog = {
        'theory': course_of('T', { 'all': { 'reassess': ['write'], 'concepts': {
            'think': None } } }, corequisites=['lab']),
        'lab': course_of('L', { 'all': { 'reassess': ['think'], 'concepts': {
            'write': { 'depends_on': ['think'] } } } }, corequisites=['theory']) }
    maps = course_maps(catalog)
    assert list(maps['T'].concepts) == ['write', 'think']
    assert list(maps['L'].concepts) == ['think', 'write']
    assert maps['T'].relations == maps['L'].relations == [('write', 'depends_on', 'think')]
    assert not maps['T'].warnings and not maps['L'].warnings

def test_unknown_requisites():
    """ The requisites are the keys of other courses of the catalog: the names of courses, other
    keys, the course itself, and the courses that are not valid are ignored with a warning, and so
    is a value that is not a list of texts. The course keeps its map """
    catalog = { 'a': course_of('CI0112'),
        'b': course_of('CI0113', prerequisites=['CI0112', 'b', 'a'], corequisites=['invalid']),
        'c': course_of('CI0114', prerequisites='a', corequisites=None, reassess_weight=-1),
        'invalid': { 'type': 'course' } }
    courses = linked_courses(catalog)
    assert list(courses) == ['CI0112', 'CI0113', 'CI0114']
    assert courses['CI0113'].get_warnings() == [
        ('unknown_requisite', { 'field': 'prerequisites', 'course': 'CI0112' }),
        ('unknown_requisite', { 'field': 'prerequisites', 'course': 'b' }),
        ('unknown_requisite', { 'field': 'corequisites', 'course': 'invalid' })]
    assert list(courses['CI0113'].concept_map.known) == ['ci0113', 'ci0112']
    assert [(code, params['field'], params['kind']) for code, params
        in courses['CI0114'].get_warnings()] == [
            ('invalid_entry_field', 'prerequisites', 'requisites'),
            ('invalid_entry_field', 'corequisites', 'requisites'),
            ('invalid_entry_field', 'reassess_weight', 'weight')]
    assert list(courses['CI0114'].concept_map.concepts) == ['ci0114']

def test_limit_of_requisites(monkeypatch):
    """ A course requires up to MAX_REQUISITES courses, directly or through others: the concepts of
    the rest are not known, with a warning """
    monkeypatch.setattr(repo_course, 'MAX_REQUISITES', 2)
    catalog = { f'c{number}': course_of(f'C{number}', prerequisites=[f'c{number + 1}'])
        for number in range(3) }
    catalog['c3'] = course_of('C3')
    assert list(course_maps(catalog)['C0'].known) == ['c0', 'c1', 'c2']
    courses = linked_courses(catalog)
    assert courses['C0'].get_warnings() == [('too_many_requisites', { 'count': 2 })]
    assert not courses['C1'].get_warnings()

def test_concepts_defined_in_several_courses():
    """ A concept that a course and one that it requires define is the one of the course, with a
    warning that tells to define it once """
    catalog = { 'a': course_of('A', map_of(loop='Loop')),
        'b': course_of('B', map_of(loop='Cycle'), prerequisites=['a']) }
    maps = course_maps(catalog)
    assert maps['B'].name('loop', 'en') == 'Cycle'
    assert maps['B'].warnings == [('shared_concept', { 'concept': 'loop' })]
    assert not maps['A'].warnings

def test_map_of_one_course():
    """ A page needs the map of its course, so only that one is linked with the ones of the courses
    that it requires, and a pull links none, whatever the number of courses """
    catalog = { 'a': course_of('A'), 'b': course_of('B', prerequisites=['a']),
        'c': course_of('C', prerequisites=['b']) }
    for linked, known in ((None, []), ('B', ['b', 'a'])):
        courses, invalid = parse_courses(copy.deepcopy(catalog), 'repo', linked)
        assert invalid == 0
        assert { name: list(course.concept_map.known) for name, course in courses.items() } == {
            'A': [], 'B': known, 'C': [] }

# Pages --------------------------------------------------------------------------------------------

def test_pages_of_a_course_with_requisites(client, professor, student, make_repo):
    """ The problems of a course cite the concepts of the ones that it requires without warnings,
    with their names, and the page of its section and the Concepts tab of its students have the
    concepts that it reassesses and defines, in its topics, and not the other ones """
    make_repo(professor, FILES)
    section_id = support.add_section(app, 'CI0113')
    support.enroll(app, student, section_id)
    client.login(professor)
    assert warnings(client.get('/problem/CI0113/average').text) == [
        'The concept curso is not in the concept map of the course: did you mean cursor?']
    response = client.get('/problem/CI0113/average/info')
    assert support.cells(response, 'concepts', 'dd') == [
        'warning Standard input, Counter-controlled loop, Iterator, curso']
    progress = section_progress(client.get(f'/section/{section_id}'), 'concepts')
    assert 'Collection-controlled loop' in json.dumps(progress)
    assert 'Standard input' not in json.dumps(progress)
    client.login(student)
    page = html.unescape(client.get('/course/CI0113').text)
    table = page[page.index('concept_table'):]
    names = ['Data input/output', 'File', 'Cursor', 'Unsigned integer', 'Flow control',
        'Counter-controlled loop', 'Collection-controlled loop', 'Generic programming', 'Iterator']
    positions = [re.search(rf'>\s*{re.escape(name)}\s*<', table).start() for name in names]
    assert positions == sorted(positions)
    assert 'Standard input' not in table

def test_warnings_of_the_requisites(client, professor, make_repo):
    """ The problem pages of a course tell its professor, in their language, the mistakes of its
    requisites and of the concepts that it reassesses """
    make_repo(professor, { **FILES,
        'courses/progra2.yaml': PROGRA2.replace('[progra1]', '[progra1, CI0112]'),
        'courses/progra2-concepts.yaml': PROGRA2_CONCEPTS.replace('- file\n', '- files\n') })
    client.login(professor)
    shown = warnings(client.get('/problem/CI0113/average').text)
    assert any('ignored CI0112 in prerequisites, which must be the key' in text for text in shown)
    assert any('ignored files in reassess of input_output' in text for text in shown)
