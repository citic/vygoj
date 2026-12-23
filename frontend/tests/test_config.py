""" Settings of the frontend: it refuses to start with settings that are not safe or not valid, each
one checked in its own process, as a server starts. The tests read their own settings
(VYGOJ_CONFIG), never config/config.py. See "Session key" and "Language server" in
design/readme.adoc """
import concurrent.futures
import os
import subprocess
import sys

import pytest

import conftest
from main import EXAMPLE_SECRET_KEY, check_secret_key
from settings import SettingsError

def start(tmp_path, env: dict = None, **settings) -> subprocess.CompletedProcess:
    """ Import the frontend in a new process, as a server starts, with the settings of the tests
    and the given ones, and the given variables of the environment. Return the process """
    config = tmp_path / 'config.py'
    conftest.write_config(str(config), { **conftest.SETTINGS, **settings })
    code = 'import main; print(main.app.config["DATA_FOLDER"])'
    return subprocess.run([sys.executable, '-c', code], cwd=conftest.SOURCE_FOLDER,
        capture_output=True, text=True, timeout=60, check=False,
        env={ **os.environ, 'VYGOJ_CONFIG': str(config), **(env or {}) })

@pytest.mark.parametrize('key', ['', None, 42, 'short', EXAMPLE_SECRET_KEY, 'x' * 31])
def test_unsafe_secret_keys(key):
    """ Missing, short, or public session keys stop the server """
    with pytest.raises(SettingsError):
        check_secret_key(key)

def test_safe_secret_key():
    """ A random key of 32 characters or more is accepted """
    check_secret_key('k' * 32)

def test_settings_of_the_tests(tmp_path):
    """ VYGOJ_CONFIG replaces config/config.py, so the tests never touch the data of the
    developer """
    process = start(tmp_path, DATA_FOLDER=str(tmp_path / 'data'))
    assert process.returncode == 0, process.stderr
    assert process.stdout.strip() == str(tmp_path / 'data')

# Settings that stop the server, and the name of the setting that its error tells
INVALID_SETTINGS = [
    ({ 'SECRET_KEY': 'short' }, 'SECRET_KEY'),
    ({ 'TRUSTED_PROXIES': -1 }, 'TRUSTED_PROXIES'),
    ({ 'TRUSTED_PROXIES': '1' }, 'TRUSTED_PROXIES'),
    ({ 'BACKENDS': [] }, 'BACKENDS'),
    ({ 'BACKENDS': 'http://localhost:9090' }, 'BACKENDS'),
    ({ 'LANG_SERVERS': ['ws://a b'] }, 'LANG_SERVERS'),
    ({ 'LANG_SERVERS': ["ws://a;script-src 'unsafe-inline'"] }, 'LANG_SERVERS'),
    ({ 'LANG_SERVER_SECRET': 'short' }, 'LANG_SERVER_SECRET'),
    ({ 'SITE_URL': None }, 'SITE_URL'),
    ({ 'SSO_CLIENT_SECRETS': [] }, 'SSO_CLIENT_SECRETS'),
    ({ 'ABS_MAX_RUN_DURATION': -1 }, 'RUN_DURATION'),
    ({ 'DEF_MAX_OUTPUT_SIZE': 'big' }, 'DEF_MAX_OUTPUT_SIZE'),
    ({ 'REPO_MAX_JOBS': 0 }, 'REPO_MAX_JOBS'),
    ({ 'REPO_JOB_TIMEOUT': True }, 'REPO_JOB_TIMEOUT'),
    ({ 'REPO_ORIGIN_HOSTS': 'github.com' }, 'REPO_ORIGIN_HOSTS'),
    ({ 'MEDIA_HOSTS': '*.example.edu' }, 'MEDIA_HOSTS'),
    ({ 'MEDIA_HOSTS': ["a.example.edu; script-src 'unsafe-inline'"] }, 'MEDIA_HOSTS'),
    ({ 'REPO_LOCAL_ORIGINS': '/home/user/dev' }, 'REPO_LOCAL_ORIGINS'),
    ({ 'REPO_LOCAL_ORIGINS': ['dev'] }, 'REPO_LOCAL_ORIGINS'),
    ({ 'STUDENT_REPO_WARNING_PERCENT': 101 }, 'STUDENT_REPO_WARNING_PERCENT'),
    ({ 'STUDENT_REPO_FULL_GC_OBJECTS': 0 }, 'STUDENT_REPO_FULL_GC_OBJECTS'),
    ({ 'DATA_FOLDER_MIN_FREE': '1 GiB' }, 'DATA_FOLDER_MIN_FREE'),
    ({ 'DEF_MAX_TOTAL_DURATION': 0 }, 'DEF_MAX_TOTAL_DURATION'),
    ({ 'DEF_MAX_RUN_DURATION': { 'C': -1 } }, 'DEF_MAX_RUN_DURATION'),
    ({ 'MIN_RUN_INTERVAL': 0 }, 'MIN_RUN_INTERVAL'),
    ({ 'MAX_RUNS_PER_HOUR': 2.5 }, 'MAX_RUNS_PER_HOUR'),
    ({ 'FAIR_SHARE_WINDOW': '10 minutes' }, 'FAIR_SHARE_WINDOW'),
    ({ 'FAIR_SHARE_LOAD': 101 }, 'FAIR_SHARE_LOAD'),
    ({ 'FAIR_SHARE_LOAD': True }, 'FAIR_SHARE_LOAD'),
    ({ 'SESSION_IDLE_MINUTES': 0 }, 'SESSION_IDLE_MINUTES'),
    ({ 'TRUSTED_SESSION_DAYS': 1.5 }, 'TRUSTED_SESSION_DAYS'),
    ({ 'SKIP_HOLY_WEEK': 'yes' }, 'SKIP_HOLY_WEEK'),
    ({ 'FIRST_WEEKDAY': 0 }, 'FIRST_WEEKDAY'),
    ({ 'TIME_ZONE': 'Costa Rica' }, 'TIME_ZONE'),
    ({ 'TIME_ZONE': 'America' }, 'TIME_ZONE'),
    ({ 'TIME_ZONE': '../America/Costa_Rica' }, 'TIME_ZONE'),
    ({ 'TIME_ZONE': None }, 'TIME_ZONE'),
]

def test_invalid_settings_stop_the_server(tmp_path):
    """ The server does not start with settings that are not valid, and says which one, without a
    traceback that would hide the message. Each case starts in its own process, all of them at
    once """
    def start_case(number: int):
        folder = tmp_path / str(number)
        folder.mkdir()
        return start(folder, **INVALID_SETTINGS[number][0])
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        processes = list(pool.map(start_case, range(len(INVALID_SETTINGS))))
    failures = [settings for (settings, message), process in zip(INVALID_SETTINGS, processes)
        if process.returncode == 0 or message not in process.stderr
        or 'Traceback' in process.stderr]
    assert not failures, f'The server started, or did not tell why, with {failures}'

def test_local_origins_must_exist_in_development(tmp_path):
    """ With FLASK_DEBUG, the server does not start if a folder of REPO_LOCAL_ORIGINS does not
    exist, and says which one. Without it, local origins are off, and the check of the start
    reports the setting instead (test_admin.py) """
    missing = str(tmp_path / 'missing')
    process = start(tmp_path, { 'FLASK_DEBUG': '1' }, REPO_LOCAL_ORIGINS=[str(tmp_path), missing])
    assert process.returncode == 1 and process.stderr == (f'error: REPO_LOCAL_ORIGINS in '
        f'config.py has folders that do not exist: {missing}\n')
    process = start(tmp_path, { 'FLASK_DEBUG': '1' }, REPO_LOCAL_ORIGINS=[str(tmp_path)])
    assert process.returncode == 0, process.stderr
    process = start(tmp_path, { 'FLASK_DEBUG': '0' }, REPO_LOCAL_ORIGINS=[missing])
    assert process.returncode == 0, process.stderr

def test_language_servers_are_optional(tmp_path):
    """ Without language servers, their secret is not needed """
    process = start(tmp_path, LANG_SERVERS=[], LANG_SERVER_SECRET='')
    assert process.returncode == 0, process.stderr

def test_request_size_limit():
    """ Request bodies are limited to twice the size of a solution, for the escapes of JSON, and
    1 MiB more (MAX_CONTENT_LENGTH), 3 MiB by default (#177) """
    config = conftest.app.config
    assert config['MAX_CONTENT_LENGTH'] == 2 * config['MAX_SOLUTION_SIZE'] + 2**20 == 3 * 2**20

def test_session_cookie_settings():
    """ The session cookie is Secure, HttpOnly, and SameSite=Lax, and CSRF tokens last as long as
    the session """
    config = conftest.app.config
    assert config['SESSION_COOKIE_SECURE'] and config['SESSION_COOKIE_HTTPONLY']
    assert config['SESSION_COOKIE_SAMESITE'] == 'Lax'
    assert config['WTF_CSRF_TIME_LIMIT'] is None
