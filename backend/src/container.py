""" The disposable container of the engine image, where the solution of a submission compiles and
runs isolated from the host """
import io
import logging
import tarfile
import threading
import docker

from bounded_output import MAX_OUTPUT_BYTES, BoundedOutput
from settings import config
from submission import THREAD_PROOF_EXTRA

logger = logging.getLogger(__name__)

# Image built by the Makefile of the engine/ subfolder (IMAGE=vygoj-engine). Change both together
IMAGE = 'vygoj-engine'
# Unprivileged user of the engine image and its numeric id (useradd -u in engine/Dockerfile)
STUDENT_USER = 'student'
STUDENT_UID = 1000
# Working directory of the student inside the container, where solution and inputs are copied
WORKDIR = '/home/student'
# Seconds between the SIGTERM and the SIGKILL sent by `timeout` to a command that does not end
KILL_GRACE = 1 # seconds
# Extra seconds a command may last after its timeout before the backend kills all student processes
# in the container. Background processes may keep the output pipe open after `timeout` ends
HANG_GRACE = 3 # seconds
# Read timeout for each call to the Docker API, longer than any command run in the container: the
# longest test case (MAX_RUN_DURATION of config.py) and its count of threads, or a compilation
DOCKER_TIMEOUT = (config['MAX_RUN_DURATION'] + THREAD_PROOF_EXTRA + KILL_GRACE + HANG_GRACE
    + 10) # seconds

# Resource limits of the container. Threads count as processes in pids_limit
CONTAINER_MEMORY = '512m'
CONTAINER_PIDS = 512
CONTAINER_CPUS = 2
# Maximum size of any file written in the container (ulimit -f), and of open files (ulimit -n)
CONTAINER_FILE_BYTES = 64 * 1024 * 1024
CONTAINER_OPEN_FILES = 4096
# Size of the /tmp file system, kept in memory and counted in CONTAINER_MEMORY
CONTAINER_TMP_SIZE = '64m'
# Label that identifies the containers created by the backend, e.g. to remove leaked ones with
# docker rm -f $(docker ps -aq --filter label=vygoj=engine)
CONTAINER_LABELS = {'vygoj': 'engine'}
# Exit status of the backend when Docker is not available. gunicorn stops on 4 (its APP_LOAD_ERROR)
# instead of restarting the workers forever, and the Flask reloader would restart on 3
DOCKER_UNAVAILABLE_STATUS = 4

# Runs "${@:2}" with its stdin read from the file "$1". Arguments are passed as positional
# parameters, never pasted into the script, so their content cannot inject shell commands
STDIN_SCRIPT = 'exec "${@:2}" < "$1"'
# Exit status of `timeout` when the command lasted longer than the limit, and when it also had to
# kill the command with SIGKILL because it ignored SIGTERM (128 + 9)
TIMEOUT_EXIT_CODE = 124
KILLED_EXIT_CODE = 137

# Docker is a server, we need a client to use it. from_env() creates a client that connects to the
# server using the default socket or configuration in your environment variables. from_env() gives
# you access to the same client when you run the `docker` command in your shell. The timeout
# bounds each API call, so a stuck container cannot block a backend worker forever.
# Doc: https://docker-py.readthedocs.io/en/stable/client.html
try:
    docker_client = docker.from_env(timeout=DOCKER_TIMEOUT)
except docker.errors.DockerException as docker_error:
    # Without Docker no solution can run, so the backend stops with a message instead of a
    # traceback
    logger.critical('Docker server not available: %s', docker_error)
    raise SystemExit(DOCKER_UNAVAILABLE_STATUS) from None

class Container:
    """ A Docker container of the engine image, restricted to run untrusted code as the student. It
        lives while a submission runs: a with block creates it, and removes it when the block ends,
        even on errors, so containers do not pile up on the host. Every command runs in it through
        run(), with a timeout and bounded outputs """

    def __init__(self):
        """ A container not created yet """
        # The container in Docker, None until create() and after remove()
        self.docker_container:docker.models.containers.Container = None

    def __enter__(self) -> 'Container':
        """ Create the container for the with block """
        self.create()
        return self

    def __exit__(self, *exc_info):
        """ Remove the container when the with block ends, even on errors """
        self.remove()

    def create(self):
        """ Create and start the container in Docker """
        # Create a container and run it but do not wait until it finishes to run the command, the
        # detach=True argument returns immediately. We run 'sleep infinity' to be sure the
        # command will last forever and keep the container running, but not consuming resources.
        # We will use the container to compile the student solution and run against all the test
        # cases defined in the Problem. Therefore, we need to run several other commands in the
        # container. This may be not the best approach, but it provides a good balance between
        # security and efficiency. After the student solution is run against all test cases, the
        # container is removed by the remove() method. Many of provided arguments are used to
        # constraint the container in order to run unsafe code coming from users. The sanitizers,
        # gdb, and valgrind work with these restrictions and the default seccomp profile.
        # Doc: https://docker-py.readthedocs.io/en/stable/containers.html
        # TODO(jhc): Run for the amount of seconds indicated by the problem or default for language
        # TODO(jhc): Limit memory from the Problem configuration
        # TODO(jhc): Make the root file system read-only. put_archive() cannot write to a tmpfs, so
        # the files would need another way in, e.g. a size-limited volume
        self.docker_container = docker_client.containers.run(
            image=IMAGE,
            # Do not wait until the command finishes, just return the reference to the container
            detach=True,
            # A dummy command to keep the container alive. As PID 1 it ignores signals sent from
            # inside the container, so `kill -9 -1` removes student processes but not the container
            command=['sleep', 'infinity'],
            # Student solutions do not have root privileges. Never run with privileged=True, it
            # gives the container full access to the devices and kernel of the host
            user=STUDENT_USER,
            working_dir=WORKDIR,
            # Drop all Linux capabilities, and forbid regaining them through setuid binaries
            cap_drop=['ALL'],
            security_opt=['no-new-privileges:true'],
            # TODO(jhc): Support the distributed programming paradigm
            network_disabled=True,
            network_mode='none',
            # Bound memory (without swap), processes and threads (fork bombs), and CPU usage
            mem_limit=CONTAINER_MEMORY,
            memswap_limit=CONTAINER_MEMORY,
            pids_limit=CONTAINER_PIDS,
            nano_cpus=int(CONTAINER_CPUS * 1e9),
            # Bound file sizes and open files. Do not write core dumps
            ulimits=[
                docker.types.Ulimit(name='fsize', soft=CONTAINER_FILE_BYTES,
                        hard=CONTAINER_FILE_BYTES),
                docker.types.Ulimit(name='nofile', soft=CONTAINER_OPEN_FILES,
                        hard=CONTAINER_OPEN_FILES),
                docker.types.Ulimit(name='core', soft=0, hard=0),
            ],
            # /tmp lives in memory and is bounded, instead of growing in the host disk
            tmpfs={'/tmp': f'size={CONTAINER_TMP_SIZE}'},
            # Enable to run linux-perf without root privileges in current session
            #sysctls={'kernel.perf_event_paranoid': 1},
            labels=CONTAINER_LABELS)

    def kill(self):
        """ Kill the container, e.g. when the submission lasts too long. Its running command ends,
            and the following ones fail. Called by the watchdog of the deadline, in its thread """
        # remove() may clear the attribute meanwhile
        docker_container = self.docker_container
        if not docker_container:
            return
        try:
            docker_container.kill()
        except docker.errors.DockerException:
            logger.exception('Could not kill the container')

    def remove(self):
        """ Kill the container if it is running and destroy it """
        if self.docker_container:
            try:
                # Force kills the container immediately, instead of waiting the stop timeout
                self.docker_container.remove(force=True)
            except docker.errors.DockerException:
                logger.exception('Could not remove container %s', self.docker_container.id)
            self.docker_container = None

    def copy_files(self, files:dict):
        """ Copy the files, a dict {name: text} with names already checked, to the folder of the
            student in the container """
        # Docker copies files to a container from a tar file. It is built in memory with fixed file
        # names, owned by the student, so no chown is needed in the container
        mem_tar = io.BytesIO()
        with tarfile.open(fileobj=mem_tar, mode='w') as tar_file:
            for name, text in files.items():
                Container._add_to_tar(tar_file, name, text)
        # Extract the tar file in the container
        self.docker_container.put_archive(path=WORKDIR, data=mem_tar.getvalue())

    @staticmethod
    def _add_to_tar(tar_file:tarfile.TarFile, name:str, text:str):
        """ Add a regular file with the given name and text to the tar file """
        data = text.encode('utf-8')
        info = tarfile.TarInfo(name)
        info.size = len(data)
        info.mode = 0o644
        info.uid = info.gid = STUDENT_UID
        tar_file.addfile(info, io.BytesIO(data))

    def run(self, argv:list, timeout:float, stdin_file:str = None, prefix:list = None,
            limits:tuple = (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES)) -> tuple:
        """
        Executes a command in the container as the student. Args:
        - argv: command and its arguments as a list. It is never interpreted by a shell
        - timeout: maximum allowed duration in seconds (can contain decimals)
        - stdin_file: optional file in the container to be used as stdin
        - prefix: optional command that wraps the timed command, e.g: /usr/bin/time
        - limits: bytes kept of stdout and of stderr (see BoundedOutput)
        Returns a tuple: (stdout, stderr, exit_code). exit_code is None if Docker did not report it
        """
        assert isinstance(argv, list) and timeout > 0
        # timeout sends SIGTERM when time is over, and SIGKILL later if the program ignores it. Nine
        # decimals (its resolution, nanoseconds) keep MIN_DURATION above 0, which means no limit
        command = (prefix or []) + ['timeout', '-k', str(KILL_GRACE), f'{timeout:.9f}'] + argv
        if stdin_file:
            command = ['bash', '-c', STDIN_SCRIPT, 'bash', stdin_file] + command
        logger.debug('Running in container: %s', command)
        # If background processes keep the output open after `timeout` ends, kill them
        hang_guard = threading.Timer(timeout + KILL_GRACE + HANG_GRACE, self.kill_processes)
        hang_guard.daemon = True
        # The low-level API streams the output, so it can be bounded, and still reports the exit
        # code. demux separates stdout and stderr chunks
        exec_id = docker_client.api.exec_create(self.docker_container.id, command,
                user=STUDENT_USER, workdir=WORKDIR)['Id']
        stdout, stderr = BoundedOutput(limits[0]), BoundedOutput(limits[1])
        hang_guard.start()
        stream = None
        try:
            stream = docker_client.api.exec_start(exec_id, stream=True, demux=True)
            for out_chunk, err_chunk in stream:
                # Output beyond the limit is read and discarded, so the program is not blocked
                # writing and ends by itself or by its timeout
                stdout.append(out_chunk)
                stderr.append(err_chunk)
        finally:
            hang_guard.cancel()
            if stream is not None:
                Container._close_response(stream)
        exit_code = docker_client.api.exec_inspect(exec_id).get('ExitCode')
        return stdout.text(), stderr.text(), exit_code

    def kill_processes(self):
        """ Kill every student process in the container but PID 1, e.g. background processes left
            by a test case, which could interfere with the following ones """
        try:
            # kill -1 signals all processes of the user, except PID 1 and the caller
            self.docker_container.exec_run(['bash', '-c', 'kill -9 -1'], user=STUDENT_USER)
        except docker.errors.DockerException:
            logger.exception('Could not kill student processes')

    @staticmethod
    def _close_response(stream:docker.types.CancellableStream):
        """ Close the HTTP response of a stream of the Docker API, e.g. the output of a command, and
            its connection with Docker. docker-py leaves it to the caller, and keeps it in a
            reference cycle with its socket, so the connection would stay open until the garbage
            collector frees it, which may also log errors when it closes their parts in another
            order. The close() of the stream fails once Docker has closed the connection, and the
            response is only reachable through a private attribute """
        stream._response.close() # pylint: disable=protected-access
