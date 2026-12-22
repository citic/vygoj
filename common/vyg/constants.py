""" Constants and enumerations shared by the VygOJ data model """
import enum


class Status(str, enum.Enum):
    """ Status of the execution of a programming solution.
    The str inheritance eases the translation to and from JSON """
    PENDING = 'pending'
    PASSED = 'passed'
    WRONG = 'wrong'
    TIMEOUT = 'timeout'
    COMPILER_ERROR = 'compiler_error'
    RUNTIME_ERROR = 'runtime_error'
    INTERNAL_ERROR = 'internal_error'

# Maximum number of allowed execution threads to be created by a user solution
MAX_THREADS = 2**15

# Largest absolute value of the points of a test case. Their sum must stay a finite number, which
# JSON can carry
MAX_POINTS = 1_000_000

# Status of a problem that is not finished (Problem.status), which students do not see
DRAFT = 'draft'

# Map file extensions to supported programming languages: the ones that the backend runs
# (LANGUAGES of backend/src/language.py). A problem without languages has all of them, so
# a language is added here when the backend runs it and the frontend has its default code and files
# (see "Default code" in frontend/design/readme.adoc); the tests of both check it
LANGUAGE_EXTENSIONS = {
    'ale': 'Alecci',
    'c': 'C',
    'cpp': 'C++',
    'java': 'Java',
    'py': 'Python',
}

# Create the inverse dictionary mapping languages to their extensions
EXTENSION_LANGUAGES = {value: key for key, value in LANGUAGE_EXTENSIONS.items()}

# Extensions of the files that students may add to the main file of a solution in each language,
# which the backend names (e.g. solution.c). The compiler of Alecci takes one file only. Languages
# do not share extensions, so the student repo tells apart the files of each language in a folder
SOLUTION_EXTENSIONS = {
    'Alecci': (),
    'C': ('c', 'h'),
    'C++': ('cpp', 'hpp'),
    'Java': ('java',),
    'Python': ('py',),
}
# Fields of the test cases that students write: arguments, input, and expected output and standard
# error. They give no points, and their outputs are compared only if they have an expected one
SOLUTION_TEST_FIELDS = ('args', 'stdin', 'stdout', 'stderr')
# Fields of the problems that the entries of a course and of its sections in the catalog may set
# for every problem inside them, which a problem replaces with its own (Material.problem_defaults())
INHERITED_FIELDS = ('min_duration', 'max_duration', 'max_total_duration', 'max_output_size',
    'tools', 'min_threads', 'max_threads', 'allow_indeterminism', 'must_contain',
    'min_solution_tests', 'max_solution_tests', 'solution_test_points')
# Fields of the test cases of files that those entries may set in tests.default, as the
# configuration file of a problem does for its own (merged field by field with it)
INHERITED_TEST_FIELDS = ('points', 'hidden', 'min_threads', 'max_threads', 'min_duration',
    'max_duration')
# Most levels of arrays and objects of the JSON of other processes (from_json()), far more than
# their data have (e.g. 8 in the configuration file of a course repo with sections), so code that
# walks the values recursively, copies them, or compares them never runs out of stack
MAX_JSON_DEPTH = 64

# Map the extension or the lowercase name of each language to its name, e.g. 'cpp' and 'c++' to
# 'C++', because vygoj.json files are written by hand
LANGUAGE_NAMES = {key: name for extension, name in LANGUAGE_EXTENSIONS.items()
    for key in (extension, name.lower())}
