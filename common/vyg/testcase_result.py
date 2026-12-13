""" Result of running a solution against one test case """
from vyg.constants import Status

# Attributes of this class are shared with JS client code and use the JS name convention
# pylint: disable=invalid-name

# A data model with an attribute for each field of its JSON, not a class with behavior
class TestCaseResult: # pylint: disable=too-many-instance-attributes
    """ Result of running a test case """
    # The name starts with Test, but pytest must not collect this class as a test suite
    __test__ = False

    def __init__(self, json_dict:dict):
        """ Construct this object getting values from the given dictionary """
        # An enumeration value code of the verdict, see vyg.Status
        self.status = Status(json_dict.get('status', Status.PASSED))
        # A human-readable verdict emitted by the judge
        self.message = json_dict.get('message', '')
        # CPU time, i.e all threads added up
        self.cpuTime = json_dict.get('cpuTime', 0.0)
        # Exit code reported by the program to the operating system after running this test case
        self.exitCode = json_dict.get('exitCode', 0)
        # Maximum memory used by the process (resident set size in bytes)
        self.memory = json_dict.get('memory', 0)
        # Text produced by the user solution in the standard error
        self.stderr = json_dict.get('stderr', '')
        # Text produced by the user solution in the standard output
        self.stdout = json_dict.get('stdout', '')
        # When the first difference of a long output with the expected one is far from their
        # start, stdout is the part of the output around it, and expectedStdout the part of the
        # expected output that starts at the same byte, both after a line that marks the cut
        # part, and stdoutLine the number of the line of the outputs where they start; 0 and ''
        # when the output is shown from its start. Same for stderr
        self.stdoutLine = json_dict.get('stdoutLine', 0)
        self.expectedStdout = json_dict.get('expectedStdout', '')
        self.stderrLine = json_dict.get('stderrLine', 0)
        self.expectedStderr = json_dict.get('expectedStderr', '')
        # Number of threads created by solution for this test case
        self.threadCount = json_dict.get('threadCount', 0)
        # Elapsed wall time running this test case in seconds
        self.wallTime = json_dict.get('wallTime', 0.0)
        # TODO(jhc): number_of_runs?
