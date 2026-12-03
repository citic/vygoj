""" Helper functions for texts, serialization, and locks of files """
import fcntl
import json
import re
import time

from vyg.constants import (EXTENSION_LANGUAGES, MAX_SOLUTION_BYTES, MAX_SOLUTION_FILE_BYTES,
    MAX_SOLUTION_FILES, SOLUTION_EXTENSIONS, Status)

# Names of the files of a solution: no folders, spaces, or dots but the one of the extension, so
# they are safe file names in the container, the logs, and the student repo. They never start with
# -, so commands such as gcc do not take them as options
SOLUTION_FILE_PATTERN = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,63}\.([a-z]{1,8})')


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

def solution_files_error(files, language: str, max_files: int = MAX_SOLUTION_FILES,
        max_file_bytes: int = MAX_SOLUTION_FILE_BYTES, max_bytes: int = MAX_SOLUTION_BYTES) -> str:
    """ Return why the files of a solution, {name: code} as they come in JSON, are not valid for
    the language, or an empty text if they are valid: up to max_files files, of up to
    max_file_bytes each and max_bytes together in UTF-8. The first file is the main file, which the
    student names, with the extension of the language (e.g. tree.c) """
    if not isinstance(files, dict) or not files:
        return 'Missing source code'
    if len(files) > max_files:
        return f'A solution has at most {max_files} files'
    extensions = SOLUTION_EXTENSIONS.get(language, ())
    size = 0
    for index, (name, code) in enumerate(files.items()):
        match = SOLUTION_FILE_PATTERN.fullmatch(name)
        if not match or (match[1] != EXTENSION_LANGUAGES.get(language) if index == 0
                else match[1] not in extensions):
            return f'Invalid file name for {language}: {name[:64]}'
        file_size = utf8_size(code)
        if file_size is None:
            return 'Invalid source code'
        if file_size > max_file_bytes:
            return f'{name} exceeds {max_file_bytes} bytes'
        size += file_size
    # Names that differ only in case would be the same file in zips opened in Windows or macOS
    same_names = len({name.lower() for name in files}) < len(files)
    return ('Two files have the same name' if same_names
        else f'Source code exceeds {max_bytes} bytes' if size > max_bytes else '')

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

def summarize_result(result_json: str, test_fields: tuple) -> dict:
    """ Return the fields of the ExecutionResult in JSON that logs keep: its status, the count of
    passed test cases, and the given fields of each test case (e.g. status and wallTime). Outputs
    are not kept. Empty if there is no result or it is not valid """
    try:
        result = json.loads(result_json) if result_json else None
    except ValueError:
        return {}
    if not isinstance(result, dict) or not isinstance(result.get('results', []), list):
        return {}
    tests = [test for test in result.get('results', []) if isinstance(test, dict)]
    return {
        'status': result.get('status', Status.PASSED.value),
        'passed': result.get('passedTestCount', 0),
        # Status is always kept. A result without it passed, the default of the readers of the
        # model (ExecutionResult, TestCaseResult, and vyg.js)
        'tests': [{ field: test.get(field, Status.PASSED.value if field == 'status' else None)
            for field in test_fields if field == 'status' or field in test } for test in tests],
    }
