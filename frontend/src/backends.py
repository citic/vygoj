""" The backends that judge the runs (BACKENDS in config.py): the order in which a run tries them,
the requests that send them the runs, their status, and their capacity, the runs that they judge at
the same time. Each backend tells its slots in its status (RUNS in its Makefile), and answers HTTP
503 to a run that finds them all taken. Each gunicorn worker keeps the slots of each backend for
STATUS_MAX_AGE seconds, so runs ask for them at most once a minute, and remembers as many seconds
the backends that did not answer, so runs try them last. See "Load of the backends" in
design/readme.adoc """
import json
import random
import time

import requests
import urllib3
from flask import current_app as app

from limits import BACKEND_CONNECT_TIMEOUT, BACKEND_STATUS_TIMEOUT

# Seconds that a worker keeps the slots of a backend before asking for its status again, and
# remembers a backend that did not answer
STATUS_MAX_AGE = 60
# Bytes of the largest status that the frontend reads. A status has about a hundred
MAX_STATUS_BYTES = 64 * 1024
# Largest number of slots counted for a backend, as MAX_RUNS in backend/src/run_slots.py
MAX_BACKEND_SLOTS = 1024

# Slots of each backend that this worker knows: {uri: (time.monotonic() when it learned them,
# slots)}, 0 if the backend did not answer its status or a run. Threads of the worker may ask for
# the same status at once; each one stores what it got
_known_slots = {}

class Backends:
    """ The backends of BACKENDS in config.py """

    @staticmethod
    def run_order() -> list:
        """ Return the URIs of the backends in the order in which a run tries them: random, so the
        runs spread over them, with the ones that did not answer in the last STATUS_MAX_AGE
        seconds at the end, so a run waits for them only when no other one judged it. A run goes
        on to the next backend if one has all its slots taken, or could not be reached """
        uris = list(app.config['BACKENDS'])
        random.shuffle(uris)
        # The sort is stable: the order stays random among the backends that answered, and among
        # the ones that did not
        return sorted(uris, key=lambda uri: Backends.known_slots(uri) == 0)

    @staticmethod
    def capacity() -> int:
        """ Return the runs that the backends judge at the same time: the sum of the slots of the
        ones that answered their status, or 0 if none of them answered """
        return sum(Backends.slots(uri) for uri in app.config['BACKENDS'])

    @staticmethod
    def slots(uri: str) -> int:
        """ Return the slots of the backend at the URI that this worker learned in the last
        STATUS_MAX_AGE seconds, or else the ones of its status now. A backend that did not answer
        has 0 """
        slots = Backends.known_slots(uri)
        if slots is None:
            Backends.ask_status(uri)
            slots = _known_slots[uri][1]
        return slots

    @staticmethod
    def known_slots(uri: str) -> int | None:
        """ Return the slots of the backend at the URI that this worker learned in the last
        STATUS_MAX_AGE seconds, 0 if it did not answer, or None if it learned nothing """
        known = _known_slots.get(uri)
        if known and time.monotonic() - known[0] < STATUS_MAX_AGE:
            return known[1]
        return None

    @staticmethod
    def mark_down(uri: str):
        """ Remember that the backend at the URI could not be reached by a run: for STATUS_MAX_AGE
        seconds it has no slots, and runs try it last """
        _known_slots[uri] = (time.monotonic(), 0)

    @staticmethod
    def mark_up(uri: str):
        """ Forget that the backend at the URI did not answer, after it answered a run, so the
        next run asks for its slots again instead of trying it last """
        if Backends.known_slots(uri) == 0:
            _known_slots.pop(uri, None)

    @staticmethod
    def post_run(uri: str, body: bytes, timeout: tuple) -> requests.Response:
        """ Send a run, the submission in JSON, to the backend at the URI with the (connect, read)
        timeout, and return its answer, streamed, so its body is not read yet """
        # The submission is already JSON text: json= would encode it again as a JSON string. The
        # caller reads the answer up to the largest result
        return requests.post(f'{uri}/run', data=body,
            headers={ 'Content-Type': 'application/json; charset=utf-8' }, timeout=timeout,
            stream=True)

    @staticmethod
    def never_reached(error: requests.exceptions.RequestException) -> bool:
        """ Return whether the request that raised the error never reached the backend: its
        connection was refused or timed out, or the name of the backend was not found. A request
        that reached it may be running there, e.g. if the connection broke afterwards """
        # requests wraps the errors of connecting in a MaxRetryError, whose reason is a
        # ConnectTimeoutError, or its subclass NewConnectionError for a refused connection or an
        # unknown name. Errors after connecting come without it
        reason = getattr(error.args[0], 'reason', None) if error.args else None
        return isinstance(reason, urllib3.exceptions.ConnectTimeoutError)

    @staticmethod
    def ask_status(uri: str) -> dict | None:
        """ Return the status of the backend at the URI, a dictionary, or None if it did not answer
        one, and remember its slots """
        status = None
        try:
            with requests.get(f'{uri}/status', timeout=(BACKEND_CONNECT_TIMEOUT,
                    BACKEND_STATUS_TIMEOUT), stream=True) as response:
                response.raise_for_status()
                status = json.loads(read_bounded(response, MAX_STATUS_BYTES))
        except (requests.exceptions.RequestException, ValueError, RecursionError) as error:
            # A stopped backend is expected, and clients poll the status, so a line without the
            # traceback. The error has the internal address of the backend: logged, not shown
            app.logger.warning('could not get the status of the backend: %s', error)
        if not isinstance(status, dict):
            status = None
        slots = status.get('slots') if status else 0
        if isinstance(slots, bool) or not isinstance(slots, int) or not (
                0 <= slots <= MAX_BACKEND_SLOTS):
            slots = 0
        _known_slots[uri] = (time.monotonic(), slots)
        return status

def read_bounded(response: requests.Response, limit: int) -> bytes:
    """ Return the body of the streamed response, or raise RequestException if it has more than
    limit bytes, so a backend cannot exhaust the memory of the frontend """
    body = bytearray()
    for chunk in response.iter_content(2**16):
        body += chunk
        if len(body) > limit:
            raise requests.exceptions.RequestException(f'answer larger than {limit} bytes')
    return bytes(body)
