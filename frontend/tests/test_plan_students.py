""" The students of the study plans of the academic units (#256): the import of the list of the
admitted ones, whose review tells who is new, who moves from another plan, and who changes, the
files with errors, the corrections and removals, the accounts that they get with their emails, the
plans with students, which are not deleted, who sees them, and the activity log, which never has
their data. See "Students of the degrees" in design/readme.adoc """
import html
import io
import re

import pytest

import conftest
import support
from test_sso import claims, fixture_provider, logged_username, set_provider, sso_login
from db import db
from students import student_import
from students.institution_student import InstitutionStudent
from students.plan_student import PlanStudent
from units.academic_unit import AcademicUnit
from users import User

app = conftest.app
assert fixture_provider # The fixture of test_sso.py

# As the lists of the University of Costa Rica: a title, other columns, and names in uppercase
FILE = '''Estudiantes empadronados;;;
Carné;Nombre;Correo institucional;Nota de admisión
b80001;MORA ROJAS ANA;Ana.Mora@ucr.ac.cr;650.5
B80002;Luis Solís;luis.solis@ucr.ac.cr;700
;;;
'''
COLUMNS = 'student code,name,email\n'

@pytest.fixture(name='dean')
def fixture_dean(client, units, make_user) -> support.TestUser:
    """ The head of ECCI, logged in. The unit has a degree with the plans 1, former, and 2, in
    force, and another one with the plan 3, in force too and older, and the service courses, with
    the plan 4. EF has a degree with the plan 5 """
    dean = make_user('dean', roles=('professor',))
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2010 },
        { 'code': '02', 'start_year': 2020 }])
    support.add_degree(app, units['ECCI'], code='4208', title='Ciencia de Datos',
        plans=[{ 'code': '03', 'start_year': 2015 }])
    support.add_service_courses(app, units['ECCI'], [])
    support.add_degree(app, units['EF'], code='2101', title='Física',
        plans=[{ 'code': '05', 'start_year': 2015 }])
    with app.app_context():
        AcademicUnit.find(units['ECCI']).head_id = dean.id
        db.session.commit()
    client.login(dean)
    return dean

def send(client, text: str | bytes, plan_id: int = 2):
    """ Send the file of the text, and return the page with its students """
    content = text.encode() if isinstance(text, str) else text
    return client.post(f'/admin/plans/{plan_id}/students/import',
        data={ 'students': (io.BytesIO(content), 'students.csv') })

def confirm(client, page, plan_id: int = 2):
    """ Send the form of the page that shows the students of a file """
    match = re.search(r'name="?text"? value=(?:"([^"]*)"|\'([^\']*)\')', page.text)
    return client.post(f'/admin/plans/{plan_id}/students/import', follow_redirects=True,
        data={ 'text': html.unescape(match[1] or match[2]), 'confirm': '1' })

def reviewed(page) -> list:
    """ Return the students of the page of the review, as (code, name, email, state) """
    assert page.status_code == 200
    return list(zip(support.cells(page, 'code', 'th'), *(support.cells(page, name)
        for name in ('fullname(?: changed)?', 'email(?: changed)?', 'import_state'))))

def students(plan_id: int = 2) -> list:
    """ Return the students of the plan, as (code, name, email, username of their account) """
    with app.app_context():
        return [(place.student.student_code, place.student.fullname, place.student.email,
            place.student.user and place.student.user.username) for place in db.session.scalars(
            db.select(PlanStudent).filter_by(plan_id=plan_id).order_by(PlanStudent.id))]

def shown(page) -> list:
    """ Return the students of the table of the page, as (code, whether they have an account) """
    return [(row['username'], row['account']) for row in support.progress_data(page)['students']]

def set_email(user: support.TestUser, email: str):
    """ Give the account of the user the email """
    with app.app_context():
        db.session.get(User, user.id).email = email
        db.session.commit()

# Import -------------------------------------------------------------------------------------------

def test_import(client, dean, make_user, log_events, data_folder):
    """ The file is reviewed before anything is stored, and then its students get into the plan,
    with the account of their email, if any, and without creating accounts. The log has only ids
    and counts """
    ana = make_user('ana')
    set_email(ana, 'ANA.MORA@ucr.ac.cr')
    page = send(client, FILE.encode('cp1252'))
    assert reviewed(page) == [('B80001', 'Mora Rojas Ana', 'ana.mora@ucr.ac.cr', 'New'),
        ('B80002', 'Luis Solís', 'luis.solis@ucr.ac.cr', 'New')]
    assert 'The plan will have 2 new students.' in page.text and not students()
    page = confirm(client, page)
    assert '2 students imported.' in page.text
    assert students() == [('B80001', 'Mora Rojas Ana', 'ana.mora@ucr.ac.cr', 'ana'),
        ('B80002', 'Luis Solís', 'luis.solis@ucr.ac.cr', None)]
    assert support.count(app, User) == 2
    # The page of the unit shows them
    assert shown(page) == [('B80002', False), ('B80001', True)]
    [event] = log_events('plan_student')
    assert event['user'] == dean.username and event['data'] == { 'action': 'import', 'plan_id': 2,
        'students': 2, 'moved_students': 0, 'changed_students': 0 }
    logs = ''.join(file.read_text() for file in (data_folder / 'log').iterdir()).lower()
    assert logs and not any(text in logs for text in ('b8000', 'mora', 'solis'))

def test_import_again(client, dean):
    """ A later file adds the new students, corrects the data of the ones that it has, telling the
    previous ones, moves the ones of another plan of the degree, and removes nobody """
    assert dean
    support.add_plan_student(app, 1, 'B1', 'Ana Mora', email='ana@ucr.ac.cr')
    support.add_plan_student(app, 2, 'B2', 'Luis Solis', email='luis@ucr.ac.cr')
    support.add_plan_student(app, 2, 'B3', 'Eva Vega', email='eva@ucr.ac.cr')
    support.add_plan_student(app, 2, 'B4', 'Leo Paz', email='leo@ucr.ac.cr')
    # Of another degree, and of another unit
    support.add_plan_student(app, 3, 'B5', 'Sol Rey', email='sol@ucr.ac.cr')
    support.add_plan_student(app, 5, 'B6', 'Paz Gil', email='paz@ucr.ac.cr')
    page = send(client, COLUMNS + 'B1,Ana Mora Rojas,ana@ucr.ac.cr\nB2,Luis Solís,luis@ucr.ac.cr\n'
        'B3,Eva Vega,eva@ucr.ac.cr\nB5,Sol Rey,sol@ucr.ac.cr\nB6,Paz Gil,paz.gil@ucr.ac.cr\n')
    assert reviewed(page) == [
        ('B1', 'Ana Mora Rojas Before: Ana Mora', 'ana@ucr.ac.cr', 'Moves from plan 01'),
        ('B2', 'Luis Solís Before: Luis Solis', 'luis@ucr.ac.cr', 'Changes'),
        ('B5', 'Sol Rey', 'sol@ucr.ac.cr', 'New'),
        ('B6', 'Paz Gil', 'paz.gil@ucr.ac.cr Before: paz@ucr.ac.cr', 'New')]
    assert '1 student of the file is in the plan already' in page.text
    page = confirm(client, page)
    assert '2 students imported.' in page.text and '1 student updated.' in page.text \
        and '1 student moved to this plan.' in page.text
    assert not students(1)
    assert [row[:3] for row in students()] == [('B1', 'Ana Mora Rojas', 'ana@ucr.ac.cr'),
        ('B2', 'Luis Solís', 'luis@ucr.ac.cr'), ('B3', 'Eva Vega', 'eva@ucr.ac.cr'),
        ('B4', 'Leo Paz', 'leo@ucr.ac.cr'), ('B5', 'Sol Rey', 'sol@ucr.ac.cr'),
        ('B6', 'Paz Gil', 'paz.gil@ucr.ac.cr')]
    # They stay in their other degrees, with the same data
    assert [row[0] for row in students(3)] == ['B5']
    assert students(5) == [('B6', 'Paz Gil', 'paz.gil@ucr.ac.cr', None)]
    # The same file changes nothing now, so there is nothing to confirm
    page = send(client, COLUMNS + 'B2,Luis Solís,luis@ucr.ac.cr\n')
    assert 'The file changes nothing in the plan.' in page.text and 'name="confirm"' not in \
        page.text and 'name=confirm' not in page.text

@pytest.mark.parametrize('row, error', [
    (',Ana Mora,ana@ucr.ac.cr', 'Student code: This field is required.'),
    ('B1,,ana@ucr.ac.cr', 'Full name: This field is required.'),
    ('B1,Ana Mora,', 'Email: This field is required.'),
    ('B1,Ana Mora,ana@ucr', 'Email: Write a valid email.'),
    (f'{"B" * 40},Ana Mora,ana@ucr.ac.cr', 'Student code: Field cannot be longer than'),
    (f'B1,Ana Mora,{"a" * 200}@ucr.ac.cr', 'Email: Field cannot be longer than'),
    ('B1,Ana Mora,ana@ucr.ac.cr\nB9,,', 'two student codes for them, B1 and B9'),
    ('B7,Ana Mora,ana@ucr.ac.cr', 'a line before it has the same student code or email'),
    ('B1,Ana Mora,EVA@ucr.ac.cr', 'a line before it has the same student code or email'),
    ('B1,Ana Mora,leo@ucr.ac.cr', 'with the code B4, has this email')])
def test_files_with_errors(client, dean, log_events, row, error):
    """ A file with an error imports nothing, also if somebody confirms it, and the page tells the
    line of each one """
    assert dean
    support.add_plan_student(app, 5, 'B4', 'Leo Paz', email='leo@ucr.ac.cr')
    text = f'{COLUMNS}B7,Eva Vega,eva@ucr.ac.cr\n{row}\n'
    page = send(client, text)
    [result] = support.cells(page, 'result')
    assert error in html.unescape(result) and support.cells(page, 'line', 'th') == ['3']
    page = client.post('/admin/plans/2/students/import', data={ 'text': text, 'confirm': '1' })
    assert 'Nothing was imported' in page.text
    assert not students() and not log_events('plan_student')

@pytest.mark.parametrize('text, message', [('', 'must be a text, CSV, or TSV file'),
    ('PK\0\0', 'must be a text, CSV, or TSV file'), (COLUMNS, 'The file has no students.'),
    ('name,email\nAna,ana@ucr.ac.cr\n', 'must have the names of its columns'),
    ('ana@ucr.ac.cr\nluis@ucr.ac.cr\n', 'must have the names of its columns'),
    (COLUMNS + 'B1,Ana,ana@x.cr\nB2,Eva,eva@x.cr\nB3,Leo,leo@x.cr\n', 'more than 2 students')])
def test_files_without_students(client, dean, monkeypatch, text, message):
    """ A file that is not a list of students, or that is too large, tells why """
    assert dean
    monkeypatch.setattr(student_import, 'MAX_PLAN_STUDENTS', 2)
    assert send(client, text).status_code == 302
    assert any(message in flash for _, flash in client.flashes())

def test_limits_of_the_plans(client, dean, monkeypatch):
    """ A plan has a number of students at most, and the plans of the service courses have none """
    assert dean
    monkeypatch.setattr(student_import, 'MAX_PLAN_STUDENTS', 2)
    support.add_plan_student(app, 2, 'B9', 'Leo Paz')
    page = confirm(client, send(client, COLUMNS + 'B1,Ana,ana@x.cr\nB2,Eva,eva@x.cr\n'))
    assert 'at most 2 students' in page.text and len(students()) == 1
    assert send(client, FILE, 4).status_code == 302
    assert any('Only the study plans' in flash for _, flash in client.flashes())

# Tab ----------------------------------------------------------------------------------------------

def test_plans_of_the_tab(client, dean, units):
    """ The tab has the plans of the careers, and shows the students of the last one that started
    of the ones in force, or of the one of the URL """
    assert dean
    for plan_id, code in ((1, 'B1'), (2, 'B2'), (3, 'B3')):
        support.add_plan_student(app, plan_id, code, f'Student {code}')
    url = f'/unit/{units["ECCI"]}'
    page = client.get(url)
    table = page.text.partition('student_plans')[2].partition('</table>')[0]
    assert re.findall(r'students=(\d+)', table) == ['3', '2', '1']
    assert shown(page) == [('B2', False)]
    for plan_id, code in ((1, 'B1'), (3, 'B3')):
        assert shown(client.get(f'{url}?students={plan_id}')) == [(code, False)]
    # Service courses, another unit, no plan, and not an id
    for plan_id in (4, 5, 99, 'x', 2**40):
        assert client.get(f'{url}?students={plan_id}').status_code == 404, plan_id

def test_units_without_plans(client, admin, units):
    """ The tab of a unit without degrees has no import """
    client.login(admin)
    page = client.get(f'/unit/{units["EIE"]}').text
    assert 'students_tab' in page and 'import_students' not in page

def test_who_sees_the_students(client, dean, units, make_user):
    """ Only who heads the unit, or one that contains it, and administrators see and change its
    students. To the others the tab does not exist, also to its professors and to the students """
    ann, prof = make_user('ann'), make_user('prof', roles=('professor',))
    support.add_plan_student(app, 2, 'B80001', 'Ann Mora', user=ann)
    support.add_professor(app, units['ECCI'], prof)
    urls = ('/admin/plan-students/1', '/admin/plan-students/1/delete',
        '/admin/plans/2/students/import')
    for user in (None, ann, prof):
        client.logout()
        if user:
            client.login(user)
        page = client.get(f'/unit/{units["ECCI"]}?students=2')
        assert page.status_code == 200
        assert not any(text in page.text for text in ('B80001', 'Ann Mora', 'students_tab'))
        assert all(client.post(url, data={ 'text': FILE, 'confirm': '1' }).status_code
            in (302, 403) for url in urls)
    assert len(students()) == 1
    # Who heads a unit does not change the students of another one
    support.add_plan_student(app, 5, 'B80002', 'Eva Vega')
    client.login(dean)
    assert 'B80001' in client.get(f'/unit/{units["ECCI"]}').text
    assert client.post('/admin/plan-students/2/delete').status_code == 403
    assert send(client, FILE, 5).status_code == 403

# Changes ------------------------------------------------------------------------------------------

def test_edit_student(client, dean, make_user, log_events):
    """ The data of a student are corrected in all their degrees, and their account follows their
    email. The log tells only what changed """
    assert dean
    ann, bob = make_user('ann@ucr.ac.cr'), make_user('bob@ucr.ac.cr')
    support.add_plan_student(app, 2, 'B1', 'Ann', user=ann)
    support.add_plan_student(app, 3, 'B1', 'Ann')
    fields = { 'student_code': ' b10 ', 'fullname': 'Ann  Mora', 'email': 'BOB@ucr.ac.cr ' }
    for _ in range(2):
        response = client.post('/admin/plan-students/1', data=fields)
        assert response.status_code == 200 and '<html' not in response.text
        assert shown(response) == [('B10', True)]
    assert students() == students(3) == [('B10', 'Ann Mora', 'bob@ucr.ac.cr', bob.username)]
    assert [event['data'] for event in log_events('plan_student')] == [{ 'action': 'update',
        'plan_student_id': 1, 'plan_id': 2, 'institution_student_id': 1,
        'changes': ['email', 'fullname', 'student_code'] }]
    # Nobody has the new email yet
    client.post('/admin/plan-students/1', data={ **fields, 'email': 'new@ucr.ac.cr' })
    assert students()[0][3] is None

@pytest.mark.parametrize('fields, name', [({ 'student_code': '' }, 'student_code'),
    ({ 'student_code': 'x' * 33 }, 'student_code'), ({ 'student_code': 'b2' }, 'student_code'),
    ({ 'fullname': ' ' }, 'fullname'), ({ 'fullname': 'x' * 129 }, 'fullname'),
    ({ 'email': 'ann' }, 'email'), ({ 'email': 'B2@example.com' }, 'email')])
def test_invalid_students(client, dean, fields, name):
    """ Every field of a student is checked, and neither their code nor their email are the ones of
    another student of the institution """
    assert dean
    support.add_plan_student(app, 2, 'B1', 'Ann')
    support.add_plan_student(app, 5, 'B2', 'Eva')
    response = client.post('/admin/plan-students/1', data={ 'student_code': 'B1',
        'fullname': 'Ann', 'email': 'b1@example.com', **fields })
    assert response.status_code == 400 and list(response.json['errors']) == [name]
    assert students() == [('B1', 'Ann', 'b1@example.com', None)]

def test_delete_student(client, dean, make_user, log_events):
    """ A student who is removed from a plan stays in their other degrees, and is forgotten with the
    last one. Their account stays """
    assert dean
    ann = make_user('ann')
    support.add_plan_student(app, 2, 'B1', 'Ann', user=ann)
    support.add_plan_student(app, 3, 'B1', 'Ann')
    response = client.post('/admin/plan-students/1/delete')
    assert response.status_code == 200 and 'has no students yet' in response.text
    assert not students() and len(students(3)) == 1
    client.post('/admin/plan-students/2/delete')
    assert support.count(app, InstitutionStudent) == 0 and support.count(app, User) == 2
    assert [event['data'] for event in log_events('plan_student')] == [{ 'action': 'delete',
        'plan_student_id': number, 'plan_id': number + 1, 'institution_student_id': 1 }
        for number in (1, 2)]

def test_plans_with_students_are_not_deleted(client, dean, units):
    """ Neither a plan with students nor its degree are deleted until the students are removed """
    assert dean
    support.add_plan_student(app, 3, 'B1', 'Ann')
    page = client.get(f'/unit/{units["ECCI"]}').text
    assert 'It has students' in page and 'A study plan of it has students' in page
    for url in ('/admin/plans/3/delete', '/admin/degrees/2/delete'):
        assert client.post(url).status_code == 302
        assert any('with students is not deleted' in flash for _, flash in client.flashes())
    assert len(students(3)) == 1
    client.post('/admin/plan-students/1/delete')
    client.post('/admin/degrees/2/delete')
    assert client.get(f'/unit/{units["ECCI"]}?students=3').status_code == 404

# Accounts -----------------------------------------------------------------------------------------

def test_first_login(client, dean, provider, log_events):
    """ The first login of the owner of the email makes them the student, and is logged without
    their data """
    assert dean
    support.add_plan_student(app, 2, 'B1', 'Ana', email='ana.mora@ucr.ac.cr')
    client.logout()
    sso_login(client, provider, claims())
    assert logged_username(client) == students()[0][3] == 'ana.mora@ucr.ac.cr'
    [event] = log_events('plan_student')
    assert event['user'] == 'ana.mora@ucr.ac.cr' and event['data'] == { 'action': 'link',
        'institution_student_id': 1 }

def test_who_does_not_enter(client, dean, provider):
    """ A provider that does not create users does not let a student of a degree in, until a
    professor invites them or somebody makes their account """
    assert dean
    set_provider(allow_new_users=False)
    support.add_plan_student(app, 2, 'B1', 'Ana', email='ana.mora@ucr.ac.cr')
    client.logout()
    sso_login(client, provider, claims())
    assert logged_username(client) is None and students()[0][3] is None

def test_password_login(client, dean, make_user, units):
    """ A login with a password links the student with the email of the account, once in each
    institution, and never one who has another account """
    assert dean
    bob = make_user('bob')
    support.add_plan_student(app, 2, 'B1', 'Bob', email='bob@ucr.ac.cr')
    support.add_plan_student(app, 2, 'B2', 'Other',
        user=make_user('other@ucr.ac.cr'))
    support.add_degree(app, units['UNA'], plans=[{ 'code': '01', 'start_year': 2010 }])
    support.add_plan_student(app, 6, 'X1', 'Bob', email='bob@ucr.ac.cr')
    set_email(bob, 'Bob@ucr.ac.cr')
    client.logout()
    assert client.post('/user', data={ 'email': 'bob', 'password': bob.password }) \
        .status_code == 302
    assert [row[3] for row in students()] == ['bob', 'other@ucr.ac.cr']
    assert [row[3] for row in students(6)] == ['bob']

def test_emails_that_only_sso_proves(client, dean, provider, make_user):
    """ The account of an email of an institution with single sign-on is the student only after
    logging in with it, neither for having the email nor with its password """
    ann = make_user('ann')
    set_email(ann, 'ana.mora@ucr.ac.cr')
    confirm(client, send(client, COLUMNS + 'B1,Ana,ana.mora@ucr.ac.cr\n'))
    assert dean and students()[0][3] is None
    client.logout()
    client.post('/user', data={ 'email': 'ann', 'password': ann.password })
    assert logged_username(client) == 'ann' and students()[0][3] is None
    client.logout()
    sso_login(client, provider, claims())
    assert students()[0][3] == 'ann'

def test_deleted_accounts(client, dean, admin, make_user):
    """ The unit keeps its students when their accounts are deleted """
    assert dean
    ann = make_user('ann@ucr.ac.cr')
    support.add_plan_student(app, 2, 'B1', 'Ann', user=ann)
    client.login(admin)
    client.post(f'/admin/users/{ann.id}/delete')
    assert students() == [('B1', 'Ann', 'ann@ucr.ac.cr', None)]
