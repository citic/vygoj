""" Fixtures shared by the tests of the backend. Tests send requests to the Flask application with
its test client, in the same process, without starting a server. A test that uses the judge fixture
runs solutions in containers of the engine image, so it is marked as docker and needs Docker; the
other tests run without it (make test-quick). See "Tests" in design/readme.adoc """
import contextlib
import functools
import json
import os
import unittest.mock

import docker
import pytest
import requests
import vyg

def docker_client():
    """ Return a client of the Docker server, or None if it is not running. The ping checks that
    the server answers, and wakes Docker Desktop from its Resource Saver mode: stopped after a
    while without use, it answers that no image exists until a request such as the ping wakes it,
    and the tests would not find the image of the engine """
    try:
        client = docker.from_env(timeout=10)
        client.ping()
        return client
    except (docker.errors.DockerException, requests.exceptions.RequestException):
        return None

DOCKER = docker_client()

# The backend reads its settings from this empty file instead of config/config.py, so the tests
# have the limits of config/defaults.py, whatever the settings of this computer
os.environ['VYGOJ_CONFIG'] = os.devnull

# container.py connects to Docker when it is imported, and exits if Docker is not running. Without
# Docker, a fake client lets the tests that run no solution import it
with contextlib.nullcontext() if DOCKER else unittest.mock.patch('docker.from_env'):
    from container import CONTAINER_LABELS, IMAGE # pylint: disable=wrong-import-position
    from language import LANGUAGES # pylint: disable=wrong-import-position
    import main # pylint: disable=wrong-import-position
    import run_log # pylint: disable=wrong-import-position
    import run_slots # pylint: disable=wrong-import-position

# Bytes of the outputs sent back for each visible test case, as the frontend sends in the problem.
# Without it, the backend sends no output
OUTPUT_SIZE = 64 * 1024

def pytest_collection_finish(session):
    """ Stop before running the tests if some selected test runs solutions and the image of the
    engine is not built. A pytest.exit() in a fixture would show a traceback of pytest """
    if DOCKER and any(item.get_closest_marker('docker') for item in session.items) \
            and not engine_image_exists():
        pytest.exit(f'Build the image {IMAGE} first: make image in the root folder',
            returncode=4)

@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    """ Mark the tests that run solutions (they use the judge fixture) as docker tests, before
    pytest selects tests by their markers (-m), and skip them if Docker is not running """
    for item in items:
        if 'judge' in getattr(item, 'fixturenames', ()):
            item.add_marker(pytest.mark.docker)
            if not DOCKER:
                item.add_marker(pytest.mark.skip(reason='Docker is not running'))

@pytest.fixture(name='log_folder', autouse=True)
def fixture_log_folder(tmp_path, monkeypatch):
    """ Every test writes the run log in a temporary folder, never in data/log of the backend """
    folder = tmp_path / 'log'
    monkeypatch.setattr(run_log, 'LOG_FOLDER', str(folder))
    return folder

@pytest.fixture(name='slots_folder', autouse=True)
def fixture_slots_folder(tmp_path, monkeypatch):
    """ Every test has the lock files of the slots of runs in a temporary folder, never in
    data/slots of the backend, so a backend running in this computer does not take them """
    folder = tmp_path / 'slots'
    monkeypatch.setattr(run_slots, 'SLOTS_FOLDER', str(folder))
    return folder

@pytest.fixture(name='client')
def fixture_client():
    """ Test client of the Flask application, which sends requests to it without a server """
    return main.app.test_client()

@pytest.fixture(name='log_events')
def fixture_log_events():
    """ Return a function that returns the events of the run log as a list of dictionaries """
    return lambda: list(run_log.run_log().read())

@functools.cache
def engine_image_exists() -> bool:
    """ True if the engine image is built. Asked once per test session """
    try:
        DOCKER.images.get(IMAGE)
        return True
    except docker.errors.ImageNotFound:
        return False

def engine_containers() -> set:
    """ Return the ids of the containers that the backend creates, running or not """
    labels = [f'{name}={value}' for name, value in CONTAINER_LABELS.items()]
    return {container.id for container in DOCKER.containers.list(all=True, sparse=True,
        filters={'label': labels})}

def submission(solution, language:str = 'C', tests:list = None, context:dict = None, *,
        student:dict = None, **problem) -> dict:
    """ Return the body of a /run request with a solution in the language, the given test cases
    (one with empty input and output by default), the context, and the given fields of the problem.
    solution is the code of the main file with its default name (e.g. solution.c), or the files
    {name: code}, the main one first. student has the other fields of the solution, e.g. the test
    cases of the student {'tests': [...]}. The problem allows only the language and sends the
    output size of the frontend, unless they are given """
    if isinstance(solution, str):
        solution = {LANGUAGES[language].source_file: solution}
    body = {
        'problem': {'languages': [language], 'max_output_size': OUTPUT_SIZE,
            'tests': [{}] if tests is None else tests, **problem},
        'solution': {'language': language, 'files': solution, **(student or {})},
    }
    if context is not None:
        body['context'] = context
    return body

def post_json(client, body) -> 'flask.Response':
    """ Send the body to /run as JSON, and return the response. The json argument of the test
    client sorts the keys of objects, but the first file of a solution is its main file, so the
    order is kept as the frontend does. The characters beyond ASCII go as they are, as the
    frontend sends them, except in a body with lone surrogates, which only escapes carry """
    try:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    except UnicodeEncodeError:
        data = json.dumps(body)
    return client.post('/run', data=data, content_type='application/json')

@pytest.fixture(name='submission')
def fixture_submission():
    """ Return the function submission(), which makes the body of a /run request """
    return submission

@pytest.fixture(name='post')
def fixture_post(client):
    """ Return a function that sends a body to /run as JSON and returns the response """
    return lambda body: post_json(client, body)

@pytest.fixture(name='judge')
def fixture_judge():
    """ Return a function that runs a solution in a container through /run, with the arguments of
    submission(), and returns the vyg.ExecutionResult. Each call uses its own client, so threads
    may run solutions at the same time. The test fails if containers of the engine remain after
    it, so do not run the backend in this computer while testing. The image of the engine was
    checked when the tests were collected """
    before = engine_containers()
    def judge(solution, language:str = 'C', tests:list = None, context:dict = None, *,
            student:dict = None, **problem) -> vyg.ExecutionResult:
        response = post_json(main.app.test_client(),
            submission(solution, language, tests, context, student=student, **problem))
        assert response.status_code == 200, response.text
        return vyg.ExecutionResult(response.get_json())
    yield judge
    assert engine_containers() <= before, 'Containers of the engine remained after the test'
