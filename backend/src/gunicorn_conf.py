""" Settings and hooks of gunicorn for the backend, which make server and make service pass to it
(GUNICORN_FLAGS of the Makefile). gunicorn runs this file in its master process, before it starts
the workers, so it imports no module that uses Docker (container.py). A stop in order (make stop,
systemctl stop or restart, Ctrl+C) waits for the runs in progress, and the run log gets a start
event when gunicorn listens and a stop event when it stops in order. A process that is killed
(kill -9, out of memory, a power failure) logs nothing, so a start without a stop before it tells
that the backend did not stop in order. The debug server (flask run) does not read this file.
gunicorn reads every name of this module that is one of its settings as that setting (e.g.
config, the path of this file), so the module imports modules, not their names """
import math
import os
import time

from deadline import DEADLINE_GRACE
from run_log import run_log
import settings
from run_slots import runs_from_environment
from submission import LIMITS

# Seconds that a stop waits beyond the longest run, so the container is removed and the answer
# reaches the frontend: the frontend waits as long (BACKEND_GRACE of frontend/src/limits.py)
STOP_GRACE = 10
# When the master process started, for the uptime of the stop event
STARTED = time.monotonic()

# Settings of gunicorn, which reads them by these names. By default it waits 30 seconds, less than
# a run may take: its total time, and the watchdog that kills its container DEADLINE_GRACE seconds
# after it, so a restart cut the runs in progress
graceful_timeout = ( # pylint: disable=invalid-name
    math.ceil(settings.config['MAX_TOTAL_DURATION']) + DEADLINE_GRACE + STOP_GRACE)

# Whether gunicorn logged its start, so it logs a stop only after a start (e.g. not when another
# server listens on its port)
STATE = {'started': False}

def server_data() -> dict:
    """ Return the version and the commit of the backend, which the make rules that run the server
    set (APP_VERSION and APP_COMMIT of common/Makefile) """
    return {'version': os.environ.get('VYGOJ_VERSION', ''),
        'commit': os.environ.get('VYGOJ_COMMIT', '')}

def on_starting(server):
    """ Tell in the log of gunicorn how long a stop waits for the runs in progress, which the stop
    timeout of systemd (TimeoutStopSec of vygoj-backend.service) must exceed """
    server.log.info('A stop waits up to %s seconds for the runs in progress', graceful_timeout)

def when_ready(_server):
    """ Log the start event when gunicorn listens, before it starts the workers: the version, the
    commit, the limits of config.py, and the slots of runs """
    run_log().write({'event': 'start', 'data': {**server_data(),
        'limits': {name: settings.config[name] for name in LIMITS},
        'runs': runs_from_environment()}})
    STATE['started'] = True

def on_exit(_server):
    """ Log the stop event, with the seconds that the backend ran, when gunicorn stops in order
    after its start """
    if STATE['started']:
        run_log().write({'event': 'stop', 'data': {**server_data(),
            'uptime': round(time.monotonic() - STARTED)}})
