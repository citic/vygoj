""" The marker of a running frontend: DATA_FOLDER/running.json, which gunicorn writes when it
listens (when_ready of gunicorn_conf.py), with the time of the start, and keeps locked with flock
while it runs; a stop in order removes it (on_exit). The system releases the lock when the process
ends, also when it is killed, so a marker without its lock tells that the frontend did not stop in
order: manage.py check-backends takes it at the next start, and reports it to the administrators
(reports.py). The lock also keeps a check made while the server runs (make backends-check) from
taking its marker. The debug server writes no marker """
import fcntl
import json
import os

import vyg

# File of the marker in DATA_FOLDER, the bytes of the largest one that is read, and the characters
# of its time that are kept: the file may have been cut, or edited by hand
MARKER_FILE = 'running.json'
MAX_MARKER_BYTES = 2**12
MAX_TIME_LENGTH = 32


class ServerMarker:
    """ The marker of the frontend that runs with a data folder """

    def __init__(self, data_folder: str):
        """ The marker of the data folder, not written by this process yet """
        self.path = os.path.join(data_folder, MARKER_FILE)
        # Descriptor of the marker while this process holds its lock
        self.descriptor = None

    def write(self, time: str) -> bool:
        """ Write the time of the start to the marker, and lock it until remove(). Return False,
        without writing it, if another server holds it. Raise OSError if it cannot be written """
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        # Not truncated before its lock, which another server may hold
        descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.ftruncate(descriptor, 0)
            os.write(descriptor, json.dumps({'time': time}).encode())
        except OSError as error:
            os.close(descriptor)
            if isinstance(error, BlockingIOError):
                return False
            raise
        self.descriptor = descriptor
        return True

    def remove(self):
        """ Remove the marker that this process wrote, when the server stops in order """
        if self.descriptor is None:
            return
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass
        finally:
            os.close(self.descriptor)
            self.descriptor = None

    def take(self) -> dict | None:
        """ Return the marker that no server holds, and remove it: the start of a frontend that did
        not stop in order, {'time': the time of the start, or ''}. Return None without a marker, or
        with the one of a server that runs. Raise OSError if it cannot be read or removed """
        try:
            with open(self.path, 'rb') as file:
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return None
                content = file.read(MAX_MARKER_BYTES + 1)
                os.remove(self.path)
        except FileNotFoundError:
            return None
        return {'time': ServerMarker.start_time(content)}

    @staticmethod
    def start_time(content: bytes) -> str:
        """ Return the time of the start in the content of a marker, or '' if it is not valid, e.g.
        cut by a power failure while it was written """
        try:
            marker = vyg.from_json(content) if len(content) <= MAX_MARKER_BYTES else None
        except ValueError:
            marker = None
        time = marker.get('time') if isinstance(marker, dict) else None
        return time[:MAX_TIME_LENGTH] if isinstance(time, str) else ''
