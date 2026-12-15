""" Helper functions for texts, serialization, and locks of files """
import fcntl
import json
import re
import shlex
import time

from vyg.constants import (EXTENSION_LANGUAGES, LANGUAGE_EXTENSIONS, MAX_JSON_DEPTH,
    SOLUTION_EXTENSIONS, SOLUTION_TEST_FIELDS, Status)

# Names of the files of a solution: no folders, spaces, or dots but the one of the extension, so
# they are safe file names in the container, the logs, and the student repo. They never start with
# -, so commands such as gcc do not take them as options
SOLUTION_FILE_PATTERN = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,63}\.([a-z]{1,8})')
# Language of each extension of the files of solutions, e.g. 'h' and 'c' to 'C'. Languages do not
# share extensions
FILE_LANGUAGES = { **{ extension: language for language, extensions in SOLUTION_EXTENSIONS.items()
    for extension in extensions }, **LANGUAGE_EXTENSIONS }


def prepend(text, prefix, sep = ' '):
    """ Prepends the prefix to the text separated by sep. The separator is not added if the text
    or the prefix is empty """
    if not text or not prefix:
        return text or prefix
    return f'{prefix}{sep}{text}'

def append(text, suffix, sep = ' '):
    """ Appends the suffix to the text separated by sep. The separator is not added if the text
    or the suffix is empty """
    if not text or not suffix:
        return text or suffix
    return f'{text}{sep}{suffix}'

def take_lock(file, wait: float, interval: float) -> bool:
    """ Take the exclusive lock (flock) of the open file, a file object or a descriptor, trying
    every interval seconds for up to wait seconds. Return whether it was taken. A lock of flock
    belongs to the open file, so it also excludes the threads of a process that opened the file
    on their own. The system releases it when the file is closed or the process ends """
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(interval)

def utf8_size(text) -> int | None:
    """ Return the bytes of the text in UTF-8, the unit of the limits of VygOJ, or None if it is not
    a text that UTF-8 can carry: not a str, or with lone surrogates, which JSON may carry (e.g.
    "\\ud800") but no file, log, or container can """
    if not isinstance(text, str):
        return None
    try:
        return len(text.encode('utf-8'))
    except UnicodeEncodeError:
        return None

def solution_files_error(files, language: str, max_files: int, max_file_bytes: int,
        max_bytes: int) -> str:
    """ Return why the files of a solution, {name: code} as they come in JSON, are not valid for
    the language, or an empty text if they are valid: up to max_files files with valid names
    (solution_names_error()), of up to max_file_bytes each and max_bytes together in UTF-8. Each
    layer passes the limits of its config.py """
    if not isinstance(files, dict) or not files:
        return 'Missing source code'
    if len(files) > max_files:
        return f'A solution has at most {max_files} files'
    error = solution_names_error(files, language)
    if error:
        return error
    size = 0
    for name, code in files.items():
        file_size = utf8_size(code)
        if file_size is None:
            return 'Invalid source code'
        if file_size > max_file_bytes:
            return f'{name} exceeds {max_file_bytes} bytes'
        size += file_size
    return f'Source code exceeds {max_bytes} bytes' if size > max_bytes else ''

def solution_names_error(files, language: str) -> str:
    """ Return why the names of the files of a solution, {name: code}, are not valid for the
    language, or an empty text if they are valid, whatever their sizes. The first file is the main
    file, which the student names, with the extension of the language (e.g. tree.c), and the
    others have extensions of the language. The names are safe as files of a folder """
    extensions = SOLUTION_EXTENSIONS.get(language, ())
    for index, name in enumerate(files):
        match = SOLUTION_FILE_PATTERN.fullmatch(name) if isinstance(name, str) else None
        if not match or (match[1] != EXTENSION_LANGUAGES.get(language) if index == 0
                else match[1] not in extensions):
            return f'Invalid file name for {language}: {str(name)[:64]}'
    # Names that differ only in case would be the same file in zips opened in Windows or macOS
    same_names = len({name.lower() for name in files}) < len(files)
    return 'Two files have the same name' if same_names else ''

def solution_file_language(name) -> str:
    """ Return the language whose solutions may have a file of the given name, e.g. 'C' for
    tree.h, or an empty text if no solution may have it (see solution_files_error()). A solution
    in a language that takes one file, as Alecci, has only its main file """
    match = SOLUTION_FILE_PATTERN.fullmatch(name) if isinstance(name, str) else None
    return FILE_LANGUAGES.get(match[1], '') if match else ''

def solution_error(solution, max_files: int, max_file_bytes: int, max_bytes: int,
        max_tests: int) -> str:
    """ Return why a solution, the Message with what its student wrote as it comes in JSON, is not
    valid, or an empty text if it is valid: its files for its language (solution_files_error()),
    its input and arguments (for problems without test cases) of up to max_file_bytes each in
    UTF-8, as a file, that split_args() splits, its test cases (solution_tests_error()), and
    max_bytes together. Each layer passes the limits of its config.py (MAX_SOLUTION_FILES,
    MAX_SOLUTION_FILE_SIZE, MAX_SOLUTION_SIZE, and MAX_SOLUTION_TESTS) """
    error = solution_files_error(solution.files, solution.language, max_files, max_file_bytes,
        max_bytes)
    if error:
        return error
    sizes = [utf8_size(text) for text in (solution.stdin, solution.args)]
    if None in sizes:
        return 'Invalid input or arguments'
    if max(sizes) > max_file_bytes:
        return f'The input and the arguments exceed {max_file_bytes} bytes each'
    if split_args(solution.args) is None:
        return 'Invalid arguments, e.g. a quote without its pair'
    # None means a solution without test cases of the student
    tests = [] if solution.tests is None else solution.tests
    error = solution_tests_error(tests, max_tests, max_file_bytes)
    if error:
        return error
    sizes += [utf8_size(code) for code in solution.files.values()]
    sizes += [utf8_size(test.get(field, '')) for test in tests for field in SOLUTION_TEST_FIELDS]
    return (f'The solution and its test cases exceed {max_bytes} bytes' if sum(sizes) > max_bytes
        else '')

def solution_tests_error(tests, max_tests: int, max_file_bytes: int) -> str:
    """ Return why the test cases that a student wrote, [{args, stdin, stdout, stderr}, ...] as they
    come in JSON, are not valid, or an empty text if they are valid: up to max_tests objects, whose
    fields of SOLUTION_TEST_FIELDS are texts of up to max_file_bytes each in UTF-8, and whose
    arguments split_args() splits. Other fields are ignored """
    if not isinstance(tests, list):
        return 'Invalid test cases of the student'
    if len(tests) > max_tests:
        return f'The student has more than {max_tests} test cases'
    for test in tests:
        sizes = ([utf8_size(test.get(field, '')) for field in SOLUTION_TEST_FIELDS]
            if isinstance(test, dict) else [None])
        if None in sizes:
            return 'Invalid test cases of the student'
        if max(sizes) > max_file_bytes:
            return f'A test case of the student exceeds {max_file_bytes} bytes in a field'
        if split_args(test.get('args', '')) is None:
            return 'Invalid arguments in a test case of the student, e.g. a quote without its pair'
    return ''

def split_args(args: str) -> list:
    """ Split the command line arguments of a test case as a shell would, e.g. 'a "b c"' are two
    arguments, but without expanding variables or globs, nor running commands. Return None if they
    cannot be split, e.g. a quote without its pair """
    try:
        return shlex.split(args)
    except ValueError:
        return None

def to_dict(data_object):
    """ Returns a dictionary with the public, non-empty data attributes of data_object, to be
    converted to JSON. Texts travel as they are: JSON strings carry any Unicode character. The
    data_object is not modified """
    # Private attributes (start with _) are not serializable, e.g. the parent of a material
    # references the whole course. Empty values are skipped to make messages shorter; readers use
    # the same defaults. The dictionary is new, but its values are shared with the object: callers
    # must replace them, not modify them
    return {field: value for field, value in data_object.__dict__.items()
        if not field.startswith('_') and value}

def to_json(data_object, ensure_ascii: bool = True):
    """ Convert the given Python object to a compact JSON string, without spaces or indentation,
    because it travels between servers and to the browser, and it is stored in logs. By default,
    characters beyond ASCII travel as escapes (\\u00e1), which carry any text, even lone
    surrogates. With ensure_ascii=False they travel as they are, up to 6 times shorter: only for
    texts already checked with utf8_size(), because a lone surrogate would fail to encode """
    # See https://docs.python.org/3/library/json.html#json.dump
    return json.dumps(data_object, default=to_dict, separators=(',', ':'),
        ensure_ascii=ensure_ascii)

def from_json(text, max_depth: int = MAX_JSON_DEPTH):
    """ Return the value of the JSON text (str or bytes in UTF-8) of another process, or raise
    ValueError if it is not valid JSON or its arrays and objects nest more than max_depth levels.
    Python 3.15 parses any depth, but copying, comparing, or walking such a value recursively
    fails; older versions raise RecursionError from about a thousand levels """
    try:
        value = json.loads(text)
    except RecursionError as error:
        raise ValueError('JSON nested too deep') from error
    # Depth first without recursion: the arrays and objects to check, each one with its level
    pending = [(value, 1)] if isinstance(value, (dict, list)) else []
    while pending:
        item, level = pending.pop()
        if level > max_depth:
            raise ValueError(f'JSON nested more than {max_depth} levels')
        items = item.values() if isinstance(item, dict) else item
        pending += [(child, level + 1) for child in items if isinstance(child, (dict, list))]
    return value

def summarize_result(result_json: str, test_fields: tuple) -> dict:
    """ Return the fields of the ExecutionResult in JSON that logs keep: its status, the count of
    passed test cases, and the given fields of each test case (e.g. status and wall_time). Outputs
    are not kept. Empty if there is no result or it is not valid """
    try:
        result = from_json(result_json) if result_json else None
    except ValueError:
        return {}
    if not isinstance(result, dict) or not isinstance(result.get('results', []), list):
        return {}
    tests = [test for test in result.get('results', []) if isinstance(test, dict)]
    return {
        'status': result.get('status', Status.PASSED.value),
        'passed': result.get('passed_test_count', 0),
        # Status is always kept. A result without it passed, the default of the readers of the
        # model (ExecutionResult, TestCaseResult, and vyg.js)
        'tests': [{ field: test.get(field, Status.PASSED.value if field == 'status' else None)
            for field in test_fields if field == 'status' or field in test } for test in tests],
    }
