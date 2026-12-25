""" The icons before the names of the problems and pages in the contents of a course, which tell
their kinds: a problem, whose icon is the button of its information, a page, or a page that plays a
video or audio (page_media() of src/courses/material_points.py, material_icon() of
templates/contents_macros.html) """
import json
import re

import pytest

import conftest
import support
import vyg
from test_material_dates import FUTURE, commit_dates
from courses.material_points import page_media

app = conftest.app

# Files of the pages that the tests add to the sample course, by their names
PAGES = {
    'video': '# Video\n\n<video src="a.mp4"></video>\n',
    'audio': '# Audio\n\n<audio src="a.mp3"></audio>\n',
    'both': '# Both\n\n<audio src="a.mp3"></audio>\n\nText\n\n<video src="a.mp4"></video>\n',
    'text': '# Text\n\nThe tags `<video>` and `<audio>` play media\n',
}

def icons(response) -> list:
    """ Return the icons of the problems and pages of the contents, in order, as (element, title,
    glyph, what the row tells that its page plays) """
    rows = re.findall(r'<tr ([^>]*)>\s*<td class="?name"?>\s*'
        r'<(button|span) ([^>]*material_icon[^>]*)>([^<]*)<', response.text)
    def attribute(name: str, attributes: str) -> str | None:
        match = re.search(rf'(?:^|\s){name}=(?:"([^"]*)"|([^\s">]+))', attributes)
        return match and (match[1] or match[2])
    return [(element, attribute('title', attributes), glyph, attribute('data-media', row))
        for row, element, attributes, glyph in rows]

@pytest.mark.parametrize('parts, media', [(['<p>Text</p>'], ''), (['', '<video src="a">'], 'video'),
    (['<audio src="a">', ''], 'audio'), (['<audio src="a">', '<video src="b">'], 'video'),
    (['<code>&lt;video&gt;</code>'], '')])
def test_media_of_a_page(parts: list, media: str):
    """ A page plays the media of any of its parts, a video before audio, never the tags that its
    text shows """
    page = vyg.Page({ 'type': 'page', 'file': 'a.md' }, None)
    page.content_parts = parts
    assert page_media(page) == media

def test_icons_of_the_contents(client, professor, course_repo):
    """ Each kind of material has its icon, the one of a problem a button, and the names of the
    kinds are in the language of the user """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'][1:] = [
        { 'type': 'page', 'file': f'_lessons/{name}.md' } for name in PAGES]
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), 'intro/_lessons/a.mp4': 'fake video',
        'intro/_lessons/a.mp3': 'fake audio',
        **{ f'intro/_lessons/{name}.md': text for name, text in PAGES.items() } })
    client.login(professor)
    assert icons(client.get('/course/CI0112')) == [('button', 'Problem information', '', None),
        ('span', 'Video', 'videocam', 'video'), ('span', 'Audio', 'volume_up', 'audio'),
        ('span', 'Video', 'videocam', 'video'), ('span', 'Page', 'description', None)]
    response = client.get('/course/CI0112', headers={ 'Accept-Language': 'es' })
    assert [title for _, title, _, _ in icons(response)] == ['Información del problema', 'Video',
        'Audio', 'Video', 'Página']

def test_icons_before_the_contents_open(client, student, professor, course_repo):
    """ The icon of a problem that a student cannot open yet only tells its kind, since its
    information is not available either """
    assert professor
    commit_dates(course_repo, { 'intro': { 'start': 2 } })
    support.enroll(app, student, support.add_section(app, **FUTURE))
    client.login(student)
    response = client.get('/course/CI0112')
    assert [icon[:2] for icon in icons(response)][:3] == [('span', 'Problem')] * 3
    assert 'material_info' not in response.text
