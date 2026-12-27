""" The load of the computer of the backend, for its status: the processors and the memory that all
its processes use, not only the solutions, since the others also slow them down """
import logging

import psutil

logger = logging.getLogger(__name__)

def machine_load() -> dict:
    """ Return the seconds that the processors have worked (cpu_busy) and all their seconds
        (cpu_total) since the computer started, added over its processors, and the bytes of memory
        that are used (memory_used) and that it has (memory_total). The two first ones only grow, so
        whoever asks computes the use of the processors between two answers, without this process
        measuring it meanwhile. It is empty if the system does not tell them, so the status is
        answered anyway """
    try:
        times = psutil.cpu_times()
        memory = psutil.virtual_memory()
    except (OSError, RuntimeError, psutil.Error) as error:
        logger.warning('the load of the computer could not be read: %s', error)
        return {}
    # Linux counts the time of the virtual machines (guest) in the one of the users too, and tells
    # the time that a processor waited for a disk (iowait) apart from the idle one
    total = sum(times) - getattr(times, 'guest', 0) - getattr(times, 'guest_nice', 0)
    idle = times.idle + getattr(times, 'iowait', 0)
    return {'cpu_busy': round(total - idle, 2), 'cpu_total': round(total, 2),
        'memory_used': memory.total - memory.available, 'memory_total': memory.total}
