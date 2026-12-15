""" The statistics of the test cases run in the container: wall time, memory, and CPU time """
import logging
import re
import vyg

from container import Container
from cpu_meter import CPU_STAT_FILE, CpuMeter

logger = logging.getLogger(__name__)

# Seconds to read the statistics in the container
STATS_TIMEOUT = 2 # seconds
# File where /usr/bin/time writes the statistics of a test case run. The solution runs as the same
# user, so it may write the file: its wall time is checked, and its memory is only informative
TIME_FILE = 'vyg_time.txt'
# Command that measures the solution in each test case, before timeout and the solution
TIME_PREFIX = ['/usr/bin/time', '-v', '-o', TIME_FILE]
# Lines of `/usr/bin/time -v` with the statistics sent to the frontend. The elapsed time is written
# as h:mm:ss or m:ss with decimals, e.g: 0:01.25
WALL_TIME_PATTERN = re.compile(
        r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (?:(\d+):)?(\d+):(\d+(?:\.\d+)?)')
MEMORY_PATTERN = re.compile(r'Maximum resident set size \(kbytes\): (\d+)')
# Writes the CPU statistics on the standard output and the file of /usr/bin/time on the standard
# error, so what the solution writes in the file cannot pass for the statistics of the cgroup
STATS_SCRIPT = f'cat {CPU_STAT_FILE}; exec cat {TIME_FILE} >&2'

class TestCaseMeter:
    """ Measures the test cases that run in a container, prefixed with TIME_PREFIX: the wall time
        and the maximum memory that /usr/bin/time wrote, and the CPU time (all threads added up)
        that the cgroup of the container counted while the test case ran """
    # Not a test class of pytest, despite its name
    __test__ = False

    def __init__(self, container:Container):
        """ A meter of the test cases that run in the container """
        self.container = container
        # The CPU time of the test cases
        self.cpu = CpuMeter()

    def calibrate(self):
        """ Start measuring the CPU of the test cases: measure the CPU of the commands around a test
            case, running an empty program as one, which is subtracted from each test case """
        self.cpu.read(self._read_cpu_stat())
        if self.cpu.usage is None:
            logger.warning('No CPU statistics in %s of the container (cgroup v2), so CPU times '
                    'are 0', CPU_STAT_FILE)
            return
        self.container.run(['true'], STATS_TIMEOUT, '/dev/null', TIME_PREFIX)
        self.container.kill_processes()
        cpu_stat, _, _ = self.container.run(['bash', '-c', STATS_SCRIPT], STATS_TIMEOUT)
        self.cpu.overhead = self.cpu.read(cpu_stat) or 0

    def measure(self, test_result:vyg.TestCaseResult, elapsed:float):
        """ Fetch the statistics of the test case that just ran, whose command the backend measured
            in elapsed seconds. The solution may write the file of /usr/bin/time, so its wall time
            is at most elapsed (it cannot pass for slower), and its memory is only informative """
        cpu_stat, time_output, _ = self.container.run(['bash', '-c', STATS_SCRIPT], STATS_TIMEOUT)
        match = WALL_TIME_PATTERN.search(time_output)
        if match:
            hours, minutes, seconds = match.groups()
            wall_time = int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds)
        else:
            wall_time = 0.0
        # The backend measures some milliseconds more than /usr/bin/time, which starts later
        test_result.wall_time = min(wall_time, round(elapsed, 2))
        test_result.cpu_time = self.cpu.test_case_seconds(cpu_stat)
        # /usr/bin/time reports kibibytes, the frontend expects bytes
        test_result.memory = int(TestCaseMeter._parse_stat(MEMORY_PATTERN, time_output)) * 1024

    def skip(self):
        """ Leave out of the next test case the CPU used since the last one, e.g. by gdb and its
            run of the solution when it counts the threads """
        self.cpu.read(self._read_cpu_stat())

    def _read_cpu_stat(self) -> str:
        """ Return the statistics of CPU of the cgroup of the container """
        cpu_stat, _, _ = self.container.run(['cat', CPU_STAT_FILE], STATS_TIMEOUT)
        return cpu_stat

    @staticmethod
    def _parse_stat(pattern:re.Pattern, time_output:str) -> float:
        """ Return the number captured by pattern in the output of /usr/bin/time, or 0 """
        match = pattern.search(time_output)
        return float(match.group(1)) if match else 0.0
