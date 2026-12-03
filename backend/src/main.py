""" Start backend execution """
import datetime
import json
import logging
import os
import time
import flask
import vyg

from errors import InvalidSubmission
from execution import Execution
from run_log import log_run, log_submission, parse_context
from submission import MAX_DATA_BYTES, Submission

# Maximum size of a /run request body. Larger requests are rejected with 413. JSON escapes new
# lines, quotes, and backslashes, so the data of a run (MAX_DATA_BYTES) takes up to twice its
# bytes, and the rest of the problem, the context, and the names of the fields fit in 1 MiB
MAX_REQUEST_BYTES = 2 * MAX_DATA_BYTES + 1024 * 1024

class Backend:
    """ Backend general controller object """
    # Software version of the backend (e.g. '0.1.0'), and its commit (e.g. 'ce271b1 2026-11-23'):
    # the make rules that run the server set them (APP_VERSION and APP_COMMIT in common/Makefile)
    VERSION = os.environ.get('VYGOJ_VERSION', '')
    COMMIT = os.environ.get('VYGOJ_COMMIT', '')
    # Number of concurrent execution jobs
    job_count = 0

    @staticmethod
    def status():
        """ Return a dictionary with the status and statistics of the backend """
        return {
            'status': 'online',
            'version': Backend.VERSION,
            'commit': Backend.COMMIT,
            'jobs': Backend.job_count,
        }


# Flask web application instance requires the name of the application (this filename)
app = flask.Flask(__name__)
# Flask rejects larger request bodies before reading them
app.config['MAX_CONTENT_LENGTH'] = MAX_REQUEST_BYTES
logging.basicConfig(level=logging.INFO)

# @app.route decorator calls the view function index() each time we receive an http request asking
# for path "/". It is converted to app.add_url_rule('/', 'index', index)
@app.route('/')
def index():
    """ Homepage provide help """
    # The return value of a view function is the response to the client
    return '<p>Help</p>\n'

@app.route('/status')
def status():
    """ Frontend wants to know if backend is running and some load statistics """
    # The return value of a view function is the response to the client
    return flask.jsonify(Backend.status())

@app.post('/run')
def run_solution():
    """ Compile and run a solution against the test cases of a problem. Return the
    ExecutionResult as JSON. The optional context of the submission (who sent it, see run_log.py)
    is only logged. Every submission is logged, also the rejected ones, with the time it arrived,
    which chooses the month of its files in the log """
    arrived = vyg.TsvLog.now()
    if flask.request.mimetype != 'application/json':
        flask.abort(flask.Response('content-type must be application/json\n', 415,
            mimetype='text/plain'))
    body = parse_body(flask.request.get_data(cache=False))
    if not body:
        reject_submission({}, 'expected a JSON object with problem and solution objects', arrived)
    context = parse_context(body.get('context'))
    if context is None:
        reject_submission({}, 'context must be an object of up to 32 short texts or numbers',
            arrived)
    try:
        job = Execution(Submission(body['problem'], body['solution']))
    except InvalidSubmission as error:
        # The message of InvalidSubmission is written by the backend and does not reveal details
        reject_submission(context, str(error), arrived)
    Backend.job_count += 1
    start = time.monotonic()
    try:
        result = job.execute()
    finally:
        Backend.job_count -= 1
    solution = job.submission.solution
    log_run(context, solution.files, { 'language': solution.language,
        'duration': round(time.monotonic() - start, 3) }, result, arrived)
    return flask.Response(result, mimetype='application/json')

def reject_submission(context:dict, reason:str, arrived:datetime.datetime):
    """ Log the invalid submission that arrived at the given moment with the reason, and answer it
    with HTTP 400 and the reason as plain text, which the frontend shows: it is written by the
    backend, and it does not reveal details """
    log_submission('run_invalid', context, { 'reason': reason }, arrived)
    flask.abort(flask.Response(f'{reason}\n', 400, mimetype='text/plain'))

def parse_body(data:bytes):
    """ Return the body of a /run request, a dictionary with problem and solution dictionaries,
        or None if data is malformed """
    try:
        body = json.loads(data)
    except (ValueError, RecursionError):
        # Invalid JSON or UTF-8, or nesting too deep
        return None
    if (isinstance(body, dict) and isinstance(body.get('problem'), dict)
            and isinstance(body.get('solution'), dict)):
        return body
    return None
