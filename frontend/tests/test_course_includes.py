""" Courses in files of their own, which the catalog of a course repo includes (#222): the paths of
an included course are relative to the root of the repo, the includes that cannot be used leave
out only their courses with their errors, and the limits of the files. The errors that a pull
reports are in test_repos.py. See "Course repositories" in design/readme.adoc """
import json

import conftest
import support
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
    monkeypatch.setattr(course_config, 'MAX_SIZE', len(catalog) + 30)
    catalog, errors = load_catalog(tmp_path / 'other', { 'vygoj.json': catalog,
        'a.yaml': 'type: course\nname: A\n', 'b.yaml': 'type: course\nname: B\n' })
    assert list(catalog) == ['a']
    assert errors[0] == { 'course': 'b', 'file': 'b.yaml', 'error': 'too_big' }
    assert errors[1] == { 'course': 'x' * MAX_REPORTED_LENGTH,
        'file': 'y' * MAX_REPORTED_LENGTH, 'error': 'invalid_include' }

def test_problems_of_an_included_course(client, professor, course_repo):
    """ The pages of a course of an included file read its problems and images from their paths
    relative to the root of the repo """
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': {
        'include': 'courses/progra1.json' } }), 'courses/progra1.json': json.dumps(PROGRA1) })
    client.login(professor)
    page = client.get('/problem/CI0112/sum')
    assert page.status_code == 200 and 'Write the sum of two numbers.' in page.text
    assert client.get('/course/CI0112/files/img/course.svg').status_code == 200
