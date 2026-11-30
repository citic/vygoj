""" The CPU time of the test cases of a submission, from the statistics of the cgroup of its
container """
import re

# Statistics of CPU of the cgroup (v2) of a container: the microseconds that all its processes have
# used. The kernel writes them, and the file system of the cgroup is read only in containers
CPU_STAT_FILE = '/sys/fs/cgroup/cpu.stat'
CPU_USAGE_PATTERN = re.compile(r'^usage_usec (\d+)$', re.MULTILINE)

class CpuMeter:
    """ Measures the CPU time of the test cases of a submission with the statistics of the cgroup
        (v2) of its container, which the kernel writes and containers only read, unlike the file
        of /usr/bin/time. A test case also counts the CPU of the commands that run and measure it
        (about 25 ms: docker exec, bash, timeout, /usr/bin/time, kill), which is subtracted """

    def __init__(self):
        """ A meter without statistics yet """
        # Microseconds of CPU that the container had used at the last read, or None if its cgroup
        # has no statistics of CPU, e.g. in a host with cgroup v1
        self.usage:int = None
        # Microseconds of CPU of the commands around a test case, measured with an empty program
        self.overhead = 0

    def read(self, cpu_stat:str) -> int:
        """ Return the microseconds of CPU that the container used since the last read, from its
            statistics, and keep them for the next one. None without the statistics of both """
        match = CPU_USAGE_PATTERN.search(cpu_stat)
        usage = int(match.group(1)) if match else None
        used = usage - self.usage if usage is not None and self.usage is not None else None
        self.usage = usage
        return used

    def test_case_seconds(self, cpu_stat:str) -> float:
        """ Return the seconds of CPU that the test case that ran since the last read used, without
            the overhead, or 0 without statistics """
        used = self.read(cpu_stat)
        return round(max(used - self.overhead, 0) / 1e6, 3) if used is not None else 0.0
