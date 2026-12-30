""" The import of the curriculum of a study plan from a file (#246): the courses that it adds, the
ones that the institution has, the units that teach them, their emphases, the files with errors, the
confirmation, and who may do it. See "Import of a curriculum" in design/readme.adoc """
import html
import io
import re

import pytest

import conftest
import support
from db import db
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.plan_course import MAX_PLAN_COURSES, InstitutionCourse, PlanCourse
from degrees.plan_emphasis import MAX_EMPHASES, PlanEmphasis
from units.academic_unit import AcademicUnit

app = conftest.app

# The terms are numbers in any of both ways, and the plan asks for courses of later rows
TABLE = '''code,name,credits,term,unit,requisites,corequisites,emphases
FS-0210,Física General I,3,1,,,,
CI-0112,Programación I,4,II,,,ci-0113,
CI-0113,Programación II,4,ii,EIE,,,
CI-0120,Arquitectura,4,4,escuela de eléctrica,"CI-0112 y CI-0113 o FS-0210",,Redes
OPT-,Optativo,3,4,,,,"Redes; Software"
OPT-,Optativo,3,4,,,,
CI-0140,Videojuegos,3,,,ci-0113,,software
'''
COLUMNS = 'code,name,credits,term,unit,requisites,corequisites,emphases\n'

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='plan_id')
def fixture_plan_id(units) -> int:
    """ A study plan of a school without courses, whose id is 1. The other schools are inside this
    one, so its plan takes their courses, and the one of physics teaches the ones with the prefix FS
    """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705' }, { 'code': '420706' }])
    with app.app_context():
        for name in ('EF', 'EIE'):
            AcademicUnit.find(units[name]).parent_id = units['ECCI']
        AcademicUnit.find(units['EF']).course_prefixes = ['FS']
        db.session.commit()
    return 1

def send(client, text: str | bytes, plan_id: int = 1):
    """ Send the file of the text, and return the page with its courses """
    content = text.encode() if isinstance(text, str) else text
    return client.post(f'/admin/plans/{plan_id}/import', data={ 'courses': (io.BytesIO(content),
        'plan.csv') })

def confirm(client, page, plan_id: int = 1):
    """ Send the form of the page that shows the courses of a file """
    # The page writes the value between the quotes that it does not have
    match = re.search(r'name="?text"? value=(?:"([^"]*)"|\'([^\']*)\')', page.text)
    text = html.unescape(match[1] or match[2])
    return client.post(f'/admin/plans/{plan_id}/import', data={ 'text': text, 'confirm': '1' },
        follow_redirects=True)

def errors(page) -> list:
    """ Return the lines and the reasons of the errors that the page shows """
    return list(zip(support.cells(page, 'line', 'th'), [text.partition(': ')[2]
        for text in support.cells(page, 'result')]))

def courses(plan_id: int = 1) -> list:
    """ Return the courses of the plan, by terms, the electives at the end """
    with app.app_context():
        items = Curriculum(db.session.get(StudyPlan, plan_id)).plan_items
        return [(item.code, item.name, item.credits, item.term, item.teaching_unit.acronym,
            item.requisites, item.corequisites, [emphasis.name for emphasis in item.emphases])
            for item in items]

EXPECTED = [('FS-0210', 'Física General I', 3, 1, 'EF', '', '', []),
    ('CI-0112', 'Programación I', 4, 2, 'ECCI', '', 'CI-0113', []),
    ('CI-0113', 'Programación II', 4, 2, 'EIE', '', '', []),
    ('CI-0120', 'Arquitectura', 4, 4, 'EIE', 'CI-0112 & CI-0113 | FS-0210', '', ['Redes']),
    ('OPT-', 'Optativo', 3, 4, 'ECCI', '', '', ['Redes', 'Software']),
    ('OPT-', 'Optativo', 3, 4, 'ECCI', '', '', []),
    ('CI-0140', 'Videojuegos', 3, None, 'ECCI', 'CI-0113', '', ['Software'])]

@pytest.mark.parametrize('delimiter', [',', ';', '\t'])
def test_import(manager, units, plan_id, log_events, delimiter):
    """ The user sees the courses of the file, and the plan gets them when they confirm it """
    text = TABLE
    if delimiter != ',':
        # The commas inside the quotes are not separators
        text = '\n'.join(delimiter.join(cell.strip('"') if ';' not in cell else cell
            for cell in line.split(',')) for line in TABLE.splitlines())
    page = send(manager, text)
    assert support.cells(page, 'code', 'th') == [course[0] for course in EXPECTED]
    assert support.cells(page, 'term')[-2:] == ['Term IV', 'Electives']
    assert support.cells(page, 'unit')[0] == 'Escuela de Física'
    assert set(support.cells(page, 'import_state')) == { 'New' }
    assert 'New emphases: Redes, Software.' in page.text
    assert not courses() and not support.count(app, InstitutionCourse)
    page = confirm(manager, page, plan_id)
    assert page.request.url.endswith(f'/unit/{units["ECCI"]}?plan={plan_id}')
    assert '7 courses imported.' in page.text and 'import_courses' not in page.text
    assert courses() == EXPECTED
    assert [event['data'] for event in log_events('study_plan')] == [
        { 'action': 'import', 'plan_id': plan_id, 'courses': 7, 'emphases': 2 }]

def test_courses_of_the_institution(manager, units, plan_id):
    """ The courses that the institution has keep their names, units, and codes, and the page tells
    the ones that the file has in another way """
    support.add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 1, units['EIE'])])
    page = send(manager, COLUMNS + 'ci-0112,Introducción,4,1,,,,\nCI-0113,,3,2,,ci-0112,,\n'
        'CI-0114,Otro,4,3,,,,\n')
    states = support.cells(page, 'import_state')
    assert states[0].startswith('Already exists') and 'keeps the name' in states[0]
    assert states[1:] == ['Already exists', 'New']
    confirm(manager, page, plan_id)
    assert courses() == [('CI-0112', 'Programación I', 4, 1, 'ECCI', '', '', []),
        ('CI-0113', 'Programación II', 3, 2, 'EIE', 'CI-0112', '', []),
        ('CI-0114', 'Otro', 4, 3, 'ECCI', '', '', [])]
    assert courses(2)[0][:3] == ('CI-0112', 'Programación I', 4)
    assert support.count(app, InstitutionCourse) == 3

def test_courses_in_several_emphases(manager, plan_id):
    """ A course is once in each emphasis, maybe with other values, and the ones of the plan are
    found by their names without regard to case """
    support.add_emphasis(app, plan_id, 'Redes')
    page = send(manager, COLUMNS + 'CI-0131,Diseño,4,5,,,,REDES\nci-0131,,3,6,,,,Software\n')
    assert 'New emphases: Software.' in page.text
    confirm(manager, page)
    assert [(code, credits, term, emphases) for code, _, credits, term, *_, emphases in courses()] \
        == [('CI-0131', 4, 5, ['Redes']), ('CI-0131', 3, 6, ['Software'])]
    assert support.count(app, InstitutionCourse) == 1 and support.count(app, PlanEmphasis) == 2

@pytest.mark.usefixtures('plan_id')
@pytest.mark.parametrize('row, error', [
    (',Programación,4,1,,,,', 'Course code'), ('A' * 17 + ',Programación,4,1,,,,', 'Course code'),
    ('A and B,Programación,4,1,,,,', 'Course code'),
    ('CI-1,,4,1,,,,', 'Write the name'), ('CI-1,Programación,,1,,,,', 'Credits'),
    ('CI-1,Programación,four,1,,,,', 'Credits'), ('CI-1,Programación,41,1,,,,', 'Credits'),
    ('CI-1,Programación,4,21,,,,', 'its term is not'), ('CI-1,Programación,4,IIX,,,,',
        'its term is not'), ('CI-1,Programación,4,0,,,,', 'its term is not'),
    ('CI-1,Programación,4,1,XX,,,', 'no unit has the name or acronym XX'),
    # The one of another institution
    ('CI-1,Programación,4,1,UNA,,,', 'no unit has the name or acronym UNA'),
    ('CI-1,Programación,4,1,Repetida,,,', 'several units have the name or acronym Repetida'),
    ('CI-1,Programación,4,1,,CI-2 CI-3,,', 'Requisites: Write the codes'),
    ('CI-1,Programación,4,1,,,CI-1,', 'Corequisites: A course does not need itself'),
    ('CI-1,Programación,4,1,,,,' + 'R' * 101, 'more than 100 characters'),
    ('CI-1,Programación,4,1,,,,"' + ','.join(map(str, range(MAX_EMPHASES + 1))) + '"',
        'at most 10 emphases'),
    ('CI-1,Programación,4,1,,,,,extra', 'more cells than columns'),
    ('CI-0,Repetido,4,1,,,,', 'already has this course'),
    ('CI-0,Repetido,4,1,,,,Redes', 'already has this course'),
    ('CI-0,Otro nombre,4,1,,,,', 'another name or unit'),
    ('CI-0,Repetido,4,1,EIE,,,', 'another name or unit')])
def test_errors(manager, units, log_events, row, error):
    """ A file with an error in a row imports nothing, also if the user confirms it """
    for unit in ('FI', 'FC'):
        support.add_unit(app, 'Repetida', units[unit])
    text = f'{COLUMNS}CI-0,Repetido,4,1,,,,\n{row}\nCI-9,Bueno,4,1,,,,\n'
    page = send(manager, text)
    (line, reason), = errors(page)
    assert line == '3' and error in reason
    assert 'name="confirm"' not in page.text and 'name=confirm' not in page.text
    page = manager.post('/admin/plans/1/import', data={ 'text': text, 'confirm': '1' })
    assert len(errors(page)) == 1
    assert not courses() and not log_events('study_plan')
    assert not support.count(app, PlanEmphasis) and not support.count(app, InstitutionCourse)

@pytest.mark.parametrize('content, error', [(b'', 'CSV'), (b'\0\1', 'CSV'),
    (COLUMNS.encode(), 'no courses'), (b'code,name,credits\nA,B,3\n', 'names of its columns'),
    (b'code,name,credits,term,level\nA,B,3,1,2\n', 'names of its columns'),
    (b'Curriculum of the plan', 'names of its columns'),
    (b'code,name,credits,term\n"A,B,3,1\n', 'quotes are not closed'),
    (b'code,name,credits,term\n' + b'OPT-,Optativo,3,1\n' * (MAX_PLAN_COURSES + 1),
        'at most 200 courses')])
@pytest.mark.usefixtures('plan_id')
def test_files_that_are_not_read(manager, content, error):
    """ A file that is not a table of courses goes back to the plan with a message """
    response = send(manager, content)
    assert response.status_code == 302 and response.location.endswith('?plan=1#curriculum')
    page = manager.get(response.location).text
    assert error in page and 'import_courses' in page

def test_plan_with_courses(manager, plan_id):
    """ Only a plan without courses is imported, also if it got them after the review """
    page = send(manager, TABLE)
    support.add_plan_courses(app, plan_id, [('CI-0001', 'Curso', 4, 1)])
    for response in (confirm(manager, page), manager.post(f'/admin/plans/{plan_id}/import',
            data={ 'courses': (io.BytesIO(TABLE.encode()), 'plan.csv') }, follow_redirects=True)):
        assert 'already has courses' in response.text and 'import_courses' not in response.text
    assert [course[0] for course in courses()] == ['CI-0001']

def test_texts_are_escaped(manager, plan_id):
    """ The cells of the file are texts, never HTML, also in the field that sends them again """
    page = send(manager, f'{COLUMNS}<b>CI</b>,<i>"A"</i>,4,1,,,,<u>E</u>\n', plan_id)
    assert not re.search(r'<b>CI|<i>"|<u>E', page.text)
    assert support.cells(page, 'name')[-1] == '<i>"A"</i>'
    confirm(manager, page)
    assert courses()[0][:2] == ('<b>CI</b>', '<i>"A"</i>')

def test_large_file(manager, plan_id):
    """ A plan with every course that it may have is imported in a request """
    text = COLUMNS + ''.join(f'CI-{number:04},Curso {number},4,{number % 10 + 1},,'
        f'{f"CI-{number - 1:04}" if number else ""},,\n' for number in range(MAX_PLAN_COURSES))
    confirm(manager, send(manager, text, plan_id))
    assert support.count(app, PlanCourse) == MAX_PLAN_COURSES

@pytest.mark.parametrize('extension', ['csv', 'tsv'])
@pytest.mark.usefixtures('plan_id')
def test_examples(manager, extension):
    """ The example files are valid in any institution, and both have the same courses """
    with open(f'{conftest.SOURCE_FOLDER}/../static/examples/curriculum.{extension}', 'rb') as file:
        page = send(manager, file.read())
    assert not errors(page)
    confirm(manager, page)
    assert len(courses()) == 10 and courses()[4][5:7] == ('CI-0111, CI-0112', 'CI-0114')

def test_who_imports(client, units, make_user, professor, plan_id):
    """ Only who manages the degrees of the unit imports the courses of its plans """
    director = make_user('director')
    with app.app_context():
        AcademicUnit.find(units['EIE']).head_id = director.id
        db.session.commit()
    assert send(client, TABLE).status_code == 403
    for user in (professor, director):
        client.login(user)
        for data in ({ 'courses': (io.BytesIO(TABLE.encode()), 'plan.csv') },
                { 'text': TABLE, 'confirm': '1' }):
            assert client.post(f'/admin/plans/{plan_id}/import', data=data).status_code == 403
    assert not courses()
    with app.app_context():
        AcademicUnit.find(units['ECCI']).head_id = director.id
        db.session.commit()
    confirm(client, send(client, TABLE))
    assert len(courses()) == 7
