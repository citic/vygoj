""" Loads programming problems from the folders of course repositories """
import collections
import copy
import functools
import glob
import html
import logging
import os
import re
import subprocess
import sys
import threading
import urllib.parse

import markdown
from flask import current_app as app

import vyg
from config_file import ConfigError, is_inside
from problems.problem_config import ProblemConfig
from repos.student_repo import NAME_PATTERN
from sanitize import sanitize_html

# Maximum seconds that asciidoctor may spend converting a problem statement to HTML
ASCIIDOCTOR_TIMEOUT = 30

# Warnings about a problem that stop it from running (problem_error() of problem_controller.py): its
# name is not valid, or its test cases or its initial code exceed the sizes of config.py, which the
# backends accept. Statements, initial codes, and test cases are kept in memory and sent to clients
# and backends, so the files beyond those sizes are not loaded
BLOCKING_WARNINGS = ('invalid_name', 'too_many_tests', 'tests_too_big', 'long_args',
    'initial_code_too_big', 'long_initial_code')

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
    its statement, initial code, and test cases """
    texts = [problem.statement, *problem.initialCodeFor.values()]
    texts += [text for test in problem.tests
        for text in (test.args, test.stdin, test.stdout, test.stderr)]
    # Values of configuration files may have any JSON type
    return sum(sys.getsizeof(text) for text in texts if isinstance(text, str))

class ProblemLoader:
    """ Fills a vyg.Problem with the files stored in its folder: the configuration file
    (config_file.py), the statement in HTML, Asciidoc, or Markdown, the initial code, and the test
    cases """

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
        """ Load problem data from the folder where it is stored. Only load() calls it, on a copy
        that no other thread sees until it is loaded """
        path = problem.get_path()
        if ProblemLoader.is_inside_course(problem, path):
            # The languages that the course sets, or that it inherits from its sections
            course_languages = list(problem.languages)
            config = ProblemLoader.load_config(problem, path)
            ProblemLoader.load_problem_statement(problem, path)
            ProblemLoader.load_initial_code(problem, path)
            ProblemLoader.load_test_cases(problem, path, config)
            ProblemLoader.choose_languages(problem, course_languages, config)
            for code, params in config.warnings:
                problem.add_warning(code, params)
            # The configuration file may set test cases and initial code too
            ProblemLoader.check_sizes(problem)
        else:
            logger.warning('problem %s: folder out of its course repo', problem.name)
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
    def is_inside(folder: str, path: str) -> bool:
        """ True if the path is the folder or is inside it. Symbolic links are resolved before
        comparing, so a link inside the folder that points out of it is out of it """
        return is_inside(folder, path)

    @staticmethod
    def is_inside_course(problem: vyg.Problem, path: str) -> bool:
        """ True if the path is inside the repository folder of the problem's course. Course repos
        are untrusted: a folder such as '../..' in vygoj.json, or a symbolic link committed to the
        repo, could make the statement or the test cases show any readable file of the server
        (e.g. config.py with the SECRET_KEY) """
        return ProblemLoader.is_inside(problem.get_course().folder, path)

    @staticmethod
    def is_loadable(problem: vyg.Problem, filename: str, max_size: int) -> bool:
        """ True if the file is a regular file inside the course repo of up to max_size bytes.
        Otherwise, the professor gets a warning, unless the file is missing """
        # A missing file is not loadable, but it is not an error worth logging
        if not os.path.isfile(filename):
            return False
        if not ProblemLoader.is_inside_course(problem, filename):
            problem.add_warning('outside_repo',
                {'file': ProblemLoader.file_name(problem, filename)})
            return False
        if os.path.getsize(filename) > max_size:
            problem.add_warning('too_big', {'file': ProblemLoader.file_name(problem, filename),
                'size': max_size})
            return False
        return True

    @staticmethod
    def read_file(problem: vyg.Problem, filename: str, max_size: int) -> str:
        """ Return the text of a file of the problem folder, or an empty string if it cannot be
        loaded safely (see is_loadable()). A file that is not UTF-8 gets the replacement character
        (U+FFFD) for its invalid bytes, and a warning for the professor, so one file never breaks
        the problem. Line endings are read as \n, also \r\n """
        if not ProblemLoader.is_loadable(problem, filename, max_size):
            return ''
        try:
            with open(filename, encoding='utf-8') as file:
                return file.read()
        except UnicodeDecodeError:
            problem.add_warning('not_utf8', { 'file': ProblemLoader.file_name(problem, filename) })
            with open(filename, encoding='utf-8', errors='replace') as file:
                return file.read()
        except OSError:
            logger.warning('problem %s: could not read %s', problem.name,
                os.path.basename(filename))
            return ''

    @staticmethod
    def file_name(problem: vyg.Problem, filename: str) -> str:
        """ Return the path of a file of the problem relative to its folder, for the warnings of
        the professor, e.g. tests/input003.txt """
        return os.path.relpath(filename, problem.get_path())

    @staticmethod
    def load_config(problem: vyg.Problem, path: str) -> ProblemConfig:
        """ Merge into the problem the valid fields of the configuration file of its folder, if
        any, and return the file, with the settings of its test cases and its warnings. A file
        that cannot be read is skipped with a warning, so a mistake of the professor does not break
        the page """
        config = ProblemConfig(problem.get_course().folder)
        try:
            fields = config.load(path)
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
    def load_problem_statement(problem: vyg.Problem, path: str):
        """ Load the problem statement from the first loadable HTML, Asciidoc, or Markdown file,
        in that order. A folder may have the statement in several formats (e.g. the Asciidoc
        source and the HTML generated from it), so only one file is shown, not all of them """
        if problem.statement:
            return
        max_size = app.config['MAX_STATEMENT_SIZE']
        converters = {
            'html': lambda filename: ProblemLoader.read_file(problem, filename, max_size),
            'adoc': lambda filename: ProblemLoader.convert_asciidoc(problem, filename),
            'md': lambda filename: markdown.markdown(ProblemLoader.read_file(problem, filename,
                max_size)),
        }
        for extension, convert in converters.items():
            # Sorted, so the chosen file does not depend on the order of the file system
            for filename in sorted(glob.glob(os.path.join(path, f'*.{extension}'))):
                if ProblemLoader.is_loadable(problem, filename, max_size):
                    problem.statement = convert(filename)
                    return

    @staticmethod
    def convert_asciidoc(problem: vyg.Problem, filename: str) -> str:
        """ Convert the given Asciidoc file of the problem to embeddable HTML. A file that
        Asciidoctor cannot convert (e.g. it is not UTF-8, or it takes too long) gives an empty
        statement and a warning for the professor; the error goes to the log, because it has
        paths of the server """
        # Course repos are untrusted, so the safe mode restricts include:: to the folder of the
        # statement, otherwise a statement could include any readable file of the server. A
        # timeout prevents a malformed statement from blocking the request forever
        # showtitle keeps the title (= Title), which the embedded output (-e) leaves out
        try:
            process = subprocess.run(['asciidoctor', '-S', 'safe', '-a', 'showtitle', filename,
                '-e', '-o', '-'], capture_output=True, encoding='utf-8', errors='replace',
                timeout=ASCIIDOCTOR_TIMEOUT, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning('problem %s: asciidoctor failed on %s: %s', problem.name,
                os.path.basename(filename), type(error).__name__)
            process = None
        if process is None or process.returncode != 0:
            if process is not None:
                logger.warning('problem %s: asciidoctor failed on %s: %s', problem.name,
                    os.path.basename(filename), process.stderr[:1000])
            problem.add_warning('statement_failed',
                { 'file': ProblemLoader.file_name(problem, filename) })
            return ''
        return process.stdout

    @staticmethod
    def load_initial_code(problem: vyg.Problem, path: str):
        """ Load the initial code of each language from the files of the initial and given
        folders, unless the configuration file had it. Files are not read beyond
        MAX_INITIAL_CODE_SIZE together, and the problem cannot run """
        if len(problem.initialCodeFor) == 0:
            files = (glob.glob(os.path.join(path, 'initial/*')) +
                    glob.glob(os.path.join(path, 'given/*')))
            room = app.config['MAX_INITIAL_CODE_SIZE']
            for filename in files:
                # Extract file extension without dot
                ext = os.path.splitext(filename)[1][1:]
                # If extension is recognized as a programming language
                if ext in vyg.LANGUAGE_EXTENSIONS and os.path.isfile(filename):
                    room -= os.path.getsize(filename)
                    if room < 0:
                        problem.add_warning('initial_code_too_big',
                            {'size': app.config['MAX_INITIAL_CODE_SIZE']})
                        return
                    language = vyg.LANGUAGE_EXTENSIONS.get(ext)
                    initial_code = ProblemLoader.read_file(problem, filename,
                        app.config['MAX_INITIAL_CODE_SIZE'])
                    # TODO(jhc): support multi-file initial codes
                    if language in problem.initialCodeFor:
                        problem.initialCodeFor[language] += '\n' + initial_code
                    else:
                        problem.initialCodeFor[language] = initial_code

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
        """ Return the default code of each language as {language: code}, read from
        DEFAULT_CODE_FOLDER once per process. Its files are part of the frontend, not of courses """
        codes = {}
        for filename in sorted(os.listdir(DEFAULT_CODE_FOLDER)):
            language = vyg.LANGUAGE_EXTENSIONS.get(os.path.splitext(filename)[1][1:])
            if language:
                with open(os.path.join(DEFAULT_CODE_FOLDER, filename), encoding='utf-8') as file:
                    codes[language] = file.read()
        return codes

    @staticmethod
    def load_test_cases(problem: vyg.Problem, path: str, config: ProblemConfig):
        """ Load the test cases from the problem folder, with the settings of the configuration
        file for each one. Files are not read beyond MAX_PROBLEM_SIZE together, nor beyond one
        test case more than MAX_PROBLEM_TESTS, and the problem cannot run (check_sizes()) """
        if len(problem.tests) > 0:
            return  # Test cases are already loaded
        # TODO(jhc): implement test case generators
        # For each file tests/input<number>.txt read its entire contents, read the content of its
        # correspondent tests/output<number>.txt file, and the optional args<number>.txt and
        # error<number>.txt files, and append a test case {'args', 'stdin', 'stdout', 'stderr'}
        input_files = sorted(glob.glob(os.path.join(path, 'tests/input*.txt')))
        room = app.config['MAX_PROBLEM_SIZE']
        for input_file in input_files:
            if len(problem.tests) > app.config['MAX_PROBLEM_TESTS']:
                break
            match = re.search(r'input(\d+)\.txt$', input_file)
            if not match:
                continue
            num = match.group(1)
            # Taken first, so the settings of a skipped test case are not reported as unknown
            settings = config.test_fields(num)
            output_file = os.path.join(path, f'tests/output{num}.txt')
            if not os.path.exists(output_file):
                # A mistake of the professor skips this test case, never the problem
                problem.add_warning('missing_output',
                    { 'file': ProblemLoader.file_name(problem, input_file) })
                continue
            files = [input_file, output_file] + [os.path.join(path, f'tests/{kind}{num}.txt')
                for kind in ('args', 'error')]
            room -= sum(os.path.getsize(file) for file in files if os.path.isfile(file))
            if room < 0:
                problem.add_warning('tests_too_big', {'size': app.config['MAX_PROBLEM_SIZE']})
                break
            input_content, output_content, args_content, error_content = (
                ProblemLoader.load_test(problem, file) for file in files)
            # TODO(jhc): if the configuration file has no stdin/stdout, fetch from file
            problem.tests.append(vyg.TestCase({
                'args': args_content,
                'stdin': input_content,
                'stdout': output_content,
                'stderr': error_content,
                'points': 1,
                **settings,
            }))
        else:
            # The settings of the test cases that were not read are not unknown
            config.warn_unused_tests()

    @staticmethod
    def load_test(problem: vyg.Problem, file_path: str) -> str:
        """ Load the contents of a file, or return an empty string if the file does not exist """
        return (ProblemLoader.read_file(problem, file_path, app.config['MAX_PROBLEM_SIZE'])
            if os.path.exists(file_path) else '')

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
        sizes = {language: vyg.utf8_size(code) or 0
            for language, code in problem.initialCodeFor.items()}
        for language, size in sizes.items():
            if size > config['MAX_SOLUTION_FILE_SIZE']:
                problem.add_warning('long_initial_code', {'language': language,
                    'size': config['MAX_SOLUTION_FILE_SIZE']})
        if (sum(sizes.values()) > config['MAX_INITIAL_CODE_SIZE']
                and 'initial_code_too_big' not in codes):
            problem.add_warning('initial_code_too_big', {'size': config['MAX_INITIAL_CODE_SIZE']})
