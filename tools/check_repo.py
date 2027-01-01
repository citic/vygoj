""" Check the files that professors write in a course repo with the schemas of tools/schemas/: its
catalog, the files of the courses and of the concept maps that it includes, the curricula of its
study plans with their includes, and the configuration file of each problem, also of the ones that
no course has yet. It reads the working folder of the repo, so it finds the mistakes before they are
committed, as the judge reads a commit: the same names, formats, and sizes, without the files that
git ignores nor following symbolic links.

make check-repo REPO=~/dev/pexercises, in the folder of the frontend, runs it with the modules of
the judge (PYTHONPATH) and jsonschema, a tool of development. It writes a line per error, and its
exit status is 0 if the files are valid, 1 if they have errors, or 2 if the repo cannot be read. See
"Validators" in tools/schemas/readme.adoc """
import json
import os
import stat
import subprocess
import sys

import jsonschema
from jsonschema.exceptions import best_match
from referencing import Registry, Resource

from config_file import (CONFIG_FILES, CURRICULUM_FILES, MAX_SIZE, ConfigError, find,
    read_object)
from config_includes import include_path, is_include
from courses.course_config import MAX_INCLUDES
from outlines.curriculum_file import MAX_INCLUDES as MAX_CURRICULUM_INCLUDES
from problems.problem_config import entry_label
from repos.git_tree import TreeEntry, join_path

SCHEMAS_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'schemas')

# Seconds that git may take to list the files of the repo
GIT_TIMEOUT = 30
# Most characters of the message of an error, which may have the whole value that is not valid
MAX_MESSAGE_LENGTH = 300

# Why a file cannot be used, by the code of its ConfigError, with the parameters of the error
CONFIG_ERRORS = {
    'too_big': 'it has more than %(size)s bytes',
    'invalid_file': 'it is not valid JSON or YAML in UTF-8: %(error)s',
    'not_object': 'it is not an object',
}

def load_schema(name: str) -> dict:
    """ Return the schema of tools/schemas/ with the name, e.g. problem """
    with open(os.path.join(SCHEMAS_FOLDER, f'{name}.schema.json'), encoding='utf-8') as file:
        return json.load(file)

SCHEMAS = { name: load_schema(name) for name in ('problem', 'course', 'concepts', 'catalog',
    'outline', 'plan', 'curriculum') }
# The schemas refer to each other by URLs relative to their $id, which validators resolve from
# the schemas that they have, without downloading them
REGISTRY = Registry().with_resources((schema['$id'], Resource.from_contents(schema))
    for schema in SCHEMAS.values())
VALIDATORS = { name: jsonschema.Draft202012Validator(schema, registry=REGISTRY)
    for name, schema in SCHEMAS.items() }

class RepoError(Exception):
    """ The files of the repo cannot be listed, e.g. the folder is not a git repo """

class WorkingTree:
    """ The files of the working folder of a repo, with the methods of GitTree that read
    configuration files. It has the files not committed yet, but not the ones that git ignores """

    def __init__(self, path: str):
        """ List the files of the repo in the path. Raise RepoError if git cannot """
        self.path = path
        # Entries of each folder, as {folder: {name: TreeEntry}}
        self.folders = { '': {} }
        for file in self._list_files():
            self._add(file)

    def _list_files(self) -> list:
        """ Return the paths of the files, relative to the folder. Raise RepoError if git fails """
        command = ['git', '-C', self.path, 'ls-files', '--cached', '--others',
            '--exclude-standard', '-z']
        try:
            result = subprocess.run(command, capture_output=True, check=True, timeout=GIT_TIMEOUT)
        except subprocess.CalledProcessError as error:
            raise RepoError(os.fsdecode(error.stderr).strip()) from error
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RepoError(str(error)) from error
        return sorted(set(os.fsdecode(result.stdout).split('\0')) - {''})

    def _add(self, file: str):
        """ Add the entries of the file and of its folders, unless the file was deleted from the
        working folder but not from git yet """
        try:
            status = os.lstat(os.path.join(self.path, file))
        except OSError:
            return
        kind = ('file' if stat.S_ISREG(status.st_mode) else
            'link' if stat.S_ISLNK(status.st_mode) else 'other')
        entry = TreeEntry(kind, status.st_size, file)
        while file:
            folder, _, name = file.rpartition('/')
            self.folders.setdefault(folder, {})[name] = entry
            file, entry = folder, TreeEntry('folder', 0, folder)

    def entries(self, folder: str) -> dict:
        """ Return the entries of the folder, as {name: TreeEntry}, empty if it does not exist """
        return self.folders.get(folder, {})

    def entry(self, path: str) -> TreeEntry | None:
        """ Return the entry of the path, or None if it does not exist """
        folder, _, name = path.rpartition('/')
        return self.entries(folder).get(name)

    def read(self, entry: TreeEntry) -> bytes:
        """ Return the content of the file of the entry, whose size the caller checked """
        with open(os.path.join(self.path, entry.oid), 'rb') as file:
            return file.read()

class RepoCheck:
    """ The check of the files of a course repo, whose errors are kept as texts """

    def __init__(self, path: str):
        """ Check the repo in the path. Raise RepoError if its files cannot be listed """
        self.tree = WorkingTree(path)
        # Errors of each file, as {path: [text]}, in the order in which they are checked. A file
        # without errors has an empty list
        self.errors = {}
        # Bytes of the catalog, or of the curriculum of a plan, and of the files that it includes,
        # and how many it includes
        self.total_size = 0
        self.includes = 0
        self.check_catalog()
        self.check_curricula()
        self.check_problems()

    def check_catalog(self):
        """ Check the catalog of the repo and the files that it includes. A repo may have only the
        curricula of study plans """
        found = find(self.tree, '')
        if found:
            filename, entry = found
            self.total_size = entry.size
            catalog = self.check_file(filename, 'catalog') or {}
            self.check_courses(filename, catalog.values(), 'course', MAX_INCLUDES)
        elif not find(self.tree, '', CURRICULUM_FILES):
            self.errors['.'] = [f'the root of the repo has none of {", ".join(CONFIG_FILES)}']

    def check_curricula(self):
        """ Check the list of study plans of the repo, if it has one, and the curriculum of each
        plan """
        found = find(self.tree, '', CURRICULUM_FILES)
        if not found:
            return
        filename, entry = found
        plans = (self.check_file(filename, 'curriculum') or {}).get('plans')
        codes = set()
        for plan in plans if isinstance(plans, list) else []:
            # The schema tells what is wrong in the others
            if not isinstance(plan, dict) or 'code' not in plan \
                    or not isinstance(plan.get('curriculum'), dict):
                continue
            code = str(plan['code']).strip()
            if code.lower() in codes:
                self.errors[filename].append(f'plans: the plan {code} is twice in the list')
            codes.add(code.lower())
            # Each load reads only the files of a plan, whose limits count the list too
            self.total_size, self.includes = entry.size, 0
            self.check_curriculum(filename, code, plan['curriculum'])

    def check_curriculum(self, filename: str, code: str, curriculum: dict):
        """ Check the curriculum of the plan of the code, in the file of the given name or in the
        one that it includes, and the files that it includes """
        if is_include(curriculum):
            path, curriculum = self.check_include(filename, curriculum, 'plan')
            if curriculum is None:
                return
            filename = path
        other = str(curriculum.get('plan')).strip()
        if 'plan' in curriculum and other.lower() != code.lower():
            self.errors[filename].append(f'plan: {other} is not {code}, its code in the list')
        courses = curriculum.get('courses')
        self.check_courses(filename, courses if isinstance(courses, list) else [], 'outline',
            MAX_CURRICULUM_INCLUDES)

    def check_courses(self, filename: str, courses, schema: str, max_includes: int):
        """ Check the files that the file of the given name includes: the ones of its courses, with
        the schema, and the ones of their concept maps, and their limits """
        for course in courses:
            file = filename
            if is_include(course):
                file, course = self.check_include(filename, course, schema)
            concept_map = course.get('concept_map') if isinstance(course, dict) else None
            if is_include(concept_map):
                self.check_include(file, concept_map, 'concepts')
        if self.includes > max_includes:
            self.errors[filename].append(f'it includes more than {max_includes} files')
        if self.total_size > MAX_SIZE:
            self.errors[filename].append(
                f'it has more than {MAX_SIZE} bytes together with the files that it includes')

    def check_include(self, filename: str, include: dict, schema: str) -> tuple:
        """ Check the file of the include of the given file with the schema of the name, and return
        its path and its object, or None for the ones that it does not have """
        path = include_path(include)
        # The schema of the file with the include tells what is wrong in the path
        if path is None:
            return None, None
        self.includes += 1
        entry = self.tree.entry(path)
        if entry is None or entry.kind != 'file':
            reason = 'does not exist, or git ignores it' if entry is None else 'is not a file'
            self.errors[filename].append(f'include: {path} {reason}')
            return path, None
        self.total_size += entry.size
        return path, self.check_file(path, schema)

    def check_problems(self):
        """ Check the configuration file of each folder but the root, except the files that the
        catalog and the curricula include, whose names may be the ones of configuration files """
        for folder in sorted(self.tree.folders):
            found = find(self.tree, folder) if folder else None
            if found and join_path(folder, found[0]) not in self.errors:
                self.check_file(join_path(folder, found[0]), 'problem')

    def check_file(self, path: str, schema: str) -> dict | None:
        """ Check the file of the path with the schema of the name, keep its errors, and return its
        object, or None if it cannot be read """
        errors = self.errors[path] = []
        try:
            value = read_object(self.tree, self.tree.entry(path), path)
        except ConfigError as error:
            # The errors of the YAML parser have several lines
            errors.append(' '.join((CONFIG_ERRORS[error.code] % error.params).split()))
            return None
        errors.extend(error_text(value, error) for error in VALIDATORS[schema].iter_errors(value))
        return value

    def lines(self) -> list:
        """ Return a line per error, as path: error, and the summary of the check """
        lines = [printable(f'{path}: {error}') for path, errors in self.errors.items()
            for error in errors]
        invalid = sum(1 for errors in self.errors.values() if errors)
        return [*lines, f'{len(self.errors)} files checked, {len(lines)} errors in {invalid} files']

def error_text(value: dict, error: jsonschema.ValidationError) -> str:
    """ Return the text of the error of the object of a file: where it is, and its message. A value
    that may have several forms fails because it has none of them, so the text is the one of the
    form that it resembles the most """
    error = best_match([error])
    place = location(value, error.absolute_path)
    message = error.message
    if len(message) > MAX_MESSAGE_LENGTH:
        half = MAX_MESSAGE_LENGTH // 2
        message = f'{message[:half]} ... {message[-half:]}'
    return f'{place}: {message}' if place else message

def location(value, path) -> str:
    """ Return the path of a value inside the object of a file as a text, where the materials of a
    course have their names instead of their indexes, which are hard to find in a long file, e.g.
    progra1.contents[1.3_loops].contents[collatz].tools[0] """
    text = ''
    for key in path:
        value = value[key]
        if isinstance(key, int):
            label = entry_label(value) if isinstance(value, dict) else ''
            text += f'[{label or key}]'
        else:
            text += f'.{key}' if text else key
    return text

def printable(text: str) -> str:
    """ Return the text with its characters that are not printable escaped, e.g. the sequences that
    control a terminal, since the files may be written by others """
    return ''.join(char if char.isprintable() else char.encode('unicode_escape').decode()
        for char in text)

def main(arguments: list) -> int:
    """ Check the repo of the arguments, and return the exit status """
    if len(arguments) != 1 or not arguments[0]:
        print('Usage: check_repo.py folder', file=sys.stderr)
        return 2
    try:
        # The shell does not expand the ~ of REPO=~/dev/pexercises
        check = RepoCheck(os.path.expanduser(arguments[0]))
    except RepoError as error:
        print(f'{arguments[0]}: {error}', file=sys.stderr)
        return 2
    print('\n'.join(check.lines()))
    return 1 if any(check.errors.values()) else 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
