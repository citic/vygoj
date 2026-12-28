""" Configuration file of a problem folder: an object with fields of vyg.Problem, e.g.
{"title": "Dining philosophers", "max_duration": 2.0, "tools": "helgrind lint"}. The fields of
PROBLEM_FIELDS are checked, and a wrong value is skipped with a warning, without the other fields.
Fields that set what the problem is in its course (FIXED_FIELDS) are skipped with a warning, and so
are the ones that VygOJ does not have, e.g. a typo. The ones of IGNORED_FIELDS are ignored without
it: they are data of other tools, e.g. notes or copies. The ones of USAGE_FIELDS, the courses that
the problem suits and the evaluations where it was given, only warn its professor. The information
of the problem (authors, concepts, creation_date, recommended_time, average_time, and the difficulty
and description of its test cases) is checked as the fields of the judge, for its information panel.

tests may be a list of complete test cases, or an object that sets fields of the test cases of the
files of the tests folder: 'default' for all of them, and the numbers of test cases as integer
ranges for their own, applied in the order of the file, so the last key that has a test case wins,
e.g. {"default": {"points": 1}, "004": {"points": 3}, "2,4,10:": {"hidden": true}}

The entries of a course and of its sections in the configuration file of the root (the catalog)
may set some of these fields for the problems inside them (vyg.INHERITED_FIELDS, and the ones of
vyg.INHERITED_TEST_FIELDS in tests.default), which check_defaults() checks the same way.

tools/schemas/problem.schema.json specifies these fields and the metadata for editors and
validators of course repos: a change of PROBLEM_FIELDS, TEST_FIELDS, or IGNORED_FIELDS changes it
too (tests/test_schemas.py) """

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
# A week of a course with a weekday, e.g. '4 wed', as the time of tools/schemas/course.schema.json
WEEKDAY_PATTERN = re.compile(r'(?:[1-9][0-9]{0,2}|1000) (?:mon|tue|wed|thu|fri|sat|sun)')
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

def check_weight(value) -> int | float:
    """ Return the value if it is a number from 0 to MAX_WEIGHT, the weight of a problem, a page,
    or a concept. Raise ValueError otherwise """
    if not 0 <= _number(value) <= MAX_WEIGHT:
        raise ValueError(value)
    return value

def _credits(value) -> int | float:
    """ Return the value if it is a number of credits of a course, from 0 to MAX_CREDITS, with
    decimals in some institutions. Raise ValueError otherwise """
    if not 0 <= _number(value) <= MAX_CREDITS:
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

def _unit(value):
    """ Return the value if it is the number of a time unit of a course, an integer from 1 (the
    first week or day) to MAX_TIME. Raise ValueError otherwise """
    if not 1 <= _integer(value) <= MAX_TIME:
        raise ValueError(value)
    return value

def _time(value):
    """ Return the value if it is a week of a course, alone or with a weekday, e.g. 4 or '4 wed'.
    Raise ValueError otherwise. It has no fractions: 4 names the whole week, so 4.5 would look
    later than 4, though the middle of a week is before its end """
    if isinstance(value, str) and WEEKDAY_PATTERN.fullmatch(value):
        return value
    return _unit(value)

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
    'initial_code_for': ('initial_code', _initial_code),
    'min_threads': ('threads', _threads),
    'max_threads': ('integer', _integer),
    'allow_indeterminism': ('none_lines', _choice('none', 'lines')),
    'must_contain': ('texts', _texts),
    'min_duration': ('number', _number),
    'max_duration': ('number', _number),
    'max_total_duration': ('number', _number),
    'max_output_size': ('number', _number),
    'tools': ('words', _words),
    'weight': ('weight', check_weight),
    # Test cases that students write (ProblemLoader.choose_solution_tests())
    'min_solution_tests': ('count', _count),
    'max_solution_tests': ('count', _count),
    'solution_test_points': ('positive_points', _positive_points),
    # Information of the problem for its information panel
    'authors': ('names', _names),
    'concepts': ('names', _names),
    'creation_date': ('day', _day),
    'recommended_time': ('duration', _duration),
    'average_time': ('duration', _duration),
    # A problem that is not finished, which students do not see
    'status': ('status', _choice(vyg.DRAFT)),
    # Where the problem may be used, and where it was (USAGE_FIELDS)
    'courses': ('names', _names),
    'exposed': ('names', _names),
}

# Fields for the warnings of the professor who uses the problem (ProblemLoader.check_usage()): the
# courses that it suits, by their keys in the catalog or their names, and the evaluations where it
# was given to students. They are not fields of vyg.Problem, so they never reach the students
USAGE_FIELDS = ('courses', 'exposed')

# Fields of the dates of the materials of a course, which only their entries in the catalog set, as
# PROBLEM_FIELDS: several courses may have a problem, each one in its own week
DATE_FIELDS = {
    'start': ('time', _time),
    'finish': ('time', _time),
    'overdue_policy': ('overdue_policy', _choice('hidden', 'disabled', 'half')),
}
# The ones that change in a course whose time_unit is the day, which has no weekdays
DAY_FIELDS = { 'start': ('unit', _unit), 'finish': ('unit', _unit) }

# Fields of the entries of the catalog that check_entry_fields() checks, by the type of the entry
ENTRY_FIELDS = {
    'course': { 'time_unit': ('time_unit', _choice('week', 'day')), 'duration': ('unit', _unit),
        # The courses that it requires, by their keys in the catalog, and the weight of the
        # concepts of theirs that it assesses again (courses/concept_map.py)
        'prerequisites': ('requisites', _names), 'corequisites': ('requisites', _names),
        'reassess_weight': ('weight', check_weight),
        'credits': ('credits', _credits) },
    'section': DATE_FIELDS,
    'problem': { **DATE_FIELDS, **{ field: PROBLEM_FIELDS[field]
        for field in ('weight', 'status', 'languages') } },
    'page': { **DATE_FIELDS, 'weight': PROBLEM_FIELDS['weight'] },
}

# Fields of a test case that the configuration file may set, as PROBLEM_FIELDS
TEST_FIELDS = {
    'args': ('text', _text),
    'stdin': ('text', _text),
    'stdout': ('text', _text),
    'stderr': ('text', _text),
    'points': ('points', _points),
    'hidden': ('flag', _flag),
    'min_threads': ('integer', _integer),
    'max_threads': ('integer', _integer),
    'min_duration': ('number', _number),
    'max_duration': ('number', _number),
    # Information of the test case for the information panel of the problem
    'difficulty': ('difficulty', _choice(*DIFFICULTIES)),
    'description': ('description', _description),
}

# Fields of the information of a problem and of its test cases, for its information panel
# (problem_info.py), which the backend does not need
INFO_FIELDS = ('authors', 'concepts', 'creation_date', 'recommended_time', 'average_time')
INFO_TEST_FIELDS = ('difficulty', 'description')

# Fields of the test cases that students write, with the value that they take when they are
# missing or not valid (vyg.Problem)
SOLUTION_TEST_FIELDS = { 'min_solution_tests': 0, 'max_solution_tests': None,
    'solution_test_points': 0 }

# Largest weight of a problem or page in the grade of the exercises of a course, and of a concept
# in the grade of its concepts
MAX_WEIGHT = 1000

# Most credits of a course
MAX_CREDITS = 100

# Largest number of a time unit of a course, a week or a day, as in WEEKDAY_PATTERN
MAX_TIME = 1000

# Fields that the course sets: the folder of a problem cannot change its name, place, type, or dates
FIXED_FIELDS = ('type', 'folder', 'name', 'contents', *DATE_FIELDS)

# Fields of the configuration file of a problem that the judge ignores without a warning: the
# metadata for its authors and for other tools, and the fields that the judge will use, whose issues
# are in tools/schemas/problem.schema.json. Move a field to PROBLEM_FIELDS when the judge uses it
IGNORED_FIELDS = ('hackerrank_id', 'copies', 'notes', 'future', 'todo', 'initial')

# Key of tests with the fields of all the test cases of the files of the tests folder
DEFAULT_TEST = 'default'

def entry_label(entry: dict) -> str:
    """ Return the name of an entry of the catalog for the warnings of the professor: its name,
    or else its folder, file, or title, up to MAX_INFO_TEXT_LENGTH characters """
    for key in ('name', 'folder', 'file', 'title'):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value[:MAX_INFO_TEXT_LENGTH]
    return ''

def check_entry_fields(entry: dict, material_type: str, time_unit: str | None) -> list:
    """ Check the fields of ENTRY_FIELDS of the entry of a material of the given type in the
    catalog, whose course has the given time_unit, or None for the default one, and remove the ones
    that are not valid. Return their warnings as (code, parameters): one per field at most """
    warnings = []
    for field, (kind, check) in ENTRY_FIELDS[material_type].items():
        if field not in entry:
            continue
        if time_unit == 'day':
            kind, check = DAY_FIELDS.get(field, (kind, check))
        try:
            check(entry[field])
        except ValueError:
            del entry[field]
            warnings.append(('invalid_entry_field', {'material': entry_label(entry),
                'field': field, 'kind': kind}))
    return warnings

def check_languages(entry: dict) -> list:
    """ Check the languages of the entry of a course, section, or problem in the catalog, which
    restrict the ones of its problems. Remove a value that is not a list of texts, which
    check_entry_fields() did before in a problem. Return its warnings as (code, parameters), one at
    most: the names that VygOJ does not have are ignored (vyg.Material), and a typo that enables
    every language should not go unnoticed """
    if 'languages' not in entry:
        return []
    kind, check = PROBLEM_FIELDS['languages']
    try:
        unknown = unknown_languages(check(entry['languages']))
    except ValueError:
        del entry['languages']
        return [('invalid_default', {'material': entry_label(entry), 'field': 'languages',
            'kind': kind})]
    return [('unknown_entry_languages', {'material': entry_label(entry),
        'languages': join_names(unknown)})] if unknown else []

def unknown_languages(names: list) -> list:
    """ Return the names that are not the ones of the languages of VygOJ, e.g. a typo """
    return [name for name in names if name not in vyg.EXTENSION_LANGUAGES]

def join_names(names: list) -> str:
    """ Return the names of a file separated by commas, for a warning: up to MAX_INFO_ITEMS, and
    MAX_INFO_TEXT_LENGTH characters of each one, so a file with thousands of them does not fill the
    page of the professor """
    shown = [name[:MAX_INFO_TEXT_LENGTH] for name in names[:MAX_INFO_ITEMS]]
    return ', '.join(shown + ['...'] * (len(names) > MAX_INFO_ITEMS))

def check_defaults(entry: dict) -> list:
    """ Check the fields that the entry of a course or section in the catalog sets for the
    problems inside it, as the configuration file of a problem checks its own: replace each one with
    its checked value (e.g. tools: [asan, lint] is 'asan lint'), and remove the invalid ones. Return
    their warnings as (code, parameters): at most one per field, and one for the fields of tests
    that problems do not take, its keys other than default and the fields of default other than
    vyg.INHERITED_TEST_FIELDS """
    material = entry_label(entry)
    warnings = []
    fields = [(entry, field, PROBLEM_FIELDS[field], field)
        for field in vyg.INHERITED_FIELDS if field in entry]
    if 'tests' in entry:
        default = check_default_test(entry['tests'])
        if default is None:
            del entry['tests']
            warnings.append(('invalid_default', {'material': material, 'field': 'tests',
                'kind': 'default_tests'}))
        else:
            tests = entry['tests']
            if set(tests) - {DEFAULT_TEST} or len(default) < len(tests.get(DEFAULT_TEST) or {}):
                warnings.append(('invalid_default_tests', {'material': material}))
            entry['tests'] = {DEFAULT_TEST: default}
            fields += [(default, field, TEST_FIELDS[field], f'tests.{DEFAULT_TEST}.{field}')
                for field in default]
    for values, field, (kind, check), name in fields:
        try:
            values[field] = check(values[field])
        except ValueError:
            del values[field]
            warnings.append(('invalid_default', {'material': material, 'field': name,
                'kind': kind}))
    return warnings

def check_default_test(tests) -> dict | None:
    """ Return the fields of vyg.INHERITED_TEST_FIELDS of tests.default of an entry of the catalog,
    unchecked, or None if tests is not an object or its default is not an object """
    if not isinstance(tests, dict):
        return None
    default = tests.get(DEFAULT_TEST)
    # A key without fields (default: in YAML) sets nothing
    if default is None:
        default = {}
    if not isinstance(default, dict):
        return None
    return {field: value for field, value in default.items() if field in vyg.INHERITED_TEST_FIELDS}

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

    def __init__(self, tree: GitTree, default_test: dict = None):
        """ tree has the files of the commit of the repo of the problem, and default_test the
        fields of its test cases that the problem inherits from its course and sections
        (vyg.Problem.default_test()), which the default ones of the file replace field by field """
        super().__init__(tree)
        # Fields of the test cases of the tests folder, by their key in the file, e.g.
        # {'004': {...}, '2,4,10:': {...}}, and the ones of all of them in DEFAULT_TEST
        self.test_settings = {DEFAULT_TEST: dict(default_test)} if default_test else {}
        # Numbers of the test cases of each key of test_settings but DEFAULT_TEST
        self.test_numbers = {}
        # Keys of test_settings that have a test case found by test_fields()
        self.used_keys = set()
        # Languages to which the file restricts the problem, which the problem loader combines with
        # the ones of the course, or empty if it does not restrict them
        self.languages = []
        # Valid fields of USAGE_FIELDS of the file, by their names
        self.usage = {}
        # Names of the fields of test cases that VygOJ does not have, each one once, in the order of
        # the file: the keys of a dictionary, as a set does not keep the order
        self.unknown_test_fields = {}

    def interpret(self, data: dict) -> dict:
        """ Return the valid fields of the problem in the object of the file, to merge them into
        the problem. The settings of the test cases of files go to test_settings, the languages to
        languages, and the fields of USAGE_FIELDS to usage """
        fields = {}
        unknown = []
        for field, value in data.items():
            if field in FIXED_FIELDS:
                self.warn('fixed_field', field=field)
            elif field == 'tests':
                self.interpret_tests(value, fields)
            elif field in PROBLEM_FIELDS:
                checked = self.check(PROBLEM_FIELDS[field], value, field=field)
                if checked is None:
                    continue
                # The problem loader combines the languages with the ones of the course
                if field == 'languages':
                    self.languages = self.known_languages(checked)
                elif field in USAGE_FIELDS:
                    self.usage[field] = checked
                else:
                    fields[field] = checked
            elif field not in IGNORED_FIELDS:
                unknown.append(field)
        self.warn_unknown_fields('unknown_fields', unknown)
        self.warn_unknown_fields('unknown_test_fields', list(self.unknown_test_fields))
        return fields

    def warn_unknown_fields(self, code: str, names: list):
        """ Keep a warning of the code with the names of the fields that VygOJ does not have, if
        any: one for all of them (join_names()) """
        if names:
            self.warn(code, fields=join_names(names))

    def known_languages(self, names: list) -> list:
        """ Return the names that are languages of VygOJ, with a warning for the others, e.g. a
        typo, which would break the problem page """
        unknown = unknown_languages(names)
        if unknown:
            self.warn('unknown_languages', languages=join_names(unknown))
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
                # The default fields replace the inherited ones field by field
                if checked is not None:
                    self.test_settings[key] = {**self.test_settings.get(key, {}), **checked}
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
            else:
                self.unknown_test_fields[field] = True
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
