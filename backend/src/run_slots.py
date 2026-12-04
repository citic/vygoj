""" The runs that a backend judges at the same time. Each one holds a slot while it is judged: a
lock file in data/slots/ (flock), shared by all the gunicorn workers of the backend and their
threads. A run that finds every slot taken is rejected at once (HTTP 503), so it never waits in the
queue of a busy worker, and the frontend tries another backend. See "Slots of runs" in
design/readme.adoc """
import contextlib
import fcntl
import logging
import os
import time

logger = logging.getLogger(__name__)

# Folder of the lock files of the slots, next to the run log. Each backend has a folder of its own:
# two backends started from the same clone would share their slots
SLOTS_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data',
    'slots')
# Runs that the backend judges at the same time, if the environment does not tell: the make rules
# that run the server pass RUNS of the Makefile in VYGOJ_RUNS
DEFAULT_RUNS = 8
# Largest number of slots, far beyond what a computer runs: each run may use 2 CPUs and 512 MiB of
# memory (container.py)
MAX_RUNS = 1024
# Seconds to wait before looking for a free slot again. /status tests each slot for a moment, so a
# run that found none may have met it in the only free one
RETRY_DELAY = 0.05 # seconds
# Exit status of the backend when VYGOJ_RUNS is not valid. gunicorn stops on 4 (its APP_LOAD_ERROR)
# instead of restarting the workers forever
INVALID_RUNS_STATUS = 4

def runs_from_environment() -> int:
    """ Return the number of slots in VYGOJ_RUNS, or DEFAULT_RUNS if it is not set. Exit with
        INVALID_RUNS_STATUS if it is not an integer from 1 to MAX_RUNS """
    value = os.environ.get('VYGOJ_RUNS', str(DEFAULT_RUNS)).strip()
    # Only digits 0-9, few enough for int() to be quick
    if not (value.isascii() and value.isdecimal() and len(value) <= len(str(MAX_RUNS))
            and 1 <= int(value) <= MAX_RUNS):
        logger.critical('VYGOJ_RUNS (RUNS in the Makefile) must be an integer from 1 to %d',
                MAX_RUNS)
        raise SystemExit(INVALID_RUNS_STATUS)
    return int(value)

class RunSlots:
    """ The slots of the runs of the backend. The locks of flock belong to an open file, not to a
        process, so two threads of a worker exclude each other as two workers do, and the system
        releases the slot of a worker that dies """
    # Number of slots, the runs that the backend judges at the same time
    count = runs_from_environment()

    @staticmethod
    @contextlib.contextmanager
    def take():
        """ Take a free slot for the with block, and release it when the block ends. The block
            receives True if it took one, or False if all of them were taken """
        descriptor = RunSlots._lock_free_slot()
        if descriptor is None:
            time.sleep(RETRY_DELAY)
            descriptor = RunSlots._lock_free_slot()
        try:
            yield descriptor is not None
        finally:
            if descriptor is not None:
                # Closing the file releases its lock
                os.close(descriptor)

    @staticmethod
    def taken() -> int:
        """ Return how many slots are taken now, by any worker """
        taken = 0
        for index in range(RunSlots.count):
            descriptor = RunSlots._open(index)
            try:
                # A shared lock is refused only while a run holds the slot
                fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                taken += 1
            finally:
                os.close(descriptor)
        return taken

    @staticmethod
    def _lock_free_slot():
        """ Return the descriptor of the lock file of a free slot, locked, or None if all of them
            are taken """
        for index in range(RunSlots.count):
            descriptor = RunSlots._open(index)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return descriptor
            except OSError as error:
                os.close(descriptor)
                # BlockingIOError: another run holds the slot. Other errors are not expected
                if not isinstance(error, BlockingIOError):
                    raise
        return None

    @staticmethod
    def _open(index:int) -> int:
        """ Open the lock file of the slot at index, created if it does not exist, readable only by
            the user of the backend """
        os.makedirs(SLOTS_FOLDER, mode=0o700, exist_ok=True)
        return os.open(os.path.join(SLOTS_FOLDER, f'slot{index:04}.lock'), os.O_RDWR | os.O_CREAT,
                0o600)
