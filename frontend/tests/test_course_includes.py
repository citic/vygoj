""" Courses in files of their own, which the catalog of a course repo includes (#222): the paths of
an included course are relative to the root of the repo, the includes that cannot be used leave
out only their courses with their errors, and the limits of the files; and the concept maps in
files of their own, which leave their course without a map when they cannot be used (#227). The
errors that a pull reports are in test_repos.py. See "Course repositories" in design/readme.adoc """
import json

import conftest
import support
from support import linked_courses
from test_page_changes import warnings
import config_includes
from content.material_folder import material_path
from courses import course_config
from courses.course_config import MAX_INCLUDES, MAX_REPORTED_LENGTH, CourseConfig
from courses.repo_course import parse_courses
from repos.git_tree import GitTree

app = conftest.app

# A course of the sample catalog, which a file of the folder courses/ has
PROGRA1 = json.loads(support.SAMPLE_FILES['vygoj.json'])['progra1']

def load_catalog(tmp_path, files: dict, links: dict = None) -> tuple:
    """ Commit the files and links in a new repo, and return the courses of its catalog and the
    errors of its includes """
    repo = str(tmp_path / 'repo')
    config = CourseConfig(GitTree(repo, support.commit_files(repo, files, links)))
    return config.load(''), config.include_errors

def test_included_courses(tmp_path):
    """ The catalog includes courses in JSON and in YAML, in the order of its keys, among the
    courses written in it, and the folders of their materials are relative to the root of the
    repo, not to the folder of the included file """
    catalog, errors = load_catalog(tmp_path, {
        'vygoj.yaml': ('progra1: {include: courses/progra1.json}\n'
            'inline: {type: course, name: CS101}\n'
            'progra2:\n  include: ./courses/../courses/progra2.yaml\n'),
        'courses/progra1.json': json.dumps(PROGRA1),
        'courses/progra2.yaml': 'type: course\nname: CI0113\n',
    })
    assert list(catalog) == ['progra1', 'inline', 'progra2']
    assert catalog['progra1'] == PROGRA1 and not errors
    assert catalog['progra2'] == { 'type': 'course', 'name': 'CI0113' }
    courses, invalid = parse_courses(catalog, '/repo')
    assert invalid == 0 and list(courses) == ['CI0112', 'CS101', 'CI0113']
    assert material_path(courses['CI0112'].find_symbol('sum')) == 'intro/sum'

def test_includes_that_cannot_be_used(tmp_path):
    """ An include whose file cannot be used leaves out its course, and keeps why: an entry with
    other keys, a path that is not a .json or .yaml file inside the repo, a missing file, a
    symbolic link (also to a file of the repo) or a folder, and a file that is not valid or not an
    object. An included file cannot include others: its include is not read """
    catalog, errors = load_catalog(tmp_path, {
        'vygoj.json': json.dumps({
            'missing': { 'include': 'courses/missing.yaml' },
            'out': { 'include': '../courses/ok.yaml' },
            'absolute': { 'include': '/etc/ok.yaml' },
            'text': { 'include': 'courses/notes.txt' },
            'number': { 'include': 42 },
            'fields': { 'include': 'courses/ok.yaml', 'name': 'CI0199' },
            'link': { 'include': 'courses/link.yaml' },
            'folder': { 'include': 'courses/folder.yaml' },
            'invalid': { 'include': 'courses/invalid.yaml' },
            'list': { 'include': 'courses/list.json' },
            'nested': { 'include': 'courses/nested.yaml' },
            'ok': { 'include': 'courses/ok.yaml' },
        }),
        'courses/ok.yaml': 'type: course\nname: CI0112\n',
        'courses/notes.txt': 'type: course\nname: CI0113\n',
        'courses/folder.yaml/info.yaml': 'type: course\nname: CI0114\n',
        'courses/invalid.yaml': 'type: [course\n',
        'courses/list.json': '[]',
        'courses/nested.yaml': 'include: courses/ok.yaml\n',
    }, links={ 'courses/link.yaml': 'ok.yaml' })
    assert [(error['course'], error['error']) for error in errors] == [
        ('missing', 'missing_file'), ('out', 'invalid_include'), ('absolute', 'invalid_include'),
        ('text', 'invalid_include'), ('number', 'invalid_include'), ('fields', 'invalid_include'),
        ('link', 'not_file'), ('folder', 'not_file'), ('invalid', 'invalid_file'),
        ('list', 'not_object')]
    assert errors[0] == { 'course': 'missing', 'file': 'courses/missing.yaml',
        'error': 'missing_file' }
    assert errors[4]['file'] == '42'
    assert catalog == { 'nested': { 'include': 'courses/ok.yaml' },
        'ok': { 'type': 'course', 'name': 'CI0112' } }
    courses, invalid = parse_courses(catalog, '/repo')
    assert list(courses) == ['CI0112'] and invalid == 1

def test_limits_of_the_includes(tmp_path, monkeypatch):
    """ A catalog includes up to MAX_INCLUDES files, which are read only if they fit with it in
    MAX_SIZE bytes, by the sizes of their entries, in the order of the catalog. The key and the
    file of an error are bounded, since the page of the professor shows them """
    includes = { f'c{number}': { 'include': 'course.yaml' } for number in range(MAX_INCLUDES + 1) }
    catalog, errors = load_catalog(tmp_path, { 'vygoj.json': json.dumps(includes),
        'course.yaml': 'type: course\n' })
    assert len(catalog) == MAX_INCLUDES
    assert errors == [{ 'course': f'c{MAX_INCLUDES}', 'file': 'course.yaml',
        'error': 'too_many_includes' }]
    catalog = json.dumps({ 'a': { 'include': 'a.yaml' }, 'b': { 'include': 'b.yaml' },
        'x' * 500: { 'include': 'y' * 500 } })
    monkeypatch.setattr(config_includes, 'MAX_SIZE', len(catalog) + 30)
    catalog, errors = load_catalog(tmp_path / 'other', { 'vygoj.json': catalog,
        'a.yaml': 'type: course\nname: A\n', 'b.yaml': 'type: course\nname: B\n' })
    assert list(catalog) == ['a']
    assert errors[0] == { 'course': 'b', 'file': 'b.yaml', 'error': 'too_big' }
    assert errors[1] == { 'course': 'x' * MAX_REPORTED_LENGTH,
        'file': 'y' * MAX_REPORTED_LENGTH, 'error': 'invalid_include' }

def test_included_concept_maps(tmp_path):
    """ The concept map of a course may be in a file of its own, from the root of the repo, whether
    the course is in the catalog or in an included file. Its file has the topics, and cannot
    include others: a topic may only have that name inside another one """
    concept_map = PROGRA1['concept_map']
    course = { **PROGRA1, 'concept_map': { 'include': 'courses/progra1-concepts.json' } }
    catalog, errors = load_catalog(tmp_path, {
        'vygoj.json': json.dumps({ 'progra1': { 'include': 'courses/progra1.json' },
            'inline': { 'type': 'course', 'name': 'CS101',
                'concept_map': { 'include': './courses/nested.yaml' } } }),
        'courses/progra1.json': json.dumps(course),
        'courses/progra1-concepts.json': json.dumps(concept_map),
        'courses/nested.yaml': ('include: courses/progra1-concepts.json\n'
            'loops: { topics: { include: { concepts: { loop: Loop } } } }\n'),
    })
    assert catalog['progra1'] == PROGRA1 and not errors
    courses = linked_courses(catalog)
    assert not courses['CI0112'].get_warnings()
    assert list(courses['CI0112'].concept_map.concepts) == ['addition', 'output', 'cursor']
    assert courses['CS101'].get_warnings() == [('nested_concept_map_include', {})]
    assert list(courses['CS101'].concept_map.concepts) == ['loop']

def test_concept_maps_that_cannot_be_included(tmp_path):
    """ An include of a concept map whose file cannot be used leaves its course without a map, with
    a warning that tells the file and why, and never leaves out the course """
    includes = { 'missing': 'courses/missing.yaml', 'out': '../concepts.yaml', 'number': 42,
        'link': 'courses/link.yaml', 'folder': 'courses/folder.yaml',
        'invalid': 'courses/invalid.yaml', 'list': 'courses/list.json', 'long': 'y' * 500 }
    catalog = { key: { 'type': 'course', 'name': key, 'concept_map': { 'include': path } }
        for key, path in includes.items() }
    catalog['fields'] = { 'type': 'course', 'name': 'fields',
        'concept_map': { 'include': 'courses/ok.yaml', 'loops': None } }
    catalog, errors = load_catalog(tmp_path, { 'vygoj.json': json.dumps(catalog),
        'courses/ok.yaml': 'loops: { concepts: { loop: Loop } }\n',
        'courses/folder.yaml/info.yaml': 'loops: { concepts: { loop: Loop } }\n',
        'courses/invalid.yaml': 'loops: [\n', 'courses/list.json': '[]',
    }, links={ 'courses/link.yaml': 'ok.yaml' })
    courses = linked_courses(catalog)
    assert not errors and list(courses) == list(catalog)
    assert { name: course.get_warnings() for name, course in courses.items() } == {
        name: [('concept_map_include', { 'file': file, 'reason': reason })]
        for name, file, reason in (('missing', 'courses/missing.yaml', 'missing_file'),
            ('out', '../concepts.yaml', 'invalid_include'), ('number', '42', 'invalid_include'),
            ('link', 'courses/link.yaml', 'not_file'),
            ('folder', 'courses/folder.yaml', 'not_file'),
            ('invalid', 'courses/invalid.yaml', 'invalid_file'),
            ('list', 'courses/list.json', 'not_object'),
            ('long', 'y' * MAX_REPORTED_LENGTH, 'invalid_include'),
            ('fields', 'courses/ok.yaml', 'invalid_include')) }
    assert not any(course.concept_map.concepts for course in courses.values())

def test_limits_of_the_included_concept_maps(tmp_path, monkeypatch):
    """ The files of the concept maps count with the ones of the courses in the limits of the
    includes, their number and their size, and the courses are included first """
    concept_map = 'loops: { concepts: { loop: Loop } }\n'
    courses = { f'c{number}': f'type: course\nname: C{number}\nconcept_map: {{ include: m.yaml }}\n'
        for number in range(2) }
    files = { 'vygoj.json': json.dumps({ key: { 'include': f'{key}.yaml' } for key in courses }),
        'm.yaml': concept_map, **{ f'{key}.yaml': text for key, text in courses.items() } }
    monkeypatch.setattr(course_config, 'MAX_INCLUDES', 3)
    catalog, errors = load_catalog(tmp_path, files)
    loaded = linked_courses(catalog)
    assert not errors and list(loaded['C0'].concept_map.concepts) == ['loop']
    assert loaded['C1'].get_warnings() == [('concept_map_include',
        { 'file': 'm.yaml', 'reason': 'too_many_includes' })]
    monkeypatch.setattr(course_config, 'MAX_INCLUDES', MAX_INCLUDES)
    size = len(files['vygoj.json']) + sum(len(text) for text in courses.values())
    monkeypatch.setattr(config_includes, 'MAX_SIZE', size + len(concept_map))
    catalog, errors = load_catalog(tmp_path / 'other', files)
    loaded = linked_courses(catalog)
    assert not errors and list(loaded['C0'].concept_map.concepts) == ['loop']
    assert loaded['C1'].get_warnings() == [('concept_map_include',
        { 'file': 'm.yaml', 'reason': 'too_big' })]

def test_problems_of_an_included_course(client, professor, course_repo):
    """ The pages of a course of an included file read its problems and images from their paths
    relative to the root of the repo """
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': {
        'include': 'courses/progra1.json' } }), 'courses/progra1.json': json.dumps(PROGRA1) })
    client.login(professor)
    page = client.get('/problem/CI0112/sum')
    assert page.status_code == 200 and 'Write the sum of two numbers.' in page.text
    assert client.get('/course/CI0112/files/img/course.svg').status_code == 200

def test_page_of_a_course_without_its_concept_map(client, professor, course_repo):
    """ A course whose concept map could not be included keeps its pages, and the ones of its
    problems tell its professor the file and why """
    course = { **PROGRA1, 'concept_map': { 'include': 'courses/concepts.yaml' } }
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': course }) })
    client.login(professor)
    assert client.get('/course/CI0112').status_code == 200
    assert warnings(client.get('/problem/CI0112/sum').text) == ['The course has no concept map, '
        'because courses/concepts.yaml could not be included: the repository has no such file']
