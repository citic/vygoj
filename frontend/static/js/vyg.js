// Common JavaScript code for the VygOJ client-side JavaScript

/// Class to create enum objects serializable to JSON
class Enum {
  constructor(fields) {
    const instance = {
      // Each field will be a property of the Enum class
      ...fields,

      // Serialize this enum value to a JSON object
      toJSON() {
        return Object.keys(this).reduce((jsonObject, key) => {
          // Only copy string properties to the JSON object, skip methods
          if (typeof this[key] === 'string') {
            jsonObject[key] = this[key];
          }
          return jsonObject;
        }, {}); // Provide an initial empty object as reduction target
      }, // toJSON

      // Load this enum value from a JSON object
      parse(jsonObject) {
        if (Object.values(this).includes(jsonObject)) {
          return jsonObject;
        }
        throw new Error(`Invalid enum value: ${jsonObject}`);
      },
    };

    // Make properties of enum object inmutable. The new object is returned replacing the instance
    // create by the new operator (referenced by this)
    // eslint-disable-next-line no-constructor-return
    return Object.freeze(instance);
  }
}

// Default name of the main file of a solution in each language, its first file, as the initial
// code names it: Java needs the public class Solution in Solution.java. The student may rename it,
// keeping its extension, and the backend runs it by its name
export const MAIN_FILES = {
  Alecci: 'solution.ale',
  C: 'solution.c',
  'C++': 'solution.cpp',
  Java: 'Solution.java',
  Python: 'solution.py',
};
// Extensions of the files that students may add to the main file in each language (none in
// Alecci, whose compiler takes one file), and the names of its files (SOLUTION_EXTENSIONS and
// SOLUTION_FILE_PATTERN in vyg). The limits of a solution are settings of the frontend, which the
// problem page gets in data-* attributes
export const SOLUTION_EXTENSIONS = {
  Alecci: [],
  C: ['c', 'h'],
  'C++': ['cpp', 'hpp'],
  Java: ['java'],
  Python: ['py'],
};
export const SOLUTION_FILE_PATTERN = /^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}\.([a-z]{1,8})$/;

export class Message {
  constructor(action, error = '', language = '', files = {}, stdin = '', args = '', tests = null) {
    // Action to perform: 'run', 'fetch_problem', 'lang_server'
    this.action = action;
    // Error message if any
    this.error = error;
    // Programming language to use, e.g. 'cpp', 'python'
    this.language = language;
    // Files of the solution to run, as { name: code }, the main file first
    this.files = files;
    // Standard input and command line arguments that the user wrote to run the code, in
    // problems without test cases
    this.stdin = stdin;
    this.args = args;
    // Test cases that the user wrote, as [{ args, stdin, stdout, stderr }, ...], run after the ones
    // of the problem. Null if the message does not have them, which keeps the stored ones
    this.tests = tests;
  }
}

// Execution status for a test case or entire submission
export const Status = new Enum({
  PENDING: 'pending',
  PASSED: 'passed',
  WRONG: 'wrong',
  TIMEOUT: 'timeout',
  COMPILER_ERROR: 'compiler_error',
  RUNTIME_ERROR: 'runtime_error',
  INTERNAL_ERROR: 'internal_error',
});

const MAX_THREADS = 2 ** 15;

/// A test case inside a problem
export class TestCase {
  constructor(json) {
    console.assert(json);
    // Command line arguments to send to the user solution when running this test case
    this.args = json?.args || '';
    // Text to send to user solution through its standard input
    this.stdin = json?.stdin || '';
    // Expected standard output
    this.stdout = json?.stdout || '';
    // Expected standard error
    // TODO(jhc): If missing (None), allow using stderr for debug, because '' must match
    this.stderr = json?.stderr || '';
    // Points that user earns if its solution matches the expected output
    this.points = json?.points || 0;
    // If true, the test case is hidden for users, so they cannot see what is in it
    this.hidden = json?.hidden || false;
    // If true, the user wrote this test case to try their solution with their own input, e.g.
    // in problems without test cases. It is run, but its outputs are not compared and it gives
    // no points
    this.custom = json?.custom || false;
    // Minimum number of threads that user solution must create in order to consider it right.
    // 0 means the one of the problem, e.g. 'stdin'
    this.min_threads = json?.min_threads || 0;
    // Maximum number of threads that user solution may create to consider it correct
    this.max_threads = json?.max_threads || MAX_THREADS;
    // Range of wall time in seconds that the solution may spend in this test case. 0 means the
    // range of the problem
    this.min_duration = json?.min_duration || 0;
    this.max_duration = json?.max_duration || 0;
    // Information of the test case for the information panel of its problem: its difficulty
    // ('easy', 'medium', or 'hard', empty if unknown), and what it checks and why, a public text
    this.difficulty = json?.difficulty || '';
    this.description = json?.description || '';
  }
}

export class Problem {
  // TODO(jhc): Some properties are not needed in the web client, remove them from JS
  constructor(json) {
    console.assert(json);
    // An identifier name for the problem, eg "uint64_adder"
    this.name = json?.name || '';
    // Title describing the problem, eg "Unsigned 64-bits adder"
    this.title = json?.title || '';
    // Problem statement in HTML code
    // TODO(jhc): use problem.{en|es|...}.{md|adoc|html} files instead
    this.statement = json?.statement || '';
    // Convert json test cases to TestCase objects
    this.tests = (json?.tests || []).map((test) => new TestCase(test));
    // Test cases that the student must write, with their expected output or error, which
    // weigh on the grade, and the most that they may write: null (missing) means the limit of the
    // judge (limit('maxSolutionTests')), and 0 that the judge compares none: the student only runs
    // inputs, without expected outputs nor errors. The points of each required one
    this.min_solution_tests = json?.min_solution_tests || 0;
    this.max_solution_tests = json?.max_solution_tests ?? null;
    this.solution_test_points = json?.solution_test_points || 0;
    // Allowed programming languages for this problem
    this.languages = json?.languages || [];
    // Initial code of each language, the files that start a solution: { language: { name: code } },
    // the main file first, as the files of a solution. Filled below
    this.initial_code_for = {};
    // Minimum number of secondary threads to solve the problem. If this number
    // is one or more, additional runs will be conducted for each test case
    this.min_threads = json?.min_threads || 1;
    // There is no limit for the default number of secondary threads
    this.max_threads = json?.max_threads || MAX_THREADS;
    // Considers valid an output that has different order than the expected
    // Supported values: 'none', 'lines'
    this.allow_indeterminism = json?.allow_indeterminism || 'none';
    // Considers invalid a solution if it does NOT contains words in this array
    this.must_contain = json?.must_contain || [];
    // Range of wall time in seconds that the solution may spend in each test case. 0 means the
    // default of the judge
    this.min_duration = json?.min_duration || 0;
    this.max_duration = json?.max_duration || 0;
    // Maximum seconds for the whole submission. 0 means the default of the judge
    this.max_total_duration = json?.max_total_duration || 0;
    // Bytes of each output of a visible test case shown to the student. 0 means the default
    this.max_output_size = json?.max_output_size || 0;
    // Extra tools, one of: asan tsan ubsan memcheck helgrind
    // this.tools = json?.tools || '';
    // Information of the problem for its information panel: the full names of its authors, the
    // concepts that it practices, the date when it was written (YYYY-MM-DD), and the times that a
    // student should take to solve it and that students took on average, e.g. '1h 30m 0s'
    this.authors = json?.authors || [];
    this.concepts = json?.concepts || [];
    this.creation_date = json?.creation_date || '';
    this.recommended_time = json?.recommended_time || '';
    this.average_time = json?.average_time || '';
    // 'draft' while its authors have not finished the problem, which only its professor and
    // administrators get then, or empty
    this.status = json?.status || '';

    // Copy only the objects of texts of the initial code, the JSON may have values of any type
    Object.entries(json?.initial_code_for || {}).forEach(([language, files]) => {
      if (files && typeof files === 'object' && !Array.isArray(files)
        && Object.values(files).every((code) => typeof code === 'string')) {
        this.initial_code_for[language] = { ...files };
      }
    });
  }

  // Returns the points of the problem: the sum of the points of its test cases, and of the ones
  // that students must write (min_solution_tests of solution_test_points each), as
  // calculate_total_points() of vyg/problem.py
  calculateTotalPoints() {
    return this.tests.reduce((sum, test) => sum + test.points, 0)
      + this.min_solution_tests * this.solution_test_points;
  }
}

/// Result of running a test case
export class TestCaseResult {
  /// This object is created by the backend after running a the user solution of a problem.
  /// The jsonObject is created by the backend and always must be provided.
  constructor(json) {
    console.assert(json);
    // An enumeration value code of the verdict, see vyg.Status. Without one it passed, as the
    // readers of vyg take it
    this.status = json?.status === undefined ? Status.PASSED : Status.parse(json.status);
    // A human-readable verdict emitted by the judge
    this.message = json?.message || ''; // text
    // CPU time, i.e all threads added
    this.cpu_time = json?.cpu_time || 0.0; // elapsed seconds
    // Exit code reported by the program to the operating system after running this test case
    this.exit_code = json?.exit_code || 0; // int
    // Maximum memory used by the process (bytes)
    this.memory = json?.memory || 0; // Used bytes
    // Text sent by the user solution to the standard output
    this.stdout = json?.stdout || ''; // text
    // Text sent by the user solution to the standard error
    this.stderr = json?.stderr || ''; // text
    // When the first difference of a long output with the expected one is far from their start,
    // stdout is the part of the output around it, and expected_stdout the part of the expected
    // output that starts at the same byte, both after a line that marks the cut part, and
    // stdout_line the number of the line of the outputs where they start; 0 and '' when the output
    // is shown from its start. Same for stderr
    this.stdout_line = json?.stdout_line || 0; // int
    this.expected_stdout = json?.expected_stdout || ''; // text
    this.stderr_line = json?.stderr_line || 0; // int
    this.expected_stderr = json?.expected_stderr || ''; // text
    // Number of threads created by solution for this test case
    this.thread_count = json?.thread_count || 0; // int
    // Wall time in seconds
    this.wall_time = json?.wall_time || 0.0; // elapsed seconds
    // number_of_runs?
  }
}

/// Result of running a user solution against all test cases
export class ExecutionResult {
  /// This object is created by the backend after running a user solution for a problem.
  /// The json object is created by the backend and always must be provided.
  constructor(json) {
    // An enumeration value code of the global verdict. For example if all test cases pass
    // except one, the status will be 'wrong'. Without one it passed, as the readers of vyg take it
    this.status = json?.status === undefined ? Status.PASSED : Status.parse(json.status);
    // A human-readable verdict emitted by the judge
    this.message = json?.message || ''; // text
    // Compiler output or null if no output was generated
    this.compile_output = json?.compile_output || ''; // text
    // Count of passed test cases
    this.passed_test_count = json?.passed_test_count || 0; // int
    // Points gained by this solution
    // TODO(jhc): Used?
    this.points = json?.points || 0; // int
    // Total points (sum of all test cases)
    this.total_points = json?.total_points || 0; // int
    // Wall time of the largest test case
    this.max_wall_time = json?.max_wall_time || -1.0; // elapsed seconds
    // Load the result of each test case
    this.results = (json?.results || []).map((result) => new TestCaseResult(result));
  }
}
