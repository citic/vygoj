""" The outlines of the courses (#262): who publishes and withdraws them, the version in force in
each term, and their printable page, which everybody sees once they are published, also from the
curriculum of a plan, of an offer, and of a student. Their load is tested in
test_curriculum_load.py. See "Course outlines" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from content.rich_text import rich_html
from outlines.course_outline import CourseOutline

app = conftest.app

@pytest.fixture(name='plan_id')
def fixture_plan_id(units) -> int:
    """ The study plan 1 of ECCI, in force, with CI-0112 (course 1), whose requisite is CI-0110,
    CI-0113 (2), and MA-0291 (3), which EF teaches """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705', 'start_year': 2020 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    support.add_service_courses(app, units['EF'], [('MA-0291', 'Cálculo', 4, 1)])
    support.add_plan_courses(app, 1, [('MA-0291', 'Cálculo', 4, 1, units['EF'])])
    return 1

def starts(course_id: int = 1) -> list:
    """ Return the ids and starts of the outlines of the course, as the pages list them """
    with app.app_context():
        return [(outline.id, outline.start_name())
            for outline in CourseOutline.of_courses([course_id])[course_id]]

def publish(client, *outline_ids, year=2027, term='I', plan_id=1):
    """ Publish the outlines from the term """
    return client.post(f'/admin/plans/{plan_id}/outlines/publish', data={
        'outline_id': list(outline_ids), 'start_year': year, 'start_term': term })

def withdraw(client, outline_id, plan_id=1):
    """ Withdraw the outline """
    return client.post(f'/admin/plans/{plan_id}/outlines/withdraw', data={
        'outline_id': outline_id })

def text_of(page) -> str:
    """ Return the text of the page without its tags, with single spaces """
    return ' '.join(html.unescape(re.sub('<[^>]*>', ' ', page.text)).split())

# Publication --------------------------------------------------------------------------------------

def test_publish_and_withdraw(client, admin, plan_id, log_events):
    """ The head publishes the chosen outlines from a term, and withdraws them, which leaves them
    as they were before """
    client.login(admin)
    first, second = support.add_outline(app, 'CI-0112'), support.add_outline(app, 'CI-0113')
    response = publish(client, first)
    assert response.status_code == 302 and response.location.endswith('#outlines')
    assert starts() == [(first, '2027-I')] and starts(2) == [(second, '')]
    assert log_events('course_outline')[-1]['data'] == { 'action': 'publish', 'outline_id': first,
        'code': 'CI-0112', 'start_year': 2027, 'start_term': 'I' }
    assert withdraw(client, first).status_code == 302
    assert starts() == [(first, '')]
    event = log_events('course_outline')[-1]['data']
    assert event['action'] == 'withdraw' and event['deleted'] is False
    # Every one at once
    publish(client, first, second, term='')
    assert starts() == [(first, '2027')] and starts(2) == [(second, '2027')]
    assert plan_id

def test_versions(client, admin, plan_id):
    """ A new outline replaces the one that starts in the same term, and the others stay. One that
    is withdrawn is deleted if the course has another one that is not published """
    assert plan_id
    client.login(admin)
    old = support.add_outline(app, 'CI-0112', (2025, 'I'))
    current = support.add_outline(app, 'CI-0112', (2027, 'I'))
    draft = support.add_outline(app, 'CI-0112')
    publish(client, draft)
    assert starts() == [(draft, '2027-I'), (old, '2025-I')]
    newest = support.add_outline(app, 'CI-0112')
    withdraw(client, old)
    assert starts() == [(newest, ''), (draft, '2027-I')]
    assert current not in dict(starts())

@pytest.mark.parametrize('fields', [{ 'year': '' }, { 'year': 1 }, { 'term': 'IV' }])
def test_wrong_start(client, admin, plan_id, fields):
    """ An outline needs a year, and a term of the institutions if any """
    assert plan_id
    client.login(admin)
    outline_id = support.add_outline(app, 'CI-0112')
    assert publish(client, outline_id, **fields).status_code == 302
    assert starts() == [(outline_id, '')]
    with client.session_transaction() as session:
        assert session['_flashes'][0][0] == 'error'

def test_nothing_chosen(client, admin, plan_id):
    """ A publication needs an outline that is not published, of a course of the plan """
    assert plan_id
    client.login(admin)
    outline_id = support.add_outline(app, 'CI-0112', (2025, 'I'))
    for chosen in ([], [outline_id], [999], ['x']):
        publish(client, *chosen)
        assert starts() == [(outline_id, '2025-I')]
    assert withdraw(client, 999).status_code == 404

def test_who_publishes(client, professor, make_user, units, plan_id):
    """ Who heads a unit that contains the one of the plan publishes the outlines of the courses
    that their units teach, and nobody else """
    head = make_user('head', roles=['professor'])
    support.set_head(app, units['FI'], head)
    own, other = support.add_outline(app, 'CI-0112'), support.add_outline(app, 'MA-0291')
    client.login(professor)
    assert publish(client, own).status_code in (403, 404)
    assert withdraw(client, own).status_code in (403, 404)
    client.login(head)
    publish(client, own, other)
    assert starts() == [(own, '2027-I')] and starts(3) == [(other, '')]
    assert plan_id

def test_in_force(client, plan_id):
    """ The outline in force on a date is the last one that started, and the curricula show the
    next one if there is none yet """
    assert client and plan_id
    old = support.add_outline(app, 'CI-0112', (2025, ''))
    new = support.add_outline(app, 'CI-0112', (2027, 'II'))
    support.add_outline(app, 'CI-0112')
    support.add_outline(app, 'CI-0113')
    with app.app_context():
        def found(method, year, month):
            return { course: outline.id for course, outline
                in method([1, 2], datetime.date(year, month, 1)).items() }
        assert found(CourseOutline.in_force, 2024, 12) == {}
        assert found(CourseOutline.in_force, 2025, 1) == { 1: old }
        assert found(CourseOutline.in_force, 2027, 6) == { 1: old }
        assert found(CourseOutline.in_force, 2027, 12) == { 1: new }
        assert found(CourseOutline.shown, 2024, 12) == { 1: old }

# Page ---------------------------------------------------------------------------------------------

def test_outline_page(client, plan_id):
    """ A visitor sees a published outline, with the data of the plan, in the language of the page,
    its contents numbered as a tree, and nothing that its author could inject """
    support.set_requisites(app, 1, { 'CI-0112': ('CI-0110', '') })
    outline_id = support.add_outline(app, 'CI-0112', (2027, 'I'))
    page = client.get(f'/outline/{outline_id}', headers={ 'Accept-Language': 'es' })
    text = text_of(page)
    for part in ('Programa del curso', 'CI-0112', 'Programación I', 'CI-0110', '2027-I',
            'Un curso de objetos .', 'Con proyectos.', 'Programar con objetos', 'Reutilizar código',
            'Un libro', 'Créditos 4'):
        assert part in text, part
    assert '<em>objetos</em>' in page.text and '<em>Un libro</em>' in page.text
    assert 'alert(1)' not in page.text
    assert support.cells(page, 'topic', 'th')[-4:] == ['1. Objetos', '1.1 Métodos', '1.2 Pruebas',
        '2. Archivos']
    # A topic has its objectives only if they are not the ones of the topic that contains it
    assert support.cells(page, 'objectives') == ['1', '', '1, 2', '2']
    assert support.cells(page, 'concepts') == ['Clase', 'Invocación', '', '']
    english = text_of(client.get(f'/outline/{outline_id}', headers={ 'Accept-Language': 'en' }))
    assert 'A course of objects.' in english and '1. Objects' in english
    assert plan_id

def test_draft_page(client, professor, admin, plan_id):
    """ Only who manages the unit sees an outline that is not published, with what it lacks """
    assert plan_id
    outline_id = support.add_outline(app, 'CI-0112', references=[])
    assert client.get(f'/outline/{outline_id}').status_code == 404
    client.login(professor)
    assert client.get(f'/outline/{outline_id}').status_code == 404
    client.login(admin)
    page = client.get(f'/outline/{outline_id}')
    assert page.status_code == 200 and 'draft_notice' in page.text
    assert 'document_warnings' in page.text
    assert client.get('/outline/999').status_code == 404

def test_chosen_plan(client, units, plan_id):
    """ The page has the data of the course in the plan of its URL, which must have the course and
    be one that the user sees """
    support.add_degree(app, units['ECCI'], code='4208', title='Otra', plans=[{ 'code': '1',
        'start_year': 2021 }, { 'code': '2' }])
    support.add_plan_courses(app, 3, [('CI-0112', 'Programación I', 7, 1)])
    support.add_plan_courses(app, 4, [('CI-0112', 'Programación I', 8, 1)])
    outline_id = support.add_outline(app, 'CI-0113', (2027, 'I'))
    assert client.get(f'/outline/{outline_id}?plan=3').status_code == 404
    outline_id = support.add_outline(app, 'CI-0112', (2027, 'I'))
    assert 'Credits 4' in text_of(client.get(f'/outline/{outline_id}?plan={plan_id}'))
    assert 'Credits 7' in text_of(client.get(f'/outline/{outline_id}?plan=3'))
    # A plan in preparation
    assert client.get(f'/outline/{outline_id}?plan=4').status_code == 404
    assert client.get(f'/outline/{outline_id}?plan=x').status_code == 404
    assert client.get(f'/outline/{outline_id}').status_code == 200

@pytest.mark.parametrize('text, is_inline, expected', [
    ('# Title\n\nA *b*', False, '<p><strong>Title</strong></p>\n<p>A <em>b</em></p>'),
    ('- a\n- b', False, '<ul>\n<li>a</li>\n<li>b</li>\n</ul>'),
    ('A _b_', True, 'A <em>b</em>'),
    ('[x](javascript:alert(1))', True, '<a rel="noopener noreferrer">x</a>'),
    ('[x](/logout)', True, '<a rel="noopener noreferrer">x</a>'),
    ('![x](https://a.b/c.png)<b onclick="x">c</b>', True, 'c'),
    ('<style>p {}</style>a', True, 'a')])
def test_rich_html(text, is_inline, expected):
    """ The texts have only the format of a document, without images, styles, nor scripts """
    assert rich_html(text, is_inline) == expected

# Links --------------------------------------------------------------------------------------------

def test_links(client, admin, plan_id):
    """ The boxes of the courses open their published outlines, in the curriculum of a plan, and in
    the one of an offer, the outline of its term """
    old = support.add_outline(app, 'CI-0112', (2025, 'I'))
    new = support.add_outline(app, 'CI-0112', (2090, 'I'))
    draft = support.add_outline(app, 'CI-0113')
    support.add_offer(app, plan_id, year=2090, term='II')
    def links(url):
        page = client.get(url).text
        return [int(number) for number in re.findall(r'/outline/(\d+)\?plan=1', page)]
    assert links('/unit/3?plan=1') == [old]
    assert links('/unit/3?offer=1') == [new]
    client.login(admin)
    page = client.get('/unit/3?plan=1').text
    assert re.search(rf'data-outline-url="?/outline/{old}\?plan=1', page)
    assert set(links('/unit/3?plan=1')) == { old, new, draft }

def test_visitors_see_no_drafts(client, plan_id):
    """ The page of the unit tells nobody else that an outline is not published """
    assert plan_id
    draft = support.add_outline(app, 'CI-0112')
    page = client.get('/unit/3?plan=1').text
    assert f'/outline/{draft}' not in page and 'course_outlines' not in page
