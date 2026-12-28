""" Problem management module """
import datetime
import hashlib
import json
import re
import requests
import flask
from flask import current_app as app
from flask_babel import force_locale, gettext
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

import vyg
from activity_log import append_code, log_event, log_run, role_letters
from backend_sampler import BackendSampler
from backend_samples import BackendSample
from backends import Backends, read_bounded
from browser_storage import draft_key
from content.document import CONTENT_SCRIPTS
from content.material_folder import material_path
from content.material_warnings import warning_texts
from content.repo_files import send_repo_file
from courses.chosen_version import ChosenVersion
from courses.course_controller import CourseController, file_version, shown_version
from courses.course_section import with_version
from courses.course_viewer import hides_drafts, owns_version
from courses.grade_history import store_grade
from courses.material_access import Attempt, MaterialAccess, enter_course
from courses.other_version import OtherVersion
from db import db
from repos.disk_space import RepoQuota, disk_low, pack_student_repo
from repos.git_repo import GitError
from repos.student_repo import (NAME_PATTERN, RUN_ACTION, SAVE_ACTION, StudentRepo, check_tests,
    solution_folder)
from limits import Limits
from problems.problem_config import MAX_DESCRIPTION_LENGTH
from problems.problem_loader import (BLOCKING_WARNINGS, ProblemLoader, has_language_conflict,
    is_kept_from_students)
from problems.problem_version import problem_version
from problems.submission import (backend_problem, backend_solution, described_solution,
    graded_problem, shared_languages)
from runs import JudgeBusy, Run, RunRejected
from users import Progress

# Actions that the client JavaScript may ask with a POST to a problem
VALID_ACTIONS = ('fetch_problem', 'lang_server', 'run', 'save')
# Actions that only logged users may ask: they run code or write to the student repo of the user
USER_ACTIONS = ('run', 'save')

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
    def get_problem(course_name: str, problem_name: str, review=None):
        """ Answer the page of the problem with the solution of the logged user in their section,
        in the version of the section that the professor chose in the course page, if any, or with
        the one of the student of the review (StudentReview of courses/student_review.py),
        whose professor sees it as the student does, and edits and runs it without saving it. The
        page has the key of the drafts of the logged user, so the browser never keeps it in its
        cache, where the next user of the browser could find it """
        problem, section_code = (review.load_problem(problem_name) if review
            else fetch_problem_version(course_name, problem_name))
        access = MaterialAccess.of_user(problem, review)
        previous, following = CourseController.neighbors(problem, section_code, access.unopened())
        version = None if review else chosen_problem(problem, section_code)
        chosen = None if review else CourseController.chosen_version(course_name, section_code)
        user = flask.session.get('user')
        return flask.render_template('problem.html', it={
            'stylesheet': 'problems',
            'title': problem.title,
            'user': user,
            'breadcrumbs': review.breadcrumbs(problem) if review else [
                # TODO(I): course
                { 'href': with_version(problem.get_course().build_url(), chosen),
                    'text': course_name },
                { 'href': with_version(problem.build_url(), chosen), 'text': problem.name },
            ],
            # The section or repo that the professor chose in the course page, where the links go
            # back, and its version of the problem compared with the one that they usually see, or
            # None
            'chosen': chosen,
            'chosen_version': version,
            'problem': problem,
            # Whether the students do not see it because its languages are not the ones of the
            # course, so the page tells it as in a draft
            'language_conflict': has_language_conflict(problem),
            'review': review,
            # Its dates, and whether the user only reads it
            **access.page_view(),
            # The code of the section of the solutions of the user, which the runs and saves of the
            # page send, and the other section that they take at once, where their solutions may
            # count too, or None
            'section_code': None if review else section_code,
            'other': (None if review or access.read_only() or not problem.languages
                else other_problem(problem, section_code)),
            # The language of the last version of the solution of the student of the review, which
            # the page starts with
            'language': review.last_language(problem) if review else None,
            # Problems of the files of the problem folder, only for the owner of the repo of the
            # course, who may fix them
            'warnings': warning_texts(problem) if owns_version(problem.get_course()) else [],
            # (number, problem) of the problems before and after this one in the course, or None
            'previous': previous,
            'next': following,
            # The browser waits for the answer of a run longer than the frontend waits a backend
            'run_timeout': Limits.client_run_timeout(problem),
            # The limits of the solutions, which the page checks before a run
            'limits': { name: app.config[name] for name in CLIENT_LIMITS },
            # The longest description of a test case of the user, which its field takes
            'max_description_length': MAX_DESCRIPTION_LENGTH,
            # The key that encrypts the drafts of the logged user in the browser (drafts.js)
            'draft_key': draft_key(user.get('email')),
            # The quota of the student repo of the logged user, which the page warns about when it
            # is near full or full, so they know that their runs will not be saved. A review saves
            # nothing
            'quota': RepoQuota.of_user(user.get('email')) if user and not review else None,
            # The grade of the logged user (or of the student of the review) in the problem, in
            # their section, next to the Run button
            'grade': problem_grade(problem, section_code, review and review.student.id),
            'scripts': [*CONTENT_SCRIPTS,
                '<script src="/js/problem/problem.js" type="module" async="async"></script>',
                '<script src="/js/site.js" type="module" async="async"></script>',
            ],
        }), 200, { 'Cache-Control': 'no-store' }

    @staticmethod
    def get_file(course_name: str, problem_name: str, filename: str):
        """ Send an image, video, audio, or subtitles of the problem folder, e.g. img/diagram.svg of
        the statement, in the version of the statement (file_version()) """
        problem, _ = fetch_problem_version(course_name, problem_name,
            find_version=file_version)
        return send_repo_file(problem.get_course(), material_path(problem), filename)

    @staticmethod
    def get_course_file(course_name: str, filename: str):
        """ Send an image of the course repository, e.g. the picture or the banner of the course.
        It follows the rules of the files of problems, but only images are served. Users who see
        the card of a course get its images, also before they enroll in it, in the version of the
        card (file_version()) """
        course = file_version(course_name, to_enter=False)[0]
        if not course:
            flask.abort(404)
        return send_repo_file(course, '', filename, images_only=True)

    @staticmethod
    def post_problem(course_name: str, problem_name: str, review=None):
        """ Client JavaScript asked for an action: fetch a problem, run user solution,
        save user code, ... All communication is made with JSON objects. In a review
        (StudentReview), the problem is the one of the section of the student, runs save
        nothing, and saves are rejected """
        # The log of a run has the time when it arrived, before the problem is loaded, which may
        # take a moment (e.g. reading its files from its course repo), so it is in the files of
        # that month
        arrived = vyg.TsvLog.now()
        message = ProblemController.parse_message()
        if message is None:
            return ProblemController.error_response(gettext('invalid message'), 400)
        # Only registered users may run or save code, so it cannot be abused anonymously. The
        # problem page hides the Run and Save buttons from anonymous visitors, but robots post here
        # directly
        if message.action in USER_ACTIONS and not flask.session.get('user'):
            return ProblemController.error_response(gettext('Log in to run code'), 401)
        try:
            return ProblemController.do_action(course_name, problem_name, message, arrived,
                review)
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
            arrived: datetime.datetime, review=None):
        """ Answer the valid message of the client, which arrived at the given moment: send the
        problem, a key for the language server, judge the solution (of the review, if any), or
        save it without judging it. The dates of the problem reject the runs and saves of students
        that arrive before it opens or after its deadline """
        attempt = None
        if message.action in USER_ACTIONS:
            # The language of the message is not checked yet, and the log keeps only known ones
            attempt = Attempt(message.action, arrived, { 'language': message.language }
                if message.language in vyg.LANGUAGE_NAMES.values() else {},
                flask.request.headers.get('X-Section-Code'))
        problem, section_code = (review.load_problem(problem_name) if review
            else fetch_problem_version(course_name, problem_name, attempt))
        if message.action == 'fetch_problem':
            return ProblemController.to_client_json(problem)
        # Only the languages enabled for the problem may be sent to the judge
        if message.language not in problem.languages:
            return ProblemController.error_response(gettext('language not enabled'), 400)
        if message.action == 'lang_server':
            return lang_server_key(message.language)
        # The messages of solution_error() are in English, but the page checks the same sizes
        # before a run, in the language of the user: only other clients get them
        error = (vyg.solution_error(message, app.config['MAX_SOLUTION_FILES'],
            app.config['MAX_SOLUTION_FILE_SIZE'], app.config['MAX_SOLUTION_SIZE'],
            app.config['MAX_SOLUTION_TESTS']) or problem_error(problem)
            or user_tests_error(problem, message))
        if error:
            return ProblemController.error_response(error, 400)
        if message.action == 'save':
            return ProblemController.save_work(problem, message, arrived, section_code, review)
        return ProblemController.judge_solution(problem, message, arrived, section_code, review)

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
        # Its 0 is a value, which vyg.to_dict() omits: a missing one is the limit of the judge
        if problem.max_solution_tests is not None:
            client_dict['max_solution_tests'] = problem.max_solution_tests
        default_code = ProblemLoader.default_code()
        initial_code = { language: files for language in problem.languages
            if (files := problem.initial_code_for.get(language) or default_code.get(language)) }
        # Empty values are omitted, as vyg.to_dict() does
        if initial_code:
            client_dict['initial_code_for'] = initial_code
        else:
            client_dict.pop('initial_code_for', None)
        if 'tests' in client_dict:
            client_dict['tests'] = client_tests(problem.tests)
        return ProblemController.json_response(utf8_json(client_dict))

    @staticmethod
    def judge_solution(problem: vyg.Problem, message: vyg.Message, arrived: datetime.datetime,
            section_code: str, review=None):
        """ Called when user input a source code solution and press Run button, which arrived at
        the given moment, the time of its events in the log. Its solution goes to the branch of
        the section of the given code in the student repo of the user, and it and its grade also
        to the other section that they take at once, if it counts there (solved_versions()). The
        grade of a professor who runs it in the version of a section changes only if the last one
        judges it the same (graded_versions()). Runs are limited per user (see runs.py), so a user
        or a robot cannot overload the backends. The run of a professor who reviews a student
        (review) is limited as theirs, and logged with the id of the student, but it is not saved
        nor graded: the professor experiments with the solution """
        user_id = Run.find_user_id(flask.session['user'].get('email'))
        if user_id is None:
            return ProblemController.error_response(gettext('Log in to run code'), 401)
        versions = [] if review else solved_versions(problem, section_code, message, arrived)
        submission = { 'problem': backend_problem(problem, message),
            'solution': backend_solution(problem, message) }
        # Cells and data of the activity log of this run
        log_cells = { 'course': problem.get_course().name, 'section_code': section_code,
            'material': problem.name, 'type': problem.type }
        run_data = { 'language': message.language }
        if review:
            run_data['review_user_id'] = review.student.id
        # The same code as the last run of this problem in the section of the user gives the same
        # result: answer it without running it, e.g. when the student reloads the page and presses
        # Run again. The hash includes the problem sent to the backend, so the result is not reused
        # if the professor changed its test cases or the administrator changed the limits, and the
        # test cases (also their descriptions, which the next run saves) or the input of the
        # student
        run = Run(user_id=user_id, course=log_cells['course'], section_code=section_code,
            problem=problem.name, code_hash=Run.submission_hash(graded_problem(problem,
            submission['problem']), described_solution(submission['solution'], message.tests)))
        repeated = run.repeated_result()
        if repeated:
            run_data.update(shared_section(versions))
            run_data.update(share_repeated(versions, message, repeated))
            log_run('run_repeated', run_data, repeated, arrived, **log_cells)
            return ProblemController.json_response(repeated)
        try:
            run.start(BackendSample.capacity())
        except RunRejected as rejection:
            # The log keeps the reasons in English, whatever the language of the user
            with force_locale('en'):
                log_event('run_rejected', { **run_data, 'reason': str(rejection) }, arrived,
                    **log_cells)
            return ProblemController.rejection_response(rejection)
        # The guid of the run event joins it with the log of the backend, which gets it in the
        # context of the submission
        run_guid = vyg.TsvLog.new_guid()
        run_data.update(shared_section(versions))
        result_json = None
        try:
            keep_run(run_data, problem, message, arrived, versions)
            # Run the test cases and wait for the array of results. The JSON of the backend is
            # answered as it came, it is parsed only to grade it. It is stored for repeated runs
            # only after it was graded, so an invalid answer is not reused
            result_json = store_run_grade(run_data, problem,
                graded_versions(versions, message.language),
                ProblemController.run_solution(submission,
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
    def save_work(problem: vyg.Problem, message: vyg.Message, arrived: datetime.datetime,
            section_code: str, review=None):
        """ Called when the user presses the Save button (or Ctrl+S in the code editor), which
        arrived at the given moment, the time of its event in the log: commit the files and the
        test cases of the message to the branch of the problem in the section of the given code in
        the student repo of the user, and to the one of the other section where they count
        (solved_versions()), as a run does, so they can go on in another computer, but without
        judging them: nothing goes to a backend nor to the runs table, and the grade stays. Answer
        {saved: true} if it made a new version, {saved: false} if the solution was already the
        last one, or an error if it could not be saved. Saves are not limited as runs:
        the quota of the student repo bounds them, and a solution that did not change makes no
        commit. The review of a student (review) saves nothing """
        if review:
            return ProblemController.error_response(
                gettext('The review of a student saves nothing'), 403)
        versions = solved_versions(problem, section_code, message, arrived)
        data = { 'language': message.language, **shared_section(versions),
            **problem_version(problem) }
        new = False
        if disk_low():
            data['unsaved'] = 'disk_full'
        else:
            new = save_in_repo(data, versions, message, SAVE_ACTION)
            data['new_version'] = new
        log_event('save', data, arrived, course=problem.get_course().name,
            section_code=section_code, material=problem.name, type=problem.type)
        unsaved = data.get('unsaved')
        if unsaved == 'disk_full':
            return ProblemController.error_response(
                gettext('The server has no space to save your code now, try again later'), 507)
        if unsaved == 'repo_full':
            return ProblemController.error_response(gettext('Your student repository is full: '
                'download it or push it from the Repositories section of the home page'), 507)
        if 'student_commit' not in data:
            return ProblemController.error_response(
                gettext('Could not save your code, try again later'), 500)
        return flask.jsonify({ 'saved': new })

    @staticmethod
    def rejection_response(rejection: RunRejected) -> tuple:
        """ Answer a run that a limit rejected with HTTP 429, its message in the language of the
        user, and the seconds to wait in the Retry-After header """
        return ProblemController.error_response(str(rejection), 429,
            { 'Retry-After': str(rejection.retry_after) })

    @staticmethod
    def get_versions(course_name: str, problem_name: str, review=None):
        """ Answer the versions of the solution of the logged user (or of the student of the
        review) to the problem, in the language of the query, from the oldest to the newest, as
        [[commit, time], ...] """
        repo, problem, language, section_code = ProblemController.solution_of_user(course_name,
            problem_name, review)
        try:
            versions = repo.versions(problem.get_course().name, section_code, problem.name,
                language)
        except (GitError, OSError, ValueError):
            app.logger.exception('could not list the versions of %s/%s', course_name, problem_name)
            versions = []
        # A run adds a version, so the browser asks for the list every time
        return flask.jsonify(versions), 200, { 'Cache-Control': 'no-store' }

    @staticmethod
    def get_version(course_name: str, problem_name: str, commit: str, review=None):
        """ Answer the files of a version of the solution of the logged user to the problem, in the
        language of the query, as a JSON object {name: code}, the main file first. Other users
        never reach it: it is read from the repo of the logged user only, or from the one of the
        student of the review, which only their professor gets """
        repo, problem, language, section_code = ProblemController.solution_of_user(course_name,
            problem_name, review)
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
    def solution_of_user(course_name: str, problem_name: str, review=None):
        """ Return the repo of the logged user (or of the student of the review), the problem, the
        language of the query, and the code of the section of the solutions of the user, or abort
        if there is no user, problem, or enabled language """
        user = flask.session.get('user')
        if not user:
            flask.abort(401)
        problem, section_code = (review.load_problem(problem_name) if review
            else fetch_problem_version(course_name, problem_name))
        # Problems with names that are not valid have no solutions in the repo (problem_error())
        if not NAME_PATTERN.fullmatch(problem.name):
            flask.abort(404)
        language = flask.request.args.get('language', '')
        if language not in problem.languages:
            flask.abort(400)
        username = review.student.username if review else user['email']
        return StudentRepo(username), problem, language, section_code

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
        earned += problem.solution_test_points * solution_test_credit(problem, tests or [],
            results[len(problem.tests):])
        # Test cases with negative points could take it out of the range
        return min(max(100 * earned / total, 0), 100)

    @staticmethod
    def run_context(run_guid: str, log_cells: dict, run_data: dict) -> dict:
        """ Return the context of a run for the log of the backend: the guid of the run event in
        the log of the frontend, the logged user, the letters of their roles, their address, the
        course, the code of the section of the user, the material, and the commits of its course
        repo (course_commit and problem_commit) from the data of the run event. The backend does
        not use it to judge """
        user = flask.session['user']
        return { 'run_guid': run_guid, 'user': user.get('email'),
            'role': role_letters(user.get('roles', ())), 'address': flask.request.remote_addr,
            **log_cells, **{ field: run_data[field] for field in ('course_commit', 'problem_commit')
            if field in run_data } }

    @staticmethod
    def run_solution(submission: dict, context: dict) -> str:
        """ Compile the solution of the submission, {problem, solution} as backend_problem() and
        backend_solution() return them, and run it against all test cases of the problem, followed
        by the ones of the solution, in the first backend of BackendSample.run_order() that is
        reached and has a free slot. The context goes to the log of the backend (see run_context()).
        Return the ExecutionResult in JSON, as the backend answered it. Raise BackendRejected if
        the backend did not accept the run, JudgeBusy if every backend that was reached had all
        its slots taken, and RequestException if it failed or no backend was reached """
        # The backend truncates the output of visible test cases to max_output_size, and does not
        # send the output of hidden ones, so large outputs do not travel to the browser
        body = utf8_json({ **submission, 'context': context })
        # The backend stops the run after max_total_duration, so this timeout is not reached
        timeout = Limits.backend_timeout(submission['problem'])
        busy = False
        unreached = None
        for backend in BackendSample.run_order():
            try:
                response = Backends.post_run(backend, body, timeout)
            except requests.exceptions.RequestException as error:
                # Only a run that never reached the backend goes to another one: one that reached
                # it may be running there, and a run that broke a backend would break the next one
                if not Backends.never_reached(error):
                    raise
                # The error has the internal address of the backend: logged, not shown
                app.logger.warning('a run could not reach a backend: %s', error)
                BackendSampler.report_down(backend)
                unreached = error
                continue
            with response:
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

def client_tests(tests: list) -> list:
    """ Return the test cases of a problem for the problem page, as dictionaries: the hidden ones
    only with their points and their description, which the professor writes for students, and
    the visible ones with the texts of their files cut to excerpts of up to MAX_EXCERPT_SIZE bytes
    each, and MAX_PAGE_TESTS_SIZE together (excerpt_sizes()) """
    dicts = [{ 'hidden': True, 'points': test.points,
        **({ 'description': test.description } if test.description else {}) }
        if test.hidden else vyg.to_dict(test) for test in tests]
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

def fetch_problem_version(course_name: str, problem_name: str, attempt: Attempt = None,
        find_version=shown_version) -> tuple:
    """ Return the problem in the version of its course that the logged user sees, with its files
    loaded, and the code of the section of the solutions of the user in their student repo (see
    shown_version(), or find_version for its media files), or abort with 404, or with 503 if git
    fails (e.g. it takes too long), which is not kept: the next request loads the problem again. A
    draft is 404 too for the students of a section (load_problem()), and a problem that its dates do
    not let them open now, or solve with the given attempt (a run or save), 403
    (MaterialAccess.check()). An attempt from the page of another section is 409
    (enter_course()) """
    course, section, section_code = enter_course(course_name, attempt, find_version)
    problem = course.find_symbol(problem_name)
    if not problem or not isinstance(problem, vyg.Problem):
        flask.abort(404)
    loaded = load_problem(problem, section_code)
    MaterialAccess(loaded, section, section_code, attempt and attempt.arrived).check(attempt)
    return loaded, section_code

def load_problem(problem: vyg.Problem, section_code: str) -> vyg.Problem:
    """ Return the problem of a course with its files loaded for who sees it in the section of the
    given code, or abort with 503 if git fails, or with 404 if it is a draft that they do not see
    (hides_drafts()), or a problem without languages of the course, which is kept from them as a
    draft (is_kept_from_students()), as if it did not exist. Every route of a problem loads it
    here, also the ones of the review of a student, so none shows nor runs a draft """
    try:
        loaded = ProblemLoader.load(problem)
    except GitError:
        app.logger.exception('could not load the problem %s of %s', problem.name,
            problem.get_course().name)
        flask.abort(503)
    if is_kept_from_students(loaded) and hides_drafts(problem.get_course(), section_code):
        flask.abort(404)
    return loaded

def other_problem(problem: vyg.Problem, section_code: str,
        now: datetime.datetime = None) -> OtherVersion | None:
    """ Return the version of the loaded problem in the other section that the logged user takes at
    once with the one of the given code, at the moment now (this one by default), or why their
    solutions do not count there, e.g. it is judged in another way in every language, or None if
    they take one section """
    other = OtherVersion.find(problem, section_code, ProblemLoader.load, now)
    if other and other.counts():
        other.share(shared_languages(problem, other.material), len(problem.languages))
    return other

def chosen_problem(problem: vyg.Problem, section_code: str) -> ChosenVersion | None:
    """ Return the version of the loaded problem that its professor chose, compared
    with the one that they usually see, with the languages that both judge the same, whose runs
    change their grade, or None if they chose none (ChosenVersion.find()) """
    chosen = ChosenVersion.find(problem, section_code, ProblemLoader.load)
    if chosen and chosen.usual:
        chosen.share(shared_languages(problem, chosen.usual), len(problem.languages))
    return chosen

def graded_versions(versions: list, language: str) -> list:
    """ Return the versions of the problem that a run solves (solved_versions()) whose grade it
    changes: all of them, but for a run in the version of the section that its professor chose,
    whose language the version that they usually see, the one of their grade, judges in another way
    (chosen_problem()) """
    chosen = chosen_problem(*versions[0]) if versions else None
    return versions if chosen is None or language in chosen.shared else []

def solved_versions(problem: vyg.Problem, section_code: str, message: vyg.Message,
        arrived: datetime.datetime) -> list:
    """ Return the versions of the problem that a run or save of the logged user solves, the ones
    that keep it, as [(problem, section code)]: first the one of the section of the given code,
    which they see, and then the one of the other section that they take at once, if it is open
    there when the message arrived and it judges the language of the message the same way """
    versions = [(problem, section_code)]
    other = other_problem(problem, section_code, arrived)
    if other and message.language in other.shared:
        versions.append((other.material, other.code))
    return versions

def shared_section(versions: list) -> dict:
    """ Return the data of the log of a run or save with the code of the other section of the user
    that keeps it too (solved_versions()), or none without it """
    return { 'shared_section_code': code for _, code in versions[1:] }

def store_run_grade(run_data: dict, problem: vyg.Problem, versions: list, backend_json: str,
        tests: list = None) -> str:
    """ Return the ExecutionResult in JSON that the backend answered for a run of the problem
    with the test cases that the user wrote (tests), after storing the grade of the logged user in
    the sections of the given versions of the problem (store_grade(), graded_versions(), none in a
    review), and in the data of the log of the run (run_data), from which its history can be made
    again (courses/grade_history.py). Problems whose points do not sum more than 0, such as the
    ones without test cases, whose runs take the input of the user, are not graded, but grade()
    also checks that the backend answered a result. Raise ValueError if it is not a JSON object """
    grade = ProblemController.grade(backend_json, problem, tests)
    if versions and problem.calculate_total_points() > 0:
        for version, section_code in versions:
            store_grade(version.get_course().name, section_code, version.name, grade)
        run_data['grade'] = round(grade, 2)
    return backend_json

def share_repeated(versions: list, message: vyg.Message, result_json: str) -> dict:
    """ Store the solution and the grade of a repeated run, whose result is the given one, in the
    other section where it counts (solved_versions()), if its grade there is another one: the
    first run was before the problem opened there, or before the user took both sections. Repeated
    runs are not limited, and this one makes both grades equal, so the next ones store nothing.
    The runs of a problem that is not graded are not shared: saving their solution does it. Return
    the data of the log with the grade there, or none if it did not change """
    data = {}
    for version, section_code in versions[1:]:
        if version.calculate_total_points() <= 0:
            continue
        grade = ProblemController.grade(result_json, version, message.tests)
        course_name = version.get_course().name
        if Progress.load_grade(course_name, section_code, version.name) == round(grade, 2):
            continue
        if not disk_low():
            save_in_repo({}, [(version, section_code)], message)
        store_grade(course_name, section_code, version.name, grade)
        data['shared_grade'] = round(grade, 2)
    return data

def problem_grade(problem: vyg.Problem, section_code: str, user_id: int = None) -> float | None:
    """ Return the grade of the logged user (or of the user of the given id) in the problem, in
    the section of the given code, with two decimals, as the course page gets it
    (Progress.load()), or None if they have none, or if the problem is not graded (its points do
    not sum more than 0) """
    if problem.calculate_total_points() <= 0:
        return None
    return Progress.load_grade(problem.get_course().name, section_code, problem.name, user_id)

def passed(test_result) -> bool:
    """ True if the result of a test case, as it came in JSON, passed. A result without status
    passed, as the readers of vyg take it (vyg.TestCaseResult), and a missing one did not """
    return (isinstance(test_result, dict)
        and test_result.get('status', vyg.Status.PASSED.value) == vyg.Status.PASSED)

def user_tests_error(problem: vyg.Problem, message: vyg.Message) -> str:
    """ Return why the problem does not take the test cases that the user wrote, in the message
    that vyg.solution_error() checked, or an empty text if it takes them, and leave in the message
    only their fields that the student repo keeps and the backend runs (check_tests()). The page
    sends no more than the problem takes, and only inputs if it compares none """
    if not isinstance(message.tests, list):
        return ''
    most = solution_tests_limit(problem)
    if len(message.tests) > most:
        return gettext('This problem takes at most %(count)s test cases of yours', count=most)
    message.tests = check_tests(message.tests)
    if not compares_solution_tests(problem) and any(test['stdout'] or test['stderr']
            for test in message.tests or []):
        return gettext('This problem does not compare the outputs of your test cases: write them '
            'without expected output nor error')
    return ''

def solution_tests_limit(problem: vyg.Problem) -> int:
    """ Return the most test cases that a student may write for the problem: the effective one
    of its load (ProblemLoader.choose_solution_tests()), or the limit of the judge if the problem
    compares none, whose students may run that many inputs """
    return problem.max_solution_tests or app.config['MAX_SOLUTION_TESTS']

def compares_solution_tests(problem: vyg.Problem) -> bool:
    """ True if the judge compares the outputs of the test cases that the students of the
    problem write with the expected ones. A max_solution_tests of 0 compares none: students write
    only their arguments and input, and the backend runs them without comparing their outputs """
    return problem.max_solution_tests != 0

def solution_test_credit(problem: vyg.Problem, tests: list, results: list) -> int:
    """ Return how many of the test cases that the students of the problem must write
    (min_solution_tests) earn their points, given the ones that a student wrote, as
    [{args, stdin, stdout, stderr}, ...] (check_tests()), and their results in the same order: the
    ones that count (counted_tests()) up to the minimum, less one for each of them that failed,
    down to 0. A test case without a result failed. static/js/problem/problem.js computes the
    same for the score of the problem page """
    if problem.min_solution_tests <= 0:
        return 0
    counted = counted_tests(problem, tests)
    failed = sum(1 for index in counted
        if not passed(results[index] if index < len(results) else None))
    return max(min(len(counted), problem.min_solution_tests) - failed, 0)

def counted_tests(problem: vyg.Problem, tests: list) -> list:
    """ Return the indexes of the test cases that a student wrote that count for the ones that
    the problem requires: the ones with an expected output or error, which the backend compares,
    whose input (input_key()) differs from the ones of the visible test cases of the problem,
    which the student could copy, and of the ones before them that count """
    inputs = { input_key(test.args, test.stdin) for test in problem.tests if not test.hidden }
    counted = []
    for index, test in enumerate(tests):
        key = input_key(test.get('args', ''), test.get('stdin', ''))
        if (test.get('stdout') or test.get('stderr')) and key not in inputs:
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

def keep_run(data: dict, problem: vyg.Problem, message: vyg.Message,
        arrived: datetime.datetime, versions: list):
    """ Keep a run that the limits accepted, which arrived at the given moment: commit its code
    and test cases to the branches of the versions of the problem that it solves in the student
    repo of the user (save_in_repo(), solved_versions(), none for the run of a review, which goes
    to no repo), and append its code to the code file of the log, unless the disk of DATA_FOLDER is
    low, which skips both. Add to its log data (data) the version of the problem (see
    problems/problem_version.py), the commit of the student repo with that solution
    (student_commit, missing if git failed), the src of its code (missing if it could not be
    appended), and why it was not kept (unsaved: repo_full or disk_full), one after the other, so
    an unexpected error keeps the ones that were done. The run goes on without them. Only
    accepted runs do it, which are limited per user, so a robot cannot fill the disk or start git
    processes with rejected or repeated runs. A repeated run has the code of the run that it
    repeats """
    # The folder and the commits of the problem recover the files that judged the run
    data.update(problem_version(problem))
    if disk_low():
        data['unsaved'] = 'disk_full'
        return
    if versions:
        save_in_repo(data, versions, message)
    src = append_code(message.files, arrived)
    if src:
        data['src'] = src

def save_in_repo(data: dict, versions: list, message: vyg.Message,
        action: str = RUN_ACTION) -> bool:
    """ Commit the files and the test cases of the run or save (action, see
    StudentRepo.save_run()) to the branch of each version of the problem that it solves
    (solved_versions()) in the student repo of the logged user, the history of their solutions,
    unless the repo is full, and add to its log data (data) the last commit of the first one
    (student_commit, new or not), the one of the section that they see, or why it was not
    saved (unsaved: repo_full). Return whether it made a new version there. A failure of git is
    logged, without student_commit, and a run goes on without it. After the answer, pack the repo
    and store its size, which the next run or save checks """
    username = flask.session['user'].get('email')
    quota = RepoQuota.of_user(username)
    if quota.full:
        data['unsaved'] = 'repo_full'
        return False
    commits = [commit_solution(username, problem, section_code, message, action)
        for problem, section_code in versions]
    if any(commits):
        # The quota is the one before these commits
        after_answer(pack_student_repo, username, quota)
    if not commits[0]:
        return False
    data['student_commit'], new = commits[0]
    return new

def commit_solution(username: str, problem: vyg.Problem, section_code: str, message: vyg.Message,
        action: str) -> tuple | None:
    """ Commit the solution of the message to the branch of the problem in the section of the given
    code in the student repo of the user, and return its commit and whether it is new
    (StudentRepo.save_run()), or None if git failed, which is logged """
    try:
        return StudentRepo(username).save_run(problem, section_code, message, action)
    except (GitError, OSError, ValueError):
        app.logger.exception('could not save the solution of %s/%s', problem.get_course().name,
            problem.name)
        return None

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

def user_tests(course_name: str, problem_name: str, review=None):
    """ Answer the test cases that the logged user (or the student of the review) wrote for the
    problem, from their student repo, as [{args, stdin, stdout, stderr, description}, ...], the
    description only when they wrote one """
    user = flask.session.get('user')
    if not user:
        flask.abort(401)
    problem, section_code = (review.load_problem(problem_name) if review
        else fetch_problem_version(course_name, problem_name))
    username = review.student.username if review else user['email']
    try:
        tests = StudentRepo(username).read_tests(problem.get_course().name, section_code,
            problem.name)
    except (GitError, OSError, ValueError):
        app.logger.exception('could not read the test cases of %s/%s', course_name, problem_name)
        tests = []
    # The ones kept before the problem compared none lose their expected outputs and errors, as
    # the next run does in the repo, whose history keeps them
    if not compares_solution_tests(problem):
        tests = [{ **test, 'stdout': '', 'stderr': '' } for test in tests]
    # A run may change them, so the browser asks for them every time
    return flask.jsonify(tests), 200, { 'Cache-Control': 'no-store' }

def lang_server_key(language: str):
    """ Answer the address of a language server and a key to connect to it with the code editor
    of a problem in the language. Only the users who may open the problem get it (do_action()
    loads the problem before), and the language server accepts it for a minute (KEY_MAX_AGE),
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
