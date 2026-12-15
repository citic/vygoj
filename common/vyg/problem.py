""" Programming problems """
from vyg.activity import Activity
from vyg.constants import MAX_THREADS
from vyg.material import Material
from vyg.testcase import TestCase

# Attributes of this class are shared with JS client code and use the JS name convention
# pylint: disable=invalid-name

# A data model with an attribute for each field of its JSON, not a class with behavior
class Problem(Activity, material_type='problem'): # pylint: disable=too-many-instance-attributes
    """ Represents a programming problem with statement, source code, and test cases """
    # Fields whose 0 is a value of its own, unlike their missing value (None): merge() copies it
    ZERO_VALUED = ('maxSolutionTests',)

    def __init__(self, json_dict: dict, parent: Material):
        """ Load the fields of this object from JSON dictionary """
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
        self.minSolutionTests = json_dict.get('minSolutionTests', 0)
        self.maxSolutionTests = json_dict.get('maxSolutionTests')
        self.solutionTestPoints = json_dict.get('solutionTestPoints', 0)
        # Initial code of each language, the files that start the solutions of students, which
        # they change as their own: {language: {name: code}}, the main file first, as the files
        # of a solution (Message.files)
        self.initialCodeFor = json_dict.get('initialCodeFor', { })
        # Minimum number of secondary threads to solve the problem. If this number
        # is one or more, additional runs will be conducted for each test case
        self.minThreads = json_dict.get('minThreads', 0)
        # There is no limit for the default number of secondary threads
        self.maxThreads = json_dict.get('maxThreads', MAX_THREADS)
        # Considers valid an output that has different order than the expected
        # Supported values: 'none', 'lines'
        self.allowIndeterminism = json_dict.get('allowIndeterminism', 'none')
        # Considers invalid a solution if it does NOT contains words in this array
        self.mustContain = json_dict.get('mustContain', '')
        # Range of wall time in seconds that the solution may spend in each test case. Test cases
        # may set their own. 0 or missing in a statement means the default of the judge, and the
        # frontend sends the backend the effective values (see frontend/src/limits.py)
        self.minDuration = json_dict.get('minDuration', 0)
        self.maxDuration = json_dict.get('maxDuration', 0)
        # Maximum seconds for the whole submission: compiling and running all test cases. The
        # test cases that do not fit are not run
        self.maxTotalDuration = json_dict.get('maxTotalDuration', 0)
        # Bytes of the standard output and error of each visible test case, and of the compiler
        # output, sent back to the student. Longer outputs are truncated
        self.maxOutputSize = json_dict.get('maxOutputSize', 0)
        # Extra tools, one of: asan tsan ubsan memcheck helgrind
        self.tools = json_dict.get('tools', '')
        # Information of the problem for students and professors, which the information panel of
        # the problem page and of the course contents shows, and the backend does not need: the
        # full names of its authors, the concepts that it practices, the date when it was written
        # (YYYY-MM-DD), and the times that a student should take to solve it and that students
        # took on average, e.g. '1h 30m 0s'. They keep the names of the configuration file
        self.authors = json_dict.get('authors', [])
        self.concepts = json_dict.get('concepts', [])
        self.creation_date = json_dict.get('creation_date', '')
        self.recommended_time = json_dict.get('recommended_time', '')
        self.average_time = json_dict.get('average_time', '')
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
        ones that students must write (minSolutionTests of solutionTestPoints each) """
        return (sum(test.points for test in self.tests)
            + self.minSolutionTests * self.solutionTestPoints)

    def has_proofs(self):
        """ Returns true if this problem requires the solution to pass extra proofs """
        # minThreads may be 'stdin' or come from untrusted JSON with any type
        if self.minThreads == 'stdin':
            return True
        return isinstance(self.minThreads, (int, float)) and self.minThreads >= 1

    def merge(self, json_dict: dict):
        """ Copy to this problem the non-empty fields of the given JSON dictionary, and the ones
        whose missing value is None (ZERO_VALUED) that it has, also when they are 0 """
        # Load the fields of this object from JSON dictionary to a new object
        problem = Problem(json_dict, self._parent)
        # Copy the fields from the loaded problem to this problem. Dictionary update does
        # not work because some fields in problem are empty and would erase existing data
        # Merge non empty properties of problem into self. An object replacement
        # is problematic because self is already referenced by parent material
        for key, value in problem.__dict__.items():
            if key[0] != '_' and (value or (key in Problem.ZERO_VALUED and key in json_dict)):
                setattr(self, key, value)
