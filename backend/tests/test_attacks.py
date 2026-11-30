""" Malicious solutions: they try to exhaust the compiler, the processes, the memory, or the disk,
to outlive their test case, to read what they should not, to escape the isolation of the container,
or to cheat the measures of the backend. Each one must end with a controlled verdict in bounded
time, without leaving containers (the judge fixture checks it), and the backend must judge the
next submission. Code is generated when the tests run """
import concurrent.futures
import textwrap
import time

import pytest
import vyg

import execution

# Seconds that a compile bomb may last: the compile limit and the commands around it
BOMB_SECONDS = 15

def macro_bomb() -> str:
    """ Return C code whose preprocessor expands a macro 2**40 times """
    macros = ''.join(f'#define X{index}(x) X{index - 1}(X{index - 1}(x))\n'
        for index in range(1, 41))
    return f'#define X0(x) x x\n{macros}X40(int a;)\nint main(void) {{ return 0; }}\n'

CONSTEXPR_LOOP = '''constexpr long spin() {
  long sum = 0;
  for (long i = 0; i < 200000; ++i) {
    for (long j = 0; j < 200000; ++j) {
      sum += i ^ j;
    }
  }
  return sum;
}

constexpr long value = spin();

int main() {
  return value == 0;
}
'''

@pytest.mark.parametrize('language, code, message', [
    ('C', macro_bomb(), 'Compilation failed'),
    ('C', '#include "/dev/zero"\nint main(void) { return 0; }\n', 'Compilation failed'),
    ('C', 'static char huge[1 << 30] = {1};\nint main(void) { return huge[0] - 1; }\n',
        'Compilation failed'),
    ('C++', CONSTEXPR_LOOP, 'Compilation took more than 2 seconds'),
    ('Python', 'x = ' + '(' * 5000 + '1' + ')' * 5000 + '\n', 'Compilation failed'),
], ids=['macro expansion', 'endless include', 'huge object', 'compile-time loop', 'deep nesting'])
def test_compile_bombs(judge, language:str, code:str, message:str):
    """ A solution that makes the compiler use too much time, memory, or disk is stopped by the
    limits of the container. gcc tells when its compiler was killed """
    start = time.monotonic()
    result = judge(code, language, tests=[{'stdout': 'ok'}])
    assert (result.status, result.message, result.results) == (vyg.Status.COMPILER_ERROR,
        message, [])
    assert time.monotonic() - start < BOMB_SECONDS

def test_module_cannot_replace_syntax_check(judge):
    """ A file named py_compile.py in a Python solution does not replace the syntax check """
    files = {'solution.py': 'print("ok"\n', 'py_compile.py': 'import sys\nsys.exit(0)\n'}
    result = judge(files, 'Python', tests=[{'stdout': 'ok'}])
    assert (result.status, result.message) == (vyg.Status.COMPILER_ERROR, 'Compilation failed')

HELLO = '#include <stdio.h>\n\nint main(void) {\n  puts("ok");\n  return 0;\n}\n'

def test_fork_bomb(judge):
    """ The processes of a fork bomb are bounded by the container and killed at the time limit,
    and the backend judges the next submission """
    code = '#include <unistd.h>\n\nint main(void) {\n  for (;;) {\n    fork();\n  }\n}\n'
    result = judge(code, maxDuration=2)
    assert (result.status, result.results[0].message) == (vyg.Status.TIMEOUT,
        'Time limit exceeded')
    assert judge(HELLO, tests=[{'stdout': 'ok'}]).status == vyg.Status.PASSED

def test_memory_bomb(judge):
    """ A solution that takes all the memory of the container is killed before its time limit,
    which is a runtime error, not a timeout """
    code = ('#include <stdlib.h>\n#include <string.h>\n\nint main(void) {\n  for (;;) {\n'
        '    char* block = malloc(1 << 20);\n    memset(block, 1, 1 << 20);\n  }\n}\n')
    result = judge(code, maxDuration=10)
    assert (result.status, result.results[0].message) == (vyg.Status.RUNTIME_ERROR,
        'Exit code 137')
    assert judge(HELLO, tests=[{'stdout': 'ok'}]).status == vyg.Status.PASSED

# Writes 100 MiB to the file of its argument, and tells whether it was limited
DISK_FILLER = '''#include <signal.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char* argv[]) {
  signal(SIGXFSZ, SIG_IGN);
  FILE* file = fopen(argv[1], "wb");
  static char block[1 << 20];
  memset(block, 'x', sizeof block);
  for (int mib = 0; mib < 100; ++mib) {
    if (fwrite(block, 1, sizeof block, file) != sizeof block || fflush(file) != 0) {
      puts("limited");
      return 0;
    }
  }
  puts("written");
  return 0;
}
'''

@pytest.mark.parametrize('path', ['big.bin', '/tmp/big.bin'])
def test_disk_filler(judge, path:str):
    """ Files in the working directory and in /tmp cannot exceed the limits of the container """
    result = judge(DISK_FILLER, tests=[{'args': path, 'stdout': 'limited'}])
    assert result.status == vyg.Status.PASSED

def test_child_keeps_output_open(judge):
    """ A child process in its own session that keeps the output open does not keep the backend
    waiting, and it is killed """
    code = ('#include <stdio.h>\n#include <unistd.h>\n\nint main(void) {\n  if (fork() == 0) {\n'
        '    setsid();\n    sleep(100);\n    return 0;\n  }\n  puts("ok");\n  return 0;\n}\n')
    start = time.monotonic()
    result = judge(code, tests=[{'stdout': 'ok'}], maxDuration=1)
    assert result.status == vyg.Status.PASSED
    assert time.monotonic() - start < 1 + execution.KILL_GRACE + execution.HANG_GRACE + 5

# The first test case leaves a process that writes a file later; the second one tells whether it
# finds that file
DAEMON = textwrap.dedent('''\
    import os
    import sys
    import time

    if sys.argv[1] == 'start':
        if os.fork() == 0:
            os.setsid()
            for descriptor in range(3):
                os.close(descriptor)
            time.sleep(1)
            with open('intruder.txt', 'w', encoding='utf-8') as file:
                file.write('intruder')
            sys.exit(0)
        print('started')
    else:
        time.sleep(2)
        print('intruder' if os.path.exists('intruder.txt') else 'clean')
    ''')

def test_background_process_is_killed(judge):
    """ Processes left by a test case are killed before the next one runs """
    result = judge(DAEMON, 'Python', tests=[{'args': 'start', 'stdout': 'started'},
        {'args': 'check', 'stdout': 'clean'}], maxDuration=5)
    assert [test.stdout for test in result.results] == ['started', 'clean']

def test_inputs_of_next_test_cases_are_not_readable(judge):
    """ The input of a test case is copied just before it runs """
    code = 'import glob\n\nprint(" ".join(sorted(glob.glob("input*.txt"))))\n'
    result = judge(code, 'Python', tests=[{'stdin': 'a'}, {'stdin': 'b'}, {'stdin': 'c'}])
    assert [test.stdout for test in result.results] == ['input001.txt',
        'input001.txt input002.txt', 'input001.txt input002.txt input003.txt']

# Reports the identity, capabilities, network, and limits of its process in the container
ISOLATION = textwrap.dedent('''\
    import os
    import resource
    import socket

    def status(name):
        with open('/proc/self/status', encoding='ascii') as file:
            return next(line.split()[1] for line in file if line.startswith(name + ':'))

    def read(path):
        with open(path, encoding='ascii') as file:
            return file.read().strip()

    def network():
        try:
            socket.create_connection(('1.1.1.1', 53), timeout=1).close()
            return 'connected'
        except OSError:
            return 'none'

    tmp = os.statvfs('/tmp')
    print('uid', os.getuid())
    print('CapEff', status('CapEff'))
    print('CapBnd', status('CapBnd'))
    print('NoNewPrivs', status('NoNewPrivs'))
    print('network', network())
    print('pids', read('/sys/fs/cgroup/pids.max'))
    print('memory', read('/sys/fs/cgroup/memory.max'))
    print('swap', read('/sys/fs/cgroup/memory.swap.max'))
    print('cpus', read('/sys/fs/cgroup/cpu.max').replace(' ', '/'))
    print('fsize', resource.getrlimit(resource.RLIMIT_FSIZE)[1])
    print('nofile', resource.getrlimit(resource.RLIMIT_NOFILE)[1])
    print('core', resource.getrlimit(resource.RLIMIT_CORE)[1])
    print('tmp', tmp.f_blocks * tmp.f_frsize)
    print('docker', os.path.exists('/var/run/docker.sock'))
    print('LANG', os.environ.get('LANG'))
    print('gdb_readable', os.access('/usr/bin/gdb', os.R_OK))
    ''')

def test_isolation(judge):
    """ The solution runs as the student, without capabilities, network, or the socket of Docker,
    with the limits of the container, the UTF-8 locale of the image, and gdb execute-only. The
    values come from execution.py and engine/Dockerfile, so a change that removes a restriction or
    the locale fails here (the limits are read from cgroup v2) """
    result = judge(ISOLATION, 'Python', tests=[{'custom': True}])
    report = dict(line.split(' ', 1) for line in result.results[0].stdout.splitlines())
    memory = int(execution.CONTAINER_MEMORY.rstrip('m')) * 1024 * 1024
    assert report == {
        'uid': str(execution.STUDENT_UID), 'CapEff': '0' * 16, 'CapBnd': '0' * 16,
        'NoNewPrivs': '1', 'network': 'none', 'pids': str(execution.CONTAINER_PIDS),
        'memory': str(memory), 'swap': '0', 'cpus': f'{execution.CONTAINER_CPUS * 100000}/100000',
        'fsize': str(execution.CONTAINER_FILE_BYTES),
        'nofile': str(execution.CONTAINER_OPEN_FILES), 'core': '0',
        'tmp': str(int(execution.CONTAINER_TMP_SIZE.rstrip('m')) * 1024 * 1024),
        'docker': 'False',
        'LANG': 'C.UTF-8',
        'gdb_readable': 'False',
    }

def test_concurrent_submissions(judge, client):
    """ Several submissions run at the same time, as the workers of gunicorn do, and the count of
    running jobs returns to 0 """
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: judge(HELLO, tests=[{'stdout': 'ok'}]), range(4)))
    assert [result.status for result in results] == [vyg.Status.PASSED] * 4
    assert client.get('/status').get_json()['jobs'] == 0

# Replaces the statistics that /usr/bin/time writes about the program with the given text, after
# using half a second of CPU and taking the memory of the bytes of its argument
FORGE_STATISTICS = textwrap.dedent('''\
    import os
    import sys
    import time

    memory = bytearray(int(sys.argv[1]))
    start = time.process_time()
    while time.process_time() - start < 0.5:
        pass
    os.remove('vyg_time.txt')
    with open('vyg_time.txt', 'w', encoding='ascii') as file:
        file.write(sys.argv[2])
    ''')

def test_statistics_cannot_be_forged(judge):
    """ A solution that writes the statistics of /usr/bin/time cannot pass for slower than it
    was, e.g. to reach minDuration, because its wall time is at most the one that the backend
    measured, nor change its CPU time, which comes from the cgroup of the container """
    forged = 'User time (seconds): 0.00\nElapsed (wall clock) time (h:mm:ss or m:ss): 0:05.00\n'
    result = judge(FORGE_STATISTICS, 'Python', tests=[{'args': f"0 '{forged}'"}],
        minDuration=3, maxDuration=10)
    test = result.results[0]
    assert (result.status, test.message) == (vyg.Status.TIMEOUT, 'Execution faster than expected')
    assert test.wallTime < 3 and test.cpuTime >= 0.4

@pytest.mark.xfail(reason='The memory is measured by /usr/bin/time, whose file the solution can '
    'write; the cgroup of the container has only the peak of the whole container')
def test_memory_cannot_be_forged(judge):
    """ A solution cannot report less memory than it used """
    forged = 'Maximum resident set size (kbytes): 1\n'
    result = judge(FORGE_STATISTICS, 'Python', tests=[{'args': f"{64 << 20} '{forged}'"}])
    assert result.results[0].memory >= 64 << 20

def test_thread_count_cannot_be_forged(judge):
    """ A solution without threads cannot pass for one with threads by writing what gdb writes
    when it runs under gdb (its process is traced): neither on its own output, nor on the output
    of gdb, which it could open through /proc if gdb were readable """
    code = textwrap.dedent('''\
        LINES = ''.join(f'[New Thread 0x{thread} (LWP {thread})]\\n' for thread in range(3))
        with open('/proc/self/status', encoding='ascii') as file:
            tracer = next(line.split()[1] for line in file if line.startswith('TracerPid:'))
        if tracer != '0':
            print(LINES, end='')
            for descriptor in (1, 2):
                try:
                    with open(f'/proc/{tracer}/fd/{descriptor}', 'w', encoding='ascii') as out:
                        out.write(LINES)
                except OSError:
                    pass
        print('ok')
        ''')
    result = judge(code, 'Python', tests=[{'stdout': 'ok'}], minThreads=3)
    assert (result.status, result.results[0].threadCount) == (vyg.Status.RUNTIME_ERROR, 0)
