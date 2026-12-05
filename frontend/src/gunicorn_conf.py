""" Settings and hooks of gunicorn for the frontend, which make server and make service pass to it
(GUNICORN_FLAGS of the Makefile). gunicorn runs this file in its master process, which does not
load the app, so it reads the settings of config.py itself (settings.py). A stop in order (make
stop, systemctl stop or restart, Ctrl+C) waits for the runs in progress, and logs the stop event
in the activity log. A process that is killed (kill -9, out of memory, a power failure) logs
nothing, so a start without a stop before it tells that the frontend did not stop in order, and the
marker of the running server remains (server_marker.py), which the next start reports to the
administrators. The debug server (flask run) does not read this file """
import math
import os
import time

import flask

import vyg
from activity_log import log_event
from limits import Limits
from server_marker import ServerMarker
from settings import load_settings

# Seconds that a stop waits beyond the longest run, so its answer reaches the browser
STOP_GRACE = 10
# When the master process started, for the uptime of the stop event
STARTED = time.monotonic()

def settings_app() -> flask.Flask:
    """ Return an app with the settings of config.py, without the pages and the database of the
    frontend, for the code that reads the settings from the current app """
    app = flask.Flask(__name__)
    load_settings(app.config)
    return app

def stop_timeout() -> int:
    """ Return the seconds that a stop waits for the requests in progress before it ends their
    workers: the longest wait for a run (Limits.max_backend_wait()) and STOP_GRACE """
    with settings_app().app_context():
        return math.ceil(Limits.max_backend_wait()) + STOP_GRACE

# Settings of gunicorn, which reads them by these names. By default it waits 30 seconds, less than
# a run may take, so a restart cut the runs in progress, which were never logged
graceful_timeout = stop_timeout() # pylint: disable=invalid-name

# The marker of this server while it runs, which it removes when it stops in order
STATE = {'marker': None}

def on_starting(server):
    """ Tell in the log of gunicorn how long a stop waits for the runs in progress, which the stop
    timeout of systemd (TimeoutStopSec of vygoj-frontend.service) must exceed """
    server.log.info('A stop waits up to %s seconds for the runs in progress', graceful_timeout)

def when_ready(server):
    """ Write the marker of the running server when gunicorn listens, before it starts the
    workers. A failure is logged, and the server runs anyway: only the report of an abnormal stop
    depends on it """
    marker = ServerMarker(settings_app().config['DATA_FOLDER'])
    try:
        if marker.write(vyg.TsvLog.format_time(vyg.TsvLog.now())):
            STATE['marker'] = marker
        else:
            server.log.warning('Another frontend runs with the data folder of this one: its '
                'marker is kept')
    except OSError as error:
        server.log.error('The marker of the running server could not be written: %s', error)

def on_exit(server):
    """ Log the stop event in the activity log, with the version, the commit, and the seconds that
    the frontend ran, when gunicorn stops in order, and then remove the marker of the running
    server: if the process is killed in the middle, the next start reports it """
    with settings_app().app_context():
        log_event('stop', {
            'version': os.environ.get('VYGOJ_VERSION', ''),
            'commit': os.environ.get('VYGOJ_COMMIT', ''),
            'uptime': round(time.monotonic() - STARTED),
        })
    if STATE['marker']:
        try:
            STATE['marker'].remove()
        except OSError as error:
            server.log.error('The marker of the running server could not be removed: %s', error)
