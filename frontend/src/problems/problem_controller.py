""" Problem management module """
import datetime
import hashlib
import io
import json
import posixpath
import re
import requests
import flask
from flask import current_app as app
from flask_babel import force_locale, gettext, lazy_gettext
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

import vyg
from activity_log import append_code, log_event, log_run, role_letters
from backends import Backends, read_bounded
from courses.course_controller import CourseController
from db import db
from repos.disk_space import RepoQuota, disk_low, pack_student_repo
from repos.git_repo import GitError
from repos.git_tree import join_path, normal_path
from repos.student_repo import NAME_PATTERN, StudentRepo, check_tests, solution_folder
from limits import CONSTRAINED_FIELDS, Limits
from problems.problem_loader import BLOCKING_WARNINGS, ProblemLoader, course_tree, material_path
from problems.problem_version import problem_version
from runs import JudgeBusy, Run, RunRejected
from users import Progress

# Fields of a problem that the backend needs to judge a solution, besides its test cases. Others,
# such as the statement or the initial code, are not sent, so submissions are smaller. The
# constrained fields are sent with their effective values
BACKEND_FIELDS = ('allowIndeterminism', 'languages', 'maxThreads', 'minThreads', 'mustContain',
    'name', 'tools') + tuple(CONSTRAINED_FIELDS)

# Actions that the client JavaScript may ask with a POST to a problem
VALID_ACTIONS = ('fetch_problem', 'lang_server', 'run')

# Settings of config.py that the problem page gets in data-* attributes, to check a run before
# sending it (static/js/problem/problem.js)
CLIENT_LIMITS = ('MAX_SOLUTION_FILES', 'MAX_SOLUTION_FILE_SIZE', 'MAX_SOLUTION_SIZE',
    'MAX_SOLUTION_TESTS')

# Fields of a test case with the texts of its files, which the problem page shows as excerpts
TEST_TEXTS = ('args', 'stdin', 'stdout', 'stderr')
# Appended to a file of a test case that the problem page shows cut, as the backend marks the
# outputs that it cuts
EXCERPT_MARK = '\n(end of excerpt)'
# Bytes read of the reason of a backend that rejected a run
MAX_REASON_BYTES = 256

# Text of each warning about the configuration file of a problem (problem_config.py), shown to
# the professor of the course. Their parameters are the name of the file, the field, the number of
# the test case, the kind of value expected, or the error found
WARNING_TEXTS = {
    'big_test': lazy_gettext('The test case %(test)s has more than %(size)s bytes, which slows '
        'down the runs and the page of the problem: prefer smaller test cases'),
    'fixed_field': lazy_gettext('%(file)s: ignored the field %(field)s, which the course sets'),
    'invalid_field': lazy_gettext('%(file)s: ignored the field %(field)s, which must be '
        '%(kind)s'),
    'initial_code_too_big': lazy_gettext('The initial code has more than %(size)s bytes, so nobody '
        'can run the problem'),
    'invalid_file': lazy_gettext('%(file)s is not valid, so it was ignored: %(error)s'),
    'invalid_name': lazy_gettext('The name %(name)s must have up to 64 letters without accents, '
        'digits, _, +, or -, so nobody can run the problem'),
    'invalid_test': lazy_gettext('%(file)s: ignored the test case %(test)s of tests, which must '
        'be an object'),
    'invalid_test_field': lazy_gettext('%(file)s: ignored the field %(field)s of the test case '
        '%(test)s, which must be %(kind)s'),
    'invalid_test_key': lazy_gettext('%(file)s: ignored %(test)s of tests, which must be default '
        'or numbers of test cases, e.g. "004" or "2,4,10:15,20:"'),
    'long_args': lazy_gettext('The arguments of the test case %(test)s have more than %(size)s '
        'bytes, so nobody can run the problem'),
    'long_initial_code': lazy_gettext('The file %(file)s of the initial code of %(language)s has '
        'more than %(size)s bytes, the most of a file of a solution, so nobody can run the '
        'problem'),
    'missing_output': lazy_gettext('%(file)s has no output file in the tests folder, so its test '
        'case was skipped'),
    'no_common_language': lazy_gettext('%(file)s: none of the languages of the problem is a '
        'language of the course, so it has the ones of the course: %(languages)s'),
    'not_object': lazy_gettext('%(file)s must be an object of fields, so it was ignored'),
    'not_utf8': lazy_gettext('%(file)s is not in UTF-8, so its invalid characters were replaced: '
        'save it in UTF-8'),
    'required_solution_tests': lazy_gettext('%(file)s: minSolutionTests is more than the '
        '%(count)s test cases that students may write, so they must write %(count)s'),
    'several_main_files': lazy_gettext('The initial code of %(language)s has several files that '
        'may be the main one, the one that runs, so it is %(file)s, the first by name: name the '
        'main file %(main)s, or write the entry point of the program (e.g. main) in only one of '
        'them'),
    'solution_tests_without_tests': lazy_gettext('%(file)s: ignored minSolutionTests, because '
        'students write test cases only in problems with test cases'),
    'skipped_initial_file': lazy_gettext('Students do not get %(file)s of the initial code: '
        'solutions have only the files that their language takes (e.g. .c and .h in C, and one '
        '.ale file in Alecci), named with letters without accents, digits, _, and -, and no '
        'folders'),
    'symbolic_link': lazy_gettext('%(file)s is a symbolic link, so it was ignored: commit the '
        'file instead'),
    'statement_failed': lazy_gettext('%(file)s could not be converted to HTML, so the problem has '
        'no statement: check that it is valid Asciidoc in UTF-8'),
    'tests_too_big': lazy_gettext('The test cases have more than %(size)s bytes together, so '
        'nobody can run the problem'),
    'too_big': lazy_gettext('%(file)s is larger than %(size)s bytes, so it was ignored'),
    'too_many_initial_entries': lazy_gettext('The initial folder has more than %(count)s files, '
        'so nobody can run the problem'),
    'too_many_initial_files': lazy_gettext('The initial code of %(language)s has more than '
        '%(count)s files, the most of a solution, so nobody can run the problem'),
    'too_many_solution_tests': lazy_gettext('%(file)s: maxSolutionTests is more than the '
        '%(count)s test cases that students may write in the judge, so they may write %(count)s'),
    'too_many_tests': lazy_gettext('The problem has more than %(count)s test cases, so nobody can '
        'run it'),
    'unknown_languages': lazy_gettext('%(file)s: ignored the languages %(languages)s, which VygOJ '
        'does not have'),
    'unknown_test': lazy_gettext('%(file)s: ignored %(test)s of tests: no input file of the tests '
        'folder has its numbers'),
}

# Kinds of values that the warnings of WARNING_TEXTS expect
KIND_TEXTS = {
    'count': lazy_gettext('an integer from 0'),
    'date': lazy_gettext('a text or a number of weeks'),
    'flag': lazy_gettext('true or false'),
    'initial_code': lazy_gettext('an object with the files of each language, an object of names '
        'and codes, named as the files of its solutions'),
    'integer': lazy_gettext('an integer'),
    'none_lines': lazy_gettext('"none" or "lines"'),
    'number': lazy_gettext('a number'),
    'overdue_policy': lazy_gettext('"hidden", "disabled", or "half"'),
    # The range of MAX_POINTS of vyg
    'points': lazy_gettext('a number from -1000000 to 1000000'),
    'positive_count': lazy_gettext('an integer from 1'),
    'positive_points': lazy_gettext('a number more than 0, up to 1000000'),
    'tests': lazy_gettext('a list of test cases or an object of settings'),
    'text': lazy_gettext('a text'),
    'texts': lazy_gettext('a list of texts'),
    'threads': lazy_gettext('an integer or "stdin"'),
    'words': lazy_gettext('a text or a list of texts'),
}

def warning_texts(problem: vyg.Problem) -> list:
    """ Return the texts of the warnings of the problem, in the language of the user """
    texts = []
    for code, params in problem.get_warnings():
        params = dict(params)
        if 'kind' in params:
            params['kind'] = str(KIND_TEXTS.get(params['kind'], params['kind']))
        texts.append(str(WARNING_TEXTS[code]) % params)
    return texts

# Files of a problem folder that browsers may get, by extension, with their media type. They are
# the images, videos, and subtitles of the statements. Other files, such as test cases or
# solutions, are never served. They are read from the version of the course in its professor repo
# into memory, up to MAX_MEDIA_FILE_SIZE bytes each (send_repo_file())
FILE_TYPES = {
    'avif': 'image/avif',
    'gif': 'image/gif',
    'jpeg': 'image/jpeg',
    'jpg': 'image/jpeg',
    'mp4': 'video/mp4',
    'ogv': 'video/ogg',
    'png': 'image/png',
    'svg': 'image/svg+xml',
    'vtt': 'text/vtt',
    'webm': 'video/webm',
    'webp': 'image/webp',
}
# Seconds that browsers may keep a problem file without asking for it again
FILE_MAX_AGE = 3600

class ProblemController:
    """Controls problems

    A problem page contains:
    - a problem statement
    - a text editor to provide a solution
    - a combo box for choosing between the enabled programming languages
    - a Submit/Run button
    - a test case list
    - a test case detail control

    Users read the problem statement, write a code solution in the selected
    programming language, and submit the solution. An AJAX code asks the
    backend to run the solution. The answers are sent to the client that shows
    them to the user.

    The answer contains compiler/interpreter diagnostics. If the code produced
    no errors a report of each passed/failed test case is provided. The AJAX
    code shows these results to the user who can modify the code and submit
    a new solution. This process repeat until user solves the problem or leaves
    the page.    
    """
    def __init__(self):
        pass

    # TODO(jhc): Merge get_problem and post_problem
    @staticmethod
    def get_problem(course_name, problem_name):
        """Get the contents page for a course"""
        problem = ProblemController.fetch_problem(course_name, problem_name)
        previous, following = CourseController.neighbors(problem)
        user = flask.session.get('user')
        return flask.render_template('problem.html', it={
            'stylesheet': 'problems',
            'title': problem.title,
            'user': user,
            'breadcrumbs': [
                # TODO(I): course
                { 'href': problem.get_course().build_url(), 'text': course_name },
                { 'href': problem.build_url(), 'text': problem.name },
            ],
            'problem': problem,
            # Problems of the files of the problem folder, only for the professor of the course
            'warnings': (warning_texts(problem)
                if CourseController.is_owner(course_name) else []),
            # (number, problem) of the problems before and after this one in the course, or None
            'previous': previous,
            'next': following,
            # The browser waits for the answer of a run longer than the frontend waits a backend
            'run_timeout': Limits.client_run_timeout(problem),
            # The limits of the solutions, which the page checks before a run
            'limits': { name: app.config[name] for name in CLIENT_LIMITS },
            # The quota of the student repo of the logged user, which the page warns about when it
            # is near full or full, so they know that their runs will not be saved
            'quota': RepoQuota.of_user(user.get('email')) if user else None,
            # The grade of the logged user in the problem, next to the Run button
            'grade': problem_grade(problem),
            'scripts': [
                '<script src="/js/problem/mathjax-config.js" defer="defer"></script>',
                '<script src="https://cdn.jsdelivr.net/npm/mathjax@4/tex-chtml.js"'
                    ' defer="defer"></script>',
                '<script src="/js/problem/diagrams.js" type="module" async="async"></script>',
                '<script src="/js/problem/problem.js" type="module" async="async"></script>',
                '<script src="/js/site.js" type="module" async="async"></script>',
            ],
        })

    @staticmethod
    def get_file(course_name: str, problem_name: str, filename: str):
        """ Send an image, video, or subtitles of the problem folder, e.g. img/diagram.svg of the
        statement """
        problem = ProblemController.fetch_problem(course_name, problem_name)
        return send_repo_file(problem.get_course(), material_path(problem), filename)

    @staticmethod
    def get_course_file(course_name: str, filename: str):
        """ Send an image of the course repository, e.g. the picture or the banner of the course.
        It follows the rules of the files of problems, but only images are served. Users who see
        the card of a course get its images, also before they enroll in it """
        course = CourseController.find_course(course_name, to_enter=False)
        if not course:
            flask.abort(404)
        return send_repo_file(course, '', filename, images_only=True)

    @staticmethod
    def post_problem(course_name: str, problem_name: str):
        """ Client JavaScript asked for an action: fetch a problem, run user solution,
        save user code, ... All communication is made with JSON objects """
        # The log of a run has the time when it arrived, before the problem is loaded, which may
        # take a moment (e.g. reading its files from its course repo), so it is in the files of
        # that month
        arrived = vyg.TsvLog.now()
        message = ProblemController.parse_message()
        if message is None:
            return ProblemController.error_response(gettext('invalid message'), 400)
        # Only registered users may run code, so it cannot be abused anonymously. The problem page
        # hides the Run button from anonymous visitors, but robots post here directly
        if message.action == 'run' and not flask.session.get('user'):
            return ProblemController.error_response(gettext('Log in to run code'), 401)
        try:
            return ProblemController.do_action(course_name, problem_name, message, arrived)
        except HTTPException:
            # E.g. 404 when the problem does not exist, Flask answers it
            raise
        except BackendRejected as rejection:
            # The limits of this frontend are larger than the ones of the backend, or a test case
            # of the problem is not valid, so the user is told why
            app.logger.warning('backend rejected running %s/%s: %s', course_name, problem_name,
                rejection)
            return ProblemController.error_response(gettext('the judge rejected the run: '
                '%(reason)s', reason=str(rejection)), 502)
        except requests.exceptions.RequestException as error:
            # A stopped or slow backend is expected, so a line without the traceback
            app.logger.warning('backend failed running %s/%s: %s', course_name, problem_name,
                error)
            return ProblemController.error_response(
                gettext('the judge is not available, try again later'), 502)
        except Exception: # pylint: disable=broad-exception-caught
            # Details may have host paths or course data, so they go to the log, not to the client
            app.logger.exception('could not %s %s/%s', message.action, course_name, problem_name)
            return ProblemController.error_response(gettext('internal error, try again later'), 500)

    @staticmethod
    def do_action(course_name: str, problem_name: str, message: vyg.Message,
            arrived: datetime.datetime):
        """ Answer the valid message of the client, which arrived at the given moment: send the
        problem, a key for the language server, or judge the solution """
        problem, section_code = fetch_problem_version(course_name, problem_name)
        if message.action == 'fetch_problem':
            return ProblemController.to_client_json(problem)
        # Only the languages enabled for the problem may be sent to the judge
        if message.language not in problem.languages:
            return ProblemController.error_response(gettext('language not enabled'), 400)
        if message.action == 'lang_server':
            return lang_server_key(message.language)
        # The messages of solution_error() are in English, but the page checks the same sizes
        # before a run, in the language of the user: only other clients get them
        error = vyg.solution_error(message, app.config['MAX_SOLUTION_FILES'],
            app.config['MAX_SOLUTION_FILE_SIZE'], app.config['MAX_SOLUTION_SIZE'],
            app.config['MAX_SOLUTION_TESTS']) or problem_error(problem)
        if error:
            return ProblemController.error_response(error, 400)
        # The page lets students write no more test cases than the problem takes
        most = max_solution_tests(problem)
        if isinstance(message.tests, list) and len(message.tests) > most:
            return ProblemController.error_response(gettext('This problem takes at most '
                '%(count)s test cases of yours', count=most), 400)
        # Only the fields of the test cases that the student repo keeps and the backend runs
        if message.tests is not None:
            message.tests = check_tests(message.tests)
        return ProblemController.judge_solution(problem, message, arrived, section_code)

    @staticmethod
    def parse_message():
        """ Return the vyg.Message in the JSON body of the request, or None if it is not valid.
        Requiring JSON also stops plain HTML forms of other sites from posting here """
        json_dict = flask.request.get_json(silent=True)
        if not isinstance(json_dict, dict) or json_dict.get('action') not in VALID_ACTIONS:
            return None
        message = vyg.Message(json_dict)
        # JSON may carry any type in these fields. The body size is bounded by MAX_CONTENT_LENGTH
        if not all(isinstance(text, str) for text in
                (message.language, message.stdin, message.args)):
            return None
        return message

    @staticmethod
    def error_response(message: str, status: int, headers=None):
        """ Errors are answered with a JSON object {error: message}, that the client shows """
        return flask.jsonify({ 'error': message }), status, headers or {}

    @staticmethod
    def json_response(json_text: str | bytes):
        """ Answer the JSON text, or its bytes in UTF-8, as JSON. Flask would send a str as HTML,
        and these texts contain HTML and program output that browsers must not render as a page """
        return flask.Response(json_text, mimetype='application/json')

    @staticmethod
    def to_client_json(problem: vyg.Problem):
        """ Answer the JSON of the problem for the client. The input and expected output of the
        hidden test cases stay in the server, so students cannot see them, and the files of the
        visible ones are cut to excerpts (client_tests()). The initial code has the files of the
        enabled languages, and the ones without initial code get their default code """
        client_dict = vyg.to_dict(problem)
        default_code = ProblemLoader.default_code()
        initial_code = { language: files for language in problem.languages
            if (files := problem.initialCodeFor.get(language) or default_code.get(language)) }
        # Empty values are omitted, as vyg.to_dict() does
        if initial_code:
            client_dict['initialCodeFor'] = initial_code
        else:
            client_dict.pop('initialCodeFor', None)
        if 'tests' in client_dict:
            client_dict['tests'] = client_tests(problem.tests)
        return ProblemController.json_response(utf8_json(client_dict))

    @staticmethod
    def fetch_problem(course_name: str, problem_name: str) -> vyg.Problem:
        """ Return the problem in the version of its course that the logged user sees, with its
        files loaded, or abort with 404 """
        return fetch_problem_version(course_name, problem_name)[0]

    @staticmethod
    def judge_solution(problem: vyg.Problem, message: vyg.Message, arrived: datetime.datetime,
            section_code: str):
        """ Called when user input a source code solution and press Run button, which arrived at
        the given moment, the time of its events in the log. Its solution goes to the branch of
        the section of the given code in the student repo of the user. Runs are limited per user
        (see runs.py), so a user or a robot cannot overload the backends """
        user_id = Run.find_user_id(flask.session['user'].get('email'))
        if user_id is None:
            return ProblemController.error_response(gettext('Log in to run code'), 401)
        course_name = problem.get_course().name
        submission = { 'problem': ProblemController.backend_problem(problem, message),
            'solution': backend_solution(problem, message) }
        code_hash = Run.submission_hash(graded_problem(problem, submission['problem']),
            submission['solution'])
        # Cells and data of the activity log of this run
        log_cells = { 'course': course_name, 'material': problem.name, 'type': problem.type }
        run_data = { 'language': message.language }
        # The same code as the last run of this problem gives the same result: answer it without
        # running it, e.g. when the student reloads the page and presses Run again. The hash
        # includes the problem sent to the backend, so the result is not reused if the professor
        # changed its test cases or the administrator changed the limits, and the test cases or
        # the input of the student
        repeated = Run.find_repeated(user_id, course_name, problem.name, code_hash)
        if repeated:
            log_run('run_repeated', run_data, repeated, arrived, **log_cells)
            return ProblemController.json_response(repeated)
        try:
            run = Run.start(user_id, course_name, problem.name, code_hash, Backends.capacity())
        except RunRejected as rejection:
            # The log keeps the reasons in English, whatever the language of the user
            with force_locale('en'):
                log_event('run_rejected', { **run_data, 'reason': str(rejection) }, arrived,
                    **log_cells)
            return ProblemController.rejection_response(rejection)
        # The guid of the run event joins it with the log of the backend, which gets it in the
        # context of the submission
        run_guid = vyg.TsvLog.new_guid()
        result_json = None
        try:
            keep_run(run_data, problem, message, arrived, section_code)
            # Run the test cases and wait for the array of results. The JSON of the backend is
            # answered as it came, it is parsed only to grade it. It is stored for repeated runs
            # only after it was graded, so an invalid answer is not reused
            result_json = store_grade(problem, ProblemController.run_solution(submission,
                ProblemController.run_context(run_guid, log_cells, run_data)), message.tests)
            return ProblemController.json_response(result_json)
        except JudgeBusy as rejection:
            # Every backend had all its slots taken. The log tells these runs from the ones that
            # failed, in English, whatever the language of the user
            with force_locale('en'):
                run_data['reason'] = str(rejection)
            return ProblemController.rejection_response(rejection)
        except Exception:
            # An error of the database leaves its transaction failed, which would stop the end of
            # the run below
            db.session.rollback()
            raise
        finally:
            # Also when the run failed (without result), or keeping it failed, so the user can run
            # again 5 seconds later instead of waiting for the run to become stale, and the log has
            # every run that the limits accepted
            run.finish(result_json)
            log_run('run_new' if result_json else 'run_failed', run_data, result_json, arrived,
                guid=run_guid, **log_cells)

    @staticmethod
    def rejection_response(rejection: RunRejected) -> tuple:
        """ Answer a run that a limit rejected with HTTP 429, its message in the language of the
        user, and the seconds to wait in the Retry-After header """
        return ProblemController.error_response(str(rejection), 429,
            { 'Retry-After': str(rejection.retry_after) })

    @staticmethod
    def save_solution(username: str, problem: vyg.Problem, message: vyg.Message,
            section_code: str, quota: RepoQuota) -> str | None:
        """ Commit the files and the test cases of the user of the run to the branch of the problem
        in the section of the given code in their student repo, the history of their solutions,
        and return its last commit (new or not), or None if git failed. A failure is logged, and
        the run goes on without it. After the answer, pack the repo and store its size, which the
        next run checks (quota is the one before this run) """
        try:
            commit = StudentRepo(username).save_run(problem, section_code, message)
        except (GitError, OSError, ValueError):
            app.logger.exception('could not save the solution of %s/%s',
                problem.get_course().name, problem.name)
            return None
        after_answer(pack_student_repo, username, quota)
        return commit

    @staticmethod
    def get_versions(course_name: str, problem_name: str):
        """ Answer the versions of the solution of the logged user to the problem, in the language
        of the query, from the oldest to the newest, as [[commit, time], ...] """
        repo, problem, language, section_code = ProblemController.solution_of_user(course_name,
            problem_name)
        try:
            versions = repo.versions(problem.get_course().name, section_code, problem.name,
                language)
        except (GitError, OSError, ValueError):
            app.logger.exception('could not list the versions of %s/%s', course_name, problem_name)
            versions = []
        # A run adds a version, so the browser asks for the list every time
        return flask.jsonify(versions), 200, { 'Cache-Control': 'no-store' }

    @staticmethod
    def get_version(course_name: str, problem_name: str, commit: str):
        """ Answer the files of a version of the solution of the logged user to the problem, in the
        language of the query, as a JSON object {name: code}, the main file first. Other users
        never reach it: it is read from the repo of the logged user only """
        repo, problem, language, section_code = ProblemController.solution_of_user(course_name,
            problem_name)
        try:
            files = repo.read(commit, solution_folder(problem.get_course().name, section_code,
                problem.name), language)
        except (GitError, OSError, ValueError):
            flask.abort(404)
        if not files:
            flask.abort(404)
        # A commit never changes, so the browser keeps its files. jsonify() would sort them by
        # name, and the main file goes first
        response = ProblemController.json_response(json.dumps(files, separators=(',', ':')))
        response.headers['Cache-Control'] = 'private, max-age=31536000, immutable'
        return response

    @staticmethod
    def solution_of_user(course_name: str, problem_name: str):
        """ Return the repo of the logged user, the problem, the language of the query, and the
        code of the section of the solutions of the user, or abort if there is no user, problem, or
        enabled language """
        user = flask.session.get('user')
        if not user:
            flask.abort(401)
        problem, section_code = fetch_problem_version(course_name, problem_name)
        # Problems with names that are not valid have no solutions in the repo (problem_error())
        if not NAME_PATTERN.fullmatch(problem.name):
            flask.abort(404)
        language = flask.request.args.get('language', '')
        if language not in problem.languages:
            flask.abort(400)
        return StudentRepo(user['email']), problem, language, section_code

    @staticmethod
    def grade(result_json: str, problem: vyg.Problem, tests: list = None) -> float:
        """ Return the grade of the ExecutionResult in JSON of a run of the problem, which the
        course page shows: the percentage of the points of the problem (calculate_total_points())
        that the run earned, from 0 to 100, or 0 if they do not sum more than 0. The results of
        the test cases of the problem come first, and each one that passed earns its points; the
        ones of the test cases that the user wrote (tests) come after them, and earn the points of
        the ones that the problem requires (solution_test_credit()). A test case without a result
        did not pass. Raises ValueError if it is not a JSON object """
        result = vyg.from_json(result_json)
        if not isinstance(result, dict):
            raise ValueError('the backend did not answer an ExecutionResult object')
        results = result.get('results')
        total = problem.calculate_total_points()
        if not isinstance(results, list) or total <= 0:
            return 0
        earned = sum(test.points for test, test_result in zip(problem.tests, results)
            if passed(test_result))
        earned += problem.solutionTestPoints * solution_test_credit(problem, tests or [],
            results[len(problem.tests):])
        # Test cases with negative points could take it out of the range
        return min(max(100 * earned / total, 0), 100)

    @staticmethod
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
        problem_dict['tests'] = [Limits.effective_test(test, problem_dict)
            for test in problem.tests]
        # Problems with many visible test cases get less of each output: the ones of the problem,
        # and the ones that the backend makes from the solution: the test cases of the user, and
        # the input and arguments of the run in a problem without test cases. A size of 0 is
        # omitted
        output_size = Limits.shown_output_size(problem_dict,
            len(message.tests or ()) + (not problem.tests))
        problem_dict.pop('maxOutputSize', None)
        if output_size:
            problem_dict['maxOutputSize'] = output_size
        return problem_dict

    @staticmethod
    def run_context(run_guid: str, log_cells: dict, run_data: dict) -> dict:
        """ Return the context of a run for the log of the backend: the guid of the run event in
        the log of the frontend, the logged user, the letters of their roles, their address, the
        material, and the commits of its course repo (course_commit and problem_commit) from the
        data of the run event. The backend does not use it to judge """
        user = flask.session['user']
        return { 'run_guid': run_guid, 'user': user.get('email'),
            'role': role_letters(user.get('roles', ())), 'address': flask.request.remote_addr,
            **log_cells, **{ field: run_data[field] for field in ('course_commit', 'problem_commit')
            if field in run_data } }

    @staticmethod
    def run_solution(submission: dict, context: dict) -> str:
        """ Compile the solution of the submission, {problem, solution} as backend_problem() and
        backend_solution() return them, and run it against all test cases of the problem, followed
        by the ones of the solution, in the first backend of Backends.run_order() that is reached
        and has a free slot. The context goes to the log of the backend (see run_context()).
        Return the ExecutionResult in JSON, as the backend answered it. Raise BackendRejected if
        the backend did not accept the run, JudgeBusy if every backend that was reached had all
        its slots taken, and RequestException if it failed or no backend was reached """
        # The backend truncates the output of visible test cases to maxOutputSize, and does not
        # send the output of hidden ones, so large outputs do not travel to the browser
        body = utf8_json({ **submission, 'context': context })
        # The backend stops the run after maxTotalDuration, so this timeout is not reached
        timeout = Limits.backend_timeout(submission['problem'])
        busy = False
        unreached = None
        for backend in Backends.run_order():
            try:
                response = Backends.post_run(backend, body, timeout)
            except requests.exceptions.RequestException as error:
                # Only a run that never reached the backend goes to another one: one that reached
                # it may be running there, and a run that broke a backend would break the next one
                if not Backends.never_reached(error):
                    raise
                # The error has the internal address of the backend: logged, not shown
                app.logger.warning('a run could not reach a backend: %s', error)
                Backends.mark_down(backend)
                unreached = error
                continue
            with response:
                Backends.mark_up(backend)
                if response.status_code == 503:
                    # Every slot of the backend is taken, at once: another one may have one free
                    busy = True
                    continue
                if response.status_code in (400, 413):
                    raise BackendRejected(response)
                response.raise_for_status()
                # The backend writes UTF-8 JSON, with valid UTF-8 (BoundedOutput.text() of the
                # backend)
                # TODO(jhc): Run the test cases in parallel
                return read_bounded(response, Limits.max_result_json()).decode('utf-8',
                    errors='replace')
        if unreached and not busy:
            raise unreached
        raise JudgeBusy()

class BackendRejected(Exception):
    """ A backend rejected a run, with HTTP 400 and the reason in plain text, or 413 if the run
    was larger than it accepts. The reason is written by the backend, and safe to show """

    def __init__(self, response: requests.Response):
        """ Take the reason from the streamed response of the backend """
        if response.status_code == 413:
            reason = 'the run is larger than the judge accepts'
        else:
            reason = next(response.iter_content(MAX_REASON_BYTES), b'')[:MAX_REASON_BYTES]
            reason = reason.decode('utf-8', errors='replace').strip()
        super().__init__(reason)

def utf8_json(data) -> bytes:
    """ Return the data in compact JSON (vyg.to_json()) encoded in UTF-8, with the characters
    beyond ASCII as they are, up to 6 times shorter than escaped. A text of a course repo may have
    lone surrogates, which only escapes carry, and then every character is escaped """
    try:
        return vyg.to_json(data, ensure_ascii=False).encode('utf-8')
    except UnicodeEncodeError:
        return vyg.to_json(data).encode('utf-8')

def backend_solution(problem: vyg.Problem, message: vyg.Message) -> dict:
    """ Return the fields of the solution of the message that the backend needs: its language and
    files, the test cases that the user wrote, which run after the ones of the problem, and, in a
    problem without test cases, the input and arguments of the run. The backend runs them as test
    cases without points, and compares their output only if they have one. Empty fields are
    omitted """
    fields = { 'tests': [{ field: text for field, text in test.items() if text }
        for test in message.tests or ()] }
    if not problem.tests:
        fields.update(stdin=message.stdin, args=message.args)
    return { 'language': message.language, 'files': message.files,
        **{ field: value for field, value in fields.items() if value } }

def client_tests(tests: list) -> list:
    """ Return the test cases of a problem for the problem page, as dictionaries: the hidden ones
    only with their points, and the visible ones with the texts of their files cut to excerpts of
    up to MAX_EXCERPT_SIZE bytes each, and MAX_PAGE_TESTS_SIZE together (excerpt_sizes()) """
    dicts = [{ 'hidden': True, 'points': test.points } if test.hidden else vyg.to_dict(test)
        for test in tests]
    # The texts of a course repo may have lone surrogates, which become ? to measure and cut them
    texts = [(test, field, test[field].encode('utf-8', errors='replace')) for test in dicts
        for field in TEST_TEXTS if test.get(field)]
    sizes = excerpt_sizes([len(data) for _, _, data in texts], app.config['MAX_EXCERPT_SIZE'],
        app.config['MAX_PAGE_TESTS_SIZE'])
    for (test, field, data), size in zip(texts, sizes):
        if size < len(data):
            # A character cut in the middle of its bytes is dropped
            test[field] = data[:size].decode('utf-8', errors='ignore') + EXCERPT_MARK
    return dicts

def excerpt_sizes(sizes: list, each: int, total: int) -> list:
    """ Return the bytes shown of each file of the given sizes: up to each, and up to total
    together. Smaller files are shown whole, and the larger ones get equal parts of the rest
    (water-filling), so a large file does not hide the others """
    shown = [0] * len(sizes)
    order = sorted(range(len(sizes)), key=lambda index: sizes[index])
    for position, index in enumerate(order):
        shown[index] = min(sizes[index], each, total // (len(order) - position))
        total -= shown[index]
    return shown

def fetch_problem_version(course_name: str, problem_name: str) -> tuple:
    """ Return the problem in the version of its course that the logged user sees, with its files
    loaded, and the code of the section of the solutions of the user in their student repo (see
    CourseController.find_course_version()), or abort with 404, or with 503 if git fails (e.g. it
    takes too long), which is not kept: the next request loads the problem again """
    course, section_code = CourseController.find_course_version(course_name)
    if not course:
        flask.abort(404)
    problem = course.find_symbol(problem_name)
    if not problem or not isinstance(problem, vyg.Problem):
        flask.abort(404)
    try:
        return ProblemLoader.load(problem), section_code
    except GitError:
        app.logger.exception('could not load the problem %s of %s', problem_name, course_name)
        flask.abort(503)

def send_repo_file(course: vyg.Course, folder: str | None, filename: str,
        images_only: bool = False):
    """ Send the file of the given name, a path from the URL relative to the given folder of the
    repo of the course (a normal path, None if out of the repo), in the version of the course: an
    image, video, or subtitles (FILE_TYPES), only an image if images_only. It must be a regular
    file inside the folder, so symbolic links are never followed, not even to another file of the
    folder, of up to MAX_MEDIA_FILE_SIZE bytes, which is read from git into memory. Otherwise abort
    with 404, or with 503 if git fails """
    relative = normal_path(filename)
    file_type = FILE_TYPES.get(posixpath.splitext(relative or '')[1][1:].lower(), '')
    if (folder is None or not relative or not file_type
            or (images_only and not file_type.startswith('image/'))):
        flask.abort(404)
    path = join_path(folder, relative)
    tree = course_tree(course)
    try:
        entry = tree.entry(path)
        if entry is None or entry.kind != 'file':
            flask.abort(404)
        if entry.size > app.config['MAX_MEDIA_FILE_SIZE']:
            app.logger.warning('%s of %s is larger than MAX_MEDIA_FILE_SIZE', path, course.name)
            flask.abort(404)
        content = tree.read(entry)
    except GitError:
        app.logger.exception('could not read %s of %s', path, course.name)
        flask.abort(503)
    # The id of the object of the file is its ETag: another content has another id. send_file
    # answers range requests, so students can jump to any second of a video
    return flask.send_file(io.BytesIO(content), mimetype=file_type, etag=entry.oid,
        max_age=FILE_MAX_AGE)

def store_grade(problem: vyg.Problem, backend_json: str, tests: list = None) -> str:
    """ Return the ExecutionResult in JSON that the backend answered for a run of the problem
    with the test cases that the user wrote (tests), after storing the grade of the logged user
    (Progress). Problems whose points do not sum more than 0, such as the ones without test cases,
    whose runs take the input of the user, are not graded, but grade() also checks that the
    backend answered a result. Raise ValueError if it is not a JSON object """
    grade = ProblemController.grade(backend_json, problem, tests)
    if problem.calculate_total_points() > 0:
        Progress.store(problem.get_course().name, problem.name, grade)
    return backend_json

def problem_grade(problem: vyg.Problem) -> float | None:
    """ Return the grade of the logged user in the problem with two decimals, as the course page
    gets it (Progress.load()), or None if they have none, or if the problem is not graded (its
    points do not sum more than 0) """
    if problem.calculate_total_points() <= 0:
        return None
    return Progress.load_grade(problem.get_course().name, problem.name)

def passed(test_result) -> bool:
    """ True if the result of a test case, as it came in JSON, passed. A result without status
    passed, as the readers of vyg take it (vyg.TestCaseResult), and a missing one did not """
    return (isinstance(test_result, dict)
        and test_result.get('status', vyg.Status.PASSED.value) == vyg.Status.PASSED)

def max_solution_tests(problem: vyg.Problem) -> int:
    """ Return the most test cases that a student may write for the problem: the effective one
    of its load (ProblemLoader.choose_solution_tests()), or the limit of the judge """
    return problem.maxSolutionTests or app.config['MAX_SOLUTION_TESTS']

def solution_test_credit(problem: vyg.Problem, tests: list, results: list) -> int:
    """ Return how many of the test cases that the students of the problem must write
    (minSolutionTests) earn their points, given the ones that a student wrote, as
    [{args, stdin, stdout}, ...] (check_tests()), and their results in the same order: the ones
    that count (counted_tests()) up to the minimum, less one for each of them that failed, down
    to 0. A test case without a result failed. static/js/problem/problem.js computes the same for
    the score of the problem page """
    if problem.minSolutionTests <= 0:
        return 0
    counted = counted_tests(problem, tests)
    failed = sum(1 for index in counted
        if not passed(results[index] if index < len(results) else None))
    return max(min(len(counted), problem.minSolutionTests) - failed, 0)

def counted_tests(problem: vyg.Problem, tests: list) -> list:
    """ Return the indexes of the test cases that a student wrote that count for the ones that
    the problem requires: the ones with an expected output, which the backend compares, whose
    input (input_key()) differs from the ones of the visible test cases of the problem, which the
    student could copy, and of the ones before them that count """
    inputs = { input_key(test.args, test.stdin) for test in problem.tests if not test.hidden }
    counted = []
    for index, test in enumerate(tests):
        key = input_key(test.get('args', ''), test.get('stdin', ''))
        if test.get('stdout') and key not in inputs:
            counted.append(index)
            inputs.add(key)
    return counted

def input_key(args: str, stdin: str) -> tuple:
    """ Return the input of a test case to compare it with others: its arguments with each run of
    white space as one space, and its standard input with \\n as line ending, without spaces and
    tabs at the end of its lines, nor new lines at its end """
    args = re.sub(r'[ \t\r\n]+', ' ', args).strip(' ')
    lines = stdin.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return args, '\n'.join(line.rstrip(' \t') for line in lines).rstrip('\n')

def graded_problem(problem: vyg.Problem, problem_dict: dict) -> dict:
    """ Return the fields of the problem that the backend gets (problem_dict) with the ones that
    grade a run without the backend, the test cases that students must write, so a run repeated
    after a change of them is graded again (Run.submission_hash()) """
    if problem.minSolutionTests <= 0:
        return problem_dict
    return { **problem_dict, 'minSolutionTests': problem.minSolutionTests,
        'solutionTestPoints': problem.solutionTestPoints }

def keep_run(data: dict, problem: vyg.Problem, message: vyg.Message,
        arrived: datetime.datetime, section_code: str):
    """ Keep a run that the limits accepted, which arrived at the given moment: commit its code
    and test cases to the branch of the section of the given code in the student repo of the
    user, unless the repo is full, and append its code to the code file of the log, unless the
    disk of DATA_FOLDER is low, which skips both. Add to its log data (data) the version of the
    problem (see problems/problem_version.py), the section code, the commit of the student repo
    with that solution (student_commit, missing if git failed), the src of its code (missing if
    it could not be appended), and why it was not kept (unsaved: repo_full or disk_full), one
    after the other, so an unexpected error keeps the ones that were done. The run goes on
    without them. Only accepted runs do it, which are limited per user, so a robot cannot fill
    the disk or start git processes with rejected or repeated runs. A repeated run has the code
    of the run that it repeats """
    # The folder and the commits of the problem recover the files that judged the run
    data.update(problem_version(problem), section_code=section_code)
    if disk_low():
        data['unsaved'] = 'disk_full'
        return
    username = flask.session['user'].get('email')
    quota = RepoQuota.of_user(username)
    if quota.full:
        data['unsaved'] = 'repo_full'
    else:
        student_commit = ProblemController.save_solution(username, problem, message,
            section_code, quota)
        if student_commit:
            data['student_commit'] = student_commit
    src = append_code(message.files, arrived)
    if src:
        data['src'] = src

def after_answer(function, *args):
    """ Call the function with the arguments when the answer of the request was sent, in the
    application context, so the user does not wait for it: the server calls it as it closes the
    response. Its errors are logged """
    # The proxy of Flask gives the application so, and it has no context after the request
    application = app._get_current_object() # pylint: disable=protected-access
    def call():
        with application.app_context():
            try:
                function(*args)
            except (GitError, OSError, ValueError, SQLAlchemyError):
                application.logger.exception('%s failed after the answer', function.__name__)
    @flask.after_this_request
    def close_with_call(response):
        response.call_on_close(call)
        return response

def problem_error(problem: vyg.Problem) -> str | None:
    """ Answer why nobody can run the problem, for the user, or None if it can run. Its
    professor sees why in the warnings of the page """
    # Runs, grades, and student repos keep problems by name
    if not NAME_PATTERN.fullmatch(problem.name):
        return gettext('This problem cannot be run because its name is not valid')
    # The backends would reject the problem
    if any(code in BLOCKING_WARNINGS for code, _ in problem.get_warnings()):
        return gettext('This problem cannot be run because its files exceed the limits of the '
            'judge')
    return None

def user_tests(course_name: str, problem_name: str):
    """ Answer the test cases that the logged user wrote for the problem, from their student repo,
    as [{args, stdin, stdout}, ...] """
    user = flask.session.get('user')
    if not user:
        flask.abort(401)
    problem, section_code = fetch_problem_version(course_name, problem_name)
    try:
        tests = StudentRepo(user['email']).read_tests(problem.get_course().name, section_code,
            problem.name)
    except (GitError, OSError, ValueError):
        app.logger.exception('could not read the test cases of %s/%s', course_name, problem_name)
        tests = []
    # A run may change them, so the browser asks for them every time
    return flask.jsonify(tests), 200, { 'Cache-Control': 'no-store' }

def lang_server_key(language: str):
    """ Answer the address of a language server and a key to connect to it with the code editor
    of a problem in the language. Only the users who may open the problem get it (do_action()
    calls fetch_problem() before), and the language server accepts it for a minute (KEY_MAX_AGE),
    so a suspended user cannot connect again. The key is signed with the secret shared with the
    language servers, which check it with the same salt. Without language servers it answers an
    empty object, and the editor only suggests the words of the code """
    if not app.config['LANG_SERVERS']:
        return flask.jsonify({})
    user = flask.session['user'].get('email')
    keys = URLSafeTimedSerializer(app.config['LANG_SERVER_SECRET'], salt='langserv')
    key = keys.dumps({'user': user, 'language': language})
    return flask.jsonify({'url': choose_lang_server(user), 'key': key})

def lang_server_status_url() -> str:
    """ Answer the address of the status of the language server of the logged user, which the
    footer of the pages shows, or an empty string for visitors and without language servers """
    user = flask.session.get('user')
    if not user or not app.config['LANG_SERVERS']:
        return ''
    return lang_server_http_url(choose_lang_server(user.get('email'))).rstrip('/') + '/status'

def lang_server_http_url(url: str) -> str:
    """ Answer the HTTP address of a language server from the WebSocket one of LANG_SERVERS, e.g.
    https://vygoj.ucr.ac.cr/langserv/ from wss://vygoj.ucr.ac.cr/langserv/ """
    return re.sub(r'^ws', 'http', url)

def choose_lang_server(user: str) -> str:
    """ Choose the language server of the user among LANG_SERVERS, which main.py checks that is
    not empty. Each server limits the editors of a user (MAX_USER_SESSIONS) in its own memory, so
    a user always gets the same one. hash() is not used because it changes in each process """
    servers = app.config['LANG_SERVERS']
    digest = hashlib.sha256(str(user).encode()).digest()
    return servers[int.from_bytes(digest[:8], 'big') % len(servers)]
