""" The backends that judge the runs (BACKENDS in config.py): the order in which a run tries them,
their status, and their capacity, the runs that they judge at the same time. Each backend tells its
slots in its status (RUNS in its Makefile), and answers HTTP 503 to a run that finds them all
taken. Each gunicorn worker keeps the slots of each backend for STATUS_MAX_AGE seconds, so runs ask
for them at most once a minute. See "Limits of runs" in design/readme.adoc """
import json
import random
import time

import requests
from flask import current_app as app

from limits import BACKEND_CONNECT_TIMEOUT

# Seconds to wait for the status of a backend, once connected
BACKEND_STATUS_TIMEOUT = 5
# Seconds that a worker keeps the slots of a backend before asking for its status again
STATUS_MAX_AGE = 60
# Bytes of the largest status that the frontend reads. A status has about a hundred
MAX_STATUS_BYTES = 64 * 1024
# Largest number of slots counted for a backend, as MAX_RUNS in backend/src/run_slots.py
MAX_BACKEND_SLOTS = 1024

# Slots of each backend that this worker knows: {uri: (time.monotonic() when it asked, slots)}.
# Threads of the worker may ask for the same status at once; each one stores what it got
_known_slots = {}

class Backends:
    """ The backends of BACKENDS in config.py """

    @staticmethod
    def run_order() -> list:
        """ Return the URIs of the backends in the order in which a run tries them, random, so the
        runs spread over them. A run goes on to the next one if a backend has all its slots
        taken """
        uris = list(app.config['BACKENDS'])
        random.shuffle(uris)
        return uris

    @staticmethod
    def capacity() -> int:
        """ Return the runs that the backends judge at the same time: the sum of the slots of the
        ones that answered their status, or 0 if none of them answered """
        return sum(Backends.slots(uri) for uri in app.config['BACKENDS'])

    @staticmethod
    def slots(uri: str) -> int:
        """ Return the slots of the backend at the URI that this worker asked for in the last
        STATUS_MAX_AGE seconds, or else the ones of its status now. A backend that did not answer
        has 0 """
        known = _known_slots.get(uri)
        if known and time.monotonic() - known[0] < STATUS_MAX_AGE:
            return known[1]
        Backends.ask_status(uri)
        return _known_slots[uri][1]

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
