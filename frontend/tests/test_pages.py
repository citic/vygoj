""" Every page of the frontend for each kind of user, in each language of the interface: it renders,
and its HTML follows the rules of the templates (frontend/CLAUDE.md) and of the CSP: no inline
scripts nor event handlers, images with alt, unique ids, labels of existing fields, forms that post
with the CSRF token, icon buttons with a name, and files of the site that exist. Scripts of the
site import files that exist """
import html
import html.parser
import io
import os
import re

import pytest

import conftest
import support

app = conftest.app
STATIC_FOLDER = os.path.join(os.path.dirname(conftest.SOURCE_FOLDER), 'static')
# Hosts of the scripts and styles of other sites that the CSP of main.py allows
CDN_HOSTS = ('cdn.jsdelivr.net', 'cdnjs.cloudflare.com', 'esm.sh', 'fonts.googleapis.com')

class PageChecker(html.parser.HTMLParser):
    """ Reads a page and keeps what breaks the rules of the templates """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.errors = []
        # Elements div and span without class nor id, whose role the markup does not tell
        self.unnamed = []
        self.ids = []
        self.labels = []
        self.files = []
        self.forms = []
        self.lang = None
        # 'file' or 'inline' inside a script element, None out of them
        self._script = None
        # The icon button or link without aria-label whose text is read, if any
        self._button = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        name = f'<{tag} {" ".join(f"{key}={value}" for key, value in attrs)}>'[:120]
        if 'id' in attributes:
            self.ids.append(attributes['id'])
        handlers = [key for key in attributes if key.startswith('on')]
        if handlers:
            self.errors.append(f'event handler {handlers} in {name}')
        if 'style' in attributes:
            self.errors.append(f'inline style in {name}')
        if (attributes.get('href') or '').lower().startswith('javascript:'):
            self.errors.append(f'javascript: URL in {name}')
        if tag in ('button', 'a') and 'material-symbols-outlined' in (attributes.get('class')
                or '') and not attributes.get('aria-label'):
            self._button = name
        check = getattr(self, f'_start_{tag}', None)
        if check:
            check(attributes, name)

    def _start_html(self, attributes: dict, _name: str):
        self.lang = attributes.get('lang')

    def _start_script(self, attributes: dict, _name: str):
        self._script = 'file' if attributes.get('src') else 'inline'
        if attributes.get('src'):
            self.files.append(attributes['src'])

    def _start_link(self, attributes: dict, _name: str):
        if attributes.get('rel') == 'stylesheet':
            self.files.append(attributes.get('href'))

    def _start_img(self, attributes: dict, name: str):
        if 'alt' not in attributes:
            self.errors.append(f'image without alt: {name}')

    def _start_label(self, attributes: dict, _name: str):
        if attributes.get('for'):
            self.labels.append(attributes['for'])

    def _start_div(self, attributes: dict, name: str):
        if 'class' not in attributes and 'id' not in attributes:
            self.unnamed.append(name)

    _start_span = _start_div

    def _start_form(self, attributes: dict, _name: str):
        self.forms.append({ 'method': (attributes.get('method') or 'get').lower(),
            'action': attributes.get('action'), 'csrf': False })

    def _start_input(self, attributes: dict, _name: str):
        if attributes.get('name') == 'csrf_token' and self.forms:
            self.forms[-1]['csrf'] = True

    def handle_endtag(self, tag):
        if tag == 'script':
            self._script = None
        if tag in ('button', 'a'):
            self._button = None

    def handle_data(self, data):
        if self._script == 'inline' and data.strip():
            self.errors.append(f'inline script: {data.strip()[:60]}')
        if self._button and data.strip():
            self.errors.append(f'icon button without aria-label: {self._button}')
            self._button = None

    def check(self) -> list:
        """ Return the errors of the page after reading it """
        errors = list(self.errors)
        if not self.lang:
            errors.append('<html> without lang')
        repeated = sorted({ value for value in self.ids if self.ids.count(value) > 1 })
        if repeated:
            errors.append(f'repeated ids: {repeated}')
        missing = sorted(set(self.labels) - set(self.ids))
        if missing:
            errors.append(f'labels of missing fields: {missing}')
        errors += [f'form that posts without CSRF token: {form["action"]}' for form in self.forms
            if form['method'] == 'post' and not form['csrf']]
        return errors

def unnamed_elements(response) -> list:
    """ Return the div and span elements of the page without class nor id """
    checker = PageChecker()
    checker.feed(response.text)
    checker.close()
    return checker.unnamed

def check_page(client, url: str, status: int = 200, headers: dict = None):
    """ Get the page, check its status and its HTML, and that its files exist. Return the
    response """
    response = client.get(url, headers=headers)
    assert response.status_code == status, f'{url}: {response.status_code}'
    checker = PageChecker()
    checker.feed(response.text)
    checker.close()
    assert not checker.check(), f'{url}: {checker.check()}'
    for path in checker.files:
        if path.startswith('/') and not path.startswith('//'):
            assert client.get(path).status_code == 200, f'{url}: {path} does not exist'
        else:
            assert re.match(rf'https://({"|".join(map(re.escape, CDN_HOSTS))})/', path), \
                f'{url}: {path} is not allowed by the CSP'
    return response

def test_the_checker_finds_what_breaks_the_rules():
    """ The checker of the pages finds each kind of error, so the tests of the pages are not
    empty """
    checker = PageChecker()
    checker.feed('<html><script>alert(1)</script><script src="/js/x.js"></script> text'
        '<p onclick="x()" style="color: red">a</p><img src="a.png"><a href="javascript:x()">b</a>'
        '<i id="a"></i><b id="a"></b><label for="missing">c</label><div>d</div>'
        '<form method="post" action="/x"></form><form method="post"><input name="csrf_token">'
        '</form><button class="material-symbols-outlined">delete</button></html>')
    checker.close()
    errors = ' | '.join(checker.check())
    for text in ('inline script', 'event handler', 'inline style', 'image without alt',
            'javascript: URL', 'repeated ids', 'labels of missing fields', 'without lang',
            'form that posts without CSRF token: /x', 'icon button without aria-label'):
        assert text in errors, text
    assert errors.count('inline script') == 1 and errors.count('CSRF') == 1
    assert checker.unnamed == ['<div >']

def check_html(response):
    """ Check the HTML of the response """
    checker = PageChecker()
    checker.feed(response.text)
    checker.close()
    assert not checker.check(), checker.check()

@pytest.mark.parametrize('language', ['en', 'es'])
@pytest.mark.parametrize('role', list(support.PAGES))
def test_pages(site, role, language):
    """ Every page renders for each kind of user, in each language, and follows the rules """
    client = site['client']
    if site[role]:
        client.login(site[role])
        with client.session_transaction(base_url=support.BASE_URL) as session:
            session['user'] = { **session['user'], 'language': language }
    for url in support.page_urls(site, role):
        response = check_page(client, url, headers={ 'Accept-Language': language })
        assert support.page_language(response) == language, url

def test_divs_and_spans_are_named(site):
    """ Every div and span of the pages has a class or an id (frontend/CLAUDE.md) """
    client = site['client']
    for role in ('student', 'professor', 'admin'):
        client.login(site[role])
        for url in support.page_urls(site, role):
            response = client.get(url)
            assert not unnamed_elements(response), url

def test_confirmations_are_ready_before_the_buttons(site):
    """ The pages with actions that ask first load the script that asks in their head, as a classic
    script, which runs before the page shows any button. A module would run later """
    client, asking = site['client'], 0
    for role in ('student', 'professor', 'admin'):
        client.login(site[role])
        for url in support.page_urls(site, role):
            head, _, body = client.get(url).text.partition('<body')
            if 'data-confirm' in body:
                asking += 1
                assert re.search(r'<script src="?/js/confirm\.js"?></script>', head), url
    assert asking

def test_forms_use_no_deprecated_features(site):
    """ The forms do not use features that the next versions of WTForms remove (#183):
    pytest.ini turns their DeprecationWarning into errors, which fail the requests """
    client = site['client']
    assert client.get('/user').status_code == 200
    client.login(site['professor'])
    assert client.get(f'/section/{site["section_id"]}').status_code == 200
    client.login(site['admin'])
    assert client.get('/admin/users/1').status_code == 200

def test_not_found_page(client):
    """ The page of a missing route follows the rules too """
    check_page(client, '/no/such/page', 404)

def test_pages_after_actions(site):
    """ Pages that show the result of an action: the form of a section with errors, the students
    added to a section, enrolled, invited, and rejected, the report of an import, and the review of
    the courses of a study plan, with and without errors """
    client = site['client']
    client.login(site['professor'])
    response = client.post(f'/section/{site["section_id"]}', data={ 'weeks': '0' })
    assert response.status_code == 200
    check_html(response)
    section_id = support.add_section(app, number=7, manual_enroll=True)
    response = client.post(f'/section/{section_id}/students', data={ 'emails':
        'email\tname\ttype\nnew@example.com\tNew\tLate\nbad\tBad\t\n' })
    assert response.status_code == 200 and 'Rejected' in response.text
    check_html(response)
    client.login(site['admin'])
    response = client.post('/admin/users/import', data={ 'users': (io.BytesIO(
        b'username,email\nnew,new@example.com\nbad,bad\n'), 'users.csv') },
        content_type='multipart/form-data')
    assert response.status_code == 200
    check_html(response)
    for name, state in (('Programación II', 'New'), ('', 'Rejected')):
        response = client.post('/admin/plans/2/import', data={ 'courses': (io.BytesIO(
            f'code,name,credits,term\nCI-0113,{name},4,1\n'.encode()), 'plan.csv') })
        assert response.status_code == 200 and state in response.text
        check_html(response)

# Static files -------------------------------------------------------------------------------------

def static_files(extension: str) -> list:
    """ Return the paths of the files of static/ with the extension """
    return sorted(os.path.join(folder, name) for folder, _, names in os.walk(STATIC_FOLDER)
        for name in names if name.endswith(extension))

IMPORT_PATTERN = re.compile(r'''(?:\bimport\b[^'"]*?\bfrom\s*|\bimport\s*\(?\s*)['"]([^'"]+)['"]''')

@pytest.mark.parametrize('path', static_files('.js'),
    ids=lambda path: os.path.relpath(path, STATIC_FOLDER))
def test_scripts_import_files_that_exist(path):
    """ The modules of the site import files of the site that exist, or modules of the CDNs """
    with open(path, encoding='utf-8') as file:
        # Without comments, which may name modules, but keeping the URLs of the strings
        code = re.sub(r'^\s*//.*$', '', re.sub(r'/\*.*?\*/', '', file.read(), flags=re.DOTALL),
            flags=re.MULTILINE)
    for target in IMPORT_PATTERN.findall(code):
        if target.startswith(('.', '/')):
            base = STATIC_FOLDER if target.startswith('/') else os.path.dirname(path)
            assert os.path.isfile(os.path.normpath(os.path.join(base, target.lstrip('/')))), \
                f'{path} imports {target}, which does not exist'
        else:
            assert re.match(rf'https://({"|".join(map(re.escape, CDN_HOSTS))})/', target), \
                f'{path} imports {target}'

def test_icons_are_in_the_font(site):
    """ The pages ask for the icons that they show: without its name in the address of the font
    (base.html), an icon would be its name as text """
    for role in support.PAGES:
        if site[role]:
            site['client'].login(site[role])
        for url in support.page_urls(site, role):
            page = html.unescape(site['client'].get(url).text)
            icons = set(re.findall(r'<\w+[^>]*material-symbols-outlined[^>]*>\s*(\w+)\s*<', page))
            names = re.search(r'icon_names=([\w,]+)', page)[1].split(',')
            assert names == sorted(names) and icons - set(names) == set(), url
        site['client'].logout()

# Files of static/ named by the src or href attributes of the templates, e.g. /js/site.js
FILE_PATTERN = r'''(?:src|href)=["'](/(?:js|css|img|icon|json|examples)/[^"'{]+)["']'''

def test_templates_reference_files_that_exist():
    """ The scripts, styles, and images that the templates name are files of static/ """
    folder = os.path.join(os.path.dirname(conftest.SOURCE_FOLDER), 'templates')
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding='utf-8') as file:
            text = file.read()
        for target in re.findall(FILE_PATTERN, text):
            assert os.path.isfile(os.path.join(STATIC_FOLDER, target.lstrip('/'))), \
                f'{name} names {target}, which does not exist'
