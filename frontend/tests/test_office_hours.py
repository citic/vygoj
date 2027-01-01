""" The office hours of the professors of a section (#262): each one writes theirs in the page of
the section, also when somebody coordinates the course, and sees the ones of the others. See
"Professors of a section" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection
from courses.offered_section import OfficeHours
from db import db

app = conftest.app

@pytest.fixture(name='other')
def fixture_other(make_user) -> support.TestUser:
    """ Another professor of the section """
    return make_user('eve', fullname='Eve Mora', roles=('professor',))

@pytest.fixture(name='section_id')
def fixture_section_id(course_repo, professor, other) -> int: # pylint: disable=unused-argument
    """ A section that the professor and the other one teach """
    return support.add_section(app, professor_ids=[professor.id, other.id])

def save(client, section_id: int, hours: str, place: str = ''):
    """ Send the office hours of the logged professor, and return the answer """
    return client.post(f'/section/{section_id}/office-hours', data={ 'office_hours': hours,
        'office_place': place })

def stored(section_id: int) -> list:
    """ Return the office hours and places of the professors of the section, in order """
    with app.test_request_context():
        section = db.session.get(CourseSection, section_id)
        return [(link.office_schedule(), link.office_place) for link in section.professor_links]

def test_save(client, professor, other, section_id, log_events):
    """ Each professor changes only their office hours, which the other one sees, and the log tells
    how many hours they are, without the place """
    client.login(professor)
    response = save(client, section_id, 'K-V 9-10:30', ' Office  312 ')
    assert response.headers['Location'] == f'/section/{section_id}#office_hours_form'
    save(client, section_id, 'Tue 9:00-10:30, Fri 9:00-10:30', 'Office 312')
    assert stored(section_id) == [('Tue 9:00-10:30, Fri 9:00-10:30', 'Office 312'), ('', '')]
    event, = log_events('office_hours')
    assert event['data'] == { 'section_id': section_id, 'hours': 3 }
    page = html.unescape(client.get(f'/section/{section_id}').text)
    assert re.search('value="?Tue 9:00-10:30, Fri 9:00-10:30"?', page)
    assert 'without office hours yet' in page
    client.login(other)
    page = html.unescape(client.get(f'/section/{section_id}').text)
    assert 'Tue 9:00-10:30, Fri 9:00-10:30 · Office 312' in page
    client.login(professor)
    save(client, section_id, '')
    assert stored(section_id) == [('', ''), ('', '')] and support.count(app, OfficeHours) == 0

@pytest.mark.parametrize('hours, place', [('tomorrow', ''), ('Mon 10-9', ''),
    ('Mon 9-11, Mon 10-12', ''), ('Mon 9-10 ' * 30, ''), ('', 'x' * 101)])
def test_errors(client, professor, section_id, hours, place):
    """ The page tells how to write what is not a schedule, with the text, and stores nothing """
    client.login(professor)
    save(client, section_id, 'Mon 9-10', 'Office 1')
    response = save(client, section_id, hours, place)
    assert response.status_code == 200 and 'field_error' in response.text
    assert (hours or place).strip()[:20] in html.unescape(response.text)
    assert stored(section_id)[0] == ('Mon 9:00-10:00', 'Office 1')

def test_who_writes_them(client, other, student, make_user, section_id):
    """ The professors write theirs also when somebody else coordinates the course, who has none to
    write in the sections of others, and nobody else may send them """
    coordinator = make_user('dean', roles=('professor',))
    support.add_team(app, 'CI0112', coordinator, year=2026, term='II')
    client.login(coordinator)
    assert 'office_hours_form' not in client.get(f'/section/{section_id}').text
    for user in (coordinator, student, make_user('bob', roles=('professor',))):
        client.login(user)
        assert save(client, section_id, 'Mon 9-10').status_code in (403, 404)
    client.login(other)
    assert save(client, section_id, 'Mon 9-10').status_code == 302
    assert stored(section_id) == [('', ''), ('Mon 9:00-10:00', '')]

def test_professor_who_leaves(professor, other, section_id, client):
    """ The office hours go with the professor whom the unit takes from the section, and stay when
    the others change """
    for user in (professor, other):
        client.login(user)
        save(client, section_id, 'Mon 9-10', user.username)
    with app.app_context():
        db.session.get(CourseSection, section_id).professor_ids = [other.id]
        db.session.commit()
    assert stored(section_id) == [('Mon 9:00-10:00', 'eve')]
    assert support.count(app, OfficeHours) == 1
