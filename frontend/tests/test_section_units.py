""" The institution and the academic units that offer a section (src/courses/section_unit.py): the
form of the section, whose units the professor finds by their names or acronyms
(src/units/unit_search.py), the pages that show them, and how the sections of each unit are
counted. See "Sections" of "Academic units" in design/readme.adoc """
import html
import re

import pytest
import sqlalchemy

import conftest
import support
from courses.course_section import CourseSection
from courses.section_unit import MAX_SECTION_UNITS, SectionUnit
from db import db
from units import unit_search

app = conftest.app

NEW_SECTION, FIND = '/course/CI0112/section/new', '/section/units'
# The fields of the form of a section that has only its start date
SECTION = { 'duration': 'semester', 'weeks': '16', 'year': '2026', 'term': 'II',
    'start_date': '2026-08-10', 'campus': 'Sede Rodrigo Facio', 'campus_code': '11',
    'number': '1', 'modality': 'regular', 'self_enroll': 'y', 'cost': '0',
    'currency': 'USD', 'save': 'Save' }

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def offered_by(section_id: int = None) -> tuple:
    """ Return the ids of the institution and of the units of the section, or of the only one """
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection) if section_id is None
            else db.select(CourseSection).filter_by(id=section_id)).one()
        return section.institution_id, section.unit_ids

def positions() -> list:
    """ Return the units of every section with their positions, in order """
    with app.app_context():
        return [(link.unit_id, link.position) for link in db.session.scalars(
            db.select(SectionUnit).order_by(SectionUnit.section_id, SectionUnit.position))]

def edit(client, section_id: int, **fields):
    """ Send the form of the section """
    return client.post(f'/section/{section_id}', data={ **SECTION, **fields })

# Form ---------------------------------------------------------------------------------------------

def test_offer_in_several_units(teaching, units, log_events):
    """ The professor chooses an institution, and several units of it, in order, also one and
    another that contains it """
    page = teaching.get(NEW_SECTION).text
    options = re.findall(r'<option[^>]*>([^<]*)',
        page.partition('name=institution_id')[2].partition('</select>')[0])
    assert options == ['(No institution)', 'Universidad de Costa Rica (UCR)',
        'Universidad Nacional (UNA)']
    chosen = [units['EIE'], units['ECCI'], units['FI']]
    response = teaching.post(NEW_SECTION, data={ **SECTION, 'number': '1 2',
        'institution_id': units['UCR'], 'unit_ids': chosen })
    assert response.status_code == 302
    events = [event['data'] for event in log_events('section_create')]
    assert [(event['institution_id'], event['unit_ids']) for event in events] \
        == [(units['UCR'], chosen)] * 2
    assert all(offered_by(event['section_id']) == (units['UCR'], chosen) for event in events)

def test_change_the_units(teaching, units, log_events):
    """ The units are added, removed, and sorted again, and the log has the change. The form shows
    them in their order """
    section_id = support.add_section(app, unit_ids=[units['ECCI'], units['EIE']])
    changed = [units['EF'], units['ECCI']]
    assert edit(teaching, section_id, institution_id=units['UCR'],
        unit_ids=changed).status_code == 302
    assert offered_by() == (units['UCR'], changed)
    assert positions() == [(units['EF'], 0), (units['ECCI'], 1)]
    changes = log_events('section_edit')[0]['data']['changes']
    assert changes['unit_ids'] == [[units['ECCI'], units['EIE']], changed]
    page = html.unescape(teaching.get(f'/section/{section_id}').text)
    assert re.findall(r'name=unit_ids value=(\d+)><span class=name>([^<]*)', page) \
        == [(str(units['EF']), 'Escuela de Física (EF)'),
            (str(units['ECCI']), 'Escuela de Computación (ECCI)')]
    assert 'data-place="Facultad de Ciencias"' in page
    # Units are optional
    assert edit(teaching, section_id, institution_id=units['UCR']).status_code == 302
    assert offered_by() == (units['UCR'], []) and positions() == []

def test_section_without_institution(teaching, units):
    """ An independent section has no units, though the request has them """
    section_id = support.add_section(app, unit_ids=[units['ECCI']])
    assert edit(teaching, section_id, institution_id='', unit_ids=units['ECCI']).status_code == 302
    assert offered_by() == (None, [])

@pytest.mark.parametrize('fields, message', [
    ({ 'unit_ids': ['UNA'] }, 'not of the institution'),
    ({ 'unit_ids': ['UCR'] }, 'not of the institution'),
    ({ 'unit_ids': ['ECCI'], 'institution_id': 'UNA' }, 'not of the institution'),
    ({ 'unit_ids': ['ECCI', '999'] }, 'was deleted'),
    ({ 'unit_ids': ['x'] }, 'was deleted'), ({ 'unit_ids': [''] }, 'was deleted'),
    ({ 'unit_ids': ['-1'] }, 'was deleted'), ({ 'unit_ids': ['9' * 5000] }, 'was deleted'),
    ({ 'unit_ids': ['4294967298'] }, 'was deleted'),
    ({ 'unit_ids': ['ECCI', 'ECCI'] }, 'is repeated'),
    ({ 'unit_ids': ['ECCI'] * (MAX_SECTION_UNITS + 1) }, 'at most 10 academic units'),
    ({ 'institution_id': 'ECCI' }, 'Not a valid choice'),
    ({ 'institution_id': '999' }, 'Not a valid choice')])
def test_invalid_units(teaching, units, fields, message):
    """ The units are at most MAX_SECTION_UNITS different ones inside the institution, which is one
    of the first level """
    def value(name: str):
        return units.get(name, name)
    data = { 'institution_id': units['UCR'], **{ name: [value(item) for item in items]
        if isinstance(items, list) else value(items) for name, items in fields.items() } }
    response = teaching.post(NEW_SECTION, data={ **SECTION, **data })
    assert response.status_code == 200 and message in html.unescape(response.text)
    with app.app_context():
        assert not db.session.scalar(db.select(db.func.count()).select_from(CourseSection))

@pytest.mark.parametrize('deleted, message', [('UNA', 'This institution was deleted'),
    ('ECCI', 'An academic unit was deleted')])
def test_unit_deleted_meanwhile(teaching, units, monkeypatch, deleted, message):
    """ The form tells that somebody deleted the institution, or a unit of it, after it checked
    them """
    section_id = support.add_section(app, unit_ids=[units['EIE']])
    def check(form) -> bool:
        with db.engine.begin() as connection:
            connection.execute(sqlalchemy.text('DELETE FROM academic_units WHERE id = :id'),
                { 'id': units[deleted] })
        return form.unit_ids.data is not None
    monkeypatch.setattr('courses.section_controller.SectionForm.check_units', check)
    fields = { 'institution_id': units['UNA'] } if deleted == 'UNA' else {
        'institution_id': units['UCR'], 'unit_ids': [units['EIE'], units['ECCI']] }
    response = edit(teaching, section_id, **fields, confirm='1')
    assert response.status_code == 200 and message in response.text
    assert offered_by() == (units['UCR'], [units['EIE']])

# Pages --------------------------------------------------------------------------------------------

def test_pages_show_every_unit(client, student, admin, units, course_repo):
    """ The lists of sections and the header of the course show the units and the institution, each
    one with its website, after the logo of the first unit, or the one of the nearest unit with a
    logo """
    assert course_repo
    with app.app_context():
        db.session.execute(sqlalchemy.text("UPDATE academic_units SET website = 'https://' ||"
            " lower(acronym) || '.example.com' WHERE acronym IN ('EIE', 'UCR')"))
        db.session.commit()
    section_id = support.add_section(app, unit_ids=[units['ECCI'], units['EIE']],
        campus='Sede Rodrigo Facio')
    support.enroll(app, student, section_id)
    client.login(admin)
    page = client.get('/')
    assert support.cells(page, 'campus') == ['ECCI, EIE, UCR, Sede Rodrigo Facio']
    assert 'Universidad de Costa Rica › Facultad de Ingeniería › Escuela de Eléctrica' \
        in html.unescape(page.text)
    client.login(student)
    page = client.get('/course/CI0112').text
    header = page.partition('<dd class=academic_unit')[2].partition('</dd>')[0]
    assert '<dt>Academic units</dt>' in page
    assert ' '.join(re.sub('<[^>]*>', '', header.partition('>')[2]).split()) == 'ECCI, EIE, UCR'
    assert re.findall('href="?([^" >]*)', header) == ['https://eie.example.com',
        'https://ucr.example.com']

@pytest.mark.parametrize('fields, label', [({ 'unit_ids': ['ECCI'] }, 'Academic unit'),
    ({ 'institution_id': 'UCR' }, 'Institution'), ({}, None)])
def test_label_of_the_header(teaching, units, fields, label):
    """ The header tells whether it has units or only the institution, and nothing for an
    independent section """
    section_id = support.add_section(app, **{ name: units[value] if isinstance(value, str)
        else [units[item] for item in value] for name, value in fields.items() })
    page = teaching.get(f'/section/{section_id}').text.partition('class=summary')[2]
    labels = re.findall('<dt>(Academic unit|Academic units|Institution)</dt>',
        page.partition('</header>')[0])
    assert labels == ([label] if label else [])

def test_counts_of_the_units(client, admin, units, course_repo):
    """ A section counts in each unit that offers it, but once in the total of its institution. The
    units with sections, and the ones that contain them, are not deleted """
    assert course_repo
    support.add_section(app, unit_ids=[units['ECCI'], units['EIE']])
    support.add_section(app, unit_ids=[units['ECCI']], number=2)
    support.add_section(app, institution_id=units['UCR'], number=3)
    client.login(admin)
    assert support.cells(client.get('/admin/institutions'), 'section_count') == ['3', '0']
    page = client.get(f'/admin/institutions/{units["UCR"]}')
    # UCR, FC, EF, FI, ECCI, and EIE
    assert support.cells(page, 'section_count') == ['3', '0', '0', '0', '2', '1']
    for unit in ('EIE', 'FI', 'UCR'):
        client.post(f'/admin/units/{units[unit]}/delete')
        assert 'was not deleted' in client.flashes()[-1][1]
    client.post(f'/admin/units/{units["FC"]}/delete')
    assert 'was not deleted' not in client.flashes()[-1][1]

def test_deleted_section(teaching, units):
    """ A deleted section takes its rows of units with it, not the units """
    section_id = support.add_section(app, unit_ids=[units['ECCI']])
    with app.app_context():
        db.session.delete(db.session.get(CourseSection, section_id))
        db.session.commit()
    assert positions() == []
    assert teaching.get(FIND, query_string={ 'institution': units['UCR'],
        'q': 'ECCI' }).get_json()['units']

# Search -------------------------------------------------------------------------------------------

def find(client, institution, text: str) -> list:
    """ Return the names of the units that the text finds """
    answer = client.get(FIND, query_string={ 'institution': institution, 'q': text })
    assert answer.status_code == 200
    return [unit['name'] for unit in answer.get_json()['units']]

def test_search_of_units(teaching, units):
    """ The words of the text are searched in the names and acronyms, without regard to case nor
    accents, only inside the institution, with a whole name or acronym first """
    ucr = units['UCR']
    school = 'Escuela de Computación (ECCI)'
    assert find(teaching, ucr, 'computacion') == find(teaching, ucr, 'ecci') == [school]
    assert find(teaching, ucr, 'COMPUTACIÓN escuela') == [school]
    assert find(teaching, ucr, 'escuela') == ['Escuela de Física (EF)', school,
        'Escuela de Eléctrica (EIE)']
    # FI is in Física too
    assert find(teaching, ucr, 'fi') == ['Facultad de Ingeniería (FI)', 'Escuela de Física (EF)']
    for text in ('', '  ', 'nacional', 'costa rica', 'escuela química', '%', '\0'):
        assert find(teaching, ucr, text) == []
    assert find(teaching, units['UNA'], 'escuela') == []
    answer = teaching.get(FIND, query_string={ 'institution': ucr, 'q': 'ecci' }).get_json()
    assert answer == { 'more': False, 'units': [{ 'id': units['ECCI'], 'name': school,
        'place': 'Facultad de Ingeniería' }] }

def test_search_is_bounded(teaching, units, monkeypatch):
    """ An answer has at most MAX_FOUND units, and tells whether there are more """
    monkeypatch.setattr(unit_search, 'MAX_FOUND', 2)
    answer = teaching.get(FIND, query_string={ 'institution': units['UCR'],
        'q': 'escuela' }).get_json()
    assert len(answer['units']) == 2 and answer['more']
    assert find(teaching, units['UCR'], 'x' * 5000) == []

@pytest.mark.parametrize('institution', ['', '999', 'x', '0', '9' * 30, 'ECCI'])
def test_search_in_no_institution(teaching, units, institution):
    """ Only the units of an institution are searched """
    answer = teaching.get(FIND, query_string={ 'q': 'escuela',
        'institution': units.get(institution, institution) })
    assert answer.status_code == 404

def test_only_professors_search_units(client, student, make_user, units):
    """ Who does not offer sections finds no units """
    query = { 'institution': units['UCR'], 'q': 'escuela' }
    assert client.get(FIND, query_string=query).status_code == 403
    for user in (student, make_user('staff', ('staff',)), make_user('boss', ('admin',))):
        client.login(user)
        assert client.get(FIND, query_string=query).status_code == 403
