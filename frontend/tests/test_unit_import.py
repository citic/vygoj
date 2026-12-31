""" The import of academic units from a file: the outlines and the tables that are read, the ones
that are not, the units that they add to the tree and the ones that exist, which do not change,
their errors, and the confirmation. See "Import of units" in design/readme.adoc """
import html
import io
import re

import pytest

import conftest
import support
from test_academic_units import tree
from db import db
from table_file import MAX_REVIEWED_SIZE, TableFileError
from units import unit_import
from units.academic_unit import MAX_LEVELS, MAX_UNITS, AcademicUnit
from units.unit_file import read_units

app = conftest.app
OUTLINE = '''Vicerrectoría de Docencia (VD)

  Facultad de Ingeniería (FI)
    Escuela de Ingeniería Eléctrica (EIE)
    Escuela de Ingeniería Química: EIQ
  Facultad de Ciencias
Vicerrectoría de Investigación (VI)
'''
IMPORTED = ['UCR', ' VD', '  Facultad de Ciencias', '  FI', '   EIE', '   EIQ', ' VI']
TABLE = '''name,acronym,parent,website,logo
Escuela de Ingeniería Eléctrica,EIE,fi,,
Facultad de Ingeniería,FI,VD,https://fi.ucr.ac.cr,https://www.media.invalid/fi.svg
Vicerrectoría de Docencia,VD,,,
Escuela de Ingeniería Química,EIQ,Facultad de Ingeniería,,
Facultad de Ciencias,,Vicerrectoría de Docencia,,
Vicerrectoría de Investigación,VI,UCR,,
'''

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='institution_id')
def fixture_institution_id() -> int:
    """ The id of an institution without units """
    return support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')

def names(entries: list) -> list:
    """ Return the acronyms (or names) of the entries, indented by the ones that contain them """
    def level(entry) -> int:
        return level(entry.parent) + 1 if entry.parent else 0
    return [f'{" " * level(entry)}{entry.acronym or entry.name}' for entry in entries]

def send(client, text: str | bytes, institution_id: int = None, filename: str = 'units.txt'):
    """ Send the file of the text, and return the page with its units """
    content = text.encode() if isinstance(text, str) else text
    place = f'{institution_id}/import' if institution_id else 'import'
    return client.post(f'/admin/institutions/{place}', data={ 'units': (io.BytesIO(content),
        filename) })

def confirm(client, page, institution_id: int = None):
    """ Send the form of the page that shows the units of a file """
    text = html.unescape(re.search(r'name="?text"? value="([^"]*)"', page.text)[1])
    place = f'{institution_id}/import' if institution_id else 'import'
    return client.post(f'/admin/institutions/{place}', data={ 'text': text, 'confirm': '1' })

def errors(page) -> list:
    """ Return the lines and the reasons of the errors that the page shows """
    return list(zip(support.cells(page, 'line', 'th'), [text.partition(': ')[2]
        for text in support.cells(page, 'result')]))

# Files --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text, expected', [
    ('A\n  B\n    C\n  D\nE', ['A', ' B', '  C', ' D', 'E']),
    ('A\n\tB\n\t\tC\n\tD\nE', ['A', ' B', '  C', ' D', 'E']),
    # Any indentation is good if the units of the same place have the same one
    ('  A\n     B\n     C\n  D', ['A', ' B', ' C', 'D']),
    ('A\r\n\r\n    B\r\n\tC\r\n', ['A', ' B', ' C']),
])
def test_outlines(text, expected):
    """ The indentation, with spaces or tabs, tells the unit that contains each one """
    with app.test_request_context():
        entries = read_units(text)
    assert names(entries) == expected and not any(entry.error for entry in entries)

@pytest.mark.parametrize('line, name, acronym', [
    ('Escuela de Física (EF)', 'Escuela de Física', 'EF'),
    ('Escuela de Física: EF', 'Escuela de Física', 'EF'),
    ('Escuela de Física(EF)  ', 'Escuela de Física', 'EF'),
    ('Escuela  de\tFísica', 'Escuela de Física', ''),
    # Several words, or a long one, are not an acronym
    ('Sede de Occidente (San Ramón)', 'Sede de Occidente (San Ramón)', ''),
    ('Escuela: artes y letras', 'Escuela: artes y letras', ''),
    ('Escuela (Otorrinolaringología)', 'Escuela (Otorrinolaringología)', ''),
    ('Sede (Turrialba) (ST)', 'Sede (Turrialba)', 'ST'), ('(EF)', '(EF)', ''),
])
def test_acronyms_of_outlines(line, name, acronym):
    """ The acronym ends the line, in parentheses or after a colon """
    with app.test_request_context():
        entry, = read_units(line)
    assert (entry.name, entry.acronym) == (name, acronym)

def test_unknown_indentation():
    """ A unit goes back only to the indentation of one before it """
    with app.test_request_context():
        entries = read_units('A\n    B\n  C\nD')
        assert [bool(entry.error) for entry in entries] == [False, False, True, False]
        assert read_units('  A\nB')[1].error

@pytest.mark.parametrize('text, filename, error', [
    ('', '', 'no units'), (' \n\n', '', 'no units'), ('name,parent\n', '', 'no units'),
    ('Escuela de Física', 'a.csv', 'first line of the table'),
    ('name;acronym\nA;B', 'a.CSV', 'first line of the table'),
    ('name,parent,head\nA,,ana', '', 'first line of the table'),
    ('name,parent,name\nA,,B', '', 'first line of the table'),
    ('name,parent\n"A,', '', 'quotes are not closed'),
    ('A\n' * (MAX_UNITS + 1), '', 'more than 1000 units'),
    ('name,parent\n' + 'A,\n' * (MAX_UNITS + 1), '', 'more than 1000 units')])
def test_files_that_are_not_read(text, filename, error):
    """ Files without units, with too many, and tables without their columns are refused """
    with app.test_request_context(), pytest.raises(TableFileError, match=error):
        read_units(text, filename)

@pytest.mark.parametrize('delimiter', [',', ';', '\t'])
def test_tables(delimiter):
    """ The first line tells a table from an outline, whatever its separator """
    with app.test_request_context():
        entries = read_units(TABLE.replace(',', delimiter))
    assert [entry.line for entry in entries] == [2, 3, 4, 5, 6, 7]
    assert (entries[1].website, entries[1].logo_url) == ('https://fi.ucr.ac.cr',
        'https://www.media.invalid/fi.svg')

# Import -------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text', [OUTLINE, TABLE, OUTLINE.replace('  ', '\t'),
    # The institution itself as the first unit of the file
    'Universidad de costa rica\n' + re.sub('^(?=.)', ' ', OUTLINE, flags=re.MULTILINE),
    TABLE + 'Universidad de Costa Rica,UCR,,,\n'])
def test_import_units(manager, institution_id, text):
    """ The page shows the tree, stores nothing, and its form imports it, whatever its format and
    the order of its units """
    page = send(manager, text, institution_id)
    assert page.status_code == 200 and not errors(page)
    assert support.cells(page, 'import_state') == ['Already exists'] + ['New'] * 6
    assert tree() == ['UCR']
    response = confirm(manager, page, institution_id)
    assert response.headers['Location'] == f'/institutions/{institution_id}'
    assert manager.flashes()[-1] == ('success', '6 units imported.')
    assert tree() == IMPORTED

def test_values_of_a_table(manager, institution_id, log_events):
    """ A table also gives the websites and logos of the units, and each unit is logged """
    confirm(manager, send(manager, TABLE, institution_id), institution_id)
    with app.app_context():
        unit = db.session.scalar(db.select(AcademicUnit).filter_by(acronym='FI'))
        assert (unit.website, unit.logo_url) == ('https://fi.ucr.ac.cr',
            'https://www.media.invalid/fi.svg')
    events = [event['data'] for event in log_events('academic_unit')]
    assert len(events) == 6 and all((event['action'], event['source']) == ('add', 'import')
        for event in events)

def test_import_institutions(manager, institution_id):
    """ In the list of institutions, the units of the first level are institutions, new or not """
    assert institution_id
    text = 'Universidad Nacional (UNA)\n  Informática\nUniversidad de Costa Rica\n  Artes\n'
    page = send(manager, text)
    assert support.cells(page, 'import_state') == ['New', 'New', 'Already exists', 'New']
    assert confirm(manager, page).headers['Location'] == '/institutions'
    assert tree() == ['UCR', ' Artes', 'UNA', ' Informática']

def test_types_of_a_table(manager, institution_id):
    """ A table gives the types of the new institutions, by their values or names, in any language
    of the interface, and only of them. The ones that exist do not change """
    assert institution_id
    header = 'name,parent,institution_type\n'
    confirm(manager, send(manager, header + 'UNA,,public\nA,,PRIVATE non-profit\n'
        'B,,Gubernamental\nC,,\nUniversidad de Costa Rica,,private\n'))
    with app.app_context():
        assert dict(db.session.execute(db.select(AcademicUnit.name,
            AcademicUnit.institution_type)).all()) == { 'UNA': 'public', 'A': 'nonprofit',
            'B': 'governmental', 'C': None, 'Universidad de Costa Rica': 'public' }
    for row, error in (('D,,personal', 'its type is none of these ones'),
            ('D,UNA,public', 'only an institution has a type')):
        page = send(manager, header + row)
        assert error in page.text and support.cells(page, 'import_state') != ['Already exists']

def test_import_again(manager, institution_id):
    """ The units that exist do not change, so a file is imported again with more units, also
    inside the ones that only the database has """
    confirm(manager, send(manager, OUTLINE, institution_id), institution_id)
    page = send(manager, OUTLINE, institution_id)
    assert 'nothing to import' in page.text and 'name=confirm' not in page.text.replace('"', '')
    page = send(manager, OUTLINE.replace('(EIE)', '(OTHER)') + '  INISA\n', institution_id)
    assert support.cells(page, 'import_state').count('New') == 1
    confirm(manager, page, institution_id)
    assert tree() == [*IMPORTED, '  INISA']
    page = send(manager, 'name,parent\nTopografía,FI\n', institution_id)
    # The unit that contains it is shown too
    assert support.cells(page, 'import_state') == ['Already exists', 'New']
    confirm(manager, page, institution_id)
    assert '   Topografía' in tree()

def test_units_of_other_institutions(manager, institution_id):
    """ The file of an institution never reaches the units of another one """
    other = support.add_unit(app, 'Universidad Nacional', acronym='UNA')
    assert errors(send(manager, 'name,parent\nArtes,UNA\n', institution_id)) == [
        ('2', 'no unit has the name or acronym UNA')]
    assert manager.post(f'/admin/institutions/{other + 1}/import').status_code == 404

LONG_OUTLINE = '\n'.join(' ' * level + f'Level {level}' for level in range(1, MAX_LEVELS + 1))

@pytest.mark.parametrize('text, expected', [
    ('name,parent\nA,B\nB,C\nC,A\nD,\n', { '2': 'it is inside itself',
        '3': 'it is inside itself', '4': 'it is inside itself' }),
    ('name,parent\nA,A\n', { '2': 'it is inside itself' }),
    ('name,parent\nA,\nB,\nC,A\nC,B\nD,C\n', { '6': 'several units have the name' }),
    ('name,parent\nA,Z\n', { '2': 'no unit has the name or acronym Z' }),
    ('name,parent\n,A\nA,\n', { '2': 'it has no name' }),
    ('name,parent\nA,,x\n', { '2': 'it has more cells than columns' }),
    ('A\n...\n  B', { '2': 'it has no name' }),
    ('A\n  B\n  b', { '3': 'another unit with this name' }),
    ('A\n    B\n  C', { '3': 'its indentation' }), ('x' * 129, { '1': 'more than 128' }),
    (f'name,parent,acronym\nA,,{"x" * 17}\n', { '2': 'more than 16' }),
    (f'name,parent,code\nA,,{"4" * 13}\n', { '2': 'more than 12' }),
    ('name,parent,code\nA,,1a\nB,,\nC,,\nD,A,1A\n', { '5': 'has the code 1A' }),
    ('name,parent,website\nA,,http://ucr.ac.cr\n', { '2': 'its website' }),
    ('name,parent,logo\nA,,https://evil.com/a.png\n', { '2': 'its logo' }),
    (LONG_OUTLINE, { str(MAX_LEVELS): 'at most 8 levels' })])
def test_errors(manager, institution_id, text, expected):
    """ A file with errors imports nothing, also if somebody confirms it, and the page tells every
    line with its reason """
    page = send(manager, text, institution_id)
    found = dict(errors(page))
    assert found.keys() == expected.keys()
    assert all(reason in found[line] for line, reason in expected.items())
    data = { 'text': text, 'confirm': '1' }
    assert manager.post(f'/admin/institutions/{institution_id}/import',
        data=data).status_code == 200
    assert tree() == ['UCR']

def test_units_of_an_institution_are_bounded(manager, institution_id, monkeypatch):
    """ The new units and the ones that exist are at most MAX_UNITS """
    support.add_unit(app, 'A', institution_id)
    monkeypatch.setattr(unit_import, 'MAX_UNITS', 4)
    assert not errors(send(manager, 'A\nB\nC', institution_id))
    assert errors(send(manager, 'A\nB\nC\nD', institution_id)) == [
        ('4', 'an institution has at most 4 units')]

@pytest.mark.parametrize('content', [b'', b'\0\1', b'A' * (MAX_REVIEWED_SIZE + 1)])
def test_files_that_are_not_texts(manager, institution_id, content):
    """ Empty files, the ones that are not texts, and the ones that are too large are refused """
    response = send(manager, content, institution_id)
    assert response.headers['Location'] == f'/institutions/{institution_id}'
    assert 'up to 200 kB' in manager.flashes()[-1][1]

def test_files_of_excel(manager, institution_id):
    """ The CSV files that Excel saves in Windows are not in UTF-8 """
    page = send(manager, 'name;parent\r\nFísica;\r\n'.encode('cp1252'), institution_id, 'a.csv')
    confirm(manager, page, institution_id)
    assert tree() == ['UCR', ' Física']

def test_large_files(manager, institution_id):
    """ An institution with every unit that it may have is imported in a request """
    text = '\n'.join(f'{"  " * (index % 5)}Unidad académica {index} (U{index})'
        for index in range(MAX_UNITS - 1))
    confirm(manager, send(manager, text, institution_id), institution_id)
    assert len(tree()) == MAX_UNITS

@pytest.mark.parametrize('name, place', [('units', True), ('institutions', False)])
@pytest.mark.parametrize('extension', ['txt', 'csv', 'tsv'])
def test_examples(manager, institution_id, name, place, extension):
    """ The example files are valid, and every format has the same units """
    with open(f'{conftest.SOURCE_FOLDER}/../static/examples/{name}.{extension}', 'rb') as file:
        page = send(manager, file.read(), institution_id if place else None, file.name)
    assert not errors(page)
    assert support.cells(page, 'import_state').count('New') == (8 if place else 11)

@pytest.mark.parametrize('role', ['student', 'professor', 'staff'])
def test_only_administrators_import(client, make_user, institution_id, role):
    """ Nobody else imports units """
    client.login(make_user('ann', roles=(role,)))
    for place in (None, institution_id):
        assert send(client, OUTLINE, place).status_code == 403
    assert tree() == ['UCR']
