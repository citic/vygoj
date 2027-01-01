""" The check of the files of a course repo with the schemas (tools/check_repo.py, make check-repo):
the files that it finds, the ones that it skips, and the errors that it tells. test_schemas.py
checks what the schemas accept """
import json
import os

import pytest

import check_repo
import support
from check_repo import RepoCheck, RepoError
from test_schemas import course_with, valid_problem
from config_file import MAX_SIZE
from courses.course_config import MAX_INCLUDES

PROBLEM = json.dumps(valid_problem())

def check(folder, files: dict, links: dict = None) -> dict:
    """ Return the errors of the files of a repo made in the folder, by the path of the file """
    support.commit_files(str(folder), files, links)
    return RepoCheck(str(folder)).errors

def catalog_of(*contents, **fields) -> str:
    """ Return a catalog in JSON with a course of the contents and fields """
    return json.dumps({ 'progra1': course_with(*contents, **fields) })

def test_valid_repo(tmp_path, capsys):
    """ The catalog, the files that it includes, and the problems are checked, each one once, with
    the schema of its kind, and a repo without errors gives the status 0 """
    support.commit_files(str(tmp_path), {
        'vygoj.yaml': 'progra1: {include: courses/info.yaml}',
        'courses/info.yaml': 'type: course\nname: CI0112\nconcept_map: {include: maps/io.json}',
        'maps/io.json': json.dumps({ 'io': { 'concepts': { 'stdin': 'Input' } } }),
        'sum/info.yaml': 'authors: [Ann]\nconcepts: [stdin]\ncreation_date: 2026-12-05\n'
            'languages: [c]\ntests: {004: {points: 2}}',
        'sum/readme.adoc': '= Sum' })
    assert check_repo.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out == '4 files checked, 0 errors in 0 files\n'

def test_errors_of_each_file(tmp_path, capsys):
    """ Each error tells its file, its place, with the names of the materials instead of their
    indexes, and what is wrong, and the status is 1 """
    support.commit_files(str(tmp_path), {
        'vygoj.json': catalog_of({ 'type': 'section', 'folder': 'intro', 'contents': [
            { 'type': 'problem', 'folder': 'sum', 'initial': ['data'] }] },
            concept_map={ 'include': 'io.json' }),
        'io.json': json.dumps({ 'io': { 'concepts': { 'stdin': { 'name': 'Input',
            'synonyms': { 'en': ['Standard input'], 'notes': ['Review'] } } } } }),
        'intro/sum/info.yaml': json.dumps(valid_problem(maxDuration=2)),
        'max/vygoj.json': json.dumps(valid_problem(tools=['asan', 'lnt'])) })
    assert check_repo.main([str(tmp_path)]) == 1
    lines = capsys.readouterr().out.splitlines()
    for line, texts in zip(lines, (
            ('vygoj.json: progra1.contents[intro].contents[sum]: ', "'initial' was unexpected"),
            ('io.json: io.concepts.stdin.synonyms: ', "'notes' does not match"),
            ('intro/sum/info.yaml: ', "'maxDuration' was unexpected"),
            ('max/vygoj.json: tools[1]: ', "'lnt' is not one of")), strict=False):
        assert line.startswith(texts[0]) and texts[1] in line
    assert lines[4:] == ['4 files checked, 4 errors in 4 files']

def test_files_that_cannot_be_read(tmp_path):
    """ A file that is not valid, or not an object, tells why, and the others are checked """
    errors = check(tmp_path, { 'vygoj.json': catalog_of(), 'list/info.json': '[]',
        'alias/info.yaml': 'title: &a Sum\nnotes: [*a]', 'latin/info.yaml': b'title: Canci\xf3n',
        'big/info.json': '{"title": "' + 'x' * MAX_SIZE + '"}', 'sum/info.json': PROBLEM,
        'dash/info.yaml': 'authors:\n  - Ann\n - Bob' })
    assert errors['list/info.json'] == ['it is not an object']
    assert errors['big/info.json'] == [f'it has more than {MAX_SIZE} bytes']
    assert 'aliases are not allowed' in errors['alias/info.yaml'][0]
    [error] = errors['dash/info.yaml']
    assert 'line 3, column 2' in error and '\n' not in error
    assert 'not valid JSON or YAML' in errors['latin/info.yaml'][0]
    assert errors['vygoj.json'] == errors['sum/info.json'] == []

def test_includes(tmp_path):
    """ The files that the catalog or a course include must be files of the repo, and the catalog
    includes up to MAX_INCLUDES """
    errors = check(tmp_path / 'missing', { 'vygoj.json': json.dumps({
        'progra1': { 'include': 'progra1.yaml' }, 'progra2': { 'include': 'link.yaml' },
        'progra3': { 'include': '../progra3.yaml' }, 'progra4': { 'include': 'progra4.json' } }),
        'progra4.json': json.dumps(course_with(concept_map={ 'include': 'maps/io.yaml' })) },
        links={ 'link.yaml': 'progra4.json' })
    assert errors['vygoj.json'][1:] == [
        'include: progra1.yaml does not exist, or git ignores it',
        'include: link.yaml is not a file']
    assert errors['vygoj.json'][0].startswith('progra3.include: ')
    assert errors['progra4.json'] == ['include: maps/io.yaml does not exist, or git ignores it']
    errors = check(tmp_path / 'many', { 'vygoj.json': json.dumps({
        f'progra{number}': { 'include': 'progra.json' } for number in range(MAX_INCLUDES + 1) }),
        'progra.json': json.dumps(course_with()) })
    assert errors['vygoj.json'] == [f'it includes more than {MAX_INCLUDES} files']

def test_files_of_the_working_folder(tmp_path):
    """ The check reads the files as they are now, also the ones not committed yet, but not the
    deleted ones, the ones that git ignores, nor symbolic links """
    support.commit_files(str(tmp_path), { 'vygoj.json': catalog_of(), 'sum/info.json': PROBLEM,
        'old/info.json': PROBLEM, '.gitignore': 'build/' }, links={ 'link/info.json': '../x.json' })
    os.remove(tmp_path / 'old' / 'info.json')
    support.write_files(str(tmp_path), { 'sum/info.json': '{}', 'new/info.json': PROBLEM,
        'build/info.json': '{}' })
    errors = RepoCheck(str(tmp_path)).errors
    assert set(errors) == { 'vygoj.json', 'sum/info.json', 'new/info.json' }
    assert errors['sum/info.json'] and not errors['new/info.json']

def test_errors_are_bounded_and_printable(tmp_path):
    """ An error has no control characters, which could change the terminal, and does not repeat a
    long value whole """
    support.commit_files(str(tmp_path), { 'info.json': catalog_of(),
        'sum/info.json': json.dumps(valid_problem(**{ '\x1b[2J': 1, 'title': ['x' * 5000] })) })
    lines = RepoCheck(str(tmp_path)).lines()
    assert all(line.isprintable() and len(line) < 400 for line in lines) and len(lines) == 3

def test_repo_without_catalog(tmp_path):
    """ A repo without catalog is an error, and its problems are checked """
    errors = check(tmp_path, { 'sum/info.json': '{}' })
    assert 'none of vygoj.json' in errors['.'][0] and errors['sum/info.json']

def test_curriculum(tmp_path):
    """ The curriculum of each study plan is checked with its courses and their concept maps, in a
    repo with a catalog or without it """
    files = { 'curriculum.yaml': 'plans:\n'
            '  - {code: 4207, curriculum: {include: plan/4207.yaml}}\n'
            '  - code: "4208"\n'
            '    curriculum: {plan: 4208, courses: [{include: plan/ci0113.yaml}]}\n',
        'plan/4207.yaml': 'plan: "4207"\ncourses:\n  - {include: plan/ci0113.yaml}\n'
            '  - {code: CI-0112, credits: many}\n  - {include: plan/ci0114.yaml}\n',
        'plan/ci0113.yaml': 'code: CI-0113\nhours: {theory: 3}\nconcept_map: {include: io.yaml}',
        'io.yaml': 'io: {objectives: [reuse], topic: {}}' }
    errors = check(tmp_path / 'alone', files)
    assert set(errors) == { 'curriculum.yaml', 'plan/4207.yaml', 'plan/ci0113.yaml', 'io.yaml' }
    assert errors['curriculum.yaml'] == []
    assert [error.partition(': ')[0] for error in errors['plan/4207.yaml']] == [
        'courses[1].credits', 'include']
    assert not errors['plan/ci0113.yaml'] and "'topic' was unexpected" in errors['io.yaml'][0]
    errors = check(tmp_path / 'both', { **files, 'vygoj.json': catalog_of() })
    assert errors['vygoj.json'] == [] and len(errors['plan/4207.yaml']) == 2

def test_list_of_plans(tmp_path):
    """ The codes of the plans are once in the list, and the same as in their curricula, and a
    wrong plan does not stop the check of the others. A file of only a plan is not a list """
    course = 'courses: [{code: CI-0112}]'
    errors = check(tmp_path / 'list', { 'plan.yaml': f'plan: "1"\n{course}',
        'curriculum.yaml': 'plans:\n  - {code: a1, curriculum: {include: plan.yaml}}\n'
            f'  - {{code: A1, curriculum: {{plan: A1, {course}}}}}\n  - 5\n  - {{title: No code}}\n'
            '  - {code: b, start_term: I, curriculum: {include: none.yaml}}\n' })
    assert errors['plan.yaml'] == ['plan: 1 is not a1, its code in the list']
    texts = ' '.join(errors['curriculum.yaml'])
    for text in ('plans: the plan A1 is twice in the list', "'start_year' is a dependency",
            "'code' is a required property", '5 is not of type', 'none.yaml does not exist'):
        assert text in texts
    errors = check(tmp_path / 'plan', { 'curriculum.yaml': f'plan: "1"\n{course}' })
    assert "'plans' is a required property" in errors['curriculum.yaml']

def test_limits_of_each_plan(tmp_path):
    """ The files of a plan have the limits of a single one, without the ones of other plans """
    long = '#' * (MAX_SIZE * 2 // 3)
    plans = [{ 'code': code, 'curriculum': { 'include': f'{code}.yaml' } } for code in 'ab']
    files = { f'{code}.yaml': f'plan: {code}\ncourses: [{{include: {code}1.yaml}}]\n'
        for code in 'ab' } | { 'a1.yaml': f'code: CI-0112\n{long}',
        'b1.yaml': f'code: CI-0113\n{long}', 'curriculum.json': json.dumps({ 'plans': plans }) }
    assert not any(check(tmp_path / 'small', files).values())
    files['a.yaml'] += long
    errors = check(tmp_path / 'large', files)
    assert 'together with the files' in errors['a.yaml'][0] and not errors['b.yaml']

def test_folder_that_is_not_a_repo(tmp_path, capsys):
    """ A folder that git cannot list, or no folder, give the status 2, without a stack trace """
    with pytest.raises(RepoError):
        RepoCheck(str(tmp_path / 'missing'))
    assert check_repo.main([str(tmp_path / 'missing')]) == 2
    assert check_repo.main([]) == 2
    captured = capsys.readouterr()
    assert not captured.out and 'Usage' in captured.err
