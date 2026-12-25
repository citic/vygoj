""" The media servers of the MEDIA_HOSTS setting (src/content/media_urls.py, #215), whose images,
videos, and audio the statements and pages may show: the values of the setting, the URLs that the
sanitizer keeps, the media_url of the catalog, which gives the address of the relative ones that
are not in the repo, and the warnings of the professor. The browser that plays them is in
browser/test_page_behavior.py, and the CSP in test_security.py. It uses the helpers of
test_problems.py """
import json
import re
import shutil
import types

import pytest

import conftest
import support
import vyg
from test_problems import fetch
from content.material_cache import MaterialCache
from content.media_urls import (MAX_MEDIA_URL_LENGTH, MAX_SHOWN_LENGTH, MAX_SHOWN_URLS, MediaUrls,
    check_config, csp_sources, join_media_url)
from courses.repo_course import parse_courses
from repos.git_repo import GitError
from sanitize import sanitize_html
from settings import SettingsError

app = conftest.app
ASCIIDOCTOR = shutil.which('asciidoctor')
FILES_URL = '/problem/CI0112/sum/files/'

def sanitize(html: str, media: MediaUrls) -> str:
    """ Return the HTML of a statement sanitized """
    return sanitize_html(html, FILES_URL, media)

# Setting ------------------------------------------------------------------------------------------

@pytest.mark.parametrize('hosts', [[], ['media.example.edu'], ['*.ucr.ac.cr', 'a.xn--p1ai']])
def test_media_hosts(hosts):
    """ Names of hosts, and wildcards of all the hosts under a domain, are valid """
    check_config({ 'MEDIA_HOSTS': hosts })
    assert csp_sources(hosts) == [f'https://{host}' for host in hosts]

@pytest.mark.parametrize('host', ['*', '*.cr', 'cr', '', None, 'https://a.ucr.ac.cr',
    'a.ucr.ac.cr/videos', 'a.ucr.ac.cr:8443', 'a.*.ac.cr', '**.ucr.ac.cr', 'a*.ucr.ac.cr',
    'a.ucr.ac.cr ', 'a.ucr.ac.cr\n', "a.ucr.ac.cr; script-src 'unsafe-inline'", '10.0.0.4',
    '.ucr.ac.cr', 'ucr..cr', '-a.ucr.ac.cr'])
def test_invalid_media_hosts(host):
    """ Values that are not names, or that would let the pages show files of any site or change
    the CSP, are not valid """
    with pytest.raises(SettingsError):
        check_config({ 'MEDIA_HOSTS': [host] })

# Sanitizer ----------------------------------------------------------------------------------------

def test_sanitize_removes_frames_and_files_of_other_sites():
    """ Frames, and images, videos, and audio of other sites are removed; videos and audio of the
    folder show their controls, without autoplay """
    media = MediaUrls()
    html = sanitize('<iframe src="https://www.youtube.com/embed/x"></iframe>'
        '<video src="https://example.com/v.mp4"></video><img src="https://example.com/i.png">'
        '<video src="media/demo.mp4" autoplay><track src="media/demo.vtt"></video>'
        '<audio src="media/demo.mp3" autoplay></audio><audio src="https://[bad/a.mp3"></audio>',
        media)
    assert 'iframe' not in html and 'example.com' not in html and 'autoplay' not in html
    assert 'a.mp3' not in html
    assert f'src="{FILES_URL}media/demo.mp4"' in html
    assert f'src="{FILES_URL}media/demo.vtt"' in html and f'src="{FILES_URL}media/demo.mp3"' in html
    assert html.count('controls') == 4 and html.count('preload="metadata"') == 4
    assert media.warnings() == [('external_media', {
        'urls': 'https://example.com/v.mp4, https://example.com/i.png' })]

def test_sanitize_keeps_files_of_media_servers():
    """ The images, videos, audio, and posters of the hosts of MEDIA_HOSTS are kept, also with the
    start and end that Asciidoctor adds, but not their subtitles, which need CORS """
    media = MediaUrls(['Media.Example.edu', '*.ucr.ac.cr'])
    kept = ['https://media.example.edu/v.mp4', 'HTTPS://a.ucr.ac.cr/v.mp4#t=60,140',
        'https://a.b.ucr.ac.cr/v.mp4?x=1', 'https://a.ucr.ac.cr']
    for url in kept:
        html = sanitize(f'<video src="{url}" poster="{url}"><source src="{url}"></video>'
            f'<audio src="{url}"></audio><img src="{url}">', media)
        assert html.count(url) == 5, url
    assert not media.warnings()
    html = sanitize('<video src="https://a.ucr.ac.cr/v.mp4"><track src="https://a.ucr.ac.cr/v.vtt">'
        '</video>', media)
    assert 'v.mp4' in html and 'v.vtt' not in html
    assert media.warnings() == [('media_not_allowed', { 'urls': 'https://a.ucr.ac.cr/v.vtt',
        'hosts': 'media.example.edu, *.ucr.ac.cr' })]

@pytest.mark.parametrize('url', ['http://a.ucr.ac.cr/v.mp4', '//a.ucr.ac.cr/v.mp4',
    'https://ucr.ac.cr/v.mp4', 'https://aucr.ac.cr/v.mp4', 'https://.ucr.ac.cr/v.mp4',
    'https://a.ucr.ac.cr.evil.com/v.mp4', 'https://a.ucr.ac.cr:8443/v.mp4',
    'https://a.ucr.ac.cr@evil.com/v.mp4', 'https://evil.com/@a.ucr.ac.cr/v.mp4',
    'https://evil.com\\@a.ucr.ac.cr/v.mp4', 'https://evil.com\\.ucr.ac.cr/v.mp4',
    'https://evil.com#.ucr.ac.cr/v.mp4', 'https://evil.com\t.ucr.ac.cr/v.mp4',
    'https:a.ucr.ac.cr/v.mp4'])
def test_sanitize_removes_files_of_hosts_like_the_allowed_ones(url):
    """ Only the hosts of MEDIA_HOSTS over https are allowed, not other hosts that browsers read in
    URLs that look like them """
    media = MediaUrls(['*.ucr.ac.cr'])
    html = sanitize(f'<video src="{url}"></video>', media)
    assert 'src' not in html and 'v.mp4' not in html and len(media.warnings()) == 1

def test_warnings_of_removed_files_are_short():
    """ The warning of a content with many files of other sites shows a few, cut and once each """
    media = MediaUrls()
    sanitize('<img src="https://example.com/a.png">' * 3 + ''.join(
        f'<img src="https://example.com/{number}{"x" * 1000}">' for number in range(100)), media)
    [(code, params)] = media.warnings()
    urls = params['urls'].split(', ')
    assert code == 'external_media' and urls[0] == 'https://example.com/a.png'
    assert len(urls) == MAX_SHOWN_URLS and max(map(len, urls)) == MAX_SHOWN_LENGTH

# Address of the media server of a course ----------------------------------------------------------

BASE = 'https://files.media.invalid/progra2/'

@pytest.mark.parametrize('base, value, expected', [
    ('', BASE, BASE),
    ('', BASE[:-1], BASE),
    ('', 'https://files.media.invalid', 'https://files.media.invalid/'),
    ('https://a.example.edu/x/', BASE, BASE),
    (BASE, '0329-io', f'{BASE}0329-io/'),
    (BASE, 'a/b/', f'{BASE}a/b/'),
    (BASE, '../progra1', 'https://files.media.invalid/progra1/'),
    (BASE, '/videos', 'https://files.media.invalid/videos/'),
    ('', '0329-io', ''),
])
def test_join_media_url(base, value, expected):
    """ An address replaces the inherited one, and a relative one is joined to it, with a final
    slash or without it """
    assert join_media_url(base, value) == expected

def test_media_urls_are_bounded():
    """ A joined media_url is never longer than its limit, which each relative URL takes """
    value = 'x' * (MAX_MEDIA_URL_LENGTH - len(BASE) - 1)
    assert len(join_media_url(BASE, value)) == MAX_MEDIA_URL_LENGTH
    with pytest.raises(ValueError):
        join_media_url(BASE, value + 'x')

def course_of(contents: list, **fields) -> vyg.Course:
    """ Return the course of a catalog with the contents and fields """
    courses, invalid = parse_courses({ 'c': { 'type': 'course', 'name': 'CI0113',
        'contents': contents, **fields } }, '/repo')
    assert invalid == 0
    return courses['CI0113']

def test_materials_inherit_the_media_url():
    """ Each section, page, and problem takes the media_url of the material that contains it,
    joined to its own if it is relative, or replaced if it is an address. It is not serialized, so
    neither the backends nor the clients get it """
    course = course_of([{ 'type': 'page', 'file': 'top.adoc' },
        { 'type': 'section', 'folder': 'io', 'media_url': '0329-io', 'contents': [
            { 'type': 'page', 'file': 'files.adoc' },
            { 'type': 'problem', 'folder': 'sum', 'media_url': 'sum/' },
            { 'type': 'section', 'folder': 'more', 'media_url': 'https://a.example.edu/x',
                'contents': [{ 'type': 'page', 'file': 'extra.md', 'media_url': 'y' }] }] },
        { 'type': 'section', 'folder': 'loops', 'contents': [
            { 'type': 'problem', 'folder': 'fibonacci' }] }], media_url=BASE)
    for name, expected in (('top', BASE), ('files', f'{BASE}0329-io/'),
            ('sum', f'{BASE}0329-io/sum/'), ('extra', 'https://a.example.edu/x/y/'),
            ('fibonacci', BASE)):
        assert course.find_symbol(name).get_media_url() == expected, name
    assert not course.get_warnings()
    assert 'media' not in vyg.to_json(course.find_symbol('sum'))
    assert course_of([{ 'type': 'page', 'file': 'a.md' }]).find_symbol('a').get_media_url() == ''

def test_invalid_media_urls_of_the_catalog():
    """ An invalid media_url, or a relative one without an address to join it to, is ignored with
    a warning in its material, which takes the one of its parent """
    course = course_of([{ 'type': 'section', 'folder': 'io', 'media_url': 'http://a.b/',
        'contents': [{ 'type': 'page', 'file': 'files.adoc', 'media_url': ['x'] }] }],
        media_url=BASE)
    page = course.find_symbol('files')
    assert page.get_media_url() == BASE and not course.get_warnings()
    size = MAX_MEDIA_URL_LENGTH
    assert course.contents[0].get_warnings() == [
        ('invalid_media_url', { 'material': 'io', 'size': size })]
    assert page.get_warnings() == [
        ('invalid_media_url', { 'material': 'files.adoc', 'size': size })]
    course = course_of([{ 'type': 'page', 'file': 'files.adoc' }], media_url='progra2')
    assert course.get_warnings() == [('relative_media_url', { 'material': 'CI0113' })]
    assert course.find_symbol('files').get_media_url() == ''

class FakeFolder:
    """ The folder of a content with the given files, as a MaterialFolder """

    def __init__(self, *files, error: Exception = None):
        self.files = files
        self.error = error

    def entry(self, path: str):
        """ Return the entry of the path, or None if the folder does not have it """
        if self.error:
            raise self.error
        return types.SimpleNamespace(kind='file') if path in self.files else None

@pytest.mark.parametrize('url, expected', [
    ('a.mp4', f'{FILES_URL}a.mp4'),
    ('./img/a%20b.png#t=5', f'{FILES_URL}img/a%20b.png#t=5'),
    ('b.mp4#t=60,140', f'{BASE}b.mp4#t=60,140'),
    ('img/b.png', f'{BASE}img/b.png'),
    ('../b.mp4', 'https://files.media.invalid/b.mp4'),
    ('/img/logo.svg', '/img/logo.svg'),
    ('https://a.media.invalid/b.mp4', 'https://a.media.invalid/b.mp4'),
])
def test_relative_files_that_the_repo_lacks(url, expected):
    """ A relative URL is a file of the folder of the content if it has it, or else one of the
    media server of the content. The other URLs do not change """
    media = MediaUrls(['*.media.invalid'], BASE, FakeFolder('a.mp4', 'img/a b.png'))
    html = sanitize(f'<video src="{url}" poster="{url}"></video><audio src="{url}"></audio>'
        f'<img src="{url}">', media)
    assert html.count(f'="{expected}"') == 4, html
    assert not media.warnings()

def test_relative_subtitles_and_links_are_files_of_the_repo():
    """ The address of the media server is not for subtitles, which need CORS, nor links """
    html = sanitize('<video src="b.mp4"><track src="b.vtt"></video><a href="b.pdf">b</a>',
        MediaUrls(['*.media.invalid'], BASE, FakeFolder()))
    assert f'src="{BASE}b.mp4"' in html
    assert f'src="{FILES_URL}b.vtt"' in html and f'href="{FILES_URL}b.pdf"' in html

def test_relative_files_of_media_servers_that_are_not_allowed():
    """ The address of a media server that MEDIA_HOSTS does not have allows nothing: its files are
    removed, with a warning that shows their whole addresses """
    media = MediaUrls(['*.ucr.ac.cr'], BASE, FakeFolder())
    assert 'src' not in sanitize('<video src="b.mp4"></video>', media)
    assert media.warnings() == [('media_not_allowed', { 'urls': f'{BASE}b.mp4',
        'hosts': '*.ucr.ac.cr' })]

def test_errors_of_git_while_finding_files():
    """ An error of git is raised, though nh3 ignores the ones of its filter, so a content is never
    kept with the wrong addresses """
    media = MediaUrls(['*.media.invalid'], BASE, FakeFolder(error=GitError('git failed')))
    with pytest.raises(GitError):
        sanitize('<video src="b.mp4"></video>', media)

# Statements and pages -----------------------------------------------------------------------------

def test_statements_show_the_files_of_media_servers(client, professor, course_repo, monkeypatch):
    """ A statement shows the videos of the servers of MEDIA_HOSTS. Without them, its professor
    sees that the site allows none """
    course_repo.commit({ 'intro/picture/problem.html': '<h1>Picture</h1>'
        '<video src="https://files.media.invalid/a.mp4"></video>' })
    client.login(professor)
    assert '<video src="https://files.media.invalid/a.mp4"' in fetch(client,
        'picture')['statement']
    assert 'Not shown' not in client.get('/problem/CI0112/picture').text
    monkeypatch.setitem(app.config, 'MEDIA_HOSTS', [])
    MaterialCache.clear()
    assert 'a.mp4' not in fetch(client, 'picture')['statement']
    text = client.get('/problem/CI0112/picture').text
    assert 'Not shown: https://files.media.invalid/a.mp4.' in text
    assert 'this site allows no media servers' in text

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_pages_show_the_files_of_media_servers(client, professor, admin, course_repo):
    """ The macros of AsciiDoc show the videos, audio, and images of the servers of MEDIA_HOSTS,
    also in the questions. The ones of other sites are removed, and the professor sees why """
    server = 'https://files.media.invalid'
    course_repo.commit({ 'intro/_lessons/cursors.adoc': ('= Cursors\n\n'
        f'video::{server}/a.mp4[]\n\nvideo::{server}/b.mp4[start=60,end=140]\n\n'
        f'audio::{server}/c.mp3[]\n\nimage::{server}/d.png[]\n\n{server}/e.pdf[Slides]\n\n'
        'video::https://example.com/f.mp4[]\n\n[questions]\n****\n[[watched]]\n'
        f'What does it show?\n\nvideo::{server}/g.mp4[]\n\n'
        'image::http://files.media.invalid/h.png[]\n\n* (x) A cursor\n* ( ) A mouse\n****\n') })
    warning = 'Not shown: https://example.com/f.mp4, http://files.media.invalid/h.png.'
    client.login(professor)
    text = client.get('/page/CI0112/cursors').text
    for tag, name in (('video', 'a.mp4'), ('video', 'b.mp4#t=60,140'), ('audio', 'c.mp3'),
            ('img', 'd.png'), ('video', 'g.mp4')):
        assert re.search(rf'<{tag} src="?{server}/{name}"?[ >]', text), name
    assert re.search(rf'<a href="?{server}/e\.pdf"?', text)
    assert warning in text and '(*.media.invalid)' in text
    client.login(admin)
    text = client.get('/page/CI0112/cursors').text
    assert f'{server}/a.mp4' in text and 'Not shown' not in text
    assert 'f.mp4' not in text and 'h.png' not in text

def catalog_with_media_url(**fields) -> str:
    """ Return the configuration file of the sample course with the fields in its section, and the
    address of a media server in the course """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['media_url'] = BASE
    catalog['progra1']['contents'][0].update(fields)
    return json.dumps(catalog)

@pytest.mark.skipif(not ASCIIDOCTOR, reason='asciidoctor is not installed')
def test_pages_with_a_media_url(client, professor, admin, course_repo):
    """ The macros of AsciiDoc with relative paths, also in the questions, show the files of the
    folder of the page, or else the ones of the media_url of its section. A change of the catalog
    applies to pages converted before, and the professor sees the media_url that is not valid """
    page = ('= Cursors\n\nvideo::cursor.mp4[]\n\nimage::img/cursor.svg[]\n\nvideo::a.mp4[start=5]'
        '\n\nvideo::https://b.media.invalid/b.mp4[]\n\n[questions]\n****\n[[watched]]\n'
        'What does it show?\n\naudio::c.mp3[]\n\n* (x) A cursor\n* ( ) A mouse\n****\n')
    course_repo.commit({ 'intro/_lessons/cursors.adoc': page })
    client.login(professor)
    files = '/page/CI0112/cursors/files'
    def sources() -> list:
        """ The sources of the page, without the commit that the ones of its folder have """
        text = client.get('/page/CI0112/cursors').text
        urls = re.findall(r'<(?:video|audio|img) src="?([^" >]+)', text)
        commit = f'?commit={course_repo.head()}'
        assert all((commit in url) == (files in url) for url in urls)
        return [url.replace(commit, '') for url in urls if 'media.invalid' in url or files in url]
    assert sources() == [f'{files}/cursor.mp4', f'{files}/img/cursor.svg', f'{files}/a.mp4#t=5',
        'https://b.media.invalid/b.mp4', f'{files}/c.mp3']
    course_repo.commit({ 'vygoj.json': catalog_with_media_url(media_url='0329-io') })
    assert sources() == [f'{files}/cursor.mp4', f'{files}/img/cursor.svg',
        f'{BASE}0329-io/a.mp4#t=5', 'https://b.media.invalid/b.mp4', f'{BASE}0329-io/c.mp3']
    course_repo.commit({ 'vygoj.json': catalog_with_media_url(media_url='0329-io?x', tools=5) })
    assert f'{BASE}a.mp4#t=5' in sources()
    text = client.get('/page/CI0112/cursors').text
    assert 'ignored the media_url of intro, which must be' in text and 'tools' not in text
    client.login(admin)
    assert 'ignored the media_url' not in client.get('/page/CI0112/cursors').text

def test_statements_with_a_media_url(client, professor, course_repo):
    """ A statement shows the images of the folder of its problem, and the videos of the media_url
    of its section that the folder does not have """
    course_repo.commit({ 'vygoj.json': catalog_with_media_url(media_url='0329-io'),
        'intro/picture/problem.html': '<img src="img/a.png"><video src="a.mp4"></video>' })
    client.login(professor)
    statement = fetch(client, 'picture')['statement']
    assert (f'src="/problem/CI0112/picture/files/img/a.png?commit={course_repo.head()}"'
        in statement)
    assert f'src="{BASE}0329-io/a.mp4"' in statement
