""" The menus of courses and academic units of the header (#250): the courses that each user may
enter, and the units of who works in them or heads them, by how much they visit them lately, and the
stars that keep some of them at the start. See "Menus of courses and units" in design/readme.adoc
"""
import datetime
import html
import json
import re

import pytest

import conftest
import support
from courses.repo_course import RepoCourse
from daily_activity import DailyActivity
from db import db
from menus import star, unit_menu
from menus.star import Star
from menus.unit_visit import UnitVisit
from units import unit_professor
from units.academic_unit import AcademicUnit

app = conftest.app
TODAY = datetime.date.today()
# The dates of a section of the term of today, and of one that ended
NOW = support.TERM_SECTION
PAST = { 'year': 2025, 'term': 'II', 'start_date': TODAY - datetime.timedelta(days=300),
    'end_date': TODAY - datetime.timedelta(days=180) }

def read_menu(client, name: str) -> str:
    """ Return the HTML of the lists of the menu, unescaped """
    response = client.get(f'/menu/{name}')
    assert response.status_code == 200 and response.headers['Cache-Control'] == 'no-store'
    return html.unescape(response.text)

def rows_of(page: str) -> list:
    """ Return the rows of the lists of a menu, as (name, details, whether it has a star) """
    return [(name, re.sub(r'\s+', ' ', details).strip(), pressed == 'true')
        for pressed, name, details in re.findall(r'(?:aria-pressed="?(\w+)"?(?:(?!</li>).)*?)?'
            r'<strong class="?code"?>([^<]*)</strong>(?:(?!</li>).)*?<small>([^<]*)</small>', page,
            re.DOTALL)]

def names_of(client, name: str) -> list:
    """ Return the names of the rows of the menu """
    return [row[0] for row in rows_of(read_menu(client, name))]

def give_star(client, url: str, starred: str = 'true') -> int:
    """ Give a star to the item of the menu, or take it, and return the status of the answer """
    return client.post(f'/menu/{url}/star', data={ 'starred': starred }).status_code

def catalog(*names) -> dict:
    """ Return the files of a repo with a course of each name, without contents """
    return { 'vygoj.json': json.dumps({ name: { 'type': 'course', 'name': name,
        'title': f'Course {name}', 'contents': [] } for name in names }) }

def visit(user: support.TestUser, course: str, days: int = 0, visits: int = 1):
    """ Store visits of the user to a course some days ago """
    with app.app_context():
        db.session.add(DailyActivity(user_id=user.id, day=TODAY - datetime.timedelta(days=days),
            course=course, section_code='0000x00000', shared=False, visits=visits, runs=0,
            saves=0, answers=0, last_active=datetime.datetime.now(datetime.timezone.utc)))
        db.session.commit()

# Courses ------------------------------------------------------------------------------------------

def test_courses_of_a_student(client, student, course_repo):
    """ A student has the courses where they are enrolled, with the section that they see, and none
    without enrollments """
    assert course_repo
    client.login(student)
    assert 'You have no courses yet' in read_menu(client, 'courses')
    support.enroll(app, student, support.add_section(app, **PAST))
    support.enroll(app, student, support.add_section(app, **NOW))
    page = read_menu(client, 'courses')
    assert rows_of(page) == [('CI0112', 'Section 001, 2026-I', False)]
    assert 'I am enrolled' in page and re.search(r'href="?/course/CI0112\b', page)

def test_courses_of_a_professor(client, professor, make_user, make_repo):
    """ A professor has each course once: the ones that they teach now with their current sections,
    the ones that they only taught, with the last one, and the prepared ones, and also the ones
    that they take """
    other = make_user('other', roles=('professor',))
    make_repo(professor, catalog('A1', 'B2', 'C3'))
    make_repo(other, catalog('D4', 'E5', 'F6'), 'others')
    support.add_section(app, 'A1', **NOW)
    support.add_section(app, 'A1', **{ **NOW, 'number': 2 })
    support.add_section(app, 'A1', **PAST)
    support.add_section(app, 'B2', **PAST)
    support.add_section(app, 'D4', professor_ids=[professor.id], **PAST)
    support.enroll(app, professor, support.add_section(app, 'E5', **NOW))
    client.login(professor)
    page = read_menu(client, 'courses')
    assert rows_of(page) == [('A1', 'Sections 001, 002, 2026-I', False),
        ('E5', 'Section 001, 2026-I', False), ('B2', 'Prepared course', False),
        ('C3', 'Prepared course', False), ('D4', 'Section 001, 2025-II', False)]
    assert re.findall(r'data-role="?(\w+)', page) == ['teaches', 'takes', 'prepares', 'prepares',
        'teaches']
    # Who is not a professor anymore only has the ones that they take
    client.login(make_user('left', roles=('student',)))
    assert not names_of(client, 'courses')

def test_courses_by_their_visits(client, professor, make_repo):
    """ The most visited courses go first: a visit weighs half after 14 days, nothing after some
    months, and a current section as much as a visit of today """
    make_repo(professor, catalog('A1', 'B2', 'C3', 'D4', 'E5'))
    support.add_section(app, 'E5', **NOW)
    visit(professor, 'B2', days=28, visits=8)
    visit(professor, 'C3', visits=3)
    visit(professor, 'D4', days=200, visits=1000)
    client.login(professor)
    assert names_of(client, 'courses') == ['C3', 'B2', 'E5', 'A1', 'D4']
    with app.app_context():
        assert DailyActivity.course_weights(professor.id) == pytest.approx({ 'B2': 2, 'C3': 3 })

def test_visits_of_the_pages_of_a_course_count(client, professor, course_repo):
    """ Opening the page of a course, or of a problem of it, is a visit to the course """
    assert course_repo
    client.login(professor)
    for url in ('/course/CI0112', '/problem/CI0112/sum', '/course/missing', '/'):
        client.get(url)
    with app.app_context():
        assert DailyActivity.course_weights(professor.id) == pytest.approx({ 'CI0112': 2 })

def test_menu_has_few_courses(client, professor, make_repo):
    """ The menu has room for some courses, and loads only them, the ones with a star first """
    names = [f'C{number:02d}' for number in range(12)]
    make_repo(professor, catalog(*names))
    client.login(professor)
    assert names_of(client, 'courses') == names[:10]
    assert give_star(client, 'courses/C11') == 204
    assert rows_of(read_menu(client, 'courses'))[0] == ('C11', 'Prepared course', True)
    assert names_of(client, 'courses') == ['C11', *names[:9]]

def test_courses_that_the_user_may_not_enter(client, student, course_repo):
    """ A course that the user visited, or gave a star to, leaves the menu when they may not enter
    it anymore, and comes back with its star """
    assert course_repo
    section_id = support.add_section(app, **NOW)
    client.login(student)
    visit(student, 'CI0112')
    assert not names_of(client, 'courses')
    assert give_star(client, 'courses/CI0112') == 404
    support.enroll(app, student, section_id)
    assert give_star(client, 'courses/CI0112') == 204
    assert rows_of(read_menu(client, 'courses'))[0][2]
    with app.app_context():
        db.session.execute(db.text('UPDATE enrollments SET withdrawn_at = now()'))
        db.session.commit()
    assert not names_of(client, 'courses')
    # The star may be taken anyway
    assert give_star(client, 'courses/CI0112', 'false') == 204
    assert support.count(app, Star) == 0

def test_courses_of_an_administrator(client, admin, course_repo):
    """ An administrator, who may enter every course, has the ones that they visit, but not the ones
    that their repo no longer has """
    assert course_repo
    client.login(admin)
    assert not names_of(client, 'courses')
    client.get('/course/CI0112')
    page = read_menu(client, 'courses')
    assert rows_of(page) == [('CI0112', 'Course of another professor', False)]
    assert 'I administer it' in page
    with app.app_context():
        db.session.execute(db.update(RepoCourse).values(hidden=True))
        db.session.commit()
    assert not names_of(client, 'courses')

def test_menu_of_courses_needs_a_session(client):
    """ Visitors have no courses nor stars """
    assert client.get('/menu/courses').status_code == 401
    assert give_star(client, 'courses/CI0112') == give_star(client, 'units/1') == 401

# Units --------------------------------------------------------------------------------------------

def test_units_of_visitors(client, units, student):
    """ Visitors, and who has no units yet, start from the institutions, whose links show their
    units. Only logged users give stars """
    assert units
    institutions = [('UCR', 'Universidad de Costa Rica', False),
        ('UNA', 'Universidad Nacional', False)]
    page = read_menu(client, 'units')
    assert rows_of(page) == institutions
    assert re.search(rf'href="?/institutions/{units["UCR"]}\b', page)
    assert 'class="star"' not in page and 'csrf' not in page
    client.login(student)
    page = read_menu(client, 'units')
    assert rows_of(page) == institutions and 'aria-pressed' in page

def test_own_units(client, units, professor):
    """ A professor has the units where they work, the base ones first, by their acronyms, or by
    their names without one, and the ones that they head. The computed status does not matter: they
    teach no section """
    lab = support.add_unit(app, 'Laboratorio', units['ECCI'])
    for unit_id, fields in ((lab, { 'is_base': False }),
            (units['EIE'], { 'is_base': False, 'status': 'on_leave' }),
            (units['ECCI'], { 'is_base': True }), (units['FC'], { 'status': 'retired' }),
            (units['EF'], { 'status': 'inactive' }), (units['UNA'], { 'is_base': True })):
        support.add_professor(app, unit_id, professor, **fields)
    with app.app_context():
        for name in ('ECCI', 'FI'):
            AcademicUnit.find(units[name]).head_id = professor.id
        db.session.commit()
    client.login(professor)
    page = read_menu(client, 'units')
    assert rows_of(page) == [('ECCI', 'Escuela de Computación · Base unit · I head it', False),
        ('UNA', 'Universidad Nacional · Base unit', False), ('Laboratorio', 'ECCI', False),
        ('EIE', 'Escuela de Eléctrica', False), ('FI', 'Facultad de Ingeniería · I head it',
            False)]
    assert re.search(rf'href="?/unit/{units["UNA"]}\b', page) and '/institutions/' not in page

def test_units_that_are_not_own(client, units, make_user):
    """ Who lost the role of professor has no units of their own, nor a professor of none """
    former = make_user('former')
    support.add_professor(app, units['ECCI'], former)
    for user in (former, make_user('new', roles=('professor',))):
        client.login(user)
        assert 'own_units' not in read_menu(client, 'units'), user.username

def test_menu_has_few_units(client, units, professor, monkeypatch):
    """ The lists have room for some units, the base one among them """
    monkeypatch.setattr(unit_professor, 'MAX_OWN_UNITS', 2)
    monkeypatch.setattr(unit_menu, 'MAX_UNITS', 1)
    assert names_of(client, 'units') == ['UCR']
    for name, is_base in (('FI', False), ('FC', False), ('ECCI', True)):
        support.add_professor(app, units[name], professor, is_base=is_base)
    client.login(professor)
    assert names_of(client, 'units') == ['ECCI', 'FI']

def test_most_visited_units(client, units, student):
    """ The units that the user visits go by the weight of their visits, which halves every 14
    days, also the institutions, whose page has their tree. What a script asks for, or what does not
    exist, is not a visit """
    client.login(student)
    for name, times in (('ECCI', 3), ('EIE', 1), ('FC', 2)):
        for _ in range(times):
            assert client.get(f'/unit/{units[name]}').status_code == 200
    client.get(f'/institutions/{units["UNA"]}')
    client.get(f'/unit/{units["FI"]}', headers={ 'Sec-Fetch-Dest': 'empty' })
    for url in ('/unit/999', f'/institutions/{units["EF"]}', '/unit/99999999999999999999'):
        assert client.get(url).status_code == 404
    assert names_of(client, 'units') == ['ECCI', 'FC', 'EIE', 'UNA']
    with app.app_context():
        db.session.execute(db.update(UnitVisit).filter_by(unit_id=units['ECCI'])
            .values(last_day=TODAY - datetime.timedelta(days=28)))
        db.session.commit()
    page = read_menu(client, 'units')
    assert [row[0] for row in rows_of(page)] == ['FC', 'EIE', 'UNA', 'ECCI']
    assert 'Most visited' in page and re.search(rf'href="?/institutions/{units["UNA"]}\b', page)
    # Another visit adds one to what the former ones weigh now
    client.get(f'/unit/{units["ECCI"]}')
    with app.app_context():
        weight, last_day = db.session.execute(db.select(UnitVisit.weight, UnitVisit.last_day)
            .filter_by(unit_id=units['ECCI'])).one()
    assert weight == pytest.approx(1.75) and last_day == TODAY

def test_visits_are_private(client, units, student, make_user):
    """ Nobody sees the visits nor the stars of others, and visitors leave none """
    client.get(f'/unit/{units["ECCI"]}')
    assert support.count(app, UnitVisit) == 0
    client.login(student)
    client.get(f'/unit/{units["ECCI"]}')
    assert give_star(client, f'units/{units["EF"]}') == 204
    client.login(make_user('bob'))
    assert names_of(client, 'units') == ['UCR', 'UNA']

def test_deleted_units(client, units, student, admin):
    """ The visits and stars of a unit go with it """
    client.login(student)
    client.get(f'/unit/{units["EF"]}')
    give_star(client, f'units/{units["EF"]}')
    client.login(admin)
    assert client.post(f'/admin/units/{units["EF"]}/delete').status_code == 302
    assert support.count(app, UnitVisit) == support.count(app, Star) == 0

# Stars --------------------------------------------------------------------------------------------

def test_stars_of_units(client, units, professor):
    """ The units with a star are the first ones of their list, also without visits """
    for name in ('ECCI', 'FI'):
        support.add_professor(app, units[name], professor)
    client.login(professor)
    client.get(f'/unit/{units["EIE"]}')
    for name in ('FI', 'EF', 'EF'):
        assert give_star(client, f'units/{units[name]}') == 204
    assert [(name, starred) for name, _, starred in rows_of(read_menu(client, 'units'))] == [
        ('FI', True), ('ECCI', False), ('EF', True), ('EIE', False)]
    for _ in range(2):
        assert give_star(client, f'units/{units["EF"]}', 'false') == 204
    assert names_of(client, 'units') == ['FI', 'ECCI', 'EIE']

def test_too_many_stars(client, units, professor, make_repo, monkeypatch):
    """ A user has some stars in the courses, and as many in the units, and the answer tells that
    they are too many. A repeated star is not one more """
    monkeypatch.setattr('menus.menu_controller.MAX_STARS', 1)
    make_repo(professor, catalog('A1', 'B2'))
    client.login(professor)
    for first, second in (('courses/A1', 'courses/B2'),
            (f'units/{units["EF"]}', f'units/{units["FC"]}')):
        assert give_star(client, first) == give_star(client, first) == 204
        response = client.post(f'/menu/{second}/star', data={ 'starred': 'true' })
        assert response.status_code == 409 and 'Only 1' in response.json['error']
        assert give_star(client, first, 'false') == give_star(client, second) == 204
    assert support.count(app, Star) == 2
    assert star.MAX_STARS <= unit_menu.MAX_UNITS

def test_stars_that_are_not_valid(client, student, units):
    """ Only true and false are stars, and only of units that exist """
    client.login(student)
    for value in ('', 'yes', '1'):
        assert give_star(client, f'units/{units["EF"]}', value) == 400
    assert client.post(f'/menu/units/{units["EF"]}/star').status_code == 400
    for number in (999, 2147483648, 99999999999999999999):
        assert give_star(client, f'units/{number}') == 404
    assert give_star(client, 'courses/..%5Cx') == 404
    assert support.count(app, Star) == 0

# Directory of institutions ------------------------------------------------------------------------

def test_directory_of_institutions(client, units, student, make_user):
    """ Everybody finds the units from the list of institutions, without their heads, sections, nor
    what manages them """
    dean = make_user('dean')
    with app.app_context():
        db.session.execute(db.update(AcademicUnit).values(head_id=dean.id))
        db.session.commit()
    for user in (None, student):
        if user:
            client.login(user)
        page = client.get('/institutions')
        assert support.cells(page, 'name', 'th') == ['Universidad de Costa Rica (UCR)',
            'Universidad Nacional (UNA)']
        assert support.cells(page, 'stat units') == ['5', '0']
        tree = client.get(f'/institutions/{units["UCR"]}')
        assert [int(unit_id) for unit_id in re.findall(r'href="?/unit/(\d+)', tree.text)] == [
            units[name] for name in ('UCR', 'FC', 'EF', 'FI', 'ECCI', 'EIE')]
        for text in (page.text, tree.text):
            assert not re.search('Dean|section_count|class="?actions|["=]/admin/', text)

def test_directory_without_institutions(client, admin):
    """ The directory is empty until an administrator adds the first institution """
    assert 'There are no institutions yet' in client.get('/institutions').text
    assert 'There are no institutions' not in read_menu(client, 'units')
    client.login(admin)
    assert 'Add the ones whose professors' in client.get('/institutions').text
