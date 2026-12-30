""" Fixtures of the tests of the client in a browser (Playwright, see "Browser tests" in
tests/readme.adoc). The frontend is served over HTTPS, with a certificate made for the tests, by a
server in a thread of the tests, with the settings, database, data folder, and fake backend of
../conftest.py, and a headless browser opens its pages: the Chromium of Playwright, or the Google
Chrome of the system where Playwright has no Chromium (e.g. macOS 13). Each test gets a new page
in a new context of the browser, with no cookies nor storage. A test fails if the page wrote an
error in the console (e.g. an exception of a script, or a resource that the CSP blocked), unless
it is marked browser_errors """
import datetime
import hashlib
import json
import logging
import os
import re
import threading

import pytest
import werkzeug.serving
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, expect

import conftest
import support
from browser.helpers import editor_code, log_in

app = conftest.app
# Hosts of the scripts, styles, and fonts that the pages load from other sites. Their files are
# kept in the cache of pytest, so the tests do not download them again, and work offline once
CDN_PATTERN = re.compile(r'^https://(esm\.sh|cdn\.jsdelivr\.net|cdnjs\.cloudflare\.com'
    r'|fonts\.googleapis\.com|fonts\.gstatic\.com)/')
# Files of the CDNs kept longer are downloaded again, so the tests follow their updates (e.g. a new
# version of Monaco), unless the download fails
CDN_MAX_AGE = datetime.timedelta(days=1)
# Headers of the CDNs that are not kept: the cache keeps the bodies decompressed
DROPPED_HEADERS = ('content-encoding', 'content-length', 'transfer-encoding', 'set-cookie')
# Milliseconds that the tests wait for an element or a state of a page: Monaco takes a while the
# first time
TIMEOUT = 30000

# Server -------------------------------------------------------------------------------------------

class TlsServer(werkzeug.serving.ThreadedWSGIServer):
    """ The development server of Werkzeug over HTTPS, with a certificate made for the tests (it
    needs the cryptography package, which Authlib brings). Werkzeug makes the TLS handshake of each
    connection in the thread that accepts them, one at a time, and Chrome failed requests of pages
    that load many files at once (net::ERR_TOO_MANY_RETRIES). This server makes each handshake in
    the thread of its connection """

    def __init__(self, host: str, port: int, wsgi_app):
        super().__init__(host, port, wsgi_app)
        # Requests are HTTPS for the frontend (wsgi.url_scheme), whose listening socket stays plain
        self.ssl_context = werkzeug.serving.generate_adhoc_ssl_context()

    def get_request(self) -> tuple:
        """ Accept a connection, whose handshake happens at its first read, in its thread """
        connection, address = self.socket.accept()
        return self.ssl_context.wrap_socket(connection, server_side=True,
            do_handshake_on_connect=False), address

@pytest.fixture(name='live_server', scope='session')
def fixture_live_server(test_database) -> str:
    """ Serve the frontend over HTTPS in a thread, in a free port, and return its address """
    assert test_database
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    server = TlsServer('127.0.0.1', 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'https://127.0.0.1:{server.port}'
    server.shutdown()
    thread.join(timeout=10)

@pytest.fixture(name='base_url', scope='session')
def fixture_base_url(live_server) -> str:
    """ Pages are opened relative to the server of the tests, e.g. page.goto('/user') """
    return live_server

@pytest.fixture(name='browser_type_launch_args', scope='session')
def fixture_browser_type_launch_args(browser_type_launch_args, playwright) -> dict:
    """ Use the Google Chrome of the system where Playwright has no Chromium """
    args = dict(browser_type_launch_args)
    if 'channel' not in args and not os.path.exists(playwright.chromium.executable_path):
        args['channel'] = 'chrome'
    return args

@pytest.fixture(name='browser', scope='session')
def fixture_browser(launch_browser):
    """ The browser of the tests, or skip them if there is none (see "Browser tests" in
    tests/readme.adoc) """
    try:
        browser = launch_browser()
    except PlaywrightError as error:
        pytest.skip(f'No browser for the tests: {error.message.splitlines()[0]}')
    yield browser
    browser.close()

@pytest.fixture(name='browser_context_args', scope='session')
def fixture_browser_context_args(browser_context_args, base_url) -> dict:
    """ Contexts accept the certificate of the tests, and prefer English """
    return { **browser_context_args, 'base_url': base_url, 'ignore_https_errors': True,
        'locale': 'en-US' }

# Pages --------------------------------------------------------------------------------------------

class CdnCache:
    """ Answers the requests of a page to the CDNs with the files kept in a folder, and keeps the
    ones that it downloads. Redirects are kept as they are, so the relative imports of a module
    are resolved against its own URL """

    def __init__(self, folder: str):
        self.folder = folder

    def paths(self, url: str) -> tuple:
        """ Return the files of the headers and of the body of the URL """
        name = hashlib.sha256(url.encode()).hexdigest()
        return os.path.join(self.folder, f'{name}.json'), os.path.join(self.folder, name)

    def handle(self, route: Route):
        """ Answer the request from the cache, or download it and keep it """
        meta_path, body_path = self.paths(route.request.url)
        kept = self.read(meta_path, body_path)
        if kept and kept['age'] < CDN_MAX_AGE.total_seconds():
            self.answer(route, kept)
            return
        try:
            response = route.fetch(max_redirects=0)
        except PlaywrightError:
            if kept:
                self.answer(route, kept)
            else:
                route.abort()
            return
        headers = { name: value for name, value in response.headers.items()
            if name.lower() not in DROPPED_HEADERS }
        body = response.body()
        if response.status < 400:
            with open(body_path, 'wb') as file:
                file.write(body)
            with open(meta_path, 'w', encoding='utf-8') as file:
                json.dump({ 'status': response.status, 'headers': headers }, file)
        route.fulfill(status=response.status, headers=headers, body=body)

    @staticmethod
    def read(meta_path: str, body_path: str) -> dict | None:
        """ Return the response kept in the files, with its age in seconds, or None """
        try:
            with open(meta_path, encoding='utf-8') as file:
                kept = json.load(file)
            with open(body_path, 'rb') as file:
                kept['body'] = file.read()
        except (OSError, ValueError):
            return None
        kept['age'] = datetime.datetime.now().timestamp() - os.path.getmtime(meta_path)
        return kept

    @staticmethod
    def answer(route: Route, kept: dict):
        """ Answer the request with a response of the cache. Its body is given as bytes: a path
        would make Playwright take the type of the file from its extension, which it lacks """
        route.fulfill(status=kept['status'], headers=kept['headers'], body=kept['body'])

@pytest.fixture(name='page_errors')
def fixture_page_errors(page: Page) -> list:
    """ Return the list of the errors that the page writes in its console (e.g. exceptions of
    scripts, resources that failed or that the CSP blocked) and its uncaught exceptions """
    errors = []
    page.on('console', lambda message: errors.append(
        f'{message.text} ({message.location.get("url")})') if message.type == 'error' else None)
    page.on('pageerror', lambda error: errors.append(f'{error.name}: {error.message}'))
    return errors

@pytest.fixture(name='services', autouse=True)
def fixture_services(monkeypatch, backend):
    """ The pages find the fake backend online (it answers its status), and no language servers,
    so the editor only suggests the words of the code """
    assert backend
    monkeypatch.setitem(app.config, 'LANG_SERVERS', [])

@pytest.fixture(name='cdn_cache', scope='session')
def fixture_cdn_cache(request, tmp_path_factory) -> CdnCache:
    """ The cache of the files of the CDNs, in the cache of pytest (.pytest_cache), or in a
    temporary folder if it is disabled """
    cache = request.config.cache
    return CdnCache(str(cache.mkdir('cdn') if cache else tmp_path_factory.mktemp('cdn')))

@pytest.fixture(name='browser_page', autouse=True)
def fixture_browser_page(database, page: Page, page_errors: list, request,
        cdn_cache: CdnCache) -> Page:
    """ Prepare the page of every test: the files of the CDNs from their cache, and the errors
    of the page collected and checked after the test. The database is requested first, so its
    tables are emptied after the page is closed """
    assert database
    page.context.route(CDN_PATTERN, cdn_cache.handle)
    page.set_default_timeout(TIMEOUT)
    expect.set_options(timeout=TIMEOUT)
    yield page
    if not request.node.get_closest_marker('browser_errors'):
        assert not page_errors, f'The page wrote errors: {page_errors}'

@pytest.fixture(name='assessment')
def fixture_assessment(page: Page, professor, course_repo) -> tuple:
    """ The Assessment tab of the page of a section of the sample course, opened by its professor.
    Return the form of the schemes and the id of the section """
    assert course_repo
    section_id = support.add_section(conftest.app)
    log_in(page, professor)
    page.goto(f'/section/{section_id}#assessment')
    form = page.locator('#assessment_form')
    # The script of the form shows its buttons once it listens to them
    expect(form.locator('button.add').first).to_be_visible()
    return form, section_id

@pytest.fixture(name='problem_page')
def fixture_problem_page(page: Page, professor, course_repo) -> Page:
    """ The page of the problem sum, opened by its professor, with the editor ready """
    assert course_repo
    log_in(page, professor)
    page.goto('/problem/CI0112/sum')
    editor_code(page)
    return page
