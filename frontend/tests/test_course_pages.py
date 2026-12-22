""" Pages of courses (src/pages/), e.g. lessons: the file of each one converted to HTML, its
warnings for the professor, the images and videos of its folder, and its place among the materials
of the course """
import json
import re
import shutil
import urllib.parse

import pytest

import conftest
import support
import vyg
from pages.page_loader import file_path

app = conftest.app
ASCIIDOCTOR = shutil.which('asciidoctor')

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def commit_pages(course_repo, pages: list, files: dict = None):
    """ Commit the sample course with the given entries of pages in its section, after its
    problems, and the given files """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'] += pages
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), **(files or {}) })

def heading(response) -> str:
    """ Return the text of the title of a page of a course, its <h2> """
    match = re.search(r'<h2>(.*?)</h2>', response.text)
    return match[1] if match else ''

# Page of a course ---------------------------------------------------------------------------------

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_page_in_asciidoc(teaching, log_events):
    """ A page shows its file converted to HTML, with the title of its first heading, the files
    that it includes, and the URLs of its video and image in the files route of the page """
    response = teaching.get('/page/CI0112/cursors')
    assert response.status_code == 200
    assert heading(response) == 'Files and cursors'
    assert response.text.count('Files and cursors') == 2   # the <h2> and the <title>
    assert 'A file has a cursor of reading.' in response.text
    assert 'return getchar();' in response.text
    assert re.search(r'<video src="?/page/CI0112/cursors/files/cursor\.mp4"?', response.text)
    assert re.search(r'<img src="?/page/CI0112/cursors/files/img/cursor\.svg"?', response.text)
    visit = log_events('visit')[-1]
    assert (visit['course'], visit['material'], visit['type']) == ('CI0112', 'cursors', 'page')
    for url in ('/page/CI0112/missing', '/page/CI0112/sum', '/page/CI0112/intro',
            '/page/CI0201/cursors', '/problem/CI0112/cursors'):
        assert teaching.get(url).status_code == 404, url

def test_pages_need_login(client, course_repo):
    """ Visitors who open a page go to the login, which brings them back to it """
    assert course_repo
    response = client.get('/page/CI0112/cursors')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/user?next=/page/CI0112/cursors')
    assert client.get('/page/CI0112/cursors/files/cursor.mp4').status_code == 404

def test_pages_in_markdown_and_html(teaching, course_repo):
    """ Pages may be written in Markdown or HTML too, which the sanitizer cleans. The title of
    the entry of the page in the catalog has priority over the heading of its file, which is
    shown only once """
    commit_pages(course_repo, [{ 'type': 'page', 'file': 'notes.md' },
        { 'type': 'page', 'file': 'more/notes.html', 'name': 'html_notes', 'title': 'Notes' }],
        { 'intro/notes.md': '# Some notes\n\nRead *this*.\n\n## Part\n',
        'intro/more/notes.html': '<h1>Old title</h1><p>Text</p><script>alert(1)</script>' })
    response = teaching.get('/page/CI0112/notes')
    assert heading(response) == 'Some notes' and '<em>this</em>' in response.text
    assert '<h3>Part</h3>' in response.text
    response = teaching.get('/page/CI0112/html_notes')
    assert heading(response) == 'Notes' and '<p>Text' in response.text
    assert 'Old title' not in response.text and 'alert(1)' not in response.text

def test_pages_among_the_materials_of_the_course(teaching):
    """ The course page links its pages, numbered with its problems, and the links to the
    materials before and after a problem or a page include the pages """
    course = teaching.get('/course/CI0112').text
    assert re.search(r'<a href="?/page/CI0112/cursors"?>1\.4 cursors</a>', course)
    assert re.search(r'class="?progress"? data-material="?cursors"?', course)
    picture = teaching.get('/problem/CI0112/picture').text
    assert re.search(r'<a href="?/page/CI0112/cursors"? rel="?next"?', picture)
    page = teaching.get('/page/CI0112/cursors').text
    assert re.search(r'<a href="?/problem/CI0112/picture"? rel="?prev"?', page)
    assert 'rel="next"' not in page and 'rel=next' not in page
    assert re.search(r'href="?/course/CI0112#cursors"?', page)

def test_warnings_of_pages_only_for_the_professor(client, professor, admin, course_repo,
        monkeypatch):
    """ A page whose file cannot be shown is empty, and only the professor of the course sees why:
    a missing file, a file out of the repo, of another format, or not in the entry, a name that
    answers cannot keep, a file larger than MAX_STATEMENT_SIZE, or a symbolic link """
    commit_pages(course_repo, [{ 'type': 'page', 'file': '_lessons/missing.adoc' },
        { 'type': 'page', 'file': '../../outside.md' },
        { 'type': 'page', 'file': '_lessons/read.c' },
        { 'type': 'page', 'file': 'adoc' },
        { 'type': 'page', 'name': 'nothing' },
        { 'type': 'page', 'file': 'my notes.md' },
        { 'type': 'page', 'file': 'big.md' },
        { 'type': 'page', 'file': 'link.md' }],
        { 'intro/my notes.md': '# Notes\n', 'intro/big.md': 'x' * 101 })
    course_repo.commit({}, links={ 'intro/link.md': '../vygoj.json' })
    expected = { 'missing': '_lessons/missing.adoc does not exist, so the page is empty',
        'outside': '../../outside.md is out of the course repository',
        'read': '_lessons/read.c is not AsciiDoc (.adoc), Markdown (.md), nor HTML (.html)',
        'adoc': 'adoc is not AsciiDoc (.adoc), Markdown (.md), nor HTML (.html)',
        'nothing': 'The entry of the page in the configuration file of the course has no file',
        'my notes': 'The name my notes of the page must have up to 64 letters',
        'big': 'big.md is larger than 100 bytes, so it was ignored',
        'link': 'link.md is a symbolic link, so it was ignored' }
    monkeypatch.setitem(app.config, 'MAX_STATEMENT_SIZE', 100)
    client.login(professor)
    for name, warning in expected.items():
        response = client.get(f'/page/CI0112/{urllib.parse.quote(name)}')
        assert response.status_code == 200 and warning in response.text, name
    assert heading(client.get('/page/CI0112/my%20notes')) == 'Notes'
    client.login(admin)
    for name, warning in expected.items():
        assert warning not in client.get(f'/page/CI0112/{urllib.parse.quote(name)}').text, name

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_pages_that_asciidoctor_cannot_convert(teaching, course_repo):
    """ A page that Asciidoctor cannot convert, e.g. not UTF-8, is empty, with a warning for the
    professor without paths of the server """
    course_repo.commit({
        'intro/_lessons/cursors.adoc': '= Cursores\n\nCanción\n'.encode('latin-1') })
    response = teaching.get('/page/CI0112/cursors')
    assert response.status_code == 200
    assert '_lessons/cursors.adoc could not be converted to HTML' in response.text
    assert course_repo.path not in response.text and 'invalid byte' not in response.text

def test_pages_that_git_cannot_read(teaching, monkeypatch):
    """ A page whose file git cannot read answers 503, without the details of git, and is not
    kept: the next request loads it """
    assert teaching.get('/course/CI0112').status_code == 200
    support.check_unreadable_files(teaching, '/page/CI0112/cursors', monkeypatch)

# Files of pages -----------------------------------------------------------------------------------

def test_files_of_pages_are_images_videos_and_audio(teaching, course_repo, tmp_path):
    """ Only the images, videos, audio, and subtitles of the folder of the file of a page are
    served, with a strict CSP, never the files that it includes, other files of the repo, nor
    symbolic links """
    response = teaching.get('/page/CI0112/cursors/files/cursor.mp4')
    assert response.status_code == 200 and response.mimetype == 'video/mp4'
    course_repo.commit({ 'intro/_lessons/cursor.mp3': 'fake audio' })
    response = teaching.get('/page/CI0112/cursors/files/cursor.mp3')
    assert response.status_code == 200 and response.mimetype == 'audio/mpeg'
    response = teaching.get('/page/CI0112/cursors/files/img/cursor.svg')
    assert response.status_code == 200 and response.mimetype == 'image/svg+xml'
    csp = response.headers['Content-Security-Policy']
    assert "default-src 'none'" in csp and 'sandbox' in csp
    secret = tmp_path / 'secret.png'
    secret.write_bytes(b'secret')
    course_repo.commit({}, links={ 'intro/_lessons/out.png': str(secret),
        'intro/_lessons/a.png': '../picture/img/a.png' })
    for path in ('read.c', 'cursors.adoc', '../picture/img/a.png', '../../img/course.svg',
            '/etc/passwd', 'img/missing.png', 'out.png', 'a.png', '%2e%2e/picture/img/a.png'):
        url = f'/page/CI0112/cursors/files/{path}'
        assert teaching.get(url).status_code == 404, url
    assert teaching.get('/page/CI0112/sum/files/cursor.mp4').status_code == 404

# Units --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('file, expected', [
    ('_lessons/cursors.adoc', 'intro/_lessons/cursors.adoc'),
    ('../shared/cursors.adoc', 'shared/cursors.adoc'),
    ('./cursors.md', 'intro/cursors.md'),
    ('../../cursors.adoc', None),
    ('/etc/passwd', None),
    ('', None),
    ('.', None),
    ('_lessons/..', None),
    ('_lessons/', None),
    (['cursors.adoc'], None),
])
def test_file_of_a_page(file, expected):
    """ The file of a page is relative to the folder of the material that contains it, and never
    goes out of the repo """
    course = vyg.Course({ 'type': 'course', 'name': 'C', 'contents': [{ 'type': 'section',
        'folder': 'intro', 'contents': [{ 'type': 'page', 'name': 'p', 'file': file }] }] }, '')
    assert file_path(course.find_symbol('p')) == expected

def test_names_of_pages():
    """ A page is named after its file, without folders nor extension, unless its entry sets a
    name """
    course = vyg.Course({ 'type': 'course', 'name': 'C', 'contents': [
        { 'type': 'page', 'file': '_lessons/file_concept.adoc' },
        { 'type': 'page', 'file': 'intro.md', 'name': 'welcome' },
        { 'type': 'page', 'file': 3, 'name': 'odd' }] }, '')
    assert [page.name for page in course.contents] == ['file_concept', 'welcome', 'odd']
    assert course.contents[2].file == ''
    assert course.find_symbol('file_concept').file == '_lessons/file_concept.adoc'
