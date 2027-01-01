""" The students that the professor of a section adds and withdraws in the Students tab of its page
(#93): the class lists that it reads, the enrollments of the ones with an account, the invitations
of the others, which their first login accepts, and who may do it. See "Students of a section" in
design/readme.adoc """
import datetime
import io

import pytest

import conftest
import support
from test_repeated_courses import LAST, NEXT, NOW, day, enroll
from test_sso import claims, fixture_provider, logged_username, set_provider, sso_login
from test_user_activity import add_activity
from courses import class_list, section_invitation
from courses.class_list import (MAX_CODE_LENGTH, ClassListError, ListedStudent,
    read_class_list)
from courses.course_section import CourseSection, Enrollment, section_code
from courses.section_invitation import SectionInvitation
from courses.section_roster import has_student_work
from db import db
from sso_provider import UserIdentity
from users import Progress, User, title_name

app = conftest.app
assert fixture_provider # The fixture of test_sso.py

# A class list of the University of Costa Rica, as its spreadsheet saves it: the type of enrollment
# is in the row before the one of each student, and there are empty rows. The students do not exist
UCR_LIST = """,sigla,grupo,modalidad,carné,,nombre,correo institucional,tipo matricula,
,,,Regular,,,,,Incluido por ORI (ordinario),
,CI0112,4,,R6X325,,MENA SALAZAR JUAN DE DIOS,JUANDEDIOS.MENA@example.com,,
,,,,,,,,,
,,,Regular,,,,S,Asignado en período ordinario,
,CI0112,4,,A2O717,,VARGAS RIVERA SAMANTHA,SAMANTHA.VARGASRIVERA@example.com,,
,,,,,,,,,
,,,,,,,,,
,,,Regular,,,,,Asignado en período ordinario,
,CI0112,4,,M7R793,,ACUñA LEDEZMA VIONICIO ALBERTO,ALBERTO.ACUNALEDEZMA@example.com,,
,,,,,,,,,
,,,Regular,,,,,Asignado en período ordinario,
,,,,,,,,,
"""
ORDINARY = 'Asignado en período ordinario'
UCR_STUDENTS = [
    ListedStudent(3, 'juandedios.mena@example.com', 'Mena Salazar Juan De Dios',
        'Incluido por ORI (ordinario)', 4, ('R6X325',)),
    ListedStudent(6, 'samantha.vargasrivera@example.com', 'Vargas Rivera Samantha', ORDINARY, 4,
        ('A2O717',)),
    ListedStudent(10, 'alberto.acunaledezma@example.com', 'Acuña Ledezma Vionicio Alberto',
        ORDINARY, 4, ('M7R793',))]

# Lists --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('separator', [',', ';', '\t'])
@pytest.mark.parametrize('newline', ['\n', '\r\n', '\r'])
def test_class_list_of_the_ucr(separator, newline):
    """ The list is read as it comes, whatever its separator and ends of line, also below a title:
    the students with their types of enrollment, without the other rows and columns """
    text = UCR_LIST.replace(',', separator).replace('\n', newline)
    assert read_class_list(text) == UCR_STUDENTS
    [first, *_] = read_class_list(f'Lista de clase{newline}{newline}{text}')
    assert (first.line, first.email) == (5, 'juandedios.mena@example.com')

def test_columns_of_a_list():
    """ The columns have names in Spanish or English, in any order, and only the email is required.
    The type in the row of a student goes before the one of the row above it, and a student without
    email is kept, so the professor knows """
    assert read_class_list('Tipo,Email,Name\nLate,,\n,ANA@example.com,Ana Mora\n'
        'Late,,\nRegular,bob@example.com,"Mora, Bob"\n,,EVA PAZ\n,cid@example.com,\n') == [
        ListedStudent(3, 'ana@example.com', 'Ana Mora', 'Late'),
        ListedStudent(5, 'bob@example.com', 'Mora, Bob', 'Regular'),
        ListedStudent(6, '', 'Eva Paz'), ListedStudent(7, 'cid@example.com')]
    assert read_class_list('correo\nana@example.com\nbob\n') == [
        ListedStudent(2, 'ana@example.com'), ListedStudent(3, '', 'Bob')]
    # The institutional email goes before another one, and a group that is not a number is ignored
    assert read_class_list('correo;Correo  Institucional;grupo\na@x.org;b@x.org;²\n') == [
        ListedStudent(2, 'b@x.org')]

def test_student_codes_of_a_list():
    """ The student codes are read in uppercase, and a code in a row of nobody is of the student
    before it. A list keeps two different codes of a student at most, bounded """
    text = ('carné,correo\n,a@x.org\na1,b@x.org\nA1,\n,\na2,c@x.org\nb2,\nc2,\n'
        + 'x' * 100 + ',d@x.org\n')
    assert [student.student_codes for student in read_class_list(text)] == [(), ('A1',),
        ('A2', 'B2'), ('X' * (MAX_CODE_LENGTH + 1),)]
    # A code before the first student is of nobody
    assert read_class_list('Student ID,email\nA1,\n,a@x.org\n') == [ListedStudent(3, 'a@x.org')]

def test_texts_without_columns():
    """ The emails of a text are taken however they are separated, and a line without them is kept
    as a student without email, but not in cells copied from a spreadsheet """
    assert [student.email for student in read_class_list(
        'a@x.org, B@x.org;c@x.org d@x.org\n\nEva Paz <e@x.org>, "F" <f@x.org>\n')] == [
        'a@x.org', 'b@x.org', 'c@x.org', 'd@x.org', 'e@x.org', 'f@x.org']
    assert read_class_list('ana.mora\nb@x\n') == [ListedStudent(1, '', 'ana.mora'),
        ListedStudent(2, 'b@x')]
    assert read_class_list('Regular\t\n\ta@x.org\n') == [ListedStudent(2, 'a@x.org')]
    assert not read_class_list(' \n\n')

def test_lists_that_are_not_read(monkeypatch):
    """ A list with too many students, whatever its rows, or with null characters is refused """
    monkeypatch.setattr(class_list, 'MAX_STUDENTS', 3)
    assert len(read_class_list(UCR_LIST)) == 3
    for text in ('a@x.org b@x.org c@x.org d@x.org', 'email\n' + 'a@x.org\n' * 4, 'a@x.org\0'):
        with pytest.raises(ClassListError):
            read_class_list(text)

@pytest.mark.parametrize('name, title', [('ALVARO DE LA OSSA', 'Alvaro De La Ossa'),
    ('ACUñA RÍOS', 'Acuña Ríos'), ('ana mora', 'Ana Mora'), ('Ana de la O', 'Ana de la O'),
    ('李雷', '李雷'), ('', '')])
def test_title_names(name, title):
    """ Only the names entirely in uppercase or lowercase change """
    assert title_name(name) == title

# Adding -------------------------------------------------------------------------------------------

@pytest.fixture(name='section_id')
def fixture_section_id(course_repo) -> int: # pylint: disable=unused-argument
    """ Section 004 of the sample course, now, with manual enrollment """
    return support.add_section(app, number=4, manual_enroll=True, **NOW)

def add(client, section_id: int, emails: str = '', content: bytes = None):
    """ Send the form that adds students, with a text and a file, if any, and return the answer """
    data = { 'emails': emails, 'list': (io.BytesIO(content or b''), 'list.csv' if content else '') }
    return client.post(f'/section/{section_id}/students', data=data,
        content_type='multipart/form-data')

def report(response) -> list:
    """ Return what the page tells of each student of the list, as (line, email or name, result) """
    assert response.status_code == 200, response.status_code
    table = support.cells(response, 'line', 'th')
    return list(zip(table, support.cells(response, 'name'), support.cells(response, 'result')))

def students(client, section_id: int) -> list:
    """ Return the students of the tab, as (name, email, status) """
    page = client.get(f'/section/{section_id}')
    return list(zip([name.removeprefix('person').strip() for name
        in support.cells(page, 'name', 'th')], support.cells(page, 'email'),
        support.cells(page, 'status')))

def rows(model) -> list:
    """ Return the (section, user or email, type of enrollment) of the rows of the table """
    who = model.user_id if model is Enrollment else model.email
    with app.app_context():
        return [tuple(row) for row in db.session.execute(db.select(model.section_id, who,
            model.enrollment_type).order_by(model.id))]

def test_add_a_class_list(client, professor, make_user, section_id, log_events):
    """ The students of the file with an account are enrolled, and the others invited, with their
    types of enrollment. Nobody gets an account, and the log has no emails """
    samantha = make_user('samantha', email='Samantha.VargasRivera@example.com')
    client.login(professor)
    users = support.count(app, User)
    response = add(client, section_id, content=UCR_LIST.encode())
    assert report(response) == [('3', 'juandedios.mena@example.com', 'Invited'),
        ('6', 'samantha.vargasrivera@example.com', 'Enrolled'),
        ('10', 'alberto.acunaledezma@example.com', 'Invited')]
    assert support.count(app, User) == users
    assert rows(Enrollment) == [(section_id, samantha.id, ORDINARY)]
    assert rows(SectionInvitation) == [
        (section_id, 'juandedios.mena@example.com', 'Incluido por ORI (ordinario)'),
        (section_id, 'alberto.acunaledezma@example.com', ORDINARY)]
    listed = students(client, section_id)
    assert [(email, status) for _, email, status in listed] == [
        ('alberto.acunaledezma@example.com', 'Pending: has not logged in yet'),
        ('juandedios.mena@example.com', 'Pending: has not logged in yet'),
        ('Samantha.VargasRivera@example.com', 'Enrolled')]
    assert listed[0][0] == 'Acuña Ledezma Vionicio Alberto'
    events = log_events('section_student')
    assert [event['data']['action'] for event in events] == ['invite', 'add', 'invite']
    assert events[1]['data'] == { 'section_id': section_id, 'action': 'add',
        'student_user_id': samantha.id }
    assert events[0]['course'] == 'CI0112' and events[0]['section_code'] == '2026a00004'
    assert 'example.com' not in str([event['data'] for event in events])

def test_add_again(client, professor, make_user, section_id):
    """ The students of the section are skipped, but their type of enrollment is updated """
    make_user('bob', email='bob@example.com')
    client.login(professor)
    add(client, section_id, 'bob@example.com new@example.com')
    text = 'email\ttype\nbob@example.com\tLate\nnew@example.com\tLate\nnew@example.com\t\n'
    assert [result for *_, result in report(add(client, section_id, text))] == [
        'Already in the section: their type of enrollment changed'] * 2 + [
        'Already in the section: is repeated in the list']
    assert [row[2] for row in rows(Enrollment) + rows(SectionInvitation)] == ['Late', 'Late']
    # A list without types keeps them
    assert [result for *_, result in report(add(client, section_id,
        'bob@example.com new@example.com'))] == ['Already in the section'] * 2
    assert [row[2] for row in rows(Enrollment) + rows(SectionInvitation)] == ['Late', 'Late']

def codes(model) -> list:
    """ Return the student codes of the rows of the table """
    with app.app_context():
        return db.session.scalars(db.select(model.student_code).order_by(model.id)).all()

def test_last_activity(client, professor, make_user, section_id):
    """ The tab tells how long ago each student was active in the section, not in the others, and
    who never was. The pending students have nothing, since they cannot open the course yet """
    client.login(professor)
    names = ('ana', 'bob', 'eva')
    users = { name: make_user(name, email=f'{name}@example.com') for name in names }
    add(client, section_id, '\n'.join([*(f'{name}@example.com' for name in names),
        'zoe@example.com']))
    with app.app_context():
        code = section_code(CourseSection.find(section_id))
    add_activity(users['ana'], 12, code, visits=1)
    add_activity(users['ana'], 30, code, visits=1)
    add_activity(users['bob'], 1, code, shared=True, runs=1)
    add_activity(users['eva'], 0, support.OPEN_CODE, visits=1)
    page = client.get(f'/section/{section_id}')
    assert dict(zip(support.cells(page, 'email'), support.cells(page, 'last_active'))) == {
        'ana@example.com': '12 days ago', 'bob@example.com': 'yesterday',
        'eva@example.com': 'never', 'zoe@example.com': '' }

def test_student_codes(client, professor, make_user, section_id, log_events):
    """ The student codes of the list are stored in the enrollments and invitations, and the tab
    shows them. Another list updates them, and one without them keeps them. The log never has
    them """
    make_user('bob', email='bob@example.com')
    client.login(professor)
    add(client, section_id, 'bob@example.com')
    assert 'Student code</th>' not in client.get(f'/section/{section_id}').text
    text = 'carné\temail\tname\nB1\tbob@example.com\t\nA1\tana@example.com\tAna\n'
    response = add(client, section_id, text)
    assert [result for *_, result in report(response)] == [
        'Already in the section: their student code changed', 'Invited']
    assert support.cells(response, 'student_code') == ['A1', 'B1']
    assert codes(Enrollment) == ['B1'] and codes(SectionInvitation) == ['A1']
    text = 'code\temail\ttype\tcarnet\n\tana@example.com\tLate\tA2\n'
    assert [result for *_, result in report(add(client, section_id, text))] == ['Already in the'
        ' section: their type of enrollment changed, their student code changed']
    add(client, section_id, 'bob@example.com ana@example.com')
    assert codes(Enrollment) == ['B1'] and codes(SectionInvitation) == ['A2']
    assert not any(code in str(log_events('section_student')) for code in ("'A1'", "'B1'", "'A2'"))

def test_wrong_student_codes(client, professor, section_id):
    """ A student has a single code in an institution: one with two different codes in the list, in
    a row or in several, is not added, as one whose code is too long """
    client.login(professor)
    text = ('carné,correo\nA1,ana@example.com\nA2,\nB1,bob@example.com\nB2,bob@example.com\n'
        f'C1,cid@example.com\nc1,CID@example.com\n{"D" * 33},dan@example.com\n')
    assert [result for *_, result in report(add(client, section_id, text))] == [
        'Rejected: the list has two student codes for them, A1 and A2',
        'Rejected: the list has two student codes for them, B1 and B2',
        'Rejected: the list has two student codes for them, B1 and B2', 'Invited',
        'Already in the section: is repeated in the list',
        'Rejected: the student code is not valid']
    assert codes(SectionInvitation) == ['C1']

def test_students_who_are_not_added(client, professor, make_user, section_id):
    """ Each student who cannot be added tells why, and the others are added """
    make_user('suspended', email='suspended@example.com', status='suspended')
    with app.app_context():
        db.session.get(User, professor.id).email = 'professor@example.com'
        db.session.commit()
    client.login(professor)
    text = ('nombre,correo,grupo\nEva,,4\nBob,bob@x,4\nCid,cid@example.com,5\n'
        'Dan,suspended@example.com,4\nPro,professor@example.com,4\nLong,'
        + 'a' * 128 + '@example.com,4\nZero,ze\u200bro@example.com,4\nAna,ana@example.com,004\n')
    assert [result for *_, result in report(add(client, section_id, text))] == [
        'Rejected: it has no email', 'Rejected: the email is not valid',
        'Rejected: is of section 005', 'Rejected: their account is suspended',
        'Rejected: they are a professor of the section', 'Rejected: the email is not valid',
        'Rejected: the email is not valid', 'Invited']
    assert not rows(Enrollment) and len(rows(SectionInvitation)) == 1

def test_students_who_repeat_the_course(client, professor, make_user, section_id):
    """ A student of a section that ended is enrolled in the new one, and one of a section whose
    dates overlap is rejected with its code """
    repeats, busy = make_user('repeats@example.com'), make_user('busy@example.com')
    support.enroll(app, repeats, support.add_section(app, **LAST))
    support.enroll(app, busy, support.add_section(app, number=5, **NOW))
    client.login(professor)
    assert [result for *_, result in report(add(client, section_id,
        'repeats@example.com busy@example.com'))] == ['Enrolled',
        'Rejected: is in section 2026a00005, whose dates overlap']
    assert support.count(app, Enrollment) == 3

def test_add_from_both_fields(client, professor, section_id):
    """ The students of the file and the ones of the text are added, also from a file of Excel in
    Windows-1252 """
    client.login(professor)
    response = add(client, section_id, 'ana@example.com',
        'nombre;correo\nBegoña Núñez;bego@example.com\n'.encode('cp1252'))
    assert [name for _, name, _ in report(response)] == ['bego@example.com', 'ana@example.com']
    assert students(client, section_id)[1][0] == 'Begoña Núñez'

@pytest.mark.parametrize('emails, content', [('', None), ('email\n', None),
    ('ana@example.com', b'PK\x03\x04\x00\x00'),
    ('ana@example.com', b'email\n' + b'a@x.org\n' * 2**17),
    ('ana@example.com ' * 501, None), ('a' * 100_001, None)])
def test_lists_that_add_nobody(client, professor, section_id, emails, content):
    """ A list that is empty or cannot be read adds nobody, and the page keeps the text of the
    professor """
    client.login(professor)
    response = add(client, section_id, emails, content)
    message = ('The list must be a CSV or TSV file' if content or len(emails) > 10
        else 'The list has no students')
    assert response.status_code == 200 and message in response.text
    assert 'ana@example.com' not in emails or 'ana@example.com' in response.text
    assert not rows(SectionInvitation)

def test_too_many_invitations(client, professor, section_id, monkeypatch):
    """ A section has a number of pending invitations at most """
    monkeypatch.setattr('courses.section_roster.MAX_INVITATIONS', 1)
    client.login(professor)
    assert [result for *_, result in report(add(client, section_id, 'a@x.org b@x.org'))] == [
        'Invited', 'Rejected: the section has too many pending invitations']
    assert section_invitation.MAX_INVITATIONS > 1

def test_only_with_manual_enrollment(client, professor, student, section_id):
    """ Without the box of the settings, the tab has no form and the server refuses it, but the
    students are still listed and withdrawn """
    client.login(professor)
    assert 'id="students_file"' in client.get(f'/section/{section_id}').text.replace(
        'id=students_file', 'id="students_file"')
    with app.app_context():
        db.session.get(CourseSection, section_id).manual_enroll = False
        db.session.commit()
    support.enroll(app, student, section_id)
    page = client.get(f'/section/{section_id}').text
    assert 'students_file' not in page and 'To add students yourself' in page
    assert add(client, section_id, 'ana@example.com').status_code == 403
    assert client.post(f'/section/{section_id}/student/{student.id}/withdraw').status_code == 302
    assert students(client, section_id)[0][-1].startswith('Withdrawn')
    assert not rows(SectionInvitation)

def test_only_the_professor(client, professor, student, make_user, section_id):
    """ Only the professor of the section adds and withdraws its students, with the CSRF token of
    the page """
    support.enroll(app, student, section_id)
    client.login(professor)
    add(client, section_id, 'new@example.com')
    with app.app_context():
        invitation_id = db.session.scalar(db.select(SectionInvitation.id))
    urls = [f'/section/{section_id}/students',
        f'/section/{section_id}/student/{student.id}/withdraw',
        f'/section/{section_id}/invitation/{invitation_id}/withdraw']
    client.logout()
    for user in (None, student, make_user('other', roles=['professor']),
            make_user('root', roles=['admin'])):
        if user:
            client.login(user)
        for url in urls:
            assert client.post(url, data={ 'emails': 'x@example.com' }).status_code in (403, 404)
    client.login(professor)
    for url in urls:
        # The rejected requests go back to a page with a message
        client.post(url, data={ 'emails': 'x@example.com' }, csrf=False)
        assert client.get(url).status_code == 404
    assert len(rows(Enrollment)) == 1 and len(rows(SectionInvitation)) == 1

# Withdrawing --------------------------------------------------------------------------------------

def test_withdraw_a_student(client, professor, make_user, section_id, log_events):
    """ A withdrawn student does not see the course, and gets their grades back when they enroll in
    the section again. Meanwhile, the professor sees who withdrew, and the code of the section,
    which names their solutions, is locked """
    student = make_user('bob@example.com')
    support.enroll(app, student, section_id)
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course='CI0112', section_code='2026a00004',
            evaluation='sum', grade=80))
        db.session.commit()
    client.login(professor)
    response = client.post(f'/section/{section_id}/student/{student.id}/withdraw')
    assert response.headers['Location'] == f'/section/{section_id}#students'
    [(_, email, status)] = students(client, section_id)
    assert email == student.username and status.startswith('Withdrawn: by the professor, on 20')
    assert client.post(f'/section/{section_id}/student/{student.id}/withdraw').status_code == 404
    assert client.get(f'/section/{section_id}/student/{student.id}').status_code == 404
    assert log_events('section_student')[0]['data'] == { 'section_id': section_id,
        'action': 'withdraw', 'student_user_id': student.id }
    with app.app_context():
        assert has_student_work(CourseSection.find(section_id))
    client.login(student)
    assert client.get('/course/CI0112').status_code != 200
    client.login(professor)
    add(client, section_id, student.username)
    client.login(student)
    assert client.get('/course/CI0112').status_code == 200
    assert support.count(app, Progress) == 1

def test_section_without_work_is_not_locked(client, professor, student, section_id):
    """ The code of a section whose only student did nothing may change after they are withdrawn
    """
    def is_locked() -> bool:
        """ Return whether the code of the section names the work of its students """
        with app.app_context():
            return has_student_work(CourseSection.find(section_id))
    support.enroll(app, student, section_id)
    client.login(professor)
    assert is_locked()
    client.post(f'/section/{section_id}/student/{student.id}/withdraw')
    assert not is_locked()

def test_withdraw_an_invitation(client, professor, section_id):
    """ The invitation with a mistyped email is deleted, only from its section """
    client.login(professor)
    add(client, section_id, 'mistyped@example.com')
    with app.app_context():
        invitation_id = db.session.scalar(db.select(SectionInvitation.id))
    other_id = support.add_section(app, number=5, **NOW)
    for url in (f'/section/{other_id}/invitation/{invitation_id}/withdraw',
            f'/section/{section_id}/invitation/{2**40}/withdraw'):
        assert client.post(url).status_code == 404
    response = client.post(f'/section/{section_id}/invitation/{invitation_id}/withdraw')
    assert response.headers['Location'] == f'/section/{section_id}#students'
    assert not rows(SectionInvitation)

# Logins -------------------------------------------------------------------------------------------

def invite(section_id: int, email: str = 'ana.mora@ucr.ac.cr', **fields):
    """ Add an invitation to the section, with the given fields """
    with app.app_context():
        db.session.add(SectionInvitation(section_id=section_id, email=email, fullname='Mora Ana',
            **fields))
        db.session.commit()

@pytest.mark.parametrize('allow_new_users', [True, False])
def test_first_login_accepts_the_invitation(client, provider, section_id, allow_new_users,
        log_events):
    """ The first login with single sign-on makes the account, with the name of the provider, and
    enrolls it, also if the provider does not create users by itself """
    set_provider(allow_new_users=allow_new_users)
    invite(section_id, enrollment_type='Late', student_code='A1')
    sso_login(client, provider, claims())
    assert logged_username(client) == 'ana.mora@ucr.ac.cr'
    assert any('Your professor enrolled you in CI0112, section 004.' in message
        for _, message in client.flashes())
    with app.app_context():
        user = db.session.scalar(db.select(User).filter_by(username='ana.mora@ucr.ac.cr'))
        user_id, fullname, roles = user.id, user.fullname, user.roles
    assert (fullname, roles) == ('Ana Mora', ['student'])
    assert rows(Enrollment) == [(section_id, user_id, 'Late')] and not rows(SectionInvitation)
    assert codes(Enrollment) == ['A1']
    assert log_events('user_create')[0]['data'] == { 'source': 'sso', 'provider': 'ucr',
        'invited': True }
    [event] = log_events('section_student')
    assert event['user'] == 'ana.mora@ucr.ac.cr' and event['data']['action'] == 'enroll'
    assert event['data']['student_user_id'] == user_id
    assert client.get('/course/CI0112').status_code == 200

@pytest.mark.parametrize('token_claims', [claims('other@ucr.ac.cr'), claims(email_verified=False)])
def test_who_is_not_invited_does_not_enter(client, provider, section_id, token_claims):
    """ A provider that does not create users only lets the owner of an invited email in, verified
    by it, and not after the section ended """
    set_provider(allow_new_users=False)
    invite(section_id)
    sso_login(client, provider, token_claims)
    assert logged_username(client) is None
    with app.app_context():
        db.session.get(CourseSection, section_id).end_date = day(-1)
        db.session.commit()
    sso_login(client, provider, claims())
    assert logged_username(client) is None
    assert support.count(app, UserIdentity) == 0 and len(rows(SectionInvitation)) == 1

def test_password_login_accepts_the_invitation(client, make_user, section_id):
    """ A login with a password accepts the invitations to the email of the account, e.g. one that
    an administrator imported after the invitation """
    invite(section_id, 'bob@example.com')
    user = make_user('bob', email='Bob@example.com')
    response = client.post('/user', data={ 'email': 'bob', 'password': user.password })
    assert response.status_code == 302 and logged_username(client) == 'bob'
    assert rows(Enrollment) == [(section_id, user.id, '')] and not rows(SectionInvitation)

def test_login_accepts_the_email_of_the_provider(client, provider, make_user, section_id):
    """ A user linked to the provider accepts the invitations to their new email in it, only if it
    is verified """
    user = make_user('ann', email='ana.mora@ucr.ac.cr')
    sso_login(client, provider, claims())
    invite(section_id, 'new.email@ucr.ac.cr')
    client.logout()
    sso_login(client, provider, claims('new.email@ucr.ac.cr', email_verified=False))
    assert not rows(Enrollment) and logged_username(client) == 'ann'
    client.logout()
    sso_login(client, provider, claims('new.email@ucr.ac.cr'))
    assert rows(Enrollment) == [(section_id, user.id, '')]

def password_login(client, user: support.TestUser):
    """ Log in with the password, after the session of another user """
    client.logout()
    client.post('/user', data={ 'email': user.username, 'password': user.password })
    assert logged_username(client) == user.username

def test_emails_that_only_sso_proves(client, provider, professor, make_user, section_id):
    """ An account with an email of an institution with single sign-on, e.g. one that was imported,
    neither is enrolled nor accepts the invitations to it until it logs in with the provider. Then
    it does with the password too """
    ann = make_user('ann', email='ana.mora@ucr.ac.cr')
    client.login(professor)
    assert report(add(client, section_id, 'ana.mora@ucr.ac.cr')) == [
        ('1', 'ana.mora@ucr.ac.cr', 'Invited')]
    password_login(client, ann)
    assert not rows(Enrollment) and len(rows(SectionInvitation)) == 1
    client.login(professor)
    assert students(client, section_id) == [('', 'ana.mora@ucr.ac.cr',
        'Pending: has not logged in with the account of their institution yet')]
    client.logout()
    sso_login(client, provider, claims())
    assert rows(Enrollment) == [(section_id, ann.id, '')] and not rows(SectionInvitation)
    next_id = support.add_section(app, number=6, manual_enroll=True, **NEXT)
    invite(next_id)
    password_login(client, ann)
    assert rows(Enrollment) == [(section_id, ann.id, ''), (next_id, ann.id, '')]

@pytest.mark.parametrize('status', ['testing', 'disabled'])
def test_providers_that_are_not_active(client, provider, make_user, section_id, status):
    """ While the provider of an institution is not active, nobody else proves its emails, so they
    are of the account that has them """
    assert provider
    set_provider(status=status)
    invite(section_id)
    password_login(client, make_user('ann', email='ana.mora@ucr.ac.cr'))
    assert len(rows(Enrollment)) == 1

def test_emails_given_to_another_person(client, provider, professor, make_user, section_id):
    """ An email is of the last user who proved it, also if another account has it written """
    ann, bob = make_user('ann', email='ana@ucr.ac.cr'), make_user('bob', email='bob@ucr.ac.cr')
    sso_login(client, provider, claims('ana@ucr.ac.cr'))
    client.logout()
    sso_login(client, provider, claims('bob@ucr.ac.cr', sub='subject-2'))
    client.logout()
    sso_login(client, provider, claims('ana@ucr.ac.cr', sub='subject-2'))
    assert logged_username(client) == 'bob'
    client.login(professor)
    assert report(add(client, section_id, 'ana@ucr.ac.cr')) == [('1', 'ana@ucr.ac.cr', 'Enrolled')]
    assert rows(Enrollment) == [(section_id, bob.id, '')]
    next_id = support.add_section(app, number=6, **NEXT)
    invite(next_id, 'ana@ucr.ac.cr')
    password_login(client, ann)
    assert len(rows(Enrollment)) == 1

def test_overlapping_invitations_stay_pending(client, provider, professor, section_id):
    """ Of two invitations to sections of a course whose dates overlap, the login accepts one, and
    the other professor sees why the other one is pending. One to the next term is accepted too """
    other_id = support.add_section(app, number=5, manual_enroll=True, **NOW)
    next_id = support.add_section(app, number=6, **NEXT)
    for invited_id in (section_id, other_id, next_id):
        invite(invited_id)
    sso_login(client, provider, claims())
    assert [row[0] for row in rows(Enrollment)] == [section_id, next_id]
    assert [row[0] for row in rows(SectionInvitation)] == [other_id]
    client.login(professor)
    assert students(client, other_id) == [('Mora Ana', 'ana.mora@ucr.ac.cr',
        'Pending: is in section 2026a00004, whose dates overlap')]
    # Withdrawn from the first section, the next login accepts the other invitation
    with app.app_context():
        db.session.execute(db.delete(Enrollment).filter_by(section_id=section_id))
        db.session.commit()
    assert students(client, other_id)[0][2] == 'Pending: will be enrolled when they log in'
    client.logout()
    sso_login(client, provider, claims())
    assert [row[0] for row in rows(Enrollment)] == [next_id, other_id]
    assert not rows(SectionInvitation)

def test_enrolled_by_themselves_meanwhile(client, provider, professor, course_repo):
    """ A user who enrolled in the section with a pending invitation is listed once, and the next
    login deletes it """
    assert course_repo
    section_id = support.add_section(app, self_enroll=True, manual_enroll=True, **NOW)
    sso_login(client, provider, claims())
    invite(section_id)
    enroll(client, section_id)
    client.login(professor)
    assert [status for *_, status in students(client, section_id)] == ['Enrolled']
    client.logout()
    sso_login(client, provider, claims())
    assert len(rows(Enrollment)) == 1 and not rows(SectionInvitation)

def test_ended_section(client, professor, course_repo): # pylint: disable=unused-argument
    """ The invitations of a section that ended tell why they stay pending """
    section_id = support.add_section(app, manual_enroll=True, **LAST)
    invite(section_id)
    client.login(professor)
    assert students(client, section_id)[0][2] == 'Pending: the section ended'
    assert day(0) == datetime.date.today()
