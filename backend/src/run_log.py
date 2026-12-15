""" Log of the submissions that the backend receives, with their verdicts and the resources that
their test cases used. It is a vyg.TsvLog, as the activity log of the frontend: two files per month
(UTC) in data/log/ (next to the logs of gunicorn), a TSV file with fixed columns and the other
fields of each event as JSON in the data column, and a code file where the files of each judged
submission are appended, in the order of the tabs of the editor (the src field of its data tells
where they are):

    data/log/log-202611-runs.tsv
    data/log/log-202611-code.txt

The frontend sends a context with each submission: the guid of the run in its activity log
(run_guid, the guid column here, which joins both logs), the user, the letters of their roles,
their address, the course, the code of the section of the user (section_code), the material, and
the commits of the version of the problem (course_commit and problem_commit). The backend does not
use the context to judge. See "Run log" in design/readme.adoc """
import datetime
import os

import flask

import vyg

# Folder of the log: data/log of the backend, where make server writes the logs of gunicorn
LOG_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data',
    'log')

# Columns of the log files, in order. Empty cells are values that do not apply or that the frontend
# did not send:
#   time: date and time in UTC, ISO 8601 with a space and milliseconds, e.g. 2026-11-08
#   14:03:12.345, when the submission arrived, though it is written when it ends
#   guid: the guid of the run in the activity log of the frontend (context run_guid), or a random
#   one
#   frontend: network address of the frontend that sent the submission
#   event: run (it was judged), run_invalid (rejected with HTTP 400, data has the reason), or start
#   and stop of the gunicorn server (gunicorn_conf.py), without the context
#   user, role, address, course, material, type: of the context sent by the frontend (role has the
#   letters of the roles of the user, e.g. PR)
#   data: JSON object with the language, where its files are in the code file (src), the seconds
#   the submission took, the status and passed test cases, the resources of each test case, and the
#   other fields of the context
COLUMNS = ('time', 'guid', 'frontend', 'event', 'user', 'role', 'address', 'course', 'material',
    'type', 'data')
# Fields of the context that have their own column. Others go to the context field of data
CONTEXT_COLUMNS = ('user', 'role', 'address', 'course', 'material', 'type')
# Fields of each test case of a run that the log keeps. Outputs are not kept
TEST_FIELDS = ('status', 'wall_time', 'cpu_time', 'memory', 'thread_count', 'exit_code')

# Limits of the context, which the frontend sends but the backend does not need to judge, so a
# large context cannot fill the log
MAX_CONTEXT_FIELDS = 32
MAX_CONTEXT_NAME = 64
MAX_CONTEXT_TEXT = 256

def run_log() -> vyg.TsvLog:
    """ Return the log of the submissions """
    return vyg.TsvLog(LOG_FOLDER, COLUMNS, 'runs')

def parse_context(value):
    """ Return the context of a submission as a dictionary, or None if it is not valid: an object
    of up to MAX_CONTEXT_FIELDS fields with short names, whose values are short texts, numbers,
    booleans, or null. A missing context is an empty one """
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > MAX_CONTEXT_FIELDS:
        return None
    for name, field in value.items():
        if len(name) > MAX_CONTEXT_NAME or not (field is None
                or isinstance(field, (bool, int, float))
                or isinstance(field, str) and len(field) <= MAX_CONTEXT_TEXT):
            return None
    return value

def log_submission(event: str, context: dict, data: dict, when: datetime.datetime):
    """ Log a submission event that arrived at the moment when, with its context and data. A
    failure to write is logged, it never stops the request """
    cells = { column: context.get(column) for column in CONTEXT_COLUMNS }
    others = { name: value for name, value in context.items()
        if name not in CONTEXT_COLUMNS and name != 'run_guid' }
    if others:
        data = { **data, 'context': others }
    run_guid = context.get('run_guid')
    run_log().write({ **cells, 'guid': run_guid if isinstance(run_guid, str) else None,
        'frontend': flask.request.remote_addr, 'event': event, 'data': data }, when)

def log_run(context: dict, files: dict, data: dict, result_json: str, when: datetime.datetime):
    """ Log a judged submission that arrived at the moment when: append its files ({name: code},
    the main one first) to the code file of the month, and log its data (language and duration),
    where its files are (src, missing if they could not be appended), and its result in JSON """
    src = run_log().append_code(files, when)
    log_submission('run', context, { **data, **({ 'src': src } if src else {}),
        **vyg.summarize_result(result_json, TEST_FIELDS) }, when)
