""" Configuration file of a problem folder: an object with fields of vyg.Problem, e.g.
{"title": "Dining philosophers", "maxDuration": 2.0, "tools": "helgrind lint"}. The fields of
PROBLEM_FIELDS are checked, and a wrong value is skipped with a warning, without the other fields.
Fields that set what the problem is in its course (FIXED_FIELDS) are skipped with a warning, and
other fields are ignored: they are data of other tools, e.g. notes or copies. The information of
the problem (authors, concepts, creation_date, recommended_time, average_time, and the difficulty
and description of its test cases) is checked as the fields of the judge, for its information
panel.

tests may be a list of complete test cases, or an object that sets fields of the test cases of the
files of the tests folder: 'default' for all of them, and the numbers of test cases as integer
ranges for their own, applied in the order of the file, so the last key that has a test case wins,
e.g. {"default": {"points": 1}, "004": {"points": 3}, "2,4,10:": {"hidden": true}}

tools/schemas/problem.schema.json specifies these fields and the metadata for editors and
validators of course repos: a change of PROBLEM_FIELDS or TEST_FIELDS changes it too
(tests/test_schemas.py) """

import datetime
import re
import sys

import vyg
from config_file import ConfigFile
from problems.integer_ranges import IntegerRanges
from repos.git_tree import GitTree

# Most items of the lists of the information of a problem (authors, concepts), and most characters
# of each one, so a mistake of a repo does not fill the information panel
MAX_INFO_ITEMS = 32
MAX_INFO_TEXT_LENGTH = 120
# Most characters of the description of a test case
MAX_DESCRIPTION_LENGTH = 500
# The date when a problem was written, YYYY-MM-DD, and the times to solve it, e.g. '1h 30m 0s',
# as the date and duration of tools/schemas/problem.schema.json
DATE_PATTERN = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
DURATION_PATTERN = re.compile(r'[0-9]{1,4}h [0-5]?[0-9]m [0-5]?[0-9]s')
# Difficulties of the test cases, from the easiest
DIFFICULTIES = ('easy', 'medium', 'hard')

def _text(value):
    """ Return the value if it is a string. Raise ValueError otherwise """
    if not isinstance(value, str):
        raise ValueError(value)
    return value

def _flag(value):
    """ Return the value if it is a boolean. Raise ValueError otherwise """
    if not isinstance(value, bool):
        raise ValueError(value)
    return value

def _integer(value):
    """ Return the value if it is an integer. Raise ValueError otherwise """
    # bool is a subclass of int in Python, but true is not a number in JSON
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(value)
    return value

def _count(value):
    """ Return the value if it is an integer from 0. Raise ValueError otherwise """
    if _integer(value) < 0:
        raise ValueError(value)
    return value

def _positive_count(value):
    """ Return the value if it is an integer from 1. Raise ValueError otherwise """
    if _integer(value) < 1:
        raise ValueError(value)
    return value

def _number(value):
    """ Return the value if it is a finite integer or real number. Raise ValueError otherwise """
    # JSON of Python and YAML accept NaN and the infinities, and integers too large for a float.
    # Comparing with the largest float rejects them all
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not abs(value) <= sys.float_info.max):
        raise ValueError(value)
    return value

def _points(value):
    """ Return the value if it is a number of points of a test case, from -MAX_POINTS to
    MAX_POINTS. Raise ValueError otherwise """
    # NaN fails every comparison, so it is rejected too
    if not -vyg.MAX_POINTS <= _number(value) <= vyg.MAX_POINTS:
        raise ValueError(value)
    return value

def _positive_points(value):
    """ Return the value if it is a number of points more than 0, up to MAX_POINTS. Raise
    ValueError otherwise """
    if not 0 < _points(value):
        raise ValueError(value)
    return value

def _texts(value):
    """ Return the value if it is a list of strings. Raise ValueError otherwise """
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(value)
    return value

def _names(value):
    """ Return the value if it is a list of up to MAX_INFO_ITEMS texts, each one with 1 to
    MAX_INFO_TEXT_LENGTH characters, e.g. the authors of a problem. Raise ValueError otherwise """
    if (len(_texts(value)) > MAX_INFO_ITEMS
            or not all(0 < len(item.strip()) and len(item) <= MAX_INFO_TEXT_LENGTH
                for item in value)):
        raise ValueError(value)
    return value

def _day(value):
    """ Return the value if it is a date that exists, written YYYY-MM-DD. Raise ValueError
    otherwise """
    if not isinstance(value, str) or not DATE_PATTERN.fullmatch(value):
        raise ValueError(value)
    # Raises ValueError for dates that do not exist, e.g. 2026-02-31
    datetime.date.fromisoformat(value)
    return value

def _duration(value):
    """ Return the value if it is a time written as hours, minutes, and seconds, e.g. '1h 30m 0s'.
    Raise ValueError otherwise """
    if not isinstance(value, str) or not DURATION_PATTERN.fullmatch(value):
        raise ValueError(value)
    return value

def _description(value):
    """ Return the value if it is a text of up to MAX_DESCRIPTION_LENGTH characters. Raise
    ValueError otherwise """
    if len(_text(value)) > MAX_DESCRIPTION_LENGTH:
        raise ValueError(value)
    return value

def _languages(value):
    """ Return the names of the languages of the value, if it is a list of strings, e.g.
    ['cpp', 'python'] is ['C++', 'Python']. Raise ValueError otherwise """
    return [vyg.LANGUAGE_NAMES.get(language.lower(), language) for language in _texts(value)]

def _words(value):
    """ Return the value as words separated by spaces, if it is a string or a list of strings,
    e.g. ['asan', 'lint'] is 'asan lint'. Raise ValueError otherwise """
    return value if isinstance(value, str) else ' '.join(_texts(value))

def _initial_code(value):
    """ Return the value if it is the initial code of each language: an object with the files of
    each one, {name: code}, whose names are the ones that its solutions may have
    (vyg.solution_file_language()), with the keys that are extensions or names of languages in any
    case as their names, as _languages() does. Raise ValueError otherwise. A language that VygOJ
    does not have keeps its name without files, for the warning of known_languages() """
    if not isinstance(value, dict):
        raise ValueError(value)
    codes = {}
    for key, files in value.items():
        language = vyg.LANGUAGE_NAMES.get(str(key).lower(), str(key))
        if not isinstance(files, dict):
            raise ValueError(value)
        if language not in vyg.EXTENSION_LANGUAGES:
            codes[language] = {}
        elif all(isinstance(code, str) and vyg.solution_file_language(name) == language
                for name, code in files.items()):
            codes[language] = dict(files)
        else:
            raise ValueError(value)
    return codes

def _threads(value):
    """ Return the value if it is an integer or 'stdin' (the number is in the standard input).
    Raise ValueError otherwise """
    return value if value == 'stdin' else _integer(value)

def _date(value):
    """ Return the value if it is a string or a number (weeks). Raise ValueError otherwise """
    return value if isinstance(value, str) else _number(value)

def _choice(*options):
    """ Return a function that returns its value if it is one of the options """
    def check(value):
        if value not in options:
            raise ValueError(value)
        return value
    return check

# Fields of a problem that its configuration file may set, with the kind of their values, which
# warnings tell, and the function that checks them. tests is checked apart
PROBLEM_FIELDS = {
    'title': ('text', _text),
    'statement': ('text', _text),
    'languages': ('texts', _languages),
    'initialCodeFor': ('initial_code', _initial_code),
    'minThreads': ('threads', _threads),
    'maxThreads': ('integer', _integer),
    'allowIndeterminism': ('none_lines', _choice('none', 'lines')),
    'mustContain': ('texts', _texts),
    'minDuration': ('number', _number),
    'maxDuration': ('number', _number),
    'maxTotalDuration': ('number', _number),
    'maxOutputSize': ('number', _number),
    'tools': ('words', _words),
    'start': ('date', _date),
    'finish': ('date', _date),
    'weight': ('number', _number),
    'overdue_policy': ('overdue_policy', _choice('hidden', 'disabled', 'half')),
    # Test cases that students write (ProblemLoader.choose_solution_tests())
    'minSolutionTests': ('count', _count),
    'maxSolutionTests': ('positive_count', _positive_count),
    'solutionTestPoints': ('positive_points', _positive_points),
    # Information of the problem for its information panel
    'authors': ('names', _names),
    'concepts': ('names', _names),
    'creation_date': ('day', _day),
    'recommended_time': ('duration', _duration),
    'average_time': ('duration', _duration),
}

# Fields of a test case that the configuration file may set, as PROBLEM_FIELDS
TEST_FIELDS = {
    'args': ('text', _text),
    'stdin': ('text', _text),
    'stdout': ('text', _text),
    'stderr': ('text', _text),
    'points': ('points', _points),
    'hidden': ('flag', _flag),
    'minThreads': ('integer', _integer),
    'maxThreads': ('integer', _integer),
    'minDuration': ('number', _number),
    'maxDuration': ('number', _number),
    # Information of the test case for the information panel of the problem
    'difficulty': ('difficulty', _choice(*DIFFICULTIES)),
    'description': ('description', _description),
}

# Fields of the information of a problem and of its test cases, for its information panel
# (problem_info.py), which the backend does not need
INFO_FIELDS = ('authors', 'concepts', 'creation_date', 'recommended_time', 'average_time')
INFO_TEST_FIELDS = ('difficulty', 'description')

# Fields of the test cases that students write
SOLUTION_TEST_FIELDS = ('minSolutionTests', 'maxSolutionTests', 'solutionTestPoints')

# Fields that the course sets: the folder of a problem cannot change its name, place, or type
FIXED_FIELDS = ('type', 'folder', 'name', 'contents')

# Key of tests with the fields of all the test cases of the files of the tests folder
DEFAULT_TEST = 'default'

def is_valid(field: str, value) -> bool:
    """ True if the value is valid for the field of PROBLEM_FIELDS, e.g. for values that the
    catalog of the course sets, which this file does not check """
    try:
        PROBLEM_FIELDS[field][1](value)
        return True
    except ValueError:
        return False

class ProblemConfig(ConfigFile):
    """ The configuration file of a problem folder """

    def __init__(self, tree: GitTree):
        """ tree has the files of the commit of the repo of the problem """
        super().__init__(tree)
        # Fields of the test cases of the tests folder, by their key in the file, e.g.
        # {'004': {...}, '2,4,10:': {...}}, and the ones of all of them in DEFAULT_TEST
        self.test_settings = {}
        # Numbers of the test cases of each key of test_settings but DEFAULT_TEST
        self.test_numbers = {}
        # Keys of test_settings that have a test case found by test_fields()
        self.used_keys = set()
        # Languages that the problem supports, which the problem loader combines with the ones of
        # the course, or empty if the file has none
        self.languages = []

    def interpret(self, data: dict) -> dict:
        """ Return the valid fields of the problem in the object of the file, to merge them into
        the problem. The settings of the test cases of files go to test_settings, and the languages
        to languages """
        fields = {}
        for field, value in data.items():
            if field in FIXED_FIELDS:
                self.warn('fixed_field', field=field)
            elif field == 'tests':
                self.interpret_tests(value, fields)
            elif field in PROBLEM_FIELDS:
                checked = self.check(PROBLEM_FIELDS[field], value, field=field)
                # The problem loader combines the languages with the ones of the course
                if field == 'languages' and checked is not None:
                    self.languages = self.known_languages(checked)
                elif checked is not None:
                    fields[field] = checked
        return fields

    def known_languages(self, names: list) -> list:
        """ Return the names that are languages of VygOJ, with a warning for the others, e.g. a
        typo, which would break the problem page """
        unknown = [name for name in names if name not in vyg.EXTENSION_LANGUAGES]
        if unknown:
            self.warn('unknown_languages', languages=', '.join(unknown))
        return [name for name in names if name in vyg.EXTENSION_LANGUAGES]

    def check(self, kind: tuple, value, **params):
        """ Return the value checked by the function of its kind (name, function), or None with a
        warning if it is not valid """
        name, check = kind
        try:
            return check(value)
        except ValueError:
            code = 'invalid_test_field' if 'test' in params else 'invalid_field'
            self.warn(code, kind=name, **params)
            return None

    def interpret_tests(self, tests, fields: dict):
        """ Put a list of complete test cases in the fields of the problem, or else an object of
        settings in test_settings """
        if isinstance(tests, list):
            checked = (self.check_test(test, str(index)) for index, test in enumerate(tests, 1))
            fields['tests'] = [test for test in checked if test is not None]
        elif isinstance(tests, dict):
            for key, test in tests.items():
                if key != DEFAULT_TEST and not self.add_test_numbers(key):
                    continue
                # A key without fields (004: in YAML) changes nothing
                checked = self.check_test({} if test is None else test, key)
                if checked is not None:
                    self.test_settings[key] = checked
        else:
            self.warn('invalid_field', field='tests', kind='tests')

    def add_test_numbers(self, key: str) -> bool:
        """ Keep the numbers of test cases of the key of tests, integer ranges such as '004' or
        '2,4,10:', and return True, or else return False with a warning """
        try:
            self.test_numbers[key] = IntegerRanges(key)
            return True
        except ValueError:
            self.warn('invalid_test_key', test=key)
            return False

    def check_test(self, test, number: str) -> dict | None:
        """ Return the valid fields of the test case, or None with a warning if it is not an
        object """
        if not isinstance(test, dict):
            self.warn('invalid_test', test=number)
            return None
        checked = {}
        for field, value in test.items():
            if field in TEST_FIELDS:
                value = self.check(TEST_FIELDS[field], value, test=number, field=field)
                if value is not None:
                    checked[field] = value
        return checked

    def test_fields(self, number: str) -> dict:
        """ Return the settings of the test case of the given number of its files (e.g. '004'):
        the default ones, replaced by the ones of each key that has its number, in the order of the
        file. Numbers are compared as integers, so '4' is '004' """
        fields = dict(self.test_settings.get(DEFAULT_TEST, {}))
        for key, settings in self.test_settings.items():
            if key != DEFAULT_TEST and int(number) in self.test_numbers[key]:
                fields.update(settings)
                self.used_keys.add(key)
        return fields

    def warn_unused_tests(self):
        """ Warn about the settings of test cases whose files test_fields() did not find """
        for key in self.test_settings:
            if key != DEFAULT_TEST and key not in self.used_keys:
                self.warn('unknown_test', test=key)
