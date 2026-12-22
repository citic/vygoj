""" The media servers of the MEDIA_HOSTS setting (src/content/media_urls.py, #215), whose images,
videos, and audio the statements and pages may show: the values of the setting, the URLs that the
sanitizer keeps, and the warnings of the professor. The browser that plays them is in
browser/test_page_behavior.py, and the CSP in test_security.py. It uses the helpers of
test_problems.py """
import re
import shutil

import pytest

import conftest
from test_problems import fetch
from content.material_cache import MaterialCache
from content.media_urls import (MAX_SHOWN_LENGTH, MAX_SHOWN_URLS, MediaUrls, check_config,
    csp_sources)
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
