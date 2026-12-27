""" The requests to the backends that judge the runs (BACKENDS in config.py): the runs, and their
status. What the frontend knows of them between requests, e.g. which ones answer and how many runs
they judge at the same time, is in the samples of their status (backend_samples.py). See "Load of
the backends" in design/readme.adoc """
import concurrent.futures
import contextvars

import requests
import urllib3
from flask import current_app as app

import vyg
from limits import BACKEND_CONNECT_TIMEOUT, BACKEND_STATUS_TIMEOUT

# Bytes of the largest status that the frontend reads. A status has less than a thousand
MAX_STATUS_BYTES = 64 * 1024
# Largest number of slots counted for a backend, as MAX_RUNS in backend/src/run_slots.py
MAX_BACKEND_SLOTS = 1024
# Largest number of the other fields of a status: the largest integer of the database (bigint)
MAX_STATUS_NUMBER = 2**63 - 1
# Characters of the version and the commit of a backend that are kept: its status is untrusted
MAX_VERSION_LENGTH = 64
# Backends that are asked for their status at the same time
MAX_STATUS_THREADS = 32

class Backends:
    """ The backends of BACKENDS in config.py """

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
        one """
        status = None
        try:
            with requests.get(f'{uri}/status', timeout=(BACKEND_CONNECT_TIMEOUT,
                    BACKEND_STATUS_TIMEOUT), stream=True) as response:
                response.raise_for_status()
                status = vyg.from_json(read_bounded(response, MAX_STATUS_BYTES))
        except (requests.exceptions.RequestException, ValueError) as error:
            # A stopped backend is expected, and it is asked again and again, so a line without the
            # traceback. The error has the internal address of the backend: logged, not shown
            app.logger.warning('could not get the status of the backend: %s', error)
        return status if isinstance(status, dict) else None

    @staticmethod
    def ask_all(uris: list) -> list:
        """ Return the status of the backend at each URI (ask_status()), in their order. They are
        asked at the same time, so the ones that are down do not delay the others """
        with concurrent.futures.ThreadPoolExecutor(min(len(uris), MAX_STATUS_THREADS)) as pool:
            # Each thread runs in a copy of this context, where Flask keeps the current app
            futures = [pool.submit(contextvars.copy_context().run, Backends.ask_status, uri)
                for uri in uris]
            return [future.result() for future in futures]

def status_text(status: dict | None, field: str) -> str:
    """ Return the text of the field of the status of a backend, e.g. its version, or an empty one
    if it has none, or one with characters that cannot be shown nor stored, e.g. a null """
    value = status.get(field) if status else None
    return value[:MAX_VERSION_LENGTH] if isinstance(value, str) and value.isprintable() else ''

def status_count(status: dict | None, field: str) -> int:
    """ Return the number of runs in the field of the status of a backend (its jobs or slots), or 0
    if it is not an integer from 0 to MAX_BACKEND_SLOTS """
    value = status_number(status, field, MAX_BACKEND_SLOTS)
    return value if isinstance(value, int) else 0

def status_number(status: dict | None, field: str, largest: int = MAX_STATUS_NUMBER):
    """ Return the number in the field of the status of a backend, or None if it is not a number
    from 0 to the largest one """
    value = status.get(field) if status else None
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    # NaN is not in any range
    return value if is_number and 0 <= value <= largest else None

def read_bounded(response: requests.Response, limit: int) -> bytes:
    """ Return the body of the streamed response, or raise RequestException if it has more than
    limit bytes, so a backend cannot exhaust the memory of the frontend """
    body = bytearray()
    for chunk in response.iter_content(2**16):
        body += chunk
        if len(body) > limit:
            raise requests.exceptions.RequestException(f'answer larger than {limit} bytes')
    return bytes(body)
