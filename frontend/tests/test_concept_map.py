""" The concept map of a course in the catalog (#228): its topics, concepts, and relations, the
warnings of the parts that the judge skips, the concepts that problems and pages cite, joined from
their entry in the catalog and their own files and checked against the map, and their names in the
information panel. The concepts of the courses that a course requires are in
test_concept_requisites.py. See "Concept maps" in design/readme.adoc """
import json
import re

import pytest

import conftest
import support
import vyg
from support import linked_courses, read_concept_map
from test_page_changes import warnings
from test_page_questions import needs_asciidoctor
from content.material_cache import MaterialCache
from courses import concept_map
from courses.concept_map import attribute_concepts, entry_concepts, join_concepts, localized
from courses.course_contents import list_materials
from courses.course_controller import CourseController
from courses.repo_course import RepoCourse, parse_courses
from db import db
from pages.page_loader import PageLoader
from problems.problem_loader import ProblemLoader

app = conftest.app

# A map with a topic inside another one, the three forms of concepts, and texts in languages
MAP = {
    'basics': None,
    'io': { 'name': { 'es': 'Entrada y salida', 'en': 'Input and output' }, 'concepts': {
            'variable': None,
            'stdin': 'Standard input',
            'stdout': { 'es': 'Salida estándar', 'en': 'Standard output' },
            'printf': { 'name': { 'es': 'Imprimir' }, 'definition': 'Writes formatted text',
                'synonyms': { 'es': ['imprimir'] }, 'weight': 2, 'notes': ['Also puts'],
                'depends_on': ['loop', 'stdout', 'loop'] } },
        'topics': { 'files': { 'concepts': {
            'fopen': { 'name': 'Open a file', 'is_a': ['stdin'] } } } } },
    'loops': { 'concepts': { 'loop': 'Loop' } } }

def warning_codes(value) -> list:
    """ Return the codes of the warnings of the concept map of the given value """
    return [code for code, _ in read_concept_map(value).warnings]

def topic_codes(topics: list) -> list:
    """ Return the codes of the given topics and of the ones inside them, as (code, level), in the
    order of the tree """
    return [pair for topic in topics
        for pair in [(topic.code, topic.level)] + topic_codes(topic.topics)]

# Reading of maps ----------------------------------------------------------------------------------

def test_topics_concepts_and_relations():
    """ A map has its topics in a tree, its concepts by their code in the order of the tree, the
    concepts of a topic before the topics inside it, and the relations of its concepts without
    repeated ones, also with a concept defined later. Concepts are nothing (named by their code),
    a name, or an object with their fields """
    concepts = read_concept_map(MAP)
    assert not concepts.warnings
    assert topic_codes(concepts.topics) == [('basics', 1), ('io', 1), ('files', 2), ('loops', 1)]
    assert concepts.topics[1].concepts == ['variable', 'stdin', 'stdout', 'printf']
    assert list(concepts.concepts) == ['variable', 'stdin', 'stdout', 'printf', 'fopen', 'loop']
    assert concepts.concepts['fopen'].topic == 'files'
    printf = concepts.concepts['printf']
    assert (printf.definition, printf.synonyms, printf.weight) == ('Writes formatted text',
        { 'es': ['imprimir'] }, 2)
    assert concepts.concepts['loop'].weight == 1
    assert concepts.relations == [('printf', 'depends_on', 'loop'),
        ('printf', 'depends_on', 'stdout'), ('fopen', 'is_a', 'stdin')]

def test_names_in_the_language_of_the_user():
    """ A name is the same in every language, or the one of the language of the user, or else the
    English one, or else the first one; a concept that the map does not have is named by its
    code """
    concepts = read_concept_map(MAP)
    names = [(concepts.name(code, 'es'), concepts.name(code, 'fr'))
        for code in ('variable', 'stdin', 'stdout', 'printf', 'nested')]
    assert names == [('variable', 'variable'), ('Standard input', 'Standard input'),
        ('Salida estándar', 'Standard output'), ('Imprimir', 'Imprimir'), ('nested', 'nested')]
    assert localized(concepts.topics[1].name, 'en') == 'Input and output'
    assert concepts.topics[1].topics[0].name == 'files'

@pytest.mark.parametrize('value, codes', [
    (None, []),
    ({}, []),
    ([], ['invalid_concept_map']),
    ({ 'loops': 'Loops' }, ['invalid_concept_map_field']),
    ({ 'nested loops': {} }, ['invalid_concept_code']),
    ({ 'include': 'courses/progra1-concepts.yaml' }, ['nested_concept_map_include']),
    ({ 'loops': { 'topics': { 'include': None } } }, []),
    ({ 'loops': { 'topics': [] } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concept': {} } }, ['unknown_concept_map_field']),
    ({ 'loops': { 'concepts': ['loop'] } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'name': '' } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'for loop': None } } }, ['invalid_concept_code']),
    ({ 'loops': { 'concepts': { 'loop': 5 } } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'nam': 'Loop' } } } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'name': 'Loop', 'es': 'Ciclo' } } } },
        ['unknown_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'weight': -1 } } } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'weight': True } } } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'synonyms': 'cycle' } } } },
        ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'definition': 'd' * 2001 } } } },
        ['invalid_concept_map_field']),
    ({ 'a': { 'concepts': { 'loop': None } }, 'b': { 'concepts': { 'loop': None } } },
        ['repeated_concept']),
    ({ 'loops': { 'concepts': { 'loop': { 'is_a': 'cycle' } } } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'is_a': [5] } } } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'concepts': { 'loop': { 'is_a': ['cycle'] } } } }, ['unknown_relation_concept']),
    ({ 'loops': { 'concepts': { 'loop': { 'part_of': ['cycle'], 'weight': 1 } } } },
        ['unknown_concept_map_field']),
    ({ 'loops': { 'reassess': 'loop' } }, ['invalid_concept_map_field']),
    ({ 'loops': { 'reassess': { 'loop': None } } }, ['invalid_concept_map_field']),
])
def test_invalid_parts_are_skipped(value, codes):
    """ The parts of a map that are not valid are skipped with a warning for the professor: a map
    that is not an object, unknown fields, values of other types, invalid codes, an include in the
    file of a map, repeated concepts, and relations with concepts that the map does not have """
    assert warning_codes(value) == codes

def test_warnings_tell_where():
    """ The warnings of a map tell the field and the topic or concept of the mistake """
    concepts = read_concept_map({ 'loops': { 'concepts': {
        'loop': { 'weight': 'x', 'is_a': ['cycle'] }, 'for loop': None } } })
    assert concepts.warnings == [
        ('invalid_concept_map_field', { 'place': 'loop', 'field': 'weight', 'kind': 'weight' }),
        ('invalid_concept_code', { 'code': 'for loop', 'place': 'loops' }),
        ('unknown_relation_concept', { 'place': 'loop', 'field': 'is_a', 'concept': 'cycle' })]
    assert list(concepts.concepts) == ['loop']

def test_cycles_of_relations():
    """ The relations of a type may not make cycles: the warning lists the concepts of the cycles,
    not the ones that only lead to them, and relations of other types do not count """
    concepts = { 'a': { 'depends_on': ['b'], 'is_a': ['b'] }, 'b': { 'depends_on': ['c'] },
        'c': { 'depends_on': ['a', 'e'] }, 'd': { 'depends_on': ['a'] }, 'e': { 'is_a': ['f'] },
        'f': { 'is_a': ['e'] } }
    assert read_concept_map({ 'all': { 'concepts': concepts } }).warnings == [
        ('relation_cycle', { 'type': 'is_a', 'concepts': 'e, f' }),
        ('relation_cycle', { 'type': 'depends_on', 'concepts': 'a, b, c' })]
    concepts.update(c={ 'depends_on': ['e'] }, f=None)
    assert not read_concept_map({ 'all': { 'concepts': concepts } }).warnings
    concepts.update(d={ 'depends_on': ['d'] })
    assert read_concept_map({ 'all': { 'concepts': concepts } }).warnings == [
        ('relation_cycle', { 'type': 'depends_on', 'concepts': 'd' })]

def test_limits_of_maps(monkeypatch):
    """ A map has bounded concepts, topics, levels of topics, and relations: the rest is ignored
    with one warning for each limit. The warnings are bounded too, and the last one counts the
    ones left out """
    monkeypatch.setattr(concept_map, 'MAX_CONCEPTS', 3)
    monkeypatch.setattr(concept_map, 'MAX_TOPICS', 3)
    monkeypatch.setattr(concept_map, 'MAX_TOPIC_DEPTH', 2)
    monkeypatch.setattr(concept_map, 'MAX_RELATIONS', 1)
    deep = { 'topics': { 'b': { 'topics': { 'c': {} } } } }
    value = { 'a': { 'concepts': { 'w': { 'is_a': ['x', 'y'], 'depends_on': ['y'] }, 'x': None,
        'y': { 'is_a': ['x'] }, 'z': None } }, 'deep': deep, 'other': {} }
    concepts = read_concept_map(value)
    assert concepts.warnings == [('too_many_relations', { 'count': 1 }),
        ('too_many_concepts', { 'count': 3 }), ('deep_topics', { 'count': 2 }),
        ('too_many_topics', { 'count': 3 })]
    assert (list(concepts.concepts), len(concepts.relations)) == (['w', 'x', 'y'], 1)
    assert topic_codes(concepts.topics) == [('a', 1), ('deep', 1), ('b', 2)]
    monkeypatch.setattr(concept_map, 'MAX_WARNINGS', 2)
    codes = { f'loop {number}': None for number in range(5) }
    assert read_concept_map({ 'loops': { 'concepts': codes } }).warnings[2:] == [
        ('more_concept_map_warnings', { 'count': 3 })]

# Concepts of materials ----------------------------------------------------------------------------

def sample_problem(value: dict | None) -> vyg.Problem:
    """ Return the problem sum of the sample course with the concept map of the given value """
    catalog = { 'progra1': { **support.SAMPLE_CATALOG['progra1'], 'concept_map': value } }
    course = linked_courses(catalog)['CI0112']
    return course.contents[0].contents[0]

def test_concepts_of_materials():
    """ The concepts of the entry of a material and of its file are joined, once each in their
    order, and the ones that the map does not have get a warning with a similar code, if any, but
    stay. The catalog and the attribute of a page are checked as the configuration file of a
    problem: up to 32 codes of up to 120 characters """
    problem = sample_problem(MAP)
    codes = join_concepts(problem, entry_concepts(problem, ['stdin', 'loop']),
        ['loop', 'stdot', 'nested', 'printf'])
    assert codes == ['stdin', 'loop', 'stdot', 'nested', 'printf']
    assert problem.get_warnings() == [
        ('similar_concept', { 'concept': 'stdot', 'similar': 'stdout' }),
        ('unknown_concept', { 'concept': 'nested' })]
    assert attribute_concepts(problem, ' stdin,stdout  loop,', 'a.adoc') == [
        'stdin', 'stdout', 'loop']
    assert attribute_concepts(problem, None, 'a.adoc') == []
    problem = sample_problem(MAP)
    assert [entry_concepts(problem, 'stdin'), entry_concepts(problem, ['x'] * 33),
        attribute_concepts(problem, ' '.join(['x'] * 33), 'a.adoc'),
        attribute_concepts(problem, 'x' * 121, 'a.adoc')] == [[], [], [], []]
    assert problem.get_warnings() == [
        ('invalid_entry_concepts', { 'material': 'sum', 'kind': 'names' }),
        ('invalid_entry_concepts', { 'material': 'sum', 'kind': 'names' }),
        ('invalid_page_concepts', { 'file': 'a.adoc' }),
        ('invalid_page_concepts', { 'file': 'a.adoc' })]

def test_concepts_without_map():
    """ A course without concepts in its map does not check the concepts of its materials """
    for value in (None, { 'basics': None }):
        problem = sample_problem(value)
        assert join_concepts(problem, ['nested loops']) == ['nested loops']
        assert not problem.get_warnings()

# Courses ------------------------------------------------------------------------------------------

def commit_concepts(course_repo, value=None, sum_concepts=None, page_concepts=None):
    """ Commit the sample catalog with a concept map, the given concepts in the entries of sum and
    cursors, and the given concepts in the configuration file of sum and in the attribute of the
    file of cursors """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    course = catalog['progra1']
    course['concept_map'] = MAP if value is None else value
    contents = course['contents'][0]['contents']
    contents[0]['concepts'] = sum_concepts or ['stdout', 'stdot']
    contents[3]['concepts'] = page_concepts or ['stdout']
    page = support.SAMPLE_FILES['intro/_lessons/cursors.adoc'].replace('= Files and cursors\n',
        '= Files and cursors\n:concepts: fopen, stdout, cursor\n', 1)
    course_repo.commit({ 'vygoj.json': json.dumps(catalog),
        'intro/sum/vygoj.json': json.dumps({ 'concepts': ['printf', 'nested', 'stdin'] }),
        'intro/_lessons/cursors.adoc': page })

def loaded_materials() -> dict:
    """ Return the problems and pages of the sample course by their name, loaded as their pages
    load them """
    with app.test_request_context():
        MaterialCache.clear()
        course = CourseController.load_course(db.session.scalar(db.select(RepoCourse)
            .filter_by(name=support.SAMPLE_COURSE)))
        return { material.name: (ProblemLoader if material.type == 'problem' else PageLoader).load(
            material) for _, material in list_materials(course.contents) }

@needs_asciidoctor
def test_concepts_of_problems_and_pages(client, professor, course_repo):
    """ Problems and pages join the concepts of their entry in the catalog and of their files,
    and their pages tell their professor the ones that the map does not have """
    commit_concepts(course_repo)
    materials = loaded_materials()
    assert materials['sum'].concepts == ['stdout', 'stdot', 'printf', 'nested', 'stdin']
    assert materials['cursors'].concepts == ['stdout', 'fopen', 'cursor']
    assert materials['echo'].concepts == []
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    assert 'The concept stdot is not in the concept map of the course: did you mean stdout?' in page
    assert 'The concept nested is not in the concept map of the course: add it' in page
    assert warnings(client.get('/page/CI0112/cursors').text) == [
        'The concept cursor is not in the concept map of the course: add it to the map, or fix '
        'its code']

def test_names_of_concepts_in_the_information(client, professor, course_repo):
    """ The information panel of a problem names its concepts as the map does, in the language of
    the user, and the ones that the map does not have by their code, after the icon of their
    warning """
    commit_concepts(course_repo)
    client.login(professor)
    response = client.get('/problem/CI0112/sum/info')
    assert support.cells(response, 'concepts', 'dd') == [
        'warning Standard output, stdot, Imprimir, nested, Standard input']
    response = client.get('/problem/CI0112/sum/info', headers={ 'Accept-Language': 'es' })
    assert support.cells(response, 'concepts', 'dd') == [
        'warning Salida estándar, stdot, Imprimir, nested, Standard input']

def test_warnings_of_the_map(client, professor, admin, course_repo):
    """ The problem pages tell the professor who owns the repo the warnings of the concept map of
    the course, and only them """
    value = { 'io': { 'concepts': { 'stdin': { 'is_a': ['files'] }, 'stdout': None } } }
    commit_concepts(course_repo, value, ['stdin'], ['stdout'])
    client.login(professor)
    page = client.get('/problem/CI0112/sum').text
    assert 'The concept map: ignored files in is_a of stdin: neither the map nor' in page
    client.login(admin)
    page = client.get('/problem/CI0112/sum')
    assert page.status_code == 200 and 'The concept map' not in page.text

# Locales ------------------------------------------------------------------------------------------

def test_texts_in_the_locales_of_the_course():
    """ The texts of the map of a course with locales show in the language of the user, or else in
    the main locale of the course, its first one; without locales, in English, or else in the first
    language of the text. The texts in languages that are not locales of the course are ignored,
    with a warning for the first one of each language, and a text without languages left is named
    by its code """
    with_locales = read_concept_map(MAP, ['es', 'en'])
    assert not with_locales.warnings
    assert with_locales.name('stdout', 'fr') == 'Salida estándar'
    assert read_concept_map(MAP).name('stdout', 'fr') == 'Standard output'
    only_spanish = read_concept_map(MAP, ['es'])
    assert only_spanish.warnings == [('unknown_text_locale',
        { 'language': 'en', 'place': 'io', 'locales': 'es' })]
    assert only_spanish.name('stdout', 'en') == 'Salida estándar'
    assert only_spanish.concepts['printf'].synonyms == { 'es': ['imprimir'] }
    english = read_concept_map({ 'io': { 'concepts': {
        'stdin': { 'en': 'Standard input' }, 'loop': { 'name': 'Loop',
            'synonyms': { 'en': ['iteration'], 'fr': ['boucle'] } } } } }, ['es'])
    assert [params['language'] for _, params in english.warnings] == ['en', 'fr']
    assert english.name('stdin', 'en') == 'stdin'
    assert english.concepts['loop'].synonyms == []

@pytest.mark.parametrize('value', ['es', [], ['es', 'es'], ['spa'], ['ES'], [None],
    ['es', 'en', 'fr', 'de', 'it', 'pt', 'ca', 'gl', 'eu']])
def test_invalid_locales(value):
    """ Locales that are not a list of up to 8 different codes of two letters are ignored, with a
    warning for the professor in the course """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['locales'] = value
    courses, invalid = parse_courses(catalog, 'repo')
    course = courses[support.SAMPLE_COURSE]
    assert invalid == 0 and course.locales == []
    assert [code for code, _ in course.get_warnings()] == ['invalid_locales']

@needs_asciidoctor
def test_language_of_the_contents(client, professor, course_repo):
    """ The titles and statements of the problems and pages of a course with locales, the title of
    its course page, and the title and description of its card in the home page are marked with
    its main locale, for browsers and assistive technologies; the ones of a course without locales
    are not """
    client.login(professor)
    for locales, mark in ((None, ''), (['es', 'en'], ' lang="?es"?')):
        catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
        catalog['progra1']['locales'] = locales
        course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
        problem = client.get('/problem/CI0112/sum').text
        assert re.search(rf'<summary><h2{mark}>Sum of two numbers</h2>', problem)
        assert re.search(rf'<div class="?statement"?{mark}>', problem)
        page = client.get('/page/CI0112/cursors').text
        assert re.search(rf'<h2{mark}>Files and cursors</h2>', page)
        assert re.search(rf'<article class="?statement"?{mark}>', page)
        assert re.search(rf'<h2{mark}><span [^>]*>CI0112</span> Programming I</h2>',
            client.get('/course/CI0112').text)
        home = client.get('/').text
        assert re.search(rf'<span class="?course_title"?{mark}>Programming I</span>', home)
        assert re.search(rf'<p class="?description"?{mark}>Introduction to programming', home)
