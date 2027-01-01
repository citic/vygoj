""" The concepts of the courses that a course requires (its prerequisites and corequisites), which
its materials cite, its concepts relate to, and its topics reassess with their own weight (#227):
the concepts of reassess and their weights, the relations between concepts of several maps, and the
pages of a course that reassesses concepts of another one. The maps are in files of their own, as in
the example of tools/schemas/readme.adoc. The courses that the study plan requires are in
test_linked_maps.py, and the includes that cannot be used in test_course_includes.py. See "Concept
maps" in design/readme.adoc """
import html
import json
import re

import pytest

import conftest
import support
from support import linked_courses, read_concept_map
from test_courses import section_progress
from test_page_changes import warnings
from courses import concept_map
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

def course_maps(catalog: dict, **requisites) -> dict:
    """ Return the concept maps of the courses of the catalog, by the name of their course, linked
    with the ones of the courses that each one requires, the nearest ones first """
    return { name: course.concept_map for name, course
        in linked_courses(catalog, requisites=requisites).items() }

# Reassessed concepts ------------------------------------------------------------------------------

def test_concepts_of_a_required_course(tmp_path):
    """ A course assesses the concepts that its topics reassess and the ones that it defines, in
    its own topics, with the names of the course that defines them. It knows the other concepts of
    the course that it requires, which its materials may cite, but does not assess them. The course
    that it requires may be later in the catalog, and does not change """
    repo = str(tmp_path / 'repo')
    config = CourseConfig(GitTree(repo, support.commit_files(repo, FILES)))
    courses = linked_courses(config.load(''), repo, { 'CI0113': ['CI0112'] })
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
        'b': course_of('B', { 'again': { 'reassess': [item] } }, **fields) }, B=['A'])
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

def test_known_concepts():
    """ A course knows the concepts of the courses that it requires, the nearest ones first, but
    assesses only its own ones """
    maps = course_maps({ name.lower(): course_of(name) for name in 'DABC' }, B=['A'],
        D=['C', 'B', 'A'])
    assert { name: list(value.known) for name, value in maps.items() } == {
        'A': ['a'], 'B': ['b', 'a'], 'C': ['c'], 'D': ['d', 'c', 'b', 'a'] }
    assert { name: list(value.concepts) for name, value in maps.items() } == {
        'A': ['a'], 'B': ['b'], 'C': ['c'], 'D': ['d'] }
    assert not any(value.warnings for value in maps.values())

def test_mutual_corequisites():
    """ Two courses may be corequisites of each other, and each one reassess and relate to the
    concepts of the other one """
    maps = course_maps({
        'theory': course_of('T', { 'all': { 'reassess': ['write'], 'concepts': {
            'think': None } } }),
        'lab': course_of('L', { 'all': { 'reassess': ['think'], 'concepts': {
            'write': { 'depends_on': ['think'] } } } }) }, T=['L'], L=['T'])
    assert list(maps['T'].concepts) == ['write', 'think']
    assert list(maps['L'].concepts) == ['think', 'write']
    assert maps['T'].relations == maps['L'].relations == [('write', 'depends_on', 'think')]
    assert not maps['T'].warnings and not maps['L'].warnings

def test_invalid_weight():
    """ A reassess_weight that is not valid is ignored with a warning, and the course keeps its
    map """
    course = linked_courses({ 'a': course_of('A', reassess_weight=-1) })['A']
    assert [(code, params['field'], params['kind']) for code, params
        in course.get_warnings()] == [('invalid_entry_field', 'reassess_weight', 'weight')]
    assert list(course.concept_map.concepts) == ['a'] and course.concept_map.reassess_weight == 1

def test_concepts_defined_in_several_courses():
    """ A concept that a course and one that it requires define is the one of the course, with a
    warning that tells to define it once """
    catalog = { 'a': course_of('A', map_of(loop='Loop')),
        'b': course_of('B', map_of(loop='Cycle')) }
    maps = course_maps(catalog, B=['A'])
    assert maps['B'].name('loop', 'en') == 'Cycle'
    assert maps['B'].warnings == [('shared_concept', { 'concept': 'loop' })]
    assert not maps['A'].warnings

def test_pull_links_no_maps():
    """ A page needs the map of its course, so only that one is linked with the ones of the courses
    that it requires, and a pull links none, whatever the number of courses """
    courses, invalid = parse_courses({ name: course_of(name) for name in 'AB' }, 'repo')
    assert invalid == 0
    assert all(len(course.concept_map.defined) == 1 and not course.concept_map.known
        for course in courses.values())

# Pages --------------------------------------------------------------------------------------------

def test_pages_of_a_course_with_requisites(client, professor, student, make_repo):
    """ The problems of a course cite the concepts of the ones that it requires without warnings,
    with their names, and the page of its section and the Concepts tab of its students have the
    concepts that it reassesses and defines, in its topics, and not the other ones """
    make_repo(professor, FILES)
    section_id = support.add_section(app, 'CI0113')
    support.require_courses(app, { 'CI0112': ('', ''), 'CI0113': ('CI0112', '') })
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

def test_warnings_of_reassessed_concepts(client, professor, make_repo):
    """ The problem pages of a course tell its professor the mistakes of the concepts that it
    reassesses, also all of them if the study plan does not tell the courses that it requires """
    make_repo(professor, { **FILES,
        'courses/progra2-concepts.yaml': PROGRA2_CONCEPTS.replace('- file\n', '- files\n') })
    support.add_section(app, 'CI0113')
    client.login(professor)
    def ignored():
        found = re.findall(r'ignored (\w+) in reassess', '\n'.join(
            warnings(client.get('/problem/CI0113/average').text)))
        return list(found)
    assert ignored() == ['files', 'cursor', 'counter_loop', 'collection_loop']
    support.require_courses(app, { 'CI0112': ('', ''), 'CI0113': ('CI0112', '') })
    assert ignored() == ['files']
