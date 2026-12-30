""" The menu of deadlines of the header (#250, src/menus/deadline_menu.py): the exercises that a
student has not passed and that close in the next days, in the courses that they see as a student,
with their extensions, how many of them are near, and who has the menu. See "Menu of deadlines" in
design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection, Enrollment
from courses.section_deadline import SectionDeadline
from courses.student_deadline import StudentDeadline
from db import db
from menus import deadline_menu
from users import Progress

app = conftest.app
# The hours of a day, and the ones left of a deadline that the menu does not have yet
DAY = 24
FAR = 15 * DAY

def in_hours(hours: float) -> datetime.datetime:
    """ Return the moment some hours from now """
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)

def set_dates(section_id: int, material: str, deadline: float, start: float = None,
        student: support.TestUser = None):
    """ Close the material in the given hours in the section, or for a student of it, and maybe
    open it in the ones of start """
    dates = { 'section_id': section_id, 'material': material, 'deadline': in_hours(deadline),
        'start': None if start is None else in_hours(start) }
    with app.app_context():
        db.session.add(StudentDeadline(user_id=student.id, **dates) if student
            else SectionDeadline(**dates))
        db.session.commit()

def give_grade(user: support.TestUser, material: str, grade: float, code=support.TERM_CODE):
    """ Store the grade of the user in the material, in the section of the code """
    with app.app_context():
        db.session.add(Progress(user_id=user.id, course='CI0112', section_code=code,
            evaluation=material, grade=grade))
        db.session.commit()

def read_menu(client) -> dict:
    """ Return the rows of the menu of the logged user by their groups, as {id of the list: [(title,
    place, URL or None, state)]}, whose near ones are as many as the count that the pages ask
    for """
    response = client.get('/menu/deadlines')
    assert response.status_code == 200 and response.headers['Cache-Control'] == 'no-store'
    page = html.unescape(response.text)
    groups = {}
    for name, rows in re.findall(r'<ul class="?(\w+_deadlines)"?[^>]*>(.*?)</ul>', page, re.DOTALL):
        groups[name] = []
        for state, row in re.findall(r'<li class="?deadline"? data-state="?(\w+)"?(.*?)</li>', rows,
                re.DOTALL):
            link = re.search(r'<a href="?([^">\s]+)', row)
            groups[name].append((re.search(r'class="?title"?[^>]*>([^<]*)', row)[1],
                re.search(r'class="?place"?>([^<]*)', row)[1], link and link[1], state))
    count = client.get('/menu/deadlines/count')
    assert count.headers['Cache-Control'] == 'no-store'
    assert count.json == { 'count': len(groups.get('soon_deadlines', [])) }
    assert re.search(rf'data-count="?{count.json["count"]}\b', page)
    return groups

def titles(client) -> list:
    """ Return the titles of all the rows of the menu, in order """
    return [row[0] for rows in read_menu(client).values() for row in rows]

@pytest.fixture(name='section_id')
def fixture_section_id(student, course_repo) -> int:
    """ The section of the term of today of the sample course, where the student is enrolled """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    return section_id

def test_deadlines_of_a_student(client, student, section_id):
    """ The menu has the exercises that close in 14 days, by their deadlines, the ones of the next
    two days apart, with their numbers of the course page. It has neither the ones that closed, nor
    the ones without tests or questions, which have no grade """
    client.login(student)
    assert not read_menu(client)
    assert 'No exercise that you have not passed closes' in client.get('/menu/deadlines').text
    set_dates(section_id, 'sum', 3 * DAY)
    set_dates(section_id, 'picture', DAY)
    set_dates(section_id, 'echo', DAY)
    set_dates(section_id, 'cursors', DAY)
    assert read_menu(client) == {
        'soon_deadlines': [('Picture', 'CI0112 · Problem 1.3', '/problem/CI0112/picture', 'soon')],
        'later_deadlines': [('Sum of two numbers', 'CI0112 · Problem 1.1', '/problem/CI0112/sum',
            'open')] }

@pytest.mark.parametrize(('hours', 'rows'), [(-1, 0), (1, 1), (13.9 * DAY, 1), (FAR, 0)])
def test_time_left(client, student, section_id, hours, rows):
    """ The menu has what has not closed and closes in the next 14 days """
    set_dates(section_id, 'sum', hours)
    client.login(student)
    assert len(titles(client)) == rows

@pytest.mark.parametrize(('grade', 'rows'), [(0, 1), (67.49, 1), (67.5, 0), (100, 0)])
def test_passed_exercises(client, student, section_id, grade, rows):
    """ What the student passed in their section leaves the menu, whatever they did in the one of
    another term """
    set_dates(section_id, 'sum', DAY)
    give_grade(student, 'sum', 100, '2025b00001')
    give_grade(student, 'sum', grade)
    client.login(student)
    assert len(titles(client)) == rows

def test_exercises_that_have_not_opened(client, student, section_id):
    """ An exam that opens and closes soon tells when it opens, without a link until then """
    set_dates(section_id, 'sum', 2 * DAY - 1, start=DAY)
    client.login(student)
    assert read_menu(client) == { 'soon_deadlines': [('Sum of two numbers', 'CI0112 · Problem 1.1',
        None, 'waiting')] }
    assert re.search(r'class="?start"?>Opens: <time', client.get('/menu/deadlines').text)

def test_extensions(client, student, make_user, section_id):
    """ The deadlines of a student with an extension are their own """
    zoe = make_user('zoe')
    support.enroll(app, zoe, section_id)
    set_dates(section_id, 'sum', -1)
    set_dates(section_id, 'sum', 5 * DAY, student=zoe)
    client.login(student)
    assert not titles(client)
    client.login(zoe)
    assert list(read_menu(client)) == ['later_deadlines'] and len(titles(client)) == 1

def test_courses_that_are_not_due(client, student, professor, make_user, section_id):
    """ An archived section has no deadlines, nor the course that the user also teaches, whose pages
    they see as its professor. Who withdrew has none either """
    set_dates(section_id, 'sum', DAY)
    support.enroll(app, professor, section_id)
    client.login(professor)
    assert not titles(client)
    zoe = make_user('zoe')
    support.enroll(app, zoe, section_id)
    client.login(zoe)
    assert len(titles(client)) == 1
    with app.app_context():
        Enrollment.find(CourseSection.find(section_id), zoe.id).withdraw(by_themselves=True)
        db.session.commit()
    assert not titles(client)
    client.login(student)
    assert len(titles(client)) == 1
    with app.app_context():
        CourseSection.find(section_id).archive_date = datetime.date.today()
        db.session.commit()
    assert not titles(client)

def test_deadlines_left_out(client, student, section_id, monkeypatch):
    """ The menu has the first deadlines, and tells how many it leaves out. The count has all the
    near ones """
    set_dates(section_id, 'sum', DAY)
    set_dates(section_id, 'picture', 2 * DAY - 1)
    monkeypatch.setattr(deadline_menu, 'MAX_DEADLINES', 1)
    client.login(student)
    page = client.get('/menu/deadlines').text
    assert 'Sum of two numbers' in page and 'Picture' not in page
    assert 'And 1 more that closes later.' in page
    assert client.get('/menu/deadlines/count').json == { 'count': 2 }

def test_who_has_the_menu(client, student, professor, make_user, section_id):
    """ The users enrolled in a section that is not archived have the menu, whatever their roles
    are, and nobody else. Visitors get no list """
    def has_menu() -> bool:
        """ Return whether the pages of the user have the menu """
        return bool(re.search(r'popovertarget="?deadlines_menu\b', client.get('/').text))
    assert not has_menu()
    assert client.get('/menu/deadlines').status_code == 401
    assert client.get('/menu/deadlines/count').status_code == 401
    client.login(make_user('zoe'))
    assert not has_menu()
    client.login(student)
    assert has_menu()
    client.login(professor)
    assert not has_menu()
    support.enroll(app, professor, section_id)
    assert has_menu()
    with app.app_context():
        CourseSection.find(section_id).archive_date = datetime.date.today()
        db.session.commit()
    assert not has_menu()
