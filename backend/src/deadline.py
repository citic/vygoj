""" The deadline of a submission, when its total time limit expires """
import contextlib
import logging
import math
import threading
import time
import vyg

from errors import FailedSolution
from submission import MIN_DURATION

logger = logging.getLogger(__name__)

# Test cases do not start after the max_total_duration of the submission, and the running one is cut
# at that time. The container is killed if the submission lasts this many seconds more, enough to
# stop the last commands. It must be shorter than BACKEND_GRACE in frontend/src/limits.py
DEADLINE_GRACE = 20 # seconds

class Deadline:
    """ The moment when the total time of a submission expires. Its commands get the time left
        until then, its test cases do not start after it, and a watchdog stops it if it lasts
        DEADLINE_GRACE seconds more, whatever the student code does """

    def __init__(self, seconds:float):
        """ A deadline seconds after start() """
        # Seconds for the whole submission
        self.seconds = seconds
        # The time.monotonic() when the time expires, from start()
        self.moment = math.inf
        # True if the watchdog expired, e.g. it killed the container
        self.expired = False

    def start(self):
        """ Start counting the time of the submission """
        self.moment = time.monotonic() + self.seconds

    def time_left(self, limit:float) -> float:
        """ Return the limit in seconds for a command, cut to the time left until the deadline """
        # timeout needs a positive limit. A command started at the deadline ends at once
        return max(min(limit, self.moment - time.monotonic()), MIN_DURATION)

    def check(self, result:vyg.ExecutionResult, pending:int):
        """ Stop the submission with a TIMEOUT in its result if its total time is over. pending:
            test cases not run yet """
        if time.monotonic() < self.moment:
            return
        message = f'Total time limit exceeded ({self.seconds:g} s)'
        if pending:
            message += f': {pending} test case{"s" if pending > 1 else ""} not run'
        raise FailedSolution(result, vyg.Status.TIMEOUT, message)

    @contextlib.contextmanager
    def watch(self, on_expire):
        """ Call on_expire(), e.g. to kill the container, if the with block lasts DEADLINE_GRACE
            seconds beyond the deadline. The watchdog stops when the block ends """
        watchdog = threading.Timer(self.moment - time.monotonic() + DEADLINE_GRACE, self._expire,
                (on_expire,))
        watchdog.daemon = True
        watchdog.start()
        try:
            yield
        finally:
            watchdog.cancel()

    def _expire(self, on_expire):
        """ Called by the watchdog when the submission lasts too long """
        self.expired = True
        logger.warning('Submission exceeded %s seconds, killing its container',
                self.seconds + DEADLINE_GRACE)
        on_expire()
