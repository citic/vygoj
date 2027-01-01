""" The import of the sections of an offer of courses from a file: the sections that it adds, the
professors that it finds by their names, the courses and professors that it leaves out, the sections
that it changes, the files with errors, the confirmation, and who may do it. See "Import of
sections" in design/readme.adoc """
import datetime
import html
import io
import re
import threading

import pytest

import conftest
import support
from courses.course_section import CourseSection
from db import db
from offers import section_import
from units.academic_unit import AcademicUnit
from users import User

app = conftest.app

COLUMNS = 'code\tnumber\tname\tprofessors\tschedule\troom\tvirtuality\n'
# The codes and numbers as the official documents write them, and a course of another unit, one that
# the plan does not have, and two professors without an account
TABLE = COLUMNS + '''CI-0112\t001\tProgramación I\tMora Ana\tL 10-11:50/ J 9-11:50\t302\tPresencial
CI0112\tG2\tOtro nombre\tsolís, LUIS; ANN@example.com; Vega Eva\tK 7-9:50, V7-8:50\t3-5\tBajo virtual
ci-0113\t10\t\tEva Vega\t\t\t
MA-0291\tG1\tCálculo\tMora Ana\tL 25\t301\tPresencial
CI-0202\t1\tPrincipios de Informática\t\t\t\t
'''

@pytest.fixture(name='people')
def fixture_people(units, make_user) -> dict:
    """ The plan 1 of ECCI, whose offer 1, with two courses of the unit and one of another, is in
    preparation. Return the professors ana, luis, and ann, and dean, who heads ECCI """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2010 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2), ('MA-0291', 'Cálculo', 4, 1, units['EF'])])
    support.add_offer(app, 1, is_published=False, start_date=datetime.date(2027, 3, 8), weeks=16)
    people = { name: make_user(name, fullname=fullname, roles=('professor',)) for name, fullname in
        (('ana', 'Ana Mora Rojas'), ('luis', 'Luis Solís'), ('ann', 'Ann Lee'), ('dean', 'Dean')) }
    with app.app_context():
        db.session.get(User, people['ann'].id).email = 'ann@example.com'
        unit = AcademicUnit.find(units['ECCI'])
        unit.head_id, unit.campus, unit.campus_code = people['dean'].id, 'Rodrigo Facio', 11
        db.session.commit()
    support.add_identities(app, units['UCR'], *people.values())
    return people

@pytest.fixture(name='manager')
def fixture_manager(client, people):
    """ The head of ECCI logged in """
    client.login(people['dean'])
    return client

def send(client, text: str | bytes, offer_id: int = 1):
    """ Send the file of the text, and return the page with its sections """
    content = text.encode() if isinstance(text, str) else text
    return client.post(f'/admin/offers/{offer_id}/import',
        data={ 'sections': (io.BytesIO(content), 'offer.tsv') })

def confirm(client, page, offer_id: int = 1):
    """ Send the form of the page that shows the sections of a file """
    match = re.search(r'name="?text"? value=(?:"([^"]*)"|\'([^\']*)\')', page.text)
    return client.post(f'/admin/offers/{offer_id}/import', follow_redirects=True,
        data={ 'text': html.unescape(match[1] or match[2]), 'confirm': '1' })

def report(page) -> list:
    """ Return the lines and the reasons of the rows that the page rejects or leaves out """
    return list(zip(support.cells(page, 'line', 'th'), support.cells(page, 'result')))

def sections(offer_id: int = 1) -> list:
    """ Return what the file tells of the sections of the offer, in the order that they were
    added """
    # The texts of the schedules are in the language of a request
    with app.test_request_context():
        return [(section.offered_course.code, section.number, section.professor_ids,
            section.schedule(), section.room, section.virtuality) for section in db.session.scalars(
            db.select(CourseSection).filter_by(offer_id=offer_id).order_by(CourseSection.id))]

def row(**values) -> str:
    """ Return a row of a file, of the section 1 of CI-0112 unless the values tell another one """
    values = { 'code': 'CI-0112', 'number': '1', **values }
    return '\t'.join(values.get(column, '') for column in COLUMNS.split()) + '\n'

# Sections -----------------------------------------------------------------------------------------

def test_import(manager, people, units, log_events):
    """ The page shows the sections of the file, with the accounts of their professors, and what is
    left out. The offer gets them when the user confirms it """
    page = send(manager, TABLE)
    assert support.cells(page, 'code', 'th') == ['CI-0112', 'CI-0112', 'CI-0113']
    assert support.cells(page, 'number') == ['001', '002', '010']
    # The courses keep their names
    assert support.cells(page, 'name')[:3] == ['Programación I', 'Programación I',
        'Programación II']
    professors = [re.sub(r'\s+', ' ', cell) for cell in support.cells(page, 'section_professors')]
    assert professors[0].startswith('Ana Mora Rojas ') and professors[2] == 'Eva Vega Not found'
    assert re.fullmatch(r'Luis Solís \S+ Ann Lee ann@example.com Vega Eva Not found',
        professors[1])
    assert set(support.cells(page, 'import_state')) == { 'New' }
    assert 'account with that name: Eva Vega, Vega Eva.' in page.text
    assert report(page) == [('5', 'Not imported'), ('6', 'Not imported')]
    assert sections() == []
    page = confirm(manager, page)
    assert page.request.url.endswith(f'/unit/{units["ECCI"]}?offer=1')
    assert '3 sections imported.' in page.text
    ids = { name: user.id for name, user in people.items() }
    assert sections() == [
        ('CI-0112', 1, [ids['ana']], 'Mon 10:00-11:50, Thu 9:00-11:50', '302', 'in_person'),
        ('CI-0112', 2, [ids['luis'], ids['ann']], 'Tue 7:00-9:50, Fri 7:00-8:50', '3-5', 'low'),
        ('CI-0113', 10, [], '', '', 'in_person')]
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        assert (section.period(), section.start_date, section.weeks, section.campus_code) == \
            ('2027-I', datetime.date(2027, 3, 8), 16, 11)
        assert (section.unit_ids, section.course_id) == ([units['ECCI']], None)
    assert [event['data'] for event in log_events('plan_offer')] == [
        { 'action': 'import', 'offer_id': 1, 'sections': 3, 'changed_sections': 0 }]
    assert log_events('offered_section') == []

def changed_cells(page) -> list:
    """ Return the texts of the cells and professors of the page that the file changes """
    return [html.unescape(re.sub(r'\s+', ' ', re.sub('<[^>]*>', '', text))).strip()
        for text in re.findall(r'<(?:td|span) class="[^"]* changed">(.*?)</(?:td|span)>',
            page.text, re.DOTALL)]

def test_update_sections(manager, people, log_events):
    """ The sections that the offer has take what the file tells, and the page shows what changes.
    The import adds professors, but it never removes one """
    support.add_offered_section(app, 1, 'CI-0112', [people['ana']], 'S 8-12', room='Aula 102')
    text = COLUMNS + row(professors='Lee Ann; Nadie', schedule='L 9-12', room='302',
        virtuality='Bajo virtual') + row(number='2')
    page = send(manager, text)
    assert support.cells(page, 'import_state') == ['Changes', 'New']
    assert '1 new section. 1 section that it already has will change.' in page.text
    professors = re.sub(r'\s+', ' ', support.cells(page, 'section_professors')[0])
    assert 'Ana Mora Rojas' in professors and '· Not in the file' in professors
    assert changed_cells(page) == ['Ann Lee ann@example.com · Added',
        'Mon 9:00-12:00 Before: Sat 8:00-12:00', '302 Before: Aula 102',
        'Slightly virtual Before: In person']
    assert sections() == [('CI-0112', 1, [people['ana'].id], 'Sat 8:00-12:00', 'Aula 102',
        'in_person')]
    page = confirm(manager, page).text
    assert '1 section imported.' in page and '1 section updated.' in page
    ids = [people['ana'].id, people['ann'].id]
    assert sections()[0] == ('CI-0112', 1, ids, 'Mon 9:00-12:00', '302', 'low')
    assert [event['data'] for event in log_events('plan_offer')] == [{ 'action': 'import',
        'offer_id': 1, 'sections': 1, 'changed_sections': 1 }]
    assert [event['data'] for event in log_events('offered_section')] == [{ 'action': 'update',
        'section_id': 1, 'course_code': 'CI-0112', 'changes': {
            'professor_user_ids': [ids[:1], ids], 'room': ['Aula 102', '302'],
            'lessons': [[[6, '08:00', '12:00']], [[1, '09:00', '12:00']]],
            'virtuality': ['in_person', 'low'] } }]
    # The same file again, e.g. a double click, changes nothing
    page = manager.post('/admin/offers/1/import', data={ 'text': text, 'confirm': '1' })
    assert 'The file changes nothing in the offer.' in page.text
    assert support.cells(page, 'import_state')[0].startswith('Already exists')
    assert not re.search(r'name="?confirm', page.text) and changed_cells(page) == []
    assert len(log_events('plan_offer')) == 1 and len(log_events('offered_section')) == 1

@pytest.mark.parametrize('text', ['code\tnumber\nCI-0112\t1\n', COLUMNS + row(),
    COLUMNS + row(professors='Nadie; Ana Mora', schedule='V 7-9, L 9-12', room='Aula 102')])
def test_what_does_not_change(manager, people, text):
    """ An empty cell, or a column that the file does not have, changes nothing, nor do the same
    values in another way """
    support.add_offered_section(app, 1, 'CI-0112', [people['luis'], people['ana']],
        'L 9-12, V 7-9', room='Aula 102', virtuality='high')
    page = send(manager, text)
    assert 'The file changes nothing in the offer.' in page.text
    assert ('account with that name: Nadie.' in page.text) == ('Nadie' in text)

def test_add_the_schedule(manager):
    """ A section without schedule nor room gets them, with no previous value to show """
    support.add_offered_section(app, 1, 'CI-0112')
    page = send(manager, COLUMNS + row(schedule='L 9-12', room='302'))
    assert changed_cells(page) == ['Mon 9:00-12:00', '302']
    confirm(manager, page)
    assert sections()[0][3:5] == ('Mon 9:00-12:00', '302')

def test_too_many_professors(manager, make_user):
    """ The professors of the file and the ones that the section has are up to 5 """
    support.add_offered_section(app, 1, 'CI-0112', [make_user(f'p{number}', fullname=f'P{number}',
        roles=('professor',)) for number in range(5)])
    assert 'already has others' in report(send(manager, COLUMNS + row(professors='Ana Mora')))[0][1]
    assert not report(send(manager, COLUMNS + row(professors='P1; P3')))

@pytest.mark.usefixtures('people')
def test_unit_in_another_campus(manager, units):
    """ A file changes the sections that the unit made before it moved to another campus, instead of
    repeating them """
    support.add_offered_section(app, 1, 'CI-0112', room='Aula 102')
    with app.app_context():
        AcademicUnit.find(units['ECCI']).campus_code = 21
        db.session.commit()
    confirm(manager, send(manager, COLUMNS + row(room='302')))
    assert [section[4] for section in sections()] == ['302']

def test_shared_courses(manager, people, units):
    """ The sections of a course that another plan offers in the term are not repeated, unless they
    are in another campus, of another unit. Only who manages their unit changes them """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '02', 'start_year': 2010 }], code='90')
    support.add_degree(app, units['FI'], plans=[{ 'code': '03', 'start_year': 2010 }], code='91')
    for plan_id in (2, 3):
        support.add_plan_courses(app, plan_id, [('CI-0112', 'Programación I', 4, 1)])
        support.add_offer(app, plan_id)
    support.add_offered_section(app, 2, 'CI-0112', [people['ana']], number=1)
    support.add_offered_section(app, 3, 'CI-0112', number=2, campus_code=30)
    support.add_offered_section(app, 3, 'CI-0112', number=3, campus_code=11, room='FI')
    page = send(manager, COLUMNS + ''.join(row(number=number, room='302') for number in '123'))
    states = support.cells(page, 'import_state')
    assert states[:2] == ['Changes', 'New'] and 'Another unit offers it' in states[2]
    confirm(manager, page)
    assert [section[1] for section in sections()] == [2]
    rooms = [section[4] for offer_id in (2, 3) for section in sections(offer_id)]
    assert rooms == ['302', '', 'FI']

@pytest.mark.usefixtures('people')
@pytest.mark.parametrize('text, found', [('ana', 'ana'), ('Ana', 'ana'), ('mora', None),
    ('ROJAS MORA', 'ana'), ('Mora Rojas, Ana', 'ana'), ('Anna Mora', None), ('An Mora', None),
    ('Carlos Mora', None), ('Eve Mora', None), ('stu', None), ('Mora; Ana', None), (';', None)])
def test_professors(manager, make_user, units, people, text, found): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ A name finds the only active professor with all its words, in any order, or none if there
    are several, or if nobody has it """
    support.add_identities(app, units['UCR'],
        make_user('eve', fullname='Eve Mora', roles=('professor',)),
        make_user('stu', fullname='Carlos Mora'),
        make_user('sam', fullname='Sam Mora', roles=('professor',)))
    with app.app_context():
        db.session.scalar(db.select(User).filter_by(username='eve')).status = 'suspended'
        db.session.commit()
    confirm(manager, send(manager, COLUMNS + row(professors=text)))
    expected = [people['ana'].id] if found or text == 'Mora; Ana' else []
    assert sections()[0][2] == expected

@pytest.mark.usefixtures('people')
@pytest.mark.parametrize('text, is_found', [('Zoe Paz', False), ('zoe', False),
    ('ZOE@una.cr', True)])
def test_professors_of_other_institutions(client, manager, admin, make_user, text, is_found): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The head of a unit names the professors of other institutions only by their whole email, and
    an administrator also by their names """
    zoe = make_user('zoe', fullname='Zoe Paz', roles=('professor',), email='zoe@una.cr')
    confirm(manager, send(manager, COLUMNS + row(professors=text)))
    assert sections()[0][2] == ([zoe.id] if is_found else [])
    if not is_found:
        client.login(admin)
        confirm(client, send(client, COLUMNS + row(professors=text)))
        assert sections()[0][2] == [zoe.id]

@pytest.mark.usefixtures('people')
@pytest.mark.parametrize('text, value', [('low', 'low'), ('SLIGHTLY VIRTUAL', 'low'),
    ('Alto virtual', 'high'), ('bimodal', 'blended'), ('Virtual', 'virtual'), ('', 'in_person')])
def test_virtualities(manager, text, value):
    """ The levels of virtuality are in any language of the interface """
    confirm(manager, send(manager, COLUMNS + row(virtuality=text)))
    assert sections()[0][5] == value

# Errors -------------------------------------------------------------------------------------------

@pytest.mark.usefixtures('people')
@pytest.mark.parametrize('line, error', [
    (row(code='', room='1'), 'no course code'), (row(number=''), 'Section number'),
    (row(number='0'), 'Section number'), (row(number='1000'), 'Section number'),
    (row(number='A1'), 'Section number'), (row(number='9'), 'a line before it has the same'),
    (row(code='ci0112', number='G09'), 'a line before it has the same'),
    (row(schedule='L 13-15-50'), 'Schedule: Write the days'),
    (row(schedule='L 9-12, L 10-11'), 'Schedule: Write the days'),
    (row(schedule='L 9-12' + ' ' * 9 + 'x' * 200), 'Schedule'), (row(room='x' * 101), 'Room'),
    (row(virtuality='Remote'), 'none of these ones: Virtual, Highly virtual'),
    (row(professors=';'.join('abcdef')), 'at most 5 professors'),
    (row().strip() + '\t' * 6 + 'extra\n', 'more cells than columns')])
def test_errors(manager, log_events, line, error):
    """ A file with an error in a row imports nothing, also if the user confirms it """
    text = COLUMNS + row(number='9') + line + row(number='10')
    page = send(manager, text)
    (number, reason), = report(page)
    assert number == '3' and error in reason
    assert not re.search(r'name="?confirm', page.text)
    page = manager.post('/admin/offers/1/import', data={ 'text': text, 'confirm': '1' })
    assert len(report(page)) == 1
    assert sections() == [] and log_events('plan_offer') == []

@pytest.mark.usefixtures('people')
@pytest.mark.parametrize('content, error', [(b'', 'CSV'), (b'\0\1', 'CSV'),
    (COLUMNS.encode(), 'no sections'), (b'code,room\nCI-0112,1\n', 'names of its columns'),
    (b'code,number,campus\nCI-0112,1,2\n', 'names of its columns'),
    (b'code,number\n"CI-0112,1\n', 'quotes are not closed'),
    (b'code,number\n' + b'CI-0112,1\n' * 1001, 'at most 1000 sections')])
def test_files_that_are_not_read(manager, content, error):
    """ A file that is not a table of sections goes back to the offer with a message """
    response = send(manager, content)
    assert response.status_code == 302
    assert response.location.endswith('?offer=1#offered_courses')
    page = manager.get(response.location).text
    assert error in page and 'import_sections' in page

@pytest.mark.usefixtures('people')
def test_limits_and_conflicts(manager, monkeypatch, log_events):
    """ An offer never gets more sections than its limit, and a professor who is deleted between the
    reading and the change stops the import """
    support.add_offered_section(app, 1, 'CI-0112')
    page = send(manager, COLUMNS + row(number='2') + row(number='3'))
    monkeypatch.setattr(section_import, 'MAX_OFFER_SECTIONS', 2)
    assert 'at most 2 sections' in confirm(manager, page).text
    monkeypatch.undo()
    monkeypatch.setattr(section_import, 'commit_unique', lambda: db.session.rollback() or False)
    assert 'something changed meanwhile' in confirm(manager, page).text
    assert len(sections()) == 1 and log_events('plan_offer') == []

@pytest.mark.usefixtures('people')
def test_section_deleted_meanwhile(manager):
    """ An import waits for the request of a professor who is deleting a section, and then adds the
    section again instead of failing """
    support.add_offered_section(app, 1, 'CI-0112', room='Aula 102')
    answers = []
    data = { 'text': COLUMNS + row(room='302'), 'confirm': '1' }
    thread = threading.Thread(target=lambda: answers.append(
        manager.post('/admin/offers/1/import', data=data)))
    with app.app_context():
        CourseSection.lock(1)
        thread.start()
        # Without the lock of the sections, the import would have read it in this time
        thread.join(0.5)
        assert thread.is_alive()
        db.session.delete(db.session.get(CourseSection, 1))
        db.session.commit()
    thread.join(10)
    assert answers[0].status_code == 302
    with app.app_context():
        assert db.session.scalars(db.select(CourseSection.id)).all() == [2]
    assert sections()[0][4] == '302'

@pytest.mark.usefixtures('people')
def test_texts_are_escaped(manager):
    """ The cells of the file are texts, never HTML, also in the field that sends them again """
    page = send(manager, COLUMNS + row(professors='<b>Eva</b>', room='<i>"A"</i>')
        + row(code='<u>X</u>'))
    assert not re.search(r'<b>Eva|<i>"|<u>X', page.text)
    confirm(manager, page)
    assert sections()[0][4] == '<i>"A"</i>'

@pytest.mark.usefixtures('people')
def test_large_file(manager):
    """ An offer gets every section that it may have in a request """
    text = COLUMNS + ''.join(row(code=code, number=str(number), professors='Mora Ana; Luis Solís',
        schedule='L 10-11:50, J 9-11:50') for code in ('CI-0112', 'CI-0113')
        for number in range(1, 501))
    assert '1000 sections imported.' in confirm(manager, send(manager, text)).text
    assert len(sections()) == 1000

@pytest.mark.parametrize('extension', ['csv', 'tsv'])
@pytest.mark.usefixtures('people')
def test_examples(manager, extension):
    """ The example files are valid, and both have the same sections """
    support.add_plan_courses(app, 1, [('CI-0111', 'Estructuras Discretas', 4, 1)])
    with open(f'{conftest.SOURCE_FOLDER}/../static/examples/sections.{extension}', 'rb') as file:
        page = send(manager, file.read())
    assert not report(page)
    confirm(manager, page)
    assert [section[:2] + section[5:] for section in sections()] == [('CI-0111', 1, 'in_person'),
        ('CI-0111', 2, 'in_person'), ('CI-0112', 1, 'low'), ('CI-0112', 2, 'blended'),
        ('CI-0113', 1, 'virtual')]

# Permissions --------------------------------------------------------------------------------------

def test_who_imports(client, people, units):
    """ Only who manages the unit imports the sections of its offers, and sees the form """
    support.add_professor(app, units['ECCI'], people['ana'])
    url = f'/unit/{units["ECCI"]}?offer=1'
    data = { 'text': TABLE, 'confirm': '1' }
    assert send(client, TABLE).status_code == 403
    client.login(people['ana'])
    assert send(client, TABLE).status_code == 403
    assert client.post('/admin/offers/1/import', data=data).status_code == 403
    page = client.get(url)
    assert page.status_code == 200 and 'import_sections' not in page.text
    assert sections() == []
    client.login(people['dean'])
    assert 'import_sections' in client.get(url).text
    assert send(client, TABLE, 9).status_code == 404
    assert client.post('/admin/offers/1/import', data=data).status_code == 302
    assert len(sections()) == 3
