""" The search of the header (#250, src/menus/site_search.py): the courses, problems, pages, and
academic units that each user finds, only the ones that they may open now, without regard to case
nor accents. See "Search of the site" in design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from courses.section_deadline import SectionDeadline
from db import db
from menus import site_search
from menus.site_search import SiteSearch
from users import User

app = conftest.app
NOW = support.TERM_SECTION
# A course of a concurrent programming catalog, with a draft, and words shared by its materials,
# the sections that contain them, and the course
CATALOG = { 'type': 'course', 'name': 'CI0117', 'title': 'Programación concurrente',
    'contents': [
        { 'type': 'problem', 'folder': 'hello', 'title': 'Hola mundo' },
        { 'type': 'section', 'folder': 'sync', 'title': 'Sincronización', 'contents': [
            { 'type': 'problem', 'folder': 'barber', 'title': 'Barbería con semáforos' },
            { 'type': 'problem', 'folder': 'high', 'title': 'Semáforo' },
            { 'type': 'problem', 'folder': 'secret', 'title': 'Semáforo sin terminar',
                'status': 'draft' },
            { 'type': 'page', 'file': 'reading.md', 'title': 'Lectura: <b>semáforos</b>' },
            { 'type': '_problem', 'folder': 'old', 'title': 'Semáforo viejo' } ] } ] }
FILES = { 'vygoj.json': json.dumps({ 'CI0117': CATALOG }),
    **{ f'{folder}/problem.md': '# Title\n\nStatement\n'
        for folder in ('hello', 'sync/barber', 'sync/high', 'sync/secret', 'sync/old') },
    'sync/reading.md': '# Title\n\nText\n' }

def search(client, text: str) -> str:
    """ Return the HTML of what the text finds """
    response = client.get('/menu/search', query_string={ 'q': text })
    assert response.status_code == 200 and response.headers['Cache-Control'] == 'no-store'
    return response.text

def results(client, text: str) -> dict:
    """ Return what the text finds, as {kind: [(name, place, URL)]} """
    groups = {}
    for kind, rows in re.findall(r'<section class="?found_(\w+)"?[^>]*>(.*?)</section>',
            search(client, text), re.DOTALL):
        groups[kind] = []
        for row in re.findall(r'<a class="?result.*?</a>', rows, re.DOTALL):
            caption, place = re.search(r'class="?caption"?>(.*?)<small class="?place"?>'
                r'(.*?)</small>', row, re.DOTALL).groups()
            name = html.unescape(re.sub(r'<[^>]*>', '', caption)).strip()
            groups[kind].append((name, html.unescape(place).strip(),
                re.search(r'href="?([^">\s]+)', row)[1]))
    return groups

def names(client, text: str) -> list:
    """ Return the names of everything that the text finds """
    return [row[0] for rows in results(client, text).values() for row in rows]

@pytest.fixture(name='repo')
def fixture_repo(professor, make_repo):
    """ The repo of the professor with the course of CATALOG """
    return make_repo(professor, FILES, 'concurrent')

@pytest.fixture(name='section_id')
def fixture_section_id(student, repo) -> int:
    """ The section of the term of today of the course, where the student is enrolled """
    assert repo
    section_id = support.add_section(app, 'CI0117', **NOW)
    support.enroll(app, student, section_id)
    return section_id

# Courses ------------------------------------------------------------------------------------------

def test_what_a_student_finds(client, student, section_id):
    """ A student finds their course, by its code or its title, and its problems and pages, with
    their numbers, without the draft nor the disabled one """
    assert section_id
    client.login(student)
    course = ('CI0117 Programación concurrente', 'Section 001, 2026-I', '/course/CI0117')
    for text in ('ci0117', 'PROGRAMACION', '  concurrente ci01 '):
        assert results(client, text) == { 'courses': [course] }, text
    assert results(client, 'semaforos') == {
        'problems': [('Barbería con semáforos', 'CI0117 · Problem 2.1', '/problem/CI0117/barber')],
        'pages': [('Lectura: <b>semáforos</b>', 'CI0117 · Page 2.4', '/page/CI0117/reading')] }
    # The exact title goes first
    assert names(client, 'Semáforo') == ['Semáforo', 'Barbería con semáforos',
        'Lectura: <b>semáforos</b>']

def test_words_of_what_contains_a_material(client, student, section_id):
    """ The words of the course and of the sections that contain a material, and its number, help to
    find it, but they do not find it alone """
    assert section_id
    client.login(student)
    assert names(client, 'ci0117 hola') == ['Hola mundo']
    assert names(client, 'sincronizacion barbe') == ['Barbería con semáforos']
    assert names(client, 'ci0117 2.2') == ['Semáforo']
    assert not names(client, 'sincronizacion')
    assert not names(client, 'hola semaforo')

def test_the_words_are_marked(client, student, section_id):
    """ The words are marked in the names, also with accents, and the names are text, not HTML """
    assert section_id
    client.login(student)
    assert 'Barbería con <mark>semáf</mark>oros' in search(client, 'semaf')
    # The minifier of the pages writes &gt; as >
    page = search(client, 'lectura b').replace('&gt;', '>')
    assert '<mark>Lectura</mark>: &lt;<mark>b</mark>>semáforos&lt;/<mark>b</mark>>' in page
    with app.test_request_context():
        found = SiteSearch('su sum', None)
        assert found.pieces('Sum İsu') == [('Sum', True), (' İ', False), ('su', True)]
        assert SiteSearch('.*', None).pieces('a.*b') == [('a', False), ('.*', True), ('b', False)]

def test_what_has_not_opened_is_not_found(client, student, professor, section_id):
    """ A student does not find a problem before it opens, but they find it after it closes, when
    they still read it. Its dates do not hide it from the professor """
    moment = datetime.datetime.now(datetime.timezone.utc)
    day = datetime.timedelta(days=1)
    with app.app_context():
        db.session.add(SectionDeadline(section_id=section_id, material='high', start=moment + day))
        db.session.add(SectionDeadline(section_id=section_id, material='barber',
            deadline=moment - day))
        db.session.commit()
    client.login(student)
    assert names(client, 'semaforo') == ['Barbería con semáforos', 'Lectura: <b>semáforos</b>']
    client.login(professor)
    assert 'Semáforo' in names(client, 'semaforo')

def test_what_a_professor_finds(client, professor, make_user, section_id):
    """ Who owns the repo also finds the drafts. Another professor of a section finds what its
    students see, and who neither teaches nor prepares the course finds nothing of it """
    assert section_id
    client.login(professor)
    assert results(client, 'terminar') == { 'problems': [('Semáforo sin terminar',
        'CI0117 · Problem 2.3', '/problem/CI0117/secret')] }
    assert not names(client, 'viejo')
    other = make_user('other', roles=('professor',))
    client.login(other)
    assert not names(client, 'semaforo') and not names(client, 'ci0117')
    support.add_section(app, 'CI0117', professor_ids=[other.id], **{ **NOW, 'number': 2 })
    assert results(client, 'ci0117')['courses'][0][1] == 'Section 002, 2026-I'
    assert 'Semáforo' in names(client, 'semaforo') and not names(client, 'terminar')

def test_version_that_the_student_sees(client, student, repo, section_id):
    """ The search has the version of the section of the student, not the last one of the repo """
    assert section_id
    catalog = json.loads(json.dumps(CATALOG))
    catalog['contents'][0]['title'] = 'Saludo'
    repo.commit({ 'vygoj.json': json.dumps({ 'CI0117': catalog }) })
    client.login(student)
    assert names(client, 'mundo') == ['Hola mundo'] and not names(client, 'saludo')

def test_what_an_administrator_finds(client, admin, student, section_id):
    """ An administrator, who may enter every course, finds any one by its code, and its materials
    with it, and also without it once they visit the course """
    assert section_id
    client.login(admin)
    assert results(client, 'ci01')['courses'] == [('CI0117 Programación concurrente',
        'Course of another professor', '/course/CI0117')]
    assert names(client, 'ci0117 hola') == ['Hola mundo']
    assert not names(client, 'hola')
    client.get('/course/CI0117')
    assert names(client, 'hola') == ['Hola mundo']
    with app.app_context():
        db.session.execute(db.text('UPDATE enrollments SET withdrawn_at = now()'))
        db.session.commit()
    client.login(student)
    assert not names(client, 'ci0117') and not names(client, 'hola')

def test_a_search_has_few_results(client, professor, make_repo, monkeypatch):
    """ Each kind has a limit, and a message tells that there are more. Only the first courses of
    the menu are searched """
    courses = [f'AB{number:02d}' for number in range(10)]
    make_repo(professor, { 'vygoj.json': json.dumps({ name: { 'type': 'course', 'name': name,
        'title': 'Many', 'contents': [] } for name in courses }) })
    client.login(professor)
    assert [row[0] for row in results(client, 'many')['courses']] == [f'{name} Many'
        for name in courses[:8]]
    assert 'There are more results' in search(client, 'many')
    assert 'There are more results' not in search(client, 'ab03')
    monkeypatch.setattr(site_search, 'MAX_SEARCHED_COURSES', 3)
    assert len(results(client, 'many')['courses']) == 3

# Units --------------------------------------------------------------------------------------------

def test_visitors_find_only_the_units(client, section_id):
    """ Visitors find the units of every institution, by their names, acronyms, and the prefixes of
    their courses, with the ones that contain them """
    assert section_id
    ucr = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    science = support.add_unit(app, 'Facultad de Ciencias', ucr)
    math = support.add_unit(app, 'Escuela de Matemática', science, acronym='EMat',
        course_prefixes=['MA'])
    other = support.add_unit(app, 'Instituto Matemático')
    school = ('Escuela de Matemática (EMat)', 'UCR › Facultad de Ciencias', f'/unit/{math}')
    institute = ('Instituto Matemático', 'Institution', f'/institutions/{other}')
    assert results(client, 'matematic') == { 'units': [institute, school] }
    # The whole prefix goes first
    assert results(client, 'MA') == { 'units': [school, institute] }
    assert results(client, 'emat escuela') == { 'units': [school] }
    assert not results(client, 'semaforo') and not results(client, 'ci0117')

def test_unit_with_the_characters_of_a_pattern(client):
    """ The characters that LIKE understands are common ones """
    support.add_unit(app, 'Escuela 100%')
    assert names(client, '0%') == ['Escuela 100%']
    assert not names(client, 'e%a') and not names(client, 'Escuela_100')

@pytest.mark.parametrize('text', ['', ' ', 'a', ' a ', '\x00', '%', 'zz', '\\', "'; --", 'é' * 5000,
    'zz ' * 5000])
def test_searches_that_find_nothing(client, admin, section_id, text):
    """ A text that is too short finds nothing, not everything, and a long one is cut """
    assert section_id
    support.add_unit(app, 'Universidad')
    for user in (None, admin):
        if user:
            client.login(user)
        assert not results(client, text)
    is_search = len(text.strip()) > 1
    assert ('Nothing was found.' in search(client, text)) == is_search

def test_search_without_courses(client, student):
    """ A user without courses finds the units """
    support.add_unit(app, 'Universidad')
    client.login(student)
    assert names(client, 'univ') == ['Universidad']
    with app.app_context():
        assert db.session.get(User, student.id)
