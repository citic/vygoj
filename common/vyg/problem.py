""" Programming problems """
from vyg.activity import Activity
from vyg.constants import DRAFT, MAX_THREADS
from vyg.material import Material
from vyg.testcase import TestCase

# A data model with an attribute for each field of its JSON, not a class with behavior
class Problem(Activity, material_type='problem'): # pylint: disable=too-many-instance-attributes
    """ Represents a programming problem with statement, source code, and test cases """

    def __init__(self, json_dict: dict, parent: Material):
        """ Load the fields of this object from JSON dictionary, under the ones that the course
        and the sections of the problem set for their problems (Material.problem_defaults()) """
        defaults = parent.problem_defaults() if parent else {}
        # The fields of the test cases of files that the problem inherits (tests.default), which
        # the frontend puts under the ones of its configuration file (default_test())
        self._default_test = defaults.pop('tests', {})
        # Fields that the problem took from its course or sections, not from its own entry nor
        # its configuration file (merge()), so the frontend adjusts them without warnings
        self._inherited = set(defaults) - set(json_dict)
        json_dict = {**defaults, **json_dict}
        super().__init__(json_dict, parent)
        # Problem statement in HTML code
        # TODO(jhc): use problem.{en|es|...}.{md|adoc|html} files instead
        self.statement = json_dict.get('statement', '')
        # An array of test cases
        self.tests = Problem.load_tests(json_dict.get('tests', []))
        # Test cases that the student must write, with their expected output or error, which
        # weigh on the grade, and the most that they may write: None (missing) means the limit of
        # the judge (MAX_SOLUTION_TESTS of the frontend), and 0 that the judge compares none:
        # students only run inputs, without expected outputs nor errors. The points of each
        # required one: 0 means the default points of the test cases of the problem. The frontend
        # sets the effective values when it loads the problem
        self.min_solution_tests = json_dict.get('min_solution_tests', 0)
        self.max_solution_tests = json_dict.get('max_solution_tests')
        self.solution_test_points = json_dict.get('solution_test_points', 0)
        # Initial code of each language, the files that start the solutions of students, which
        # they change as their own: {language: {name: code}}, the main file first, as the files
        # of a solution (Message.files)
        self.initial_code_for = json_dict.get('initial_code_for', { })
        # Minimum number of secondary threads to solve the problem. If this number
        # is one or more, additional runs will be conducted for each test case
        self.min_threads = json_dict.get('min_threads', 0)
        # There is no limit for the default number of secondary threads
        self.max_threads = json_dict.get('max_threads', MAX_THREADS)
        # Considers valid an output that has different order than the expected
        # Supported values: 'none', 'lines'
        self.allow_indeterminism = json_dict.get('allow_indeterminism', 'none')
        # Considers invalid a solution if it does NOT contains words in this array
        self.must_contain = json_dict.get('must_contain', '')
        # Range of wall time in seconds that the solution may spend in each test case. Test cases
        # may set their own. 0 or missing in a statement means the default of the judge, and the
        # frontend sends the backend the effective values (see frontend/src/limits.py)
        self.min_duration = json_dict.get('min_duration', 0)
        self.max_duration = json_dict.get('max_duration', 0)
        # Maximum seconds for the whole submission: compiling and running all test cases. The
        # test cases that do not fit are not run
        self.max_total_duration = json_dict.get('max_total_duration', 0)
        # Bytes of the standard output and error of each visible test case, and of the compiler
        # output, sent back to the student. Longer outputs are truncated
        self.max_output_size = json_dict.get('max_output_size', 0)
        # Extra tools, one of: asan tsan ubsan memcheck helgrind
        self.tools = json_dict.get('tools', '')
        # Information of the problem for students and professors, which the information panel of
        # the problem page and of the course contents shows, and the backend does not need: the
        # full names of its authors, the codes of the concepts of the concept map of its course that
        # it practices (the frontend joins the ones of its entry and of its configuration file),
        # the date when it was written (YYYY-MM-DD), and the times that a student should take to
        # solve it and that students took on average, e.g. '1h 30m 0s'. They keep the names of
        # the configuration file
        self.authors = json_dict.get('authors', [])
        self.concepts = json_dict.get('concepts', [])
        self.creation_date = json_dict.get('creation_date', '')
        self.recommended_time = json_dict.get('recommended_time', '')
        self.average_time = json_dict.get('average_time', '')
        # DRAFT while its authors have not finished the problem, so the frontend keeps it from
        # students, or empty when it is ready. The backend does not need it
        self.status = json_dict.get('status', '')
        # True when the frontend already loaded the files of the problem folder
        self.folder_loaded = False
        # Title in the heading that starts the statement, which the frontend takes out of it when
        # it loads the folder, e.g. 'Formateador de fecha'. Empty if the statement has none
        self.statement_title = ''

    @staticmethod
    def load_tests(json_tests):
        """ For each given test case, add it to the self.test[] array """
        tests = []
        for test in json_tests:
            tests.append(TestCase(test))
        return tests

    def calculate_total_points(self):
        """ Return the points of the problem: the sum of the points of its test cases, and of the
        ones that students must write (min_solution_tests of solution_test_points each) """
        return (sum(test.points for test in self.tests)
            + self.min_solution_tests * self.solution_test_points)

    def is_draft(self) -> bool:
        """ True if the authors of the problem have not finished it, so students do not see it """
        return self.status == DRAFT

    def has_proofs(self):
        """ Returns true if this problem requires the solution to pass extra proofs """
        # min_threads may be 'stdin' or come from untrusted JSON with any type
        if self.min_threads == 'stdin':
            return True
        return isinstance(self.min_threads, (int, float)) and self.min_threads >= 1

    def default_test(self) -> dict:
        """ Return a copy of the fields of the test cases of files that the problem inherits from
        its course and sections, e.g. {'points': 10} """
        return dict(self._default_test)

    def is_inherited(self, field: str) -> bool:
        """ True if the value of the field came from the course or the sections of the problem,
        not from its entry nor its configuration file """
        return field in self._inherited

    def merge(self, json_dict: dict):
        """ Copy to this problem the fields of the given JSON dictionary, e.g. the ones of its
        configuration file, also the empty ones: the nearest value wins whole, so tools: [] in the
        file of the problem removes the tools of its course """
        # Load the fields from the JSON dictionary to a new object, which converts them as the
        # constructor does (e.g. tests to TestCase objects). Only its fields of the dictionary are
        # copied: its other fields are the defaults, which would replace the ones of this problem.
        # The object is not replaced, because its parent and course already reference it
        problem = Problem(json_dict, self._parent)
        for key in json_dict:
            if key[0] != '_' and key in problem.__dict__:
                setattr(self, key, getattr(problem, key))
        self._inherited -= set(json_dict)
