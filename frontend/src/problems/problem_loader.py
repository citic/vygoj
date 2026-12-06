""" Loads programming problems from their folders in the version of their course: a commit of its
professor repo, read from the objects of its clone (repos/git_tree.py) """
import collections
import copy
import fnmatch
import functools
import html
import logging
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import threading
import urllib.parse

import markdown
from flask import current_app as app

import vyg
from config_file import MAX_SIZE as MAX_CONFIG_SIZE, ConfigError, find as find_config
from problems.problem_config import (DEFAULT_TEST, PROBLEM_FIELDS, SOLUTION_TEST_FIELDS,
    ProblemConfig, is_valid)
from repos.git_tree import GitTree, TreeEntry, join_path, normal_path
from repos.student_repo import NAME_PATTERN
from sanitize import sanitize_html

# Maximum seconds that asciidoctor may spend converting a problem statement to HTML
ASCIIDOCTOR_TIMEOUT = 30
# Asciidoctor extension that keeps the [mermaid] blocks of statements, drawn by the problem page
MERMAID_EXTENSION = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mermaid_block.rb')

# Warnings about a problem that stop it from running (problem_error() of problem_controller.py): its
# name is not valid, or its test cases or its initial code exceed the sizes of config.py, which the
# backends accept. Statements, initial codes, and test cases are kept in memory and sent to clients
# and backends, so the files beyond those sizes are not loaded
BLOCKING_WARNINGS = ('invalid_name', 'too_many_tests', 'tests_too_big', 'long_args',
    'initial_code_too_big', 'long_initial_code', 'too_many_initial_files',
    'too_many_initial_entries')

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

# The heading that starts a statement, which is its title, after the tags that open before it,
# e.g. <h1>Formateador de fecha</h1>, or <div><h2>Enunciado</h2> in HTML statements. A heading
# after text, such as a section, is not a title
TITLE_PATTERN = re.compile(r'\s*(?:<[a-z][^>]*>\s*)*(<(h[12])\b[^>]*>(.*?)</\2>)',
    re.IGNORECASE | re.DOTALL)

# Level of the first headings of a statement inside the problem page, where <h1> is the name of the
# site and <h2> is the title of the statement (templates/problem.html)
STATEMENT_HEADING_LEVEL = 3

# Opening or closing tag of a heading, e.g. <h4 id="x"> or </h4>. It is applied to sanitized HTML,
# where '<' only starts tags (nh3 escapes it in texts and attribute values)
HEADING_TAG_PATTERN = re.compile(r'<(/?)h([1-6])\b', re.IGNORECASE)

logger = logging.getLogger(__name__)

# Problems are shared by the threads of a gunicorn worker. The load lock prevents two threads from
# loading the same problem at once, which would take its memory twice. The cache lock guards the
# cache of loaded problems, so the threads that use a loaded problem do not wait for a slow load
_load_lock = threading.Lock()
_cache_lock = threading.Lock()

class ProblemCache:
    """ The problems that a worker loaded, with the files of their folders, up to
    MAX_LOADED_PROBLEMS_SIZE bytes of memory together: the least recently used ones are dropped
    first, and loaded again from their folders when they are used. Courses keep their problems as
    their configuration files give them, and the cache keeps a loaded copy of each one, so a dropped
    copy stays whole for the requests that still use it """
    # Loaded copies by the problem of the course, as {problem: (copy, bytes)}, the least recently
    # used first. Each gunicorn worker is a separate process with its own cache
    loaded = collections.OrderedDict()
    # Bytes of the loaded copies together
    size = 0

    @staticmethod
    def get(problem: vyg.Problem) -> vyg.Problem | None:
        """ Return the loaded copy of the problem of a course, which becomes the most recently
        used, or None if the cache does not have it """
        with _cache_lock:
            entry = ProblemCache.loaded.get(problem)
            if entry is None:
                return None
            ProblemCache.loaded.move_to_end(problem)
            return entry[0]

    @staticmethod
    def put(problem: vyg.Problem, loaded: vyg.Problem):
        """ Keep the loaded copy of the problem of a course, and drop the least recently used
        ones beyond MAX_LOADED_PROBLEMS_SIZE. The newest one stays, even if it is larger """
        size = memory_size(loaded)
        limit = app.config['MAX_LOADED_PROBLEMS_SIZE']
        with _cache_lock:
            old = ProblemCache.loaded.pop(problem, None)
            ProblemCache.size += size - (old[1] if old else 0)
            ProblemCache.loaded[problem] = (loaded, size)
            while ProblemCache.size > limit and len(ProblemCache.loaded) > 1:
                _, (_, dropped) = ProblemCache.loaded.popitem(last=False)
                ProblemCache.size -= dropped

    @staticmethod
    def clear():
        """ Drop every loaded problem, e.g. between tests """
        with _cache_lock:
            ProblemCache.loaded.clear()
            ProblemCache.size = 0

def memory_size(problem: vyg.Problem) -> int:
    """ Return the bytes of memory of the texts of a loaded problem, which take almost all of it:
    its statement, the files of its initial code, and its test cases """
    texts = [problem.statement, *(code for files in problem.initialCodeFor.values()
        for code in files.values())]
    texts += [text for test in problem.tests
        for text in (test.args, test.stdin, test.stdout, test.stderr)]
    # Values of configuration files may have any JSON type
    return sum(sys.getsizeof(text) for text in texts if isinstance(text, str))

def material_path(material: vyg.Material) -> str | None:
    """ Return the folder of the material relative to the root of the repo of its course, joining
    the folders of the materials that contain it (e.g. intro/sum, or '' for the root), or None if it
    goes out of the repo or a folder is not a text. Folders come from the configuration file of the
    repo, written by its professor, so a folder such as ../.. or /etc never leaves the repo """
    folders = []
    while material.get_parent() is not None:
        if not isinstance(material.folder, str):
            return None
        folders.append(material.folder)
        material = material.get_parent()
    return normal_path(posixpath.join('', *reversed(folders)))

def course_tree(course: vyg.Course) -> GitTree:
    """ Return the files of the version of the course that was loaded: the commit of its professor
    repo, in the clone of its folder. Raise ValueError if the course has no commit """
    return GitTree(course.folder, course.commit)

class ProblemFolder:
    """ The files of the folder of a problem in the version of its course. Paths given to its
    methods are relative to the folder, e.g. tests/input001.txt, as the warnings of the professor
    show them """

    def __init__(self, problem: vyg.Problem, tree: GitTree, path: str):
        """ The folder of the problem is the normal path in the tree (material_path()) """
        self.problem = problem
        self.tree = tree
        self.path = path

    def entries(self, folder: str = '') -> dict:
        """ Return the entries of the folder, as {name: TreeEntry} (GitTree.entries()) """
        return self.tree.entries(join_path(self.path, folder))

    def entry(self, path: str) -> TreeEntry | None:
        """ Return the entry of the path, or None if it does not exist """
        return self.tree.entry(join_path(self.path, path))

    def loadable(self, path: str, max_size: int) -> TreeEntry | None:
        """ Return the entry of the path if it is a regular file of up to max_size bytes, or else
        None. A symbolic link or a larger file gets a warning for the professor; a missing file or
        a folder does not """
        entry = self.entry(path)
        if entry is None or entry.kind not in ('file', 'link'):
            return None
        if entry.kind == 'link':
            self.problem.add_warning('symbolic_link', {'file': path})
            return None
        if entry.size > max_size:
            self.problem.add_warning('too_big', {'file': path, 'size': max_size})
            return None
        return entry

    def read_text(self, path: str, max_size: int) -> str:
        """ Return the text of a file of the folder, or an empty string if it cannot be loaded
        (see loadable()). A file that is not UTF-8 gets the replacement character (U+FFFD) for its
        invalid bytes, and a warning for the professor, so one file never breaks the problem.
        Line endings are read as \n, also \r\n and \r, as Python reads text files """
        entry = self.loadable(path, max_size)
        if entry is None:
            return ''
        content = self.tree.read(entry)
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            self.problem.add_warning('not_utf8', {'file': path})
            text = content.decode('utf-8', errors='replace')
        return text.replace('\r\n', '\n').replace('\r', '\n')

    def prefetch(self, paths: list):
        """ Read the files of the paths at once (GitTree.prefetch()), whose sizes the caller
        checked """
        self.tree.prefetch([entry for entry in map(self.entry, paths) if entry])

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

class ProblemLoader:
    """ Fills a vyg.Problem with the files of its folder in the version of its course: the
    configuration file (config_file.py), the statement in HTML, Asciidoc, or Markdown, the initial
    code, and the test cases """

    @staticmethod
    def load(problem: vyg.Problem) -> vyg.Problem:
        """ Return a copy of the problem of a course with the files of its folder loaded, from
        the cache of this worker (ProblemCache), or else from its folder. The problem of the course
        is not changed, and the copy must not be changed: other threads may be using it """
        loaded = ProblemCache.get(problem)
        if loaded:
            return loaded
        with _load_lock:
            # Another thread may have loaded the problem while this one waited for the lock
            loaded = ProblemCache.get(problem)
            if not loaded:
                # The copy keeps the parent of the problem, so it is still in its course
                parent = problem.get_parent()
                loaded = copy.deepcopy(problem, {id(parent): parent})
                ProblemLoader.load_folder(loaded)
                ProblemCache.put(problem, loaded)
        return loaded

    @staticmethod
    def load_folder(problem: vyg.Problem):
        """ Load problem data from its folder, in the version of its course. Only load() calls it,
        on a copy that no other thread sees until it is loaded. Raise GitError if git fails """
        path = material_path(problem)
        if path is not None:
            folder = ProblemFolder(problem, course_tree(problem.get_course()), path)
            # The languages that the course sets, or that it inherits from its sections
            course_languages = list(problem.languages)
            config = ProblemLoader.load_config(problem, folder)
            ProblemLoader.load_problem_statement(problem, folder)
            ProblemLoader.load_initial_code(problem, folder)
            ProblemLoader.load_test_cases(problem, folder, config)
            ProblemLoader.choose_languages(problem, course_languages, config)
            ProblemLoader.choose_solution_tests(problem, config, bool(problem.tests))
            for code, params in config.warnings:
                problem.add_warning(code, params)
            # The configuration file may set test cases and initial code too
            ProblemLoader.order_initial_code(problem)
            ProblemLoader.check_sizes(problem)
        else:
            logger.warning('problem %s: folder out of its course repo', problem.name)
            # The catalog of the course may set them, unchecked
            ProblemLoader.choose_solution_tests(problem, ProblemConfig(None), bool(problem.tests))
        # Runs, grades, and student repos keep problems by name, so its professor is told that
        # students cannot run it (problem_error() of problem_controller.py)
        if not NAME_PATTERN.fullmatch(problem.name):
            problem.add_warning('invalid_name', {'name': problem.name})
        # Sanitize here, also when the folder was not loaded, because the statement may come
        # from configuration files too
        problem.statement = sanitize_html(problem.statement,
            f'{ProblemLoader.page_url(problem)}/files/')
        ProblemLoader.take_title(problem)
        ProblemLoader.renumber_headings(problem)
        problem.folder_loaded = True

    @staticmethod
    def take_title(problem: vyg.Problem):
        """ Move the heading that starts the statement to the title of the statement, as text,
        so the problem page shows it above the statement, and only once """
        match = TITLE_PATTERN.match(problem.statement)
        if match:
            problem.statement_title = html.unescape(re.sub('<[^>]*>', '', match[3])).strip()
            statement = problem.statement
            problem.statement = statement[:match.start(1)] + statement[match.end(1):]

    @staticmethod
    def renumber_headings(problem: vyg.Problem):
        """ Renumber the headings of the statement so they follow the title of the statement in
        the problem page without gaps. Authors may use any levels, e.g. <h1>, <h4>, and <h6>:
        each level used becomes the next one by rank, <h3>, <h4>, and <h5>, keeping their order.
        Levels beyond <h6> stay <h6> """
        levels = sorted({int(level) for _, level in HEADING_TAG_PATTERN.findall(problem.statement)})
        new_levels = {level: min(STATEMENT_HEADING_LEVEL + rank, 6)
            for rank, level in enumerate(levels)}
        problem.statement = HEADING_TAG_PATTERN.sub(
            lambda match: f'<{match[1]}h{new_levels[int(match[2])]}', problem.statement)

    @staticmethod
    def page_url(problem: vyg.Problem) -> str:
        """ URL of the problem page, the base of the relative URLs of its statement. It is built
        here because build_url() uses the type, which is '_problem' for disabled problems """
        course_name = urllib.parse.quote(problem.get_course().name)
        return f'/problem/{course_name}/{urllib.parse.quote(problem.name)}'

    @staticmethod
    def load_config(problem: vyg.Problem, folder: ProblemFolder) -> ProblemConfig:
        """ Merge into the problem the valid fields of the configuration file of its folder, if
        any, and return the file, with the settings of its test cases and its warnings. A file
        that cannot be read is skipped with a warning, so a mistake of the professor does not break
        the page """
        config = ProblemConfig(folder.tree)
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
    def load_problem_statement(problem: vyg.Problem, folder: ProblemFolder):
        """ Load the problem statement from the first loadable HTML, Asciidoc, or Markdown file,
        in that order. A folder may have the statement in several formats (e.g. the Asciidoc
        source and the HTML generated from it), so only one file is shown, not all of them """
        if problem.statement:
            return
        max_size = app.config['MAX_STATEMENT_SIZE']
        converters = {
            'html': lambda name: folder.read_text(name, max_size),
            'adoc': lambda name: ProblemLoader.convert_asciidoc(problem, folder, name),
            'md': lambda name: markdown.markdown(folder.read_text(name, max_size)),
        }
        names = [name for name in folder.entries() if not name.startswith('.')]
        for extension, convert in converters.items():
            # Sorted, so the chosen file does not depend on the order of the entries
            for name in sorted(name for name in names if name.endswith(f'.{extension}')):
                if folder.loadable(name, max_size):
                    problem.statement = convert(name)
                    return

    @staticmethod
    def convert_asciidoc(problem: vyg.Problem, folder: ProblemFolder, name: str) -> str:
        """ Convert the Asciidoc file of the given name of the problem folder to embeddable HTML.
        A file that Asciidoctor cannot convert (e.g. it is not UTF-8, or it takes too long) gives
        an empty statement and a warning for the professor; the error goes to the log, because it
        has paths of the server. Raise GitError if git fails """
        # Asciidoctor reads the statement and the files that it includes (e.g.
        # include::tests/input000.txt[]) from the disk, so the files of the problem folder are
        # written to a temporary folder, bounded, and the statement after them, whatever room they
        # took. Course repos are untrusted, so the safe mode restricts include:: to that folder,
        # otherwise a statement could include any readable file of the server. A timeout prevents
        # a malformed statement from blocking the request forever. showtitle keeps the title
        # (= Title), which the embedded output (-e) leaves out, and the extension (-r) marks the
        # [mermaid] blocks, which the problem page draws (mermaid_block.rb)
        try:
            with tempfile.TemporaryDirectory() as temporary:
                folder.tree.extract(folder.path, temporary, app.config['MAX_STATEMENT_SIZE'],
                    app.config['MAX_PROBLEM_SIZE'])
                statement = os.path.join(temporary, name)
                with open(statement, 'wb') as file:
                    file.write(folder.tree.read(folder.entry(name)))
                process = subprocess.run(['asciidoctor', '-S', 'safe', '-a', 'showtitle',
                    '-r', MERMAID_EXTENSION, statement, '-e', '-o', '-'], capture_output=True,
                    encoding='utf-8', errors='replace', timeout=ASCIIDOCTOR_TIMEOUT, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning('problem %s: asciidoctor failed on %s: %s', problem.name, name,
                type(error).__name__)
            process = None
        if process is None or process.returncode != 0:
            if process is not None:
                logger.warning('problem %s: asciidoctor failed on %s: %s', problem.name, name,
                    process.stderr[:1000])
            problem.add_warning('statement_failed', { 'file': name })
            return ''
        return process.stdout

    @staticmethod
    def load_initial_code(problem: vyg.Problem, folder: ProblemFolder):
        """ Load the initial code of each language, {language: {name: code}}, from the files of
        the initial folder, unless the configuration file had it: the files that the solutions of
        a language may have (vyg.solution_file_language()). Other files and subfolders are skipped
        with a warning, and hidden ones without it. A folder of more than MAX_INITIAL_ENTRIES
        entries is not read, and files are not read beyond MAX_INITIAL_CODE_SIZE together; then
        nobody can run the problem """
        _, check_initial_code = PROBLEM_FIELDS['initialCodeFor']
        try:
            problem.initialCodeFor = check_initial_code(problem.initialCodeFor)
        except ValueError:
            # The entry of the problem in the configuration file of the root may have any value
            problem.initialCodeFor = {}
        initial = folder.entry(INITIAL_FOLDER)
        if problem.initialCodeFor or initial is None:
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
                problem.initialCodeFor.setdefault(language, {})[posixpath.basename(path)] = (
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
        for language, files in problem.initialCodeFor.items():
            # The languages that VygOJ does not have were warned by choose_languages()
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
        problem.initialCodeFor = ordered

    @staticmethod
    def choose_languages(problem: vyg.Problem, course_languages: list, config: ProblemConfig):
        """ Set the languages of the problem: the ones of the course that the problem supports
        too, or else the ones of the course, with a warning if the problem set others. The problem
        supports the languages of its configuration file, or else the ones of its initial code.
        Without languages in the course nor in the problem, every language of VygOJ is enabled """
        # The keys of initialCodeFor are written by hand too, so only languages of VygOJ count,
        # with a warning for the others
        problem_languages = config.languages or config.known_languages(list(problem.initialCodeFor))
        if not course_languages:
            problem.languages = problem_languages or list(vyg.LANGUAGE_EXTENSIONS.values())
            return
        common = [language for language in course_languages if language in problem_languages]
        problem.languages = common or course_languages
        if config.languages and not common:
            config.warn('no_common_language', languages=', '.join(course_languages))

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
        problems of it (points()) with three git processes in all, instead of a few for each
        problem: their folders are listed at once with their tests folders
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
    def points(problem: vyg.Problem, tree: GitTree = None) -> int | float:
        """ Return the points of the problem of a course, the sum of the points of its test cases,
        as load() loads them, without loading it: only its configuration file is read, and the
        names and sizes of the files of its tests folder, from the given files of the version of
        its course (points_tree()), or else from new ones. The problem is not changed. Raise
        GitError if git fails, or ValueError if its course has no commit """
        loaded = ProblemCache.get(problem)
        if loaded:
            return loaded.calculate_total_points()
        path = material_path(problem)
        if path is None:
            return 0
        # The copy gets the fields of the configuration file and the warnings, as load() does
        parent = problem.get_parent()
        copied = copy.deepcopy(problem, {id(parent): parent})
        folder = ProblemFolder(copied, tree or course_tree(copied.get_course()), path)
        config = ProblemLoader.load_config(copied, folder)
        tests = [] if copied.tests else ProblemLoader.choose_test_files(copied, folder, config)
        ProblemLoader.choose_solution_tests(copied, config, bool(copied.tests or tests))
        return copied.calculate_total_points() + sum(settings.get('points', DEFAULT_TEST_POINTS)
            for settings, _ in tests)

    @staticmethod
    def choose_solution_tests(problem: vyg.Problem, config: ProblemConfig, has_tests: bool):
        """ Set the effective number of test cases that the students of the problem must write
        (minSolutionTests) and may write (maxSolutionTests), and the points of each required one
        (solutionTestPoints), with a warning in the configuration file for the values that cannot
        be used: students may write up to MAX_SOLUTION_TESTS, they must write no more than they
        may, and only in problems with test cases (has_tests), whose page has the buttons of
        their test cases. The points are by default the ones of the default test case of the
        problem, if more than 0, or else DEFAULT_TEST_POINTS """
        # The catalog of the course may set them too, without the checks of the configuration file
        for field in SOLUTION_TEST_FIELDS:
            if getattr(problem, field) and not is_valid(field, getattr(problem, field)):
                setattr(problem, field, 0)
        limit = app.config['MAX_SOLUTION_TESTS']
        if problem.maxSolutionTests > limit:
            config.warn('too_many_solution_tests', count=limit)
        problem.maxSolutionTests = min(problem.maxSolutionTests or limit, limit)
        if problem.minSolutionTests and not has_tests:
            config.warn('solution_tests_without_tests')
            problem.minSolutionTests = 0
        if problem.minSolutionTests > problem.maxSolutionTests:
            config.warn('required_solution_tests', count=problem.maxSolutionTests)
            problem.minSolutionTests = problem.maxSolutionTests
        if not problem.solutionTestPoints:
            default = config.test_settings.get(DEFAULT_TEST, {}).get('points', 0)
            problem.solutionTestPoints = default if default > 0 else DEFAULT_TEST_POINTS

    @staticmethod
    def load_test_cases(problem: vyg.Problem, folder: ProblemFolder, config: ProblemConfig):
        """ Load the test cases from the problem folder, with the settings of the configuration
        file for each one (choose_test_files()) """
        if len(problem.tests) > 0:
            return  # Test cases are already loaded
        tests = ProblemLoader.choose_test_files(problem, folder, config)
        folder.prefetch([path for _, paths in tests for path in paths])
        problem.tests.extend(ProblemLoader.read_test(folder, settings, paths)
            for settings, paths in tests)

    @staticmethod
    def choose_test_files(problem: vyg.Problem, folder: ProblemFolder,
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
    def read_test(folder: ProblemFolder, settings: dict, paths: list) -> vyg.TestCase:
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
        for language, files in problem.initialCodeFor.items():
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
