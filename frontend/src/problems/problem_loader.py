""" Loads programming problems from their folders in the version of their course: a commit of its
professor repo, read from the objects of its clone (repos/git_tree.py) """
import copy
import fnmatch
import functools
import logging
import os
import posixpath
import re
import sys
import urllib.parse

from flask import current_app as app

import vyg
from config_file import MAX_SIZE as MAX_CONFIG_SIZE, ConfigError, find as find_config
from content.document import (FORMATS, ConversionError, convert_file, renumber_headings,
    take_title)
from content.material_cache import MaterialCache
from content.material_folder import MaterialFolder, course_tree, material_path
from content.material_warnings import add_catalog_warnings
from content.media_urls import MediaUrls
from courses.concept_map import entry_concepts, join_concepts, unique_concepts
from problems.problem_config import (DEFAULT_TEST, PROBLEM_FIELDS, SOLUTION_TEST_FIELDS,
    ProblemConfig, is_valid, join_names)
from repos.git_tree import GitTree, join_path
from repos.student_repo import NAME_PATTERN
from sanitize import sanitize_html

# Warnings about a problem that stop it from running (problem_error() of problem_controller.py): its
# name is not valid, or its test cases or its initial code exceed the sizes of config.py, which the
# backends accept. Statements, initial codes, and test cases are kept in memory and sent to clients
# and backends, so the files beyond those sizes are not loaded
BLOCKING_WARNINGS = ('invalid_name', 'too_many_tests', 'tests_too_big', 'long_args',
    'initial_code_too_big', 'long_initial_code', 'too_many_initial_files',
    'too_many_initial_entries')

# Warning about a problem whose configuration file and course restrict it to languages that have
# none in common, which keeps it from the students (is_kept_from_students())
LANGUAGE_CONFLICT = 'no_common_language'

# Folder of a problem with its initial code: the files that start the solutions of each language
INITIAL_FOLDER = 'initial'
# Folder of a problem with the files of its test cases: input<number>.txt, output<number>.txt, and
# the optional args<number>.txt and error<number>.txt
TESTS_FOLDER = 'tests'
# Points of a test case of files whose configuration file sets none
DEFAULT_TEST_POINTS = 1
# Most entries of the initial folder, far more than the files of solutions in every language. A
# folder with more is not read, so its entries cannot fill the memory of the server with warnings
MAX_INITIAL_ENTRIES = 256
# Entry point of a program in each language, which tells the main file of an initial code among
# several files with the extension of the language (e.g. main.cpp, but not common.cpp)
ENTRY_POINTS = {
    'C': re.compile(r'\bint\s+main\s*\('),
    'C++': re.compile(r'\bint\s+main\s*\('),
    'Java': re.compile(r'\bstatic\s+void\s+main\s*\('),
    'Python': re.compile(r'''\b__name__\s*==\s*['"]__main__['"]'''),
}

# Folder with the default code of each language, shown when a problem has no initial code for it.
# Each file is named after the source file of the backend, e.g. solution.c, Solution.java. It is in
# static/ of the frontend, two folders above this one (src/problems/), so browsers may also get
# the files, e.g. /initial/Solution.java
DEFAULT_CODE_FOLDER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'static', 'initial')

logger = logging.getLogger(__name__)

def memory_size(problem: vyg.Problem) -> int:
    """ Return the bytes of memory of the texts of a loaded problem, which take almost all of it:
    its statement, the files of its initial code, and its test cases """
    texts = [problem.statement, *(code for files in problem.initial_code_for.values()
        for code in files.values())]
    texts += [text for test in problem.tests
        for text in (test.args, test.stdin, test.stdout, test.stderr)]
    # Values of configuration files may have any JSON type
    return sum(sys.getsizeof(text) for text in texts if isinstance(text, str))

def main_file(problem: vyg.Problem, language: str, files: dict) -> str:
    """ Return the name of the main file of the initial code of the language, {name: code},
    the file that runs: the one named as the main file of the default code of the language
    (e.g. solution.c), or else the only file with the extension of the language, or else the
    only one of those that writes the entry point of a program (ENTRY_POINTS, e.g. main in C),
    or else the first of those by name, with a warning for the professor. Return an empty name
    if no file has the extension """
    default_name = next(iter(ProblemLoader.default_code()[language]))
    if default_name in files:
        return default_name
    extension = f'.{vyg.EXTENSION_LANGUAGES[language]}'
    candidates = sorted(name for name in files if name.endswith(extension))
    if len(candidates) <= 1:
        return candidates[0] if candidates else ''
    pattern = ENTRY_POINTS.get(language)
    entries = [name for name in candidates if pattern and pattern.search(files[name])]
    if len(entries) == 1:
        return entries[0]
    problem.add_warning('several_main_files', {'language': language, 'file': candidates[0],
        'main': default_name})
    return candidates[0]

def has_language_conflict(problem: vyg.Problem) -> bool:
    """ True if the languages of the loaded problem and the ones of its course have none in common
    (ProblemLoader.choose_languages()) """
    return any(code == LANGUAGE_CONFLICT for code, _ in problem.get_warnings())

def is_kept_from_students(problem: vyg.Problem) -> bool:
    """ True if the students of the sections do not see the loaded problem: it is a draft, or its
    languages are not the ones of the course, so it is as a draft until its professor fixes them.
    Ask it instead of vyg.Problem.is_draft() whether they see it """
    return problem.is_draft() or has_language_conflict(problem)

class ProblemLoader:
    """ Fills a vyg.Problem with the files of its folder in the version of its course: the
    configuration file (config_file.py), the statement in HTML, Asciidoc, or Markdown, the initial
    code, and the test cases """

    @staticmethod
    def load(problem: vyg.Problem) -> vyg.Problem:
        """ Return a copy of the problem of a course with the files of its folder loaded, from
        the cache of this worker (MaterialCache), or else from its folder. The problem of the
        course is not changed, and the copy must not be changed: other threads may be using it """
        return MaterialCache.load(problem, ProblemLoader.load_folder, memory_size)

    @staticmethod
    def load_folder(problem: vyg.Problem):
        """ Load problem data from its folder, in the version of its course. Only load() calls it,
        on a copy that no other thread sees until it is loaded. Raise GitError if git fails """
        add_catalog_warnings(problem)
        # The concepts of its entry in the catalog, which the ones of its file join below instead
        # of replacing them, as merge() does with its other fields
        catalog_concepts = entry_concepts(problem, problem.concepts)
        problem.concepts = []
        path = material_path(problem)
        folder = None
        if path is not None:
            folder = MaterialFolder(problem, course_tree(problem.get_course()), path)
            config = ProblemLoader.load_config(problem, folder)
            ProblemLoader.check_usage(problem, config)
            ProblemLoader.load_problem_statement(problem, folder)
            ProblemLoader.load_initial_code(problem, folder)
            ProblemLoader.load_test_cases(problem, folder, config)
            ProblemLoader.choose_languages(problem, config)
            # The keys of initial_code_for are written by hand too, so the professor is told the
            # ones that are not languages of VygOJ. The others do not restrict the languages
            config.known_languages(list(problem.initial_code_for))
            ProblemLoader.choose_solution_tests(problem, config, bool(problem.tests))
            for code, params in config.warnings:
                problem.add_warning(code, params)
            # The configuration file may set test cases and initial code too
            ProblemLoader.order_initial_code(problem)
            ProblemLoader.check_sizes(problem)
        else:
            logger.warning('problem %s: folder out of its course repo', problem.name)
            # The catalog of the course may set them, unchecked
            ProblemLoader.choose_solution_tests(problem, ProblemConfig(None,
                problem.default_test()), bool(problem.tests))
        problem.concepts = join_concepts(problem, catalog_concepts, problem.concepts)
        # Runs, grades, and student repos keep problems by name, so its professor is told that
        # students cannot run it (problem_error() of problem_controller.py)
        if not NAME_PATTERN.fullmatch(problem.name):
            problem.add_warning('invalid_name', {'name': problem.name})
        # Sanitize here, also when the folder was not loaded, because the statement may come
        # from configuration files too
        media = MediaUrls(app.config['MEDIA_HOSTS'], problem.get_media_url(), folder)
        problem.statement = sanitize_html(problem.statement,
            f'{ProblemLoader.page_url(problem)}/files/', media, problem.get_course().commit)
        for code, params in media.warnings():
            problem.add_warning(code, params)
        problem.statement_title, statement = take_title(problem.statement)
        problem.statement = renumber_headings(statement)
        problem.folder_loaded = True

    @staticmethod
    def page_url(problem: vyg.Problem) -> str:
        """ URL of the problem page, the base of the relative URLs of its statement. It is built
        here because build_url() uses the type, which is '_problem' for disabled problems """
        course_name = urllib.parse.quote(problem.get_course().name)
        return f'/problem/{course_name}/{urllib.parse.quote(problem.name)}'

    @staticmethod
    def load_config(problem: vyg.Problem, folder: MaterialFolder) -> ProblemConfig:
        """ Merge into the problem the valid fields of the configuration file of its folder, if
        any, and return the file, with the settings of its test cases and its warnings. A file
        that cannot be read is skipped with a warning, so a mistake of the professor does not break
        the page """
        config = ProblemConfig(folder.tree, problem.default_test())
        try:
            fields = config.load(folder.path)
            if fields:
                problem.merge(fields)
        except ConfigError as error:
            config.warnings.append((error.code, error.params))
        # The fields were checked, so this never happens, but a mistake of a repo must not break
        # the page
        except Exception as error: # pylint: disable=broad-exception-caught
            logger.exception('problem %s: could not merge %s', problem.name, config.filename)
            config.warn('invalid_file', error=type(error).__name__)
        return config

    @staticmethod
    def check_usage(problem: vyg.Problem, config: ProblemConfig):
        """ Warn the professor who uses the problem in the course about the evaluations where it was
        given, whose students may have its statement and solutions, and about a course that is not
        among the ones that the problem suits. A problem that does not list them, or lists none,
        suits every course. The warnings change nothing else: the professor decides """
        exposed = config.usage.get('exposed')
        if exposed:
            problem.add_warning('exposed', {'evaluations': join_names(exposed)})
        courses = config.usage.get('courses')
        concept_map = problem.get_course().concept_map
        # The reader of the catalog tells the key of the course (parse_course())
        if courses and concept_map and not concept_map.course.is_in(courses):
            course = concept_map.course
            problem.add_warning('unlisted_course', {'courses': join_names(courses),
                'course': course.key or course.name, 'file': config.filename})

    @staticmethod
    def load_problem_statement(problem: vyg.Problem, folder: MaterialFolder):
        """ Load the problem statement from the first loadable HTML, Asciidoc, or Markdown file,
        in that order (FORMATS). A folder may have the statement in several formats (e.g. the
        Asciidoc source and the HTML generated from it), so only one file is shown, not all of
        them. A file that Asciidoctor does not convert gives an empty statement and a warning for
        the professor """
        if problem.statement:
            return
        max_size = app.config['MAX_STATEMENT_SIZE']
        names = [name for name in folder.entries() if not name.startswith('.')]
        for extension in FORMATS:
            # Sorted, so the chosen file does not depend on the order of the entries
            for name in sorted(name for name in names if name.endswith(f'.{extension}')):
                if folder.loadable(name, max_size):
                    problem.statement = ProblemLoader.convert_statement(problem, folder, name)
                    return

    @staticmethod
    def convert_statement(problem: vyg.Problem, folder: MaterialFolder, name: str) -> str:
        """ Return the HTML of the statement of the given name of the folder of the problem, or
        an empty text with a warning for the professor if asciidoctor does not convert it """
        max_folder_size = app.config['MAX_PROBLEM_SIZE']
        try:
            return convert_file(folder, name, app.config['MAX_STATEMENT_SIZE'],
                max_folder_size) or ''
        except ConversionError as error:
            problem.add_warning(*error.warning(name, 'statement_failed', max_folder_size))
            return ''

    @staticmethod
    def load_initial_code(problem: vyg.Problem, folder: MaterialFolder):
        """ Load the initial code of each language, {language: {name: code}}, from the files of
        the initial folder, unless the configuration file had it: the files that the solutions of
        a language may have (vyg.solution_file_language()). Other files and subfolders are skipped
        with a warning, and hidden ones without it. A folder of more than MAX_INITIAL_ENTRIES
        entries is not read, and files are not read beyond MAX_INITIAL_CODE_SIZE together; then
        nobody can run the problem """
        _, check_initial_code = PROBLEM_FIELDS['initial_code_for']
        try:
            problem.initial_code_for = check_initial_code(problem.initial_code_for)
        except ValueError:
            # The entry of the problem in the configuration file of the root may have any value
            problem.initial_code_for = {}
        initial = folder.entry(INITIAL_FOLDER)
        if problem.initial_code_for or initial is None:
            return
        if initial.kind == 'link':
            problem.add_warning('symbolic_link', {'file': INITIAL_FOLDER})
            return
        entries = folder.entries(INITIAL_FOLDER)
        if len(entries) > MAX_INITIAL_ENTRIES:
            problem.add_warning('too_many_initial_entries', {'count': MAX_INITIAL_ENTRIES})
            return
        max_size = app.config['MAX_INITIAL_CODE_SIZE']
        room = max_size
        # (language, path) of the files to read, chosen by their sizes before they are read
        files = []
        for name, entry in sorted(entries.items()):
            # Hidden files are not code, e.g. the .gitkeep that keeps an empty folder in git
            if name.startswith('.'):
                continue
            language = vyg.solution_file_language(name)
            # A symbolic link is skipped by loadable(), with its own warning
            if not language or entry.kind not in ('file', 'link'):
                problem.add_warning('skipped_initial_file', {'file': name})
                continue
            room -= entry.size
            if room < 0:
                problem.add_warning('initial_code_too_big', {'size': max_size})
                break
            files.append((language, join_path(INITIAL_FOLDER, name)))
        folder.prefetch([path for _, path in files])
        for language, path in files:
            if folder.loadable(path, max_size):
                problem.initial_code_for.setdefault(language, {})[posixpath.basename(path)] = (
                    folder.read_text(path, max_size))

    @staticmethod
    def order_initial_code(problem: vyg.Problem):
        """ Put the main file first in the initial code of each language, from the folder or the
        configuration file, and the other files after it, by name (main_file()). A language
        without a file of its extension (e.g. only tree.h in C) gets the main file of its default
        code. The other files must have the extensions that the language takes, so only one file
        of Alecci is kept, with a warning for the others. Languages that VygOJ does not have are
        dropped """
        default_code = ProblemLoader.default_code()
        ordered = {}
        for language, files in problem.initial_code_for.items():
            # The languages that VygOJ does not have were warned by load_folder()
            if language not in vyg.EXTENSION_LANGUAGES:
                continue
            main = main_file(problem, language, files)
            initial_code = { main: files[main] } if main else dict(default_code[language])
            for name in sorted(files):
                if name == main:
                    continue
                if name.rsplit('.', 1)[-1] in vyg.SOLUTION_EXTENSIONS[language]:
                    initial_code[name] = files[name]
                else:
                    problem.add_warning('skipped_initial_file', {'file': name})
            ordered[language] = initial_code
        problem.initial_code_for = ordered

    @staticmethod
    def choose_languages(problem: vyg.Problem, config: ProblemConfig):
        """ Set the languages of the problem: every language of VygOJ, but the ones that its
        course (the problem has the languages of its entry in the catalog, which it may inherit
        from its sections and course) or its configuration file leave out, each of which restricts
        them only if it has some. If both have some and none in common, it has the ones of its
        file, so its professor may run it, and a warning that keeps it from the students
        (is_kept_from_students()): its test cases may fail in the languages of the course """
        course_languages = problem.languages
        if not course_languages:
            problem.languages = config.languages or list(vyg.LANGUAGE_EXTENSIONS.values())
        elif config.languages:
            common = [language for language in course_languages if language in config.languages]
            problem.languages = common or config.languages
            if not common:
                config.warn(LANGUAGE_CONFLICT, languages=', '.join(config.languages),
                    course_languages=', '.join(course_languages))

    @staticmethod
    @functools.cache
    def default_code() -> dict:
        """ Return the default code of each language as {language: {name: code}}, its main file
        named as the backend names it (e.g. solution.c), read from DEFAULT_CODE_FOLDER once per
        process. Its files are part of the frontend, not of courses """
        codes = {}
        for filename in sorted(os.listdir(DEFAULT_CODE_FOLDER)):
            language = vyg.LANGUAGE_EXTENSIONS.get(os.path.splitext(filename)[1][1:])
            if language:
                with open(os.path.join(DEFAULT_CODE_FOLDER, filename), encoding='utf-8') as file:
                    codes[language] = { filename: file.read() }
        return codes

    @staticmethod
    def points_tree(course: vyg.Course, problems: list) -> GitTree:
        """ Return the files of the version of the course, ready to count the points of the given
        problems of it (summary()) with three git processes in all, instead
        of a few for each problem: their folders are listed at once with their tests folders
        (GitTree.list_trees()), and their configuration files are read at once. Raise GitError if
        git fails, or ValueError if the course has no commit """
        tree = course_tree(course)
        paths = [path for path in map(material_path, problems) if path is not None]
        tree.list_trees(paths)
        configs = [found[1] for found in (find_config(tree, path) for path in paths) if found]
        # Larger files are not read (ConfigFile.read())
        tree.prefetch([entry for entry in configs if entry.size <= MAX_CONFIG_SIZE])
        return tree

    @staticmethod
    def summary(problem: vyg.Problem, tree: GitTree = None) -> tuple:
        """ Return the points of the problem of a course, the sum of the points of its test cases,
        its weight, or None if neither its configuration file nor its entry in the catalog has
        one, whether it is a draft, the codes of its concepts, the ones of its entry and of
        its configuration file, and whether its languages and the ones of its course have none in
        common (has_language_conflict()), as load() loads them, without loading it: only its
        configuration file is read, and the names and sizes of the files of its tests folder, from
        the given files of the version of its course (points_tree()), or else from new ones. The
        problem is not changed. Raise GitError if git fails, or ValueError if its course has no
        commit """
        loaded = MaterialCache.get(problem)
        if loaded:
            return (loaded.calculate_total_points(), loaded.weight, loaded.is_draft(),
                loaded.concepts, has_language_conflict(loaded))
        # The copy gets the fields of the configuration file and the warnings, as load() does
        parent = problem.get_parent()
        copied = copy.deepcopy(problem, {id(parent): parent})
        catalog_concepts = entry_concepts(copied, copied.concepts)
        copied.concepts = []
        path = material_path(copied)
        if path is None:
            return 0, None, copied.is_draft(), catalog_concepts, False
        folder = MaterialFolder(copied, tree or course_tree(copied.get_course()), path)
        config = ProblemLoader.load_config(copied, folder)
        tests = [] if copied.tests else ProblemLoader.choose_test_files(copied, folder, config)
        ProblemLoader.choose_solution_tests(copied, config, bool(copied.tests or tests))
        ProblemLoader.choose_languages(copied, config)
        for code, params in config.warnings:
            copied.add_warning(code, params)
        points = copied.calculate_total_points() + sum(settings.get('points', DEFAULT_TEST_POINTS)
            for settings, _ in tests)
        return (points, copied.weight, copied.is_draft(),
            unique_concepts(catalog_concepts, copied.concepts), has_language_conflict(copied))

    @staticmethod
    def choose_solution_tests(problem: vyg.Problem, config: ProblemConfig, has_tests: bool):
        """ Set the effective number of test cases that the students of the problem must write
        (min_solution_tests) and may write (max_solution_tests), and the points of each required one
        (solution_test_points), adjusting the values that cannot be used: students may write up to
        MAX_SOLUTION_TESTS, the default, they must write no more than they may, and only in
        problems with test cases (has_tests), whose page has the buttons of their test cases. The
        configuration file gets a warning for the values of the problem, not for the ones that it
        inherits from its course or sections, which are meant for many problems. A
        max_solution_tests of 0 stays: students only run inputs, which the judge does not compare,
        and must write none. The points are by default the ones of the default test case of the
        problem, if more than 0, or else DEFAULT_TEST_POINTS """
        # The entry of the problem in the catalog may set them too, without the checks of the
        # configuration file
        for field, missing in SOLUTION_TEST_FIELDS.items():
            value = getattr(problem, field)
            if value is not None and not is_valid(field, value):
                setattr(problem, field, missing)
        def adjust(field: str, value: int, code: str, **params):
            """ Set the field to the value, with a warning of the code if it is not inherited """
            if not problem.is_inherited(field):
                config.warn(code, **params)
            setattr(problem, field, value)
        limit = app.config['MAX_SOLUTION_TESTS']
        if problem.max_solution_tests is None:
            problem.max_solution_tests = limit
        elif problem.max_solution_tests > limit:
            adjust('max_solution_tests', limit, 'too_many_solution_tests', count=limit)
        if problem.min_solution_tests and not has_tests:
            adjust('min_solution_tests', 0, 'solution_tests_without_tests')
        if problem.min_solution_tests > problem.max_solution_tests:
            adjust('min_solution_tests', problem.max_solution_tests, 'required_solution_tests',
                count=problem.max_solution_tests)
        if not problem.solution_test_points:
            default = config.test_settings.get(DEFAULT_TEST, {}).get('points', 0)
            problem.solution_test_points = default if default > 0 else DEFAULT_TEST_POINTS

    @staticmethod
    def load_test_cases(problem: vyg.Problem, folder: MaterialFolder, config: ProblemConfig):
        """ Load the test cases from the problem folder, with the settings of the configuration
        file for each one (choose_test_files()) """
        if len(problem.tests) > 0:
            return  # Test cases are already loaded
        tests = ProblemLoader.choose_test_files(problem, folder, config)
        folder.prefetch([path for _, paths in tests for path in paths])
        problem.tests.extend(ProblemLoader.read_test(folder, settings, paths)
            for settings, paths in tests)

    @staticmethod
    def choose_test_files(problem: vyg.Problem, folder: MaterialFolder,
            config: ProblemConfig) -> list:
        """ Return the test cases of files of the problem folder to read, as (settings, paths of
        the input, output, arguments, and error), with the settings of the configuration file for
        each one, chosen by the names and sizes of the files before they are read, so points()
        counts the same test cases as load_test_cases(). Files are not read beyond
        MAX_PROBLEM_SIZE together, nor beyond one test case more than MAX_PROBLEM_TESTS, and the
        problem cannot run (check_sizes()) """
        # TODO(jhc): implement test case generators
        # Each file tests/input<number>.txt with its tests/output<number>.txt file, and the
        # optional args<number>.txt and error<number>.txt files, is a test case {'args', 'stdin',
        # 'stdout', 'stderr'}
        entries = folder.entries(TESTS_FOLDER)
        room = app.config['MAX_PROBLEM_SIZE']
        tests = []
        for name in sorted(name for name in entries if fnmatch.fnmatchcase(name, 'input*.txt')):
            if len(tests) > app.config['MAX_PROBLEM_TESTS']:
                break
            match = re.search(r'input(\d+)\.txt$', name)
            if not match:
                continue
            num = match.group(1)
            # Taken first, so the settings of a skipped test case are not reported as unknown
            settings = config.test_fields(num)
            if f'output{num}.txt' not in entries:
                # A mistake of the professor skips this test case, never the problem
                problem.add_warning('missing_output', { 'file': join_path(TESTS_FOLDER, name) })
                continue
            names = [name] + [f'{kind}{num}.txt' for kind in ('output', 'args', 'error')]
            room -= sum(entries[file].size for file in names
                if file in entries and entries[file].kind == 'file')
            if room < 0:
                problem.add_warning('tests_too_big', {'size': app.config['MAX_PROBLEM_SIZE']})
                break
            tests.append((settings, [join_path(TESTS_FOLDER, file) for file in names]))
        else:
            # The settings of the test cases that were not read are not unknown
            config.warn_unused_tests()
        return tests

    @staticmethod
    def read_test(folder: MaterialFolder, settings: dict, paths: list) -> vyg.TestCase:
        """ Return the test case of the files of the given paths (input, output, arguments, and
        error), with the settings of the configuration file. A missing file of arguments or error
        is empty """
        input_content, output_content, args_content, error_content = (
            folder.read_text(path, app.config['MAX_PROBLEM_SIZE']) for path in paths)
        # TODO(jhc): if the configuration file has no stdin/stdout, fetch from file
        return vyg.TestCase({
            'args': args_content,
            'stdin': input_content,
            'stdout': output_content,
            'stderr': error_content,
            'points': DEFAULT_TEST_POINTS,
            **settings,
        })

    @staticmethod
    def check_sizes(problem: vyg.Problem):
        """ Warn the professor about the test cases and the initial code of the loaded problem,
        from files or from the configuration file, that the backends do not accept, so it cannot
        run (BLOCKING_WARNINGS), and about the test cases that are only large """
        config = app.config
        if len(problem.tests) > config['MAX_PROBLEM_TESTS']:
            problem.add_warning('too_many_tests', {'count': config['MAX_PROBLEM_TESTS']})
        total = 0
        for number, test in enumerate(problem.tests, 1):
            sizes = [vyg.utf8_size(text) or 0 for text in (test.args, test.stdin, test.stdout,
                test.stderr)]
            if sizes[0] > config['MAX_SOLUTION_FILE_SIZE']:
                problem.add_warning('long_args', {'test': number,
                    'size': config['MAX_SOLUTION_FILE_SIZE']})
            if sum(sizes) > config['TEST_SIZE_WARNING']:
                problem.add_warning('big_test', {'test': number,
                    'size': config['TEST_SIZE_WARNING']})
            total += sum(sizes)
        # The loader stops reading test files beyond the size, with the same warning
        codes = [code for code, _ in problem.get_warnings()]
        if total > config['MAX_PROBLEM_SIZE'] and 'tests_too_big' not in codes:
            problem.add_warning('tests_too_big', {'size': config['MAX_PROBLEM_SIZE']})
        # The initial code of a language becomes the files of a solution, so it has their limits
        total = 0
        for language, files in problem.initial_code_for.items():
            if len(files) > config['MAX_SOLUTION_FILES']:
                problem.add_warning('too_many_initial_files', {'language': language,
                    'count': config['MAX_SOLUTION_FILES']})
            for name, code in files.items():
                size = vyg.utf8_size(code) or 0
                if size > config['MAX_SOLUTION_FILE_SIZE']:
                    problem.add_warning('long_initial_code', {'language': language, 'file': name,
                        'size': config['MAX_SOLUTION_FILE_SIZE']})
                total += size
        if total > config['MAX_INITIAL_CODE_SIZE'] and 'initial_code_too_big' not in codes:
            problem.add_warning('initial_code_too_big', {'size': config['MAX_INITIAL_CODE_SIZE']})
