""" The signature sheets of a section (src/courses/signature_sheet.py): their rows, the header with
the logos of the institution and of the academic units, the fields that they leave out, the generic
ones, and who opens them. See "Signature sheets" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from courses.section_invitation import SectionInvitation
from courses.signature_sheet import MAX_SIGNATURES, MAX_UNIT_LOGOS
from db import db
from units.academic_unit import AcademicUnit

app = conftest.app

# The address of an image in a server of the MEDIA_HOSTS of the tests, for the logo of a unit
LOGO_URL = 'https://www.media.invalid/img/{}.svg'

@pytest.fixture(name='section_id')
def fixture_section_id(client, professor, make_user, units, course_repo) -> int:
    """ Section 004 of the sample course, offered by two schools, with an enrolled student, and
    two invited ones, one of them without a name. Its professor is logged in """
    assert course_repo
    section_id = support.add_section(app, number=4, unit_ids=[units['ECCI'], units['EIE']])
    support.enroll(app, make_user('bob', email='bob@example.com', fullname='Bob Núñez'), section_id)
    with app.app_context():
        for email, fullname, code in (('ana@example.com', 'Ana Mora', 'A1'),
                ('zoe@example.com', '', '')):
            db.session.add(SectionInvitation(section_id=section_id, email=email, fullname=fullname,
                student_code=code))
        db.session.commit()
    client.login(professor)
    return section_id

def sheet(client, section_id: int, **fields):
    """ Open the signature sheet of the section with the fields of its form """
    return client.get(f'/section/{section_id}/signatures', query_string=fields)

def facts(response) -> dict:
    """ Return the texts of the header of the sheet, by their classes """
    assert response.status_code == 200, response.status_code
    header = response.text.partition('<article>')[2].partition('</header>')[0]
    texts = re.findall(r'<(?:p|h2)(?: class="?(\w+)"?)?[^>]*>(.*?)</(?:p|h2)>', header, re.DOTALL)
    # The times in English have a narrow space before AM and PM
    return { name or 'course': html.unescape(text).replace('\u202f', ' ') for name, text in texts }

def logos(response) -> list:
    """ Return the names of the units whose logos the sheet shows, in order """
    return [html.unescape(name) for name in
        re.findall(r'<img class="?unit_logo"?[^>]*alt="([^"]*)"', response.text)]

def set_logos(units: dict, *acronyms):
    """ Give a logo of their own to the units of the acronyms """
    with app.app_context():
        for acronym in acronyms:
            db.session.get(AcademicUnit, units[acronym]).logo_url = LOGO_URL.format(acronym)
        db.session.commit()

# Rows ---------------------------------------------------------------------------------------------

def test_rows_of_the_students(client, section_id):
    """ The sheet has every student, enrolled or invited, in the order of the tab, and then empty
    rows. The ones without a name have their email """
    response = sheet(client, section_id, count=5)
    assert support.cells(response, 'position') == ['1', '2', '3', '4', '5']
    assert support.cells(response, 'name') == ['Ana Mora', 'Bob Núñez', 'zoe@example.com', '', '']
    assert support.cells(response, 'student_code') == ['A1', '', '', '', '']
    assert support.cells(response, 'signature') == [''] * 5
    # The header tells the section of all of them
    assert not support.cells(response, 'number')

def test_names_in_uppercase(client, section_id):
    """ The names are in uppercase if the professor asks for it, not the emails """
    assert support.cells(sheet(client, section_id, uppercase='y'), 'name') == ['ANA MORA',
        'BOB NÚÑEZ', 'zoe@example.com']

@pytest.mark.parametrize('fields', [{}, { 'count': '' }, { 'count': 1 }])
def test_no_student_is_left_out(client, section_id, fields):
    """ A sheet with less signatures than students has all of them """
    assert len(support.cells(sheet(client, section_id, **fields), 'name')) == 3

def test_generic_sheet(client, section_id):
    """ A generic sheet has only empty rows, with a column for the section of each student, which
    its header leaves out """
    response = sheet(client, section_id, generic='y', uppercase='y', count=2)
    for name in ('number', 'student_code', 'name', 'signature'):
        assert support.cells(response, name) == ['', ''], name
    assert 'mora' not in response.text.lower()
    assert facts(response)['professor'] == 'Prof'
    assert '<title>Signatures of CI0112 - VygOJ' in response.text

# Header -------------------------------------------------------------------------------------------

def test_header(client, section_id):
    """ The header has the institution, the main unit, the course, the section with its professor,
    and the activity """
    response = sheet(client, section_id, date='2026-12-25', start_time='08:00', end_time='09:50',
        description='  First <b>exam</b> ')
    texts = facts(response)
    assert texts.pop('course').startswith('CI0112 - ')
    assert texts == { 'institution': 'Universidad de Costa Rica', 'unit': 'Escuela de Computación',
        'professor': 'Section 004 • Prof',
        'moment': 'Friday, December 25, 2026, 8:00 AM – 9:50 AM',
        'description': 'First <b>exam</b>' }
    assert '<title>Signatures of section 004 of CI0112 - VygOJ' in response.text
    assert response.headers['Cache-Control'] == 'no-store'

@pytest.mark.parametrize('fields, moment', [({}, None),
    ({ 'date': '', 'start_time': '', 'end_time': '', 'description': ' ' }, None),
    ({ 'date': '2026-12-25' }, 'Friday, December 25, 2026'),
    ({ 'start_time': '08:00' }, '8:00 AM'), ({ 'end_time': '09:50' }, 'until 9:50 AM')])
def test_empty_fields_are_left_out(client, section_id, fields, moment):
    """ The header leaves out the fields that the professor did not write """
    texts = facts(sheet(client, section_id, **fields))
    assert texts.get('moment') == moment and 'description' not in texts

def test_moment_in_spanish(client, section_id):
    """ The date and the hours are in the language of the professor """
    response = client.get(f'/section/{section_id}/signatures?date=2026-12-25&start_time=13:00'
        '&end_time=14:50', headers={ 'Accept-Language': 'es' })
    assert facts(response)['moment'] == 'viernes, 25 de diciembre de 2026, 13:00 – 14:50'

def test_logos(client, section_id, units):
    """ The institution has its logo at the start, and the units theirs, or the one of the nearest
    unit that contains them, once, but never the one of the institution again """
    assert not logos(sheet(client, section_id))
    set_logos(units, 'UCR')
    assert logos(sheet(client, section_id)) == ['Universidad de Costa Rica (UCR)']
    set_logos(units, 'FI')
    faculty = 'Facultad de Ingeniería (FI)'
    assert logos(sheet(client, section_id)) == ['Universidad de Costa Rica (UCR)', faculty]
    set_logos(units, 'EIE')
    assert logos(sheet(client, section_id)) == ['Universidad de Costa Rica (UCR)', faculty,
        'Escuela de Eléctrica (EIE)']

def test_logos_that_do_not_fit(client, section_id, units):
    """ The header shows the logos of the first units, the ones that it has room for """
    added = [support.add_unit(app, f'Unit {number}', units['UCR'], logo_url=LOGO_URL.format(number))
        for number in range(MAX_UNIT_LOGOS + 1)]
    other_id = support.add_section(app, number=5, unit_ids=added)
    assert logos(sheet(client, other_id)) == [f'Unit {number}' for number in range(MAX_UNIT_LOGOS)]
    assert not logos(sheet(client, section_id))

def test_section_without_students(client, section_id):
    """ A section without students nor units, only of its institution, has a sheet too, with an
    empty row """
    response = sheet(client, support.add_section(app, number=section_id + 10))
    assert set(facts(response)) == { 'course', 'institution', 'professor' }
    assert not logos(response)
    assert support.cells(response, 'name') == ['']

# Form and permissions -----------------------------------------------------------------------------

def test_form_of_the_tab(client, section_id):
    """ The tab has the table of the students, then the form that adds them, only with manual
    enrollment, and then the one of the sheets, which suggests the number of students """
    page = client.get(f'/section/{section_id}').text
    assert re.search(r'<input[^>]*id="?signatures_count"?[^>]*>', page)
    [count] = re.findall(r'<input[^>]*name="?count\b[^>]*>', page)
    assert re.search(r'min="?3\b', count) and re.search(r'value="?3\b', count)
    assert page.index('students_table') < page.index('To add students yourself') \
        < page.index('signature_form')

@pytest.mark.parametrize('fields', [{ 'count': 0 }, { 'count': MAX_SIGNATURES + 1 },
    { 'count': 'x' }, { 'date': '2026-13-01' }, { 'start_time': '25:00' },
    { 'start_time': '09:00', 'end_time': '09:00' }, { 'description': 'x' * 201 }])
def test_fields_that_are_not_valid(client, section_id, fields):
    """ The page checks the fields, so a request with others is not of its form """
    assert sheet(client, section_id, **fields).status_code == 400

def test_only_the_professor(client, section_id, student, make_user):
    """ Only the professor of the section opens its sheets, which have the names and codes of its
    students """
    support.enroll(app, student, section_id)
    client.logout()
    assert sheet(client, section_id).status_code == 302
    for user in (student, make_user('other', roles=['professor']),
            make_user('root', roles=['admin'])):
        client.login(user)
        assert sheet(client, section_id).status_code == 403, user.username
        client.logout()
