""" The thread that takes the samples of the backends (backend_samples.py). Each gunicorn worker has
one, from its first request, and the database decides which of them takes each sample, so the
samples go on while any worker lives. See "Samples of the backends" in design/readme.adoc """
import threading

from flask import current_app as app

from backend_samples import DOWN_SAMPLE_INTERVAL, BackendSample

# Seconds between the samples asked by the runs that could not reach a backend: many runs may find
# it down at once
URGENT_INTERVAL = 1
# Seconds that the thread waits at least, e.g. while another worker takes the sample, and after an
# error, e.g. the database does not answer
MIN_WAIT = 1
ERROR_WAIT = 10

class BackendSampler:
    """ The thread of this worker """
    _thread = None
    _start_lock = threading.Lock()
    # Set when a run could not reach a backend, to take a sample now
    _wake = threading.Event()

    @classmethod
    def start(cls, flask_app):
        """ Start the thread of this process, if it is not running. It takes the first sample at
        once, if there is no recent one. It ends with the process """
        if cls._thread:
            return
        with cls._start_lock:
            if not cls._thread:
                cls._thread = threading.Thread(target=cls.run, args=(flask_app,),
                    name='backend-sampler', daemon=True)
                cls._thread.start()

    @classmethod
    def run(cls, flask_app):
        """ Take the samples when they are due, or a run asks for one, until the process ends """
        urgent = False
        while True:
            with flask_app.app_context():
                wait = cls.turn(urgent)
            urgent = cls._wake.wait(wait)
            cls._wake.clear()

    @staticmethod
    def turn(urgent: bool) -> float:
        """ Take a sample if it is due, or urgent, unless another worker does it. Return the seconds
        until the next turn """
        try:
            if urgent:
                BackendSample.take(URGENT_INTERVAL)
            elif BackendSample.seconds_to_next() <= 0:
                # Another worker may have taken it since then
                BackendSample.take(DOWN_SAMPLE_INTERVAL)
            return max(BackendSample.seconds_to_next(), MIN_WAIT)
        except Exception: # pylint: disable=broad-exception-caught
            # Any error, e.g. of the database, would end the thread, and with it the samples
            app.logger.exception('The sample of the backends failed')
            return ERROR_WAIT

    @classmethod
    def report_down(cls, uri: str):
        """ Tell that a run could not reach the backend at the URI: it is down for every worker
        until the next sample, which is taken now """
        BackendSample.mark_down(uri)
        cls._wake.set()
