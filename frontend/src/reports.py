""" Reports of the judge for its administrators (/admin/reports): the check of the backends when the
frontend starts, and the disk. make runs manage.py check-backends before the servers start: it asks
each backend of BACKENDS for its status, compares the limits of the runs that the backend reports
with the settings of config.py (BACKEND_LIMITS), writes its errors and warnings to the standard
error, and keeps them in DATA_FOLDER/reports/backends.json until the next start, so they remain
until the administrators configure the layers alike and start them again. A backend that accepts
less than a setting rejects or cuts the runs that the frontend accepted: an error. One that accepts
more is a warning, since the same values in every layer are the best. The home page shows the worst
severity of the reports in the color of its Reports tile """
import datetime
import json
import os
import time

import flask
from flask import current_app as app
from flask_babel import force_locale, gettext, lazy_gettext

import vyg
from activity_log import log_event
from backends import Backends
from limits import Limits
from repos.disk_space import DiskReport
from users import require_admin

# Settings of config.py that the limits of the backends bound, and the names of those limits in the
# config.py of the backends, which their /status reports. The sizes have the same names in both;
# the backends cut the outputs and the times of a run to the others
BACKEND_LIMITS = {
    'MAX_PROBLEM_TESTS': 'MAX_PROBLEM_TESTS',
    'MAX_PROBLEM_SIZE': 'MAX_PROBLEM_SIZE',
    'MAX_SOLUTION_FILES': 'MAX_SOLUTION_FILES',
    'MAX_SOLUTION_FILE_SIZE': 'MAX_SOLUTION_FILE_SIZE',
    'MAX_SOLUTION_SIZE': 'MAX_SOLUTION_SIZE',
    'MAX_SOLUTION_TESTS': 'MAX_SOLUTION_TESTS',
    'ABS_MAX_OUTPUT_SIZE': 'MAX_SHOWN_OUTPUT_SIZE',
    'ABS_MAX_RUN_DURATION': 'MAX_RUN_DURATION',
    'ABS_MAX_TOTAL_DURATION': 'MAX_TOTAL_DURATION',
}
# Folder of the reports in DATA_FOLDER, the file of the check of the backends in it, and the bytes
# of the largest one that the page reads
REPORTS_FOLDER = 'reports'
BACKENDS_REPORT = 'backends.json'
MAX_REPORT_BYTES = 2**20
# Characters of the version and the commit of a backend that are kept: its status is untrusted
MAX_VERSION_LENGTH = 64
# Seconds that the check asks again, every second, the backends that did not answer, because the
# backends may start at the same time as the frontend (make in the root folder, or the services
# when the computer starts), and take a second or two to listen. A stopped backend delays the start
# of the frontend by this time
OFFLINE_WAIT = 5
# Severities of the reports, from the least to the most severe
SEVERITIES = ('ok', 'warning', 'error')
# Text of each kind of report, with its severity. The parameters are the setting of config.py and
# its value, and the limit of the backend and its value
REPORT_TEXTS = {
    'offline': ('error', lazy_gettext('The backend did not answer its status.')),
    'no_limits': ('error', lazy_gettext('The backend did not report the limits of its runs: '
        'update it to the version of the frontend.')),
    'invalid_limit': ('error', lazy_gettext('The backend reported an invalid %(limit)s.')),
    'backend_smaller': ('error', lazy_gettext('%(setting)s of config.py is %(value)s, but the '
        'backend accepts %(backend_value)s (%(limit)s of its config.py), so it rejects or cuts the '
        'runs beyond it. Use the same value in both.')),
    'backend_larger': ('warning', lazy_gettext('%(setting)s of config.py is %(value)s, and the '
        'backend accepts %(backend_value)s (%(limit)s of its config.py). Use the same value in '
        'both.')),
    'not_checked': ('warning', lazy_gettext('The backends were not checked when the frontend '
        'started: start it with make, which checks them first.')),
    'invalid_report': ('error', lazy_gettext('The report of the backends could not be read: start '
        'the frontend again with make.')),
}
# Fields of each report besides its code, and their types: the parameters of its text
REPORT_FIELDS = {'setting': str, 'value': (int, float), 'limit': str, 'backend_value': (int, float)}


def new_report(code: str, **params) -> dict:
    """ Return a report of the kind of REPORT_TEXTS with its parameters """
    return {'code': code, **params}

def report_severity(report: dict) -> str:
    """ Return the severity of a report: warning or error """
    return REPORT_TEXTS[report['code']][0]

def report_text(report: dict) -> str:
    """ Return the text of a report in the language of the request """
    return str(REPORT_TEXTS[report['code']][1]) % {field: report[field]
        for field in REPORT_FIELDS if field in report}

def worst_severity(severities) -> str:
    """ Return the most severe of the severities, or ok if there is none """
    return max(severities, key=SEVERITIES.index, default='ok')


class BackendCheck:
    """ The check of the backends when the frontend starts: {'time': the ISO time of the check,
    'reports': the reports of the check itself, 'backends': [{'uri', 'online', 'version', 'commit',
    'limits', 'reports'}, ...]}, kept in DATA_FOLDER/reports/backends.json. The limits are the ones
    of BACKEND_LIMITS that the backend reported as numbers """

    @staticmethod
    def run() -> dict:
        """ Ask each backend for its status, one after the other, and return the check. The
        backends that do not answer are asked again every second for OFFLINE_WAIT seconds, and each
        time takes the timeouts of its status at most """
        check_time = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        backends = [BackendCheck.check(uri) for uri in app.config['BACKENDS']]
        deadline = time.monotonic() + OFFLINE_WAIT
        while not all(backend['online'] for backend in backends) and time.monotonic() < deadline:
            time.sleep(1)
            backends = [backend if backend['online'] else BackendCheck.check(backend['uri'])
                for backend in backends]
        return {'time': check_time, 'reports': [], 'backends': backends}

    @staticmethod
    def check(uri: str) -> dict:
        """ Return the check of the backend at the URI: its version and commit, and its reports """
        status = Backends.ask_status(uri)
        backend = {'uri': uri, 'online': status is not None, 'version': '', 'commit': '',
            'limits': BackendCheck.reported_limits(status), 'reports': BackendCheck.compare(status)}
        for field in ('version', 'commit'):
            value = status.get(field) if status else None
            if isinstance(value, str):
                backend[field] = value[:MAX_VERSION_LENGTH]
        return backend

    @staticmethod
    def reported_limits(status: dict | None) -> dict:
        """ Return the limits of BACKEND_LIMITS that the status of a backend reports as numbers, or
        an empty dictionary if it did not answer """
        limits = status.get('limits') if status else None
        if not isinstance(limits, dict):
            return {}
        return { limit: limits[limit] for limit in BACKEND_LIMITS.values()
            if Limits.is_number(limits.get(limit)) }

    @staticmethod
    def compare(status: dict | None) -> list:
        """ Return the reports of a backend with the status, or None if it did not answer: the
        limits that differ from the settings of config.py, or that it does not report """
        if status is None:
            return [new_report('offline')]
        limits = status.get('limits')
        if not isinstance(limits, dict):
            return [new_report('no_limits')]
        reports = []
        for setting, limit in BACKEND_LIMITS.items():
            value = app.config[setting]
            backend_value = limits.get(limit)
            if not Limits.is_number(backend_value) or backend_value < 0:
                reports.append(new_report('invalid_limit', limit=limit))
            elif backend_value != value:
                reports.append(new_report('backend_smaller' if backend_value < value
                    else 'backend_larger', setting=setting, value=value, limit=limit,
                    backend_value=backend_value))
        return reports

    @staticmethod
    def lines(check: dict) -> list:
        """ Return the lines of the reports of the check, in English, for the standard error """
        with force_locale('en'):
            return [f'{report_severity(report)}: backend {backend["uri"]}: '
                f'{report_text(report)}' for backend in check['backends']
                for report in backend['reports']]

    @staticmethod
    def path() -> str:
        """ Return the path of the file of the check """
        return os.path.join(app.config['DATA_FOLDER'], REPORTS_FOLDER, BACKENDS_REPORT)

    @staticmethod
    def save(check: dict):
        """ Write the check to its file, replacing the one of the last start. Raise OSError if it
        cannot be written """
        path = BackendCheck.path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # A page that reads the file meanwhile gets the old one or the new one, never a part. Its
        # empty lists and texts are kept, which vyg.to_json() would omit
        temporary = f'{path}.new'
        with open(temporary, 'w', encoding='utf-8') as file:
            json.dump(check, file)
        os.replace(temporary, path)

    @staticmethod
    def load() -> dict:
        """ Return the check of the last start of the frontend. Without its file, or with one that
        is not valid, e.g. edited by hand, it has no backends and a report that tells it """
        try:
            with open(BackendCheck.path(), 'rb') as file:
                data = file.read(MAX_REPORT_BYTES + 1)
            check = vyg.from_json(data) if len(data) <= MAX_REPORT_BYTES else None
        except FileNotFoundError:
            return {'time': '', 'reports': [new_report('not_checked')], 'backends': []}
        except (OSError, ValueError):
            check = None
        if not BackendCheck.is_valid(check):
            return {'time': '', 'reports': [new_report('invalid_report')], 'backends': []}
        return check

    @staticmethod
    def is_valid(check) -> bool:
        """ True if the check read from its file has the fields and types that the page shows """
        return (isinstance(check, dict) and isinstance(check.get('time'), str)
            and BackendCheck.are_reports(check.get('reports'))
            and isinstance(check.get('backends'), list)
            and all(isinstance(backend, dict) and isinstance(backend.get('online'), bool)
                and all(isinstance(backend.get(field), str)
                    for field in ('uri', 'version', 'commit'))
                and BackendCheck.are_limits(backend.get('limits'))
                and BackendCheck.are_reports(backend.get('reports'))
                for backend in check['backends']))

    @staticmethod
    def are_limits(limits) -> bool:
        """ True if limits is a dictionary of limits of BACKEND_LIMITS with numbers """
        return isinstance(limits, dict) and all(limit in BACKEND_LIMITS.values()
            and Limits.is_number(value) for limit, value in limits.items())

    @staticmethod
    def are_reports(reports) -> bool:
        """ True if reports is a list of reports of known kinds with fields of their types """
        return isinstance(reports, list) and all(isinstance(report, dict)
            and report.get('code') in REPORT_TEXTS
            and all(isinstance(report[field], kind) and not isinstance(report[field], bool)
                for field, kind in REPORT_FIELDS.items() if field in report)
            for report in reports)

    @staticmethod
    def log_start(check: dict):
        """ Log the start of the frontend in the activity log: its version and commit, the limits
        of its config.py, and the check of each backend with its limits, so the log keeps how the
        administrators changed them """
        log_event('start', {
            'version': os.environ.get('VYGOJ_VERSION', ''),
            'commit': os.environ.get('VYGOJ_COMMIT', ''),
            'limits': Limits.settings(),
            'backends': [{ field: backend[field]
                for field in ('uri', 'online', 'version', 'commit', 'limits') }
                for backend in check['backends']],
        })

    @staticmethod
    def severities(check: dict) -> list:
        """ Return the severity of each report of the check """
        return [report_severity(report) for report in check['reports'] + [
            report for backend in check['backends'] for report in backend['reports']]]

    @staticmethod
    def severity(check: dict) -> str:
        """ Return the worst severity of the reports of the check """
        return worst_severity(BackendCheck.severities(check))


class Reports:
    """ The reports that the administrators see: the check of the backends and the disk """

    @staticmethod
    def summary(disk_report: DiskReport) -> tuple:
        """ Return the worst severity of the reports of the check of the backends and of the disk
        report (ok, warning, or error), and how many reports there are, for the Reports tile of
        the home page """
        severities = BackendCheck.severities(BackendCheck.load()) + disk_report.severities
        return worst_severity(severities), len(severities)


class ReportController:
    """ The page of reports of the administrators """

    @staticmethod
    def show():
        """ Show the reports of the check of the backends of the last start, with their texts in
        the language of the user, and of the disk """
        require_admin()
        check = BackendCheck.load()
        for item in [check] + check['backends']:
            item['texts'] = [(report_severity(report), report_text(report))
                for report in item['reports']]
        return flask.render_template('reports.html', it={
            'title': gettext('Reports'),
            'user': flask.session.get('user'),
            'check': check,
            'disk_report': DiskReport(),
        })
