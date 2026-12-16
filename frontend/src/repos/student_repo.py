""" Student repos: the git repo of each user with the solutions to the problems that they submit
as students (their answers to the questions of pages are in the database, pages/answer.py). Every
user may be a student of courses made by other professors.

Each user has a bare repo, without working tree, in DATA_FOLDER/user/<username>/<STUDENT_REPO_NAME>
(student_repo by default). The solution of a problem has this logical path, which does not exist
on disk:

    <course>/<section code>/<problem>/src/solution.c, tree.h, tree.c...

The section code is the one of the section where the user is enrolled in the course (e.g.
2026b11002, see section_code() in courses/course_section.py), or 0000x00000 for the users who run
its problems without being enrolled, such as its professor. The src folder holds the files of the
solution in each language, told apart by their extensions (solution_extensions()). The student
names the main file, the first one in the Files line of the message of each commit.

The test cases that the user writes for a problem are in the configuration file of the problem,
as in course repos: <course>/<section code>/<problem>/info.yaml, {tests: [{args, stdin, stdout,
stderr, description}, ...]}, without the empty fields, and the texts of several lines as literal
blocks, so they read as the files of a tests folder (yaml_of_tests())

Each problem has a branch problems/<course>/<section code>/<problem> with the linear history of its
solution, a commit per run or save (the Save button of the problem page) with new code or test
cases. The trees of its commits hold the full logical path, so the branches of the problems are
merged without conflicts into the main branch, which is made when the repo is copied or pushed: its
files are the last version of every solution, so it is the working tree of the copies. The user
may push the repo to a remote of their own (origin) """

import os
import re

import yaml
from flask import current_app as app

import vyg
from config_file import ConfigError, parse
from problems.problem_config import MAX_DESCRIPTION_LENGTH
from repos.git_repo import COMMIT_PATTERN, GitError, GitRepo, check_ssh_url, user_folder

# Codes of sections (section_code() of courses/course_section.py): year, letter of the term, campus
# code, and number. They are parts of refs and paths of git, checked before they become them
SECTION_CODE_PATTERN = re.compile(r'[0-9]{4}[abcx][0-9]{5}')
# Names of courses and problems (folders of the course repos, e.g. collatz_3n+1) and files of
# solutions. They are parts of refs and paths of git, so they cannot have dots, slashes, or spaces
NAME_PATTERN = re.compile(r'[A-Za-z0-9_+-]{1,64}')
# Characters of the names of sections that the messages of commits replace with _, and the length
# of those names in messages. Messages are not refs nor paths, but course repos are untrusted, so a
# section name cannot break the line of the message
SECTION_UNSAFE = re.compile(r'[^\w.+-]+')
SECTION_LENGTH = 64
# Actions of the commits made by runs and by saves, which commit without running, after the path
# of the problem in their messages
RUN_ACTION = 'run'
SAVE_ACTION = 'save'
# Line of the messages of the commits of runs with the names of their files in the order of the
# tabs of the editor, which git does not keep: trees sort the files by name
FILES_LINE = 'Files: '
# File with the test cases that the user wrote for a problem
TESTS_FILENAME = 'info.yaml'
FILENAME_PATTERN = re.compile(r'[A-Za-z0-9_-]{1,64}\.[a-z0-9]{1,8}')
# Prefix of the refs of the branches of the problems
PROBLEMS_REFS = 'refs/heads/problems/'
# Branch that merges the branches of the problems, and message of its commits
MAIN_BRANCH = 'main'
MAIN_REF = f'refs/heads/{MAIN_BRANCH}'
MAIN_MESSAGE = 'Merge the solutions of the problems'
# Setting of the config of the repo with the URL of the remote of the user
ORIGIN_SETTING = 'remote.origin.url'
# What a push sends: main and the branches of the problems
PUSH_REFSPECS = (f'{MAIN_REF}:{MAIN_REF}', f'{PROBLEMS_REFS}*:{PROBLEMS_REFS}*')

class StudentRepo(GitRepo):
    """ The bare git repo with the solutions that a user submits as a student """

    def __init__(self, username: str):
        """ Find the folder of the repo from the username of the user """
        super().__init__(os.path.join(user_folder(username), app.config['STUDENT_REPO_NAME']))

    def save_run(self, problem: vyg.Problem, section_code: str, run: vyg.Message,
            action: str = RUN_ACTION) -> tuple:
        """ Commit the files of a run or a save (action, RUN_ACTION or SAVE_ACTION; its language
        and files, {name: code}) as the solution of the problem in the section of the given code,
        and the test cases that the user wrote (checked by check_tests(), None if it did not send
        them), at the end of the branch of the problem, in one commit, unless they did not change.
        The files of the language that the solution no longer has are removed, and problems
        without test cases of the user get no file. Return the last commit of the branch (the new
        one, or the one with that solution), and whether it is new """
        self.create()
        course = problem.get_course().name
        branch = problem_branch(course, section_code, problem.name)
        folder = solution_folder(course, section_code, problem.name)
        old_commit = self.last_commit(branch)
        old_names = self.solution_files(branch, folder, run.language) if old_commit else []
        files = { solution_path(folder, name): code for name, code in run.files.items() }
        if run.tests is not None and (run.tests
                or self.read_tests(course, section_code, problem.name)):
            files[tests_path(course, section_code, problem.name)] = yaml_of_tests(run.tests)
        commit = self.commit_files(branch, files,
            [solution_path(folder, name) for name in old_names if name not in run.files],
            f'{commit_message(problem, section_code, action)}\n\n{FILES_LINE}'
            f'{" ".join(run.files)}')
        return commit, commit != old_commit

    def read_tests(self, course: str, section_code: str, problem: str) -> list:
        """ Return the test cases that the user wrote for the problem in the section of the given
        code, from the last commit of its branch, or an empty list if it has none """
        commit = self.last_commit(problem_branch(course, section_code, problem))
        path = tests_path(course, section_code, problem)
        try:
            data = parse(self.read_file(commit, path), TESTS_FILENAME) if commit else {}
        except GitError:
            # The branch has solutions but no test cases yet
            return []
        except ConfigError:
            data = {}
        tests = check_tests(data.get('tests') if isinstance(data, dict) else None)
        return tests or []

    def versions(self, course: str, section_code: str, problem: str, language: str) -> list:
        """ Return the versions of the solution of the problem in the section of the given code in
        the language, the commits that changed its files, from the oldest to the newest, as
        [commit, time] pairs, with the time in seconds since the epoch """
        folder = solution_folder(course, section_code, problem)
        return self.file_versions(problem_branch(course, section_code, problem),
            [f'{folder}/*.{extension}' for extension in solution_extensions(language)])

    def last_language(self, course: str, section_code: str, problem: str,
            languages: list) -> str | None:
        """ Return the language of the last version of the solution of the problem in the section
        of the given code, the one of the given languages whose main file has the extension of the
        first file of its run (FILES_LINE of its commit), or None if it has none """
        commit = self.last_commit(problem_branch(course, section_code, problem))
        if not commit:
            return None
        message = self.git('log', '-1', '--format=%B', commit).splitlines()
        names = next((line.removeprefix(FILES_LINE).split() for line in message
            if line.startswith(FILES_LINE)), [])
        extension = names[0].rpartition('.')[2] if names else None
        return next((language for language in languages
            if vyg.EXTENSION_LANGUAGES.get(language) == extension), None)

    def last_problem(self, course: str, section_code: str) -> str | None:
        """ Return the name of the problem of the course in the section of the given code whose
        solution got a version last, or None if the user has no solutions there """
        check_names(course)
        check_section_code(section_code)
        # The last part of the ref of the branch is the name of the problem
        return self.git('for-each-ref', '--sort=-committerdate', '--count=1',
            '--format=%(refname:lstrip=-1)', f'{PROBLEMS_REFS}{course}/{section_code}/') or None

    def read(self, commit: str, folder: str, language: str) -> dict:
        """ Return the files of the solution in the language in the folder of the commit (see
        solution_folder()), as {name: code}, in the order of the tabs of its run (the main file
        first) """
        if not COMMIT_PATTERN.fullmatch(commit):
            raise ValueError('invalid commit')
        message = self.git('log', '-1', '--format=%B', commit).splitlines()
        order = next((line.removeprefix(FILES_LINE).split() for line in message
            if line.startswith(FILES_LINE)), [])
        names = sorted(self.solution_files(commit, folder, language),
            key=lambda name: order.index(name) if name in order else len(order))
        return { name: self.read_file(commit, solution_path(folder, name)) for name in names }

    def solution_files(self, commit: str, folder: str, language: str) -> list:
        """ Return the names of the files of the solution in the language in the folder of the
        commit (or the last commit of a branch), sorted by name """
        extensions = solution_extensions(language)
        return sorted(name for name in self.file_names(commit, folder)
            if name.rpartition('.')[2] in extensions)

    def archive_solutions(self) -> bytes:
        """ Return a zip archive with the last version of the solution of every problem, in its
        logical path """
        self.create()
        return self.archive(PROBLEMS_REFS)

    def info(self) -> dict:
        """ Return the number of commits and problems of the repo, and the time of its last
        commit (None if it has none) """
        self.create()
        return {
            'commits': self.commit_count(PROBLEMS_REFS),
            'problems': len(self.refs(PROBLEMS_REFS)),
            'last_commit': self.last_commit_time(PROBLEMS_REFS),
        }

    def solutions_hash(self) -> str:
        """ Return a hash of the solutions of the repo, which changes with each new version of a
        solution """
        return self.refs_hash(PROBLEMS_REFS)

    def origin(self) -> str:
        """ Return the URL of the remote of the user, or an empty string if they have none """
        return self.get_config(ORIGIN_SETTING) or ''

    def set_origin(self, url: str) -> str:
        """ Set the remote of the user to the URL, or remove it if the URL is empty. Raise
        ValueError if it is not an SSH URL of the hosts of REPO_ORIGIN_HOSTS. Return the URL """
        self.create()
        url = url.strip() if isinstance(url, str) else ''
        if url:
            url = check_ssh_url(url, app.config['REPO_ORIGIN_HOSTS'])
        self.set_config(ORIGIN_SETTING, url or None)
        return url

    def build_main(self) -> str | None:
        """ Merge the new commits of the branches of the problems into the main branch, and make
        it the default branch. Return its last commit, or None if the repo has no solutions """
        commit = self.merge_branches(MAIN_REF, PROBLEMS_REFS, MAIN_MESSAGE)
        if commit:
            self.git('symbolic-ref', 'HEAD', MAIN_REF)
        return commit

    def copy_with_tree(self, folder: str, timeout: float) -> GitRepo:
        """ Copy the repo to the folder with the main branch in its working tree. Raise
        ValueError if the repo has no solutions """
        if not self.build_main():
            raise ValueError('empty repo')
        return self.copy_to(folder, MAIN_BRANCH, timeout)

    def push_to_origin(self, ssh_command: str, timeout: float) -> str:
        """ Push main and the branches of the problems to the remote of the user, with the given
        ssh command. Raise ValueError if the user has no valid remote or no solutions """
        # Checked again, in case the hosts of config.py changed since the user set it
        check_ssh_url(self.origin(), app.config['REPO_ORIGIN_HOSTS'])
        if not self.build_main():
            raise ValueError('empty repo')
        return self.push('origin', list(PUSH_REFSPECS), ssh_command, timeout)

def problem_branch(course: str, section_code: str, problem: str) -> str:
    """ Return the ref of the branch with the history of the solution of the problem in the section
    of the given code """
    return f'{PROBLEMS_REFS}{problem_folder(course, section_code, problem)}'

def problem_folder(course: str, section_code: str, problem: str) -> str:
    """ Return the logical path of the folder of the problem in the section of the given code, e.g.
    CI0113/2026b11002/median, after checking its parts """
    check_names(course, problem)
    check_section_code(section_code)
    return f'{course}/{section_code}/{problem}'

def solution_folder(course: str, section_code: str, problem: str) -> str:
    """ Return the logical path of the folder with the files of the solution of the problem in the
    section of the given code """
    return f'{problem_folder(course, section_code, problem)}/src'

def solution_path(folder: str, filename: str) -> str:
    """ Return the logical path of a file of the solution in its folder """
    if not FILENAME_PATTERN.fullmatch(filename):
        raise ValueError('invalid file name')
    return f'{folder}/{filename}'

def tests_path(course: str, section_code: str, problem: str) -> str:
    """ Return the logical path of the file with the test cases that the user wrote for the
    problem in the section of the given code """
    return f'{problem_folder(course, section_code, problem)}/{TESTS_FILENAME}'

def check_tests(tests) -> list | None:
    """ Return the test cases that a user wrote, with only the fields of vyg.SOLUTION_TEST_FIELDS
    and their description, if any (description_of()), or None if they are not valid with the
    limits of config.py (MAX_SOLUTION_TESTS and MAX_SOLUTION_FILE_SIZE,
    vyg.solution_tests_error()). They come from the browser, or from the repo """
    if vyg.solution_tests_error(tests, app.config['MAX_SOLUTION_TESTS'],
            app.config['MAX_SOLUTION_FILE_SIZE']):
        return None
    return [{ **{ field: test.get(field, '') for field in vyg.SOLUTION_TEST_FIELDS },
        **({ 'description': description } if (description := description_of(test)) else {}) }
        for test in tests]

class _TestsDumper(yaml.SafeDumper):
    """ Writes the file of the test cases of a user (yaml_of_tests()) """

def _represent_text(dumper: _TestsDumper, text: str) -> yaml.ScalarNode:
    """ Return the YAML node of a text of a test case of a user: a literal block if it has several
    lines (or ends with a line break) of printable characters, which reads as the text, or else the
    style that PyYAML chooses, e.g. a plain scalar for a line, or a double-quoted one with escapes
    for the characters that a block would change, such as tabs and the line breaks of Unicode,
    which the parser of YAML turns into \n """
    printable = all(character == '\n' or character.isprintable() for character in text)
    style = '|' if '\n' in text and printable else None
    return dumper.represent_scalar('tag:yaml.org,2002:str', text, style=style)

_TestsDumper.add_representer(str, _represent_text)

def yaml_of_tests(tests: list) -> str:
    """ Return the YAML of the file of the test cases of a user (check_tests()), {tests: [...]},
    with the fields of each one in their order, without the empty ones, and the characters beyond
    ASCII as they are. parse() reads it back as the same test cases """
    return yaml.dump({ 'tests': [{ field: text for field, text in test.items() if text }
        for test in tests] }, Dumper=_TestsDumper, allow_unicode=True, sort_keys=False,
        default_flow_style=False, width=100)

def description_of(test: dict) -> str:
    """ Return the description of a test case that a user wrote, what it checks, as a text of one
    line with its spaces collapsed, as the field of the problem page writes it, or an empty text
    if it has none, or it is not a text of up to MAX_DESCRIPTION_LENGTH characters. The judge
    ignores it, so an invalid one is dropped, not the test case """
    description = test.get('description')
    if not isinstance(description, str):
        return ''
    description = ' '.join(description.split())
    return description if len(description) <= MAX_DESCRIPTION_LENGTH else ''

def commit_message(problem: vyg.Problem, section_code: str, action: str = RUN_ACTION) -> str:
    """ Return the message of the commit of a run or a save (action) of the problem in the section
    of the given code: the path of the problem in the course, with the section code and the names
    of its sections and subsections, and the action, e.g.
    CI0112/2026b11002/1.1_intro_io/practice/sum_int: run """
    course = problem.get_course()
    sections = []
    parent = problem.get_parent()
    while parent and parent is not course:
        if parent.name:
            sections.append(SECTION_UNSAFE.sub('_', parent.name)[:SECTION_LENGTH])
        parent = parent.get_parent()
    path = '/'.join([course.name, section_code, *reversed(sections), problem.name])
    return f'{path}: {action}'

def check_names(*names: str):
    """ Raise ValueError if a name of a course or problem is not valid. Course repos validate them
    too: this check keeps the refs and paths of the repo safe if they did not """
    for name in names:
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(f'invalid name: {name!r}')

def check_section_code(section_code: str):
    """ Raise ValueError if the code of a section is not valid. The server makes the codes: this
    check keeps the refs and paths of the repo safe if a code went wrong """
    if not isinstance(section_code, str) or not SECTION_CODE_PATTERN.fullmatch(section_code):
        raise ValueError(f'invalid section code: {section_code!r}')

def solution_extensions(language: str) -> set:
    """ Return the extensions of the files of a solution in the language: the one of its main
    file (e.g. c) and the ones of the files that the student adds (e.g. c and h) """
    return {vyg.EXTENSION_LANGUAGES[language], *vyg.SOLUTION_EXTENSIONS[language]}
