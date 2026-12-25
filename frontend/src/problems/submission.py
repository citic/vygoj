""" What judges a run of a problem: the fields of the problem and of the solution that a backend
gets, and the ones that grade its result in the frontend. Two versions of a problem with the same
ones give the same grade to the same solution (shared_languages()). See "Code runs" and "Two
sections at once" in design/readme.adoc """
import vyg
from limits import CONSTRAINED_FIELDS, Limits
from problems.problem_config import INFO_TEST_FIELDS

# Fields of a problem that the backend needs to judge a solution, besides its test cases. Others,
# such as the statement or the initial code, are not sent, so submissions are smaller. The
# constrained fields are sent with their effective values
BACKEND_FIELDS = ('allow_indeterminism', 'languages', 'max_threads', 'min_threads', 'must_contain',
    'name', 'tools') + tuple(CONSTRAINED_FIELDS)

def backend_problem(problem: vyg.Problem, message: vyg.Message) -> dict:
    """ Return the fields of the problem that the backend needs to judge a solution in the
    language of the message, with the effective limits of the problem and of each of its test
    cases. The backend runs the ones of the solution after them (backend_solution()) """
    problem_dict = { field: value for field, value in vyg.to_dict(problem).items()
        if field in BACKEND_FIELDS }
    # Limits of the professor out of the range of config.py, or missing, are replaced
    for field in CONSTRAINED_FIELDS:
        problem_dict.pop(field, None)
    problem_dict.update(Limits.effective_problem(problem, message.language))
    problem_dict['tests'] = [{ field: value
        for field, value in Limits.effective_test(test, problem_dict).items()
        if field not in INFO_TEST_FIELDS } for test in problem.tests]
    # Problems with many visible test cases get less of each output: the ones of the problem,
    # and the ones that the backend makes from the solution: the test cases of the user, and
    # the input and arguments of the run in a problem without test cases, which has no
    # expected outputs. A size of 0 is omitted
    output_size = Limits.shown_output_size(problem_dict,
        [*(message.tests or ()), *([{}] if not problem.tests else [])])
    problem_dict.pop('max_output_size', None)
    if output_size:
        problem_dict['max_output_size'] = output_size
    return problem_dict

def backend_solution(problem: vyg.Problem, message: vyg.Message) -> dict:
    """ Return the fields of the solution of the message that the backend needs: its language and
    files, the test cases that the user wrote, which run after the ones of the problem, and, in a
    problem without test cases, the input and arguments of the run. The backend runs them as test
    cases without points, and compares their output only if they have one. Empty fields are
    omitted, and so are the descriptions of the test cases, which the backend ignores """
    fields = { 'tests': [{ field: test[field] for field in vyg.SOLUTION_TEST_FIELDS
        if test.get(field) } for test in message.tests or ()] }
    if not problem.tests:
        fields.update(stdin=message.stdin, args=message.args)
    return { 'language': message.language, 'files': message.files,
        **{ field: value for field, value in fields.items() if value } }

def described_solution(solution: dict, tests: list | None) -> dict:
    """ Return the solution sent to the backend (backend_solution()) with the descriptions of the
    test cases that the user wrote (tests), if any, for the hash of the submission: a run that
    changes only them is judged again, and saves them in the student repo, instead of answering
    the stored result of the last one. Without descriptions it is the same solution, so the hash
    does not change """
    descriptions = [test.get('description', '') for test in tests or ()]
    return { **solution, 'descriptions': descriptions } if any(descriptions) else solution

def graded_problem(problem: vyg.Problem, problem_dict: dict) -> dict:
    """ Return the fields of the problem that the backend gets (problem_dict) with the ones that
    grade a run without the backend, the test cases that students must write, so a run repeated
    after a change of them is graded again (Run.submission_hash()) """
    if problem.min_solution_tests <= 0:
        return problem_dict
    return { **problem_dict, 'min_solution_tests': problem.min_solution_tests,
        'solution_test_points': problem.solution_test_points }

def shared_languages(problem: vyg.Problem, other: vyg.Problem) -> list:
    """ Return the languages enabled in both problems, two versions of the same one, whose solutions
    get the same grade in both: the backend gets the same problem, but for the list of its
    languages, which only tells the enabled ones, students must write the same test cases, and
    may write as many. A change of the statement or of the initial code does not count """
    languages = [language for language in problem.languages if language in other.languages]
    if problem is other:
        return languages
    if problem.max_solution_tests != other.max_solution_tests:
        return []
    def judged(version: vyg.Problem, language: str) -> dict:
        fields = backend_problem(version, vyg.Message({ 'language': language }))
        return graded_problem(version, { **fields, 'languages': None })
    return [language for language in languages
        if judged(problem, language) == judged(other, language)]
