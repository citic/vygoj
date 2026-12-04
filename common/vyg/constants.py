""" Constants and enumerations shared by the VygOJ data model """
import enum


class Status(str, enum.Enum):
    """ Status of the execution of a programming solution.
    The str inheritance eases the translation to and from JSON """
    PENDING = 'pending'
    PASSED = 'passed'
    WRONG = 'wrong'
    TIMEOUT = 'timeout'
    COMPILER_ERROR = 'compilerError'
    RUNTIME_ERROR = 'runtimeError'
    INTERNAL_ERROR = 'internalError'

# Maximum number of allowed execution threads to be created by a user solution
MAX_THREADS = 2**15

# Largest absolute value of the points of a test case. Their sum must stay a finite number, which
# JSON can carry
MAX_POINTS = 1_000_000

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
# Default limits of the solutions of students: most files of a solution, most bytes of each file
# in UTF-8 (also of the input and the arguments of a run, and of each field of their test cases),
# most bytes of a whole solution, its files with its input, arguments, and test cases, and most
# test cases that a student writes. The frontend may change them in its config.py
# (MAX_SOLUTION_FILES, MAX_SOLUTION_FILE_SIZE, MAX_SOLUTION_SIZE, and MAX_SOLUTION_TESTS), and
# passes its values to solution_error(); the backend and the code files of the log use these ones,
# so a frontend with larger values needs them changed here too
MAX_SOLUTION_FILES = 32
MAX_SOLUTION_FILE_BYTES = 16 * 1024
MAX_SOLUTION_BYTES = 1024 * 1024
MAX_SOLUTION_TESTS = 32
# Fields of the test cases that students write: arguments, input, and expected output. They give no
# points, and their output is compared only if they have one
SOLUTION_TEST_FIELDS = ('args', 'stdin', 'stdout')
# Most levels of arrays and objects of the JSON of other processes (from_json()), far more than
# their data have (e.g. 8 in the configuration file of a course repo with sections), so code that
# walks the values recursively, copies them, or compares them never runs out of stack
MAX_JSON_DEPTH = 64

# Map the extension or the lowercase name of each language to its name, e.g. 'cpp' and 'c++' to
# 'C++', because vygoj.json files are written by hand
LANGUAGE_NAMES = {key: name for extension, name in LANGUAGE_EXTENSIONS.items()
    for key in (extension, name.lower())}
