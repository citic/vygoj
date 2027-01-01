""" The assistants of the sections: the professor of a section adds and removes them in its page,
which gives them no permissions, and their résumés show the sections, also after they are deleted.
See "Assistants of a section" in design/readme.adoc """
import datetime
import json
import re

import pytest

import conftest
import support
from test_courses import SECTION
from test_resumes import add_to_plan, set_link, store
from courses import assistant_controller
from courses.course_section import CourseSection
from courses.section_assistant import SectionAssistant
from db import db
from users import User

app = conftest.app

@pytest.fixture(name='section_id')
def fixture_section_id(course_repo) -> int: # pylint: disable=unused-argument
    """ A section with dates of the sample course """
    return support.add_section(app, start_date=datetime.date(2026, 3, 9),
        end_date=datetime.date(2026, 7, 4), campus='Sede Central')

def add(client, section_id: int, user: str):
    """ Add the user of the username or email as an assistant, and return the answer """
    return client.post(f'/section/{section_id}/assistant', data={ 'user': user })

def assistants() -> list:
    """ Return the columns of the assistants of every section, without their users """
    with app.app_context():
        return [{ name: getattr(row, name) for name in ('id', 'user_id', 'section_id', 'number',
            'course_title', 'place', 'year', 'start_date', 'end_date', 'professor_names', 'shown') }
            for row in db.session.scalars(db.select(SectionAssistant).order_by(
                SectionAssistant.id))]

def test_add_and_remove(client, professor, student, section_id, log_events):
    """ The professor adds an assistant by their username, whose row copies the section, and removes
    them. The log has both, with the id of the assistant """
    client.login(professor)
    response = add(client, section_id, f' {student.username} ')
    assert (response.status_code, response.headers['Location']) == (302,
        f'/section/{section_id}#assistants')
    with app.app_context():
        fullname = db.session.get(User, professor.id).fullname or ''
    [row] = assistants()
    assert row == { 'id': row['id'], 'user_id': student.id, 'section_id': section_id, 'number': 1,
        'course_title': 'Programming I', 'place': 'Test Institute, Sede Central', 'year': 2026,
        'start_date': datetime.date(2026, 3, 9), 'end_date': datetime.date(2026, 7, 4),
        'professor_names': fullname, 'shown': True }
    page = client.get(f'/section/{section_id}').text
    assert f'/section/{section_id}/assistant/{row["id"]}/remove' in page
    # Another section does not remove them
    other_id = support.add_section(app, number=2)
    assert client.post(f'/section/{other_id}/assistant/{row["id"]}/remove').status_code == 404
    response = client.post(f'/section/{section_id}/assistant/{row["id"]}/remove')
    assert response.headers['Location'] == f'/section/{section_id}#assistants'
    assert not assistants()
    assert client.post(f'/section/{section_id}/assistant/{row["id"]}/remove').status_code == 404
    events = log_events('section_assistant')
    assert [event['data'] for event in events] == [{ 'section_id': section_id, 'action': action,
        'assistant_user_id': student.id } for action in ('add', 'remove')]
    assert events[0]['course'] == 'CI0112' and events[0]['section_code']

def test_add_by_email(client, professor, make_user, section_id):
    """ The email finds the user without regard to case """
    user = make_user('bob', email='Bob@example.com')
    client.login(professor)
    add(client, section_id, 'bob@EXAMPLE.com')
    assert [row['user_id'] for row in assistants()] == [user.id]

def test_users_who_are_not_added(client, professor, make_user, section_id, monkeypatch):
    """ Only other active users are added, once each one, and up to a number of them """
    monkeypatch.setattr(assistant_controller, 'MAX_ASSISTANTS', 1)
    suspended = make_user('suspended', status='suspended')
    first, second = make_user('first'), make_user('second')
    client.login(professor)
    for user, message in ((suspended.username, 'No active user has'), ('nobody', 'No active user'),
            ('', 'No active user has'), ('a' * 1000, 'No active user has'),
            ('a\0b', 'No active user has'), (professor.username, 'is a professor of the section')):
        add(client, section_id, user)
        assert message in client.get(f'/section/{section_id}').text, user
    assert not assistants()
    add(client, section_id, first.username)
    add(client, section_id, first.username)
    assert 'is already an assistant' in client.get(f'/section/{section_id}').text
    add(client, section_id, second.username)
    assert 'A section has at most 1 assistants' in client.get(f'/section/{section_id}').text
    assert [row['user_id'] for row in assistants()] == [first.id]

def test_only_the_professor_changes_them(client, student, professor, make_user, section_id):
    """ Neither the assistant, nor another professor, nor a visitor change the assistants, and
    being one gives no access to the section """
    client.login(professor)
    add(client, section_id, student.username)
    [row] = assistants()
    remove = f'/section/{section_id}/assistant/{row["id"]}/remove'
    client.logout()
    assert add(client, section_id, student.username).status_code == 404
    assert client.post(remove).status_code == 404
    for user in (student, make_user('other', 'professor')):
        client.login(user)
        assert add(client, section_id, 'nobody').status_code in (403, 404)
        assert client.post(remove).status_code in (403, 404)
        assert client.get(f'/section/{section_id}').status_code in (403, 404)
    assert assistants() == [row]
    with app.app_context():
        assert db.session.get(User, student.id).roles == ['student']

def test_changes_of_the_section(client, professor, student, admin, course_repo, section_id): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The copy follows the section: the form of its professor, the one of its unit, and the
    version of its course """
    client.login(professor)
    add(client, section_id, student.username)
    assert client.post(f'/section/{section_id}', data=SECTION).status_code == 302
    assert assistants()[0]['end_date'] == datetime.date(2026, 11, 28)
    with app.app_context():
        offer_id = db.session.get(CourseSection, section_id).offer_id
    client.login(admin)
    assert client.post(f'/admin/offers/{offer_id}/sections/{section_id}', data={ 'number': '7',
        'virtuality': 'low', 'in_team': 'y', 'professor_ids': professor.id }).status_code == 200
    assert assistants()[0]['number'] == 7
    client.login(professor)
    catalog = { 'progra1': { **support.SAMPLE_CATALOG['progra1'], 'title': 'Programming One' } }
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    client.post(f'/section/{section_id}/update')
    assert assistants()[0]['course_title'] == 'Programming One'

def test_resume(client, professor, student, section_id):
    """ The work experience of the assistant has the section among what they wrote, by its dates,
    unless they unmark its box, also in the public page """
    client.login(professor)
    add(client, section_id, student.username)
    store(student, { 'experience': [{ 'role': 'Tester', 'start_year': 2020, 'end_year': 2021 },
        { 'role': 'Developer', 'start_year': 2027 }] })
    client.login(student)
    def order(page: str) -> list:
        return sorted((role for role in ('Developer', 'Course assistant', 'Tester')
            if role in page), key=page.index)
    page = client.get('/user/resume').text
    assert order(page) == ['Developer', 'Course assistant', 'Tester']
    assert 'Programming I, section 001' in page and 'Mar 2026 – Jul 2026' in page
    link = set_link(client, 'change')
    assert 'Course assistant' in client.get(link).text
    # The box, among the fields of the form, which changes only the ones of the user
    [row] = assistants()
    fields = { 'experience-0-role': 'Tester' }
    client.post('/user/resume', data=fields)
    assert not assistants()[0]['shown']
    assert order(client.get('/user/resume').text) == ['Tester']
    assert 'Course assistant' not in client.get(link).text
    assert re.search(rf'name="?assistantships"? value="?{row["id"]}\b', client.get('/user').text)
    client.post('/user/resume', data={ **fields, 'assistantships': [row['id'], 10 ** 12] })
    assert assistants()[0]['shown']

def test_other_users_keep_their_boxes(client, professor, student, section_id, log_events):
    """ The form of a user does not change the assistantships of another one, and the log has the
    name of the field when it changes theirs """
    client.login(professor)
    add(client, section_id, student.username)
    client.post('/user/resume', data={ 'others': 'English' })
    assert assistants()[0]['shown']
    client.login(student)
    client.post('/user/resume', data={})
    assert [event['data']['fields'] for event in log_events('resume_edit')] == [['others'],
        ['assistantships']]

def test_deleted_sections_and_users(client, professor, student, section_id):
    """ The assistant keeps the section in their résumé after it is deleted, and their rows go with
    them """
    client.login(professor)
    add(client, section_id, student.username)
    with app.app_context():
        db.session.execute(db.delete(CourseSection))
        db.session.commit()
    [row] = assistants()
    assert row['section_id'] is None
    client.login(student)
    assert 'Programming I, section 001' in client.get('/user/resume').text
    with app.app_context():
        db.session.execute(db.delete(User).filter_by(id=student.id))
        db.session.commit()
    assert not assistants()

@pytest.mark.usefixtures('course_repo')
def test_sections_without_dates(client, professor, student):
    """ A section without dates is of its year, instead of going on """
    add_to_plan()
    client.login(professor)
    add(client, support.add_section(app), student.username)
    client.login(student)
    page = client.get('/user/resume').text
    assert '2026' in page and 'present' not in page
