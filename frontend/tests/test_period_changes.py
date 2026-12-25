""" The confirmation of the form of a section (Settings) when it changes the dates of the contents
for students who have progress (src/courses/period_changes.py, #238): when it asks, the dates that
it shows, the contents that would open again or close, and what it stores. The dates of a calendar
are in test_section_calendar.py, and the other fields of the form in test_courses.py """
import datetime
import html
import re

import pytest

import conftest
import support
from test_courses import SECTION, store_grade
from test_material_dates import DATES, commit_dates
from test_section_deadlines import set_deadline
from courses.course_controller import CourseController
from courses.course_section import CourseSection
from courses.section_calendar import WEEK, today, week_start
from db import db
from units.institution_calendar import LessonBreak
from users import Progress

app = conftest.app
DAY = datetime.timedelta(days=1)
# The problems and pages of the sample course, as the confirmation lists them
MATERIALS = '1.1 Sum of two numbers, 1.2 Echo, 1.3 Picture, 1.4 cursors'

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='start')
def fixture_start() -> datetime.date:
    """ The first day of this week, when the section of the tests starts """
    with app.app_context():
        return week_start(today())

@pytest.fixture(name='section_id')
def fixture_section_id(client, professor, student, course_repo, start) -> int:
    """ A section with a student who has a grade, whose professor is logged in. Its course opens its
    unit in the week 3 and closes it in the week 4, and its problem echo on the Wednesday """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, start_date=start)
    support.enroll(app, student, section_id)
    store_grade(student, 'sum', 0)
    client.login(professor)
    return section_id

def save(client, section_id: int, start: datetime.date | None, **fields):
    """ Send the form of the section, as its page does, with the start date and the fields """
    return client.post(f'/section/{section_id}', data={ **SECTION, 'campus_code': '',
        'start_date': start or '', 'end_date': '', 'archive_date': '', **fields })

def stored(section_id: int) -> CourseSection:
    """ Return the section of the database, detached from its session """
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        db.session.expunge_all()
        return section

def set_start(section_id: int, start: datetime.date | None):
    """ Change the start date of the section in the database, or remove it """
    with app.app_context():
        db.session.get(CourseSection, section_id).start_date = start
        db.session.commit()

def hidden_fields(page) -> dict:
    """ Return the hidden fields of the form of the confirmation, but its token """
    fields = re.findall(r'<input type="?hidden"? name="?([^" >]*)"? value(?:="?([^">]*))?',
        page.text.partition('<main')[2])
    return { name: html.unescape(value) for name, value in fields if name != 'csrf_token' }

def warnings(page) -> dict:
    """ Return the contents that the confirmation warns of, by the kind of their change """
    return { kind: html.unescape(text).rpartition(': ')[2] for kind, text in re.findall(
        r'<li class="?(reopened|closed)"?.*?<p>(.*?)</', page.text, re.DOTALL) }

def changed_dates(page) -> dict:
    """ Return the old and new deadlines of the contents that the confirmation lists, as {label:
    [old, new]} """
    rows = re.findall(r'<th scope="?row"?>(.*?)</th>(.*?)</tr>', page.text, re.DOTALL)
    return { label.strip(): [datetime.datetime.fromisoformat(date).date() for date in re.findall(
        r'class="?finish"?>.*?<time datetime="?([^" >]*)', cells, re.DOTALL)]
        for label, cells in rows }

# When it asks -------------------------------------------------------------------------------------

def test_dates_are_confirmed_first(client, section_id, start, log_events):
    """ The new dates of a section with progress are stored when its professor confirms them, with
    the other fields that they changed, also the password, in a page that no cache keeps """
    page = save(client, section_id, start + WEEK, password='<secret> 1', manual_enroll='y')
    assert page.status_code == 200 and page.headers['Cache-Control'] == 'no-store'
    assert stored(section_id).start_date == start and not log_events('section_edit')
    # The unit closes on Saturday, and its problem echo on Wednesday
    last, wednesday = start + 4 * WEEK - DAY, start + 3 * WEEK + 3 * DAY
    assert changed_dates(page) == { '1 Introduction': [last, last + WEEK],
        '1.2 Echo': [wednesday, wednesday + WEEK] }
    assert not warnings(page)
    fields = hidden_fields(page)
    assert fields['password'] == '<secret> 1' and fields['confirm'] == '1'
    # Only the fields that the form sent
    assert set(fields) == { *SECTION, 'confirm', 'manual_enroll' } - { 'save' }
    assert client.post(f'/section/{section_id}', data=fields).status_code == 302
    section = stored(section_id)
    assert section.start_date == start + WEEK and section.password == '<secret> 1'
    assert [event['data']['changes'] for event in log_events('section_edit')] == [{
        'start_date': [start.isoformat(), (start + WEEK).isoformat()],
        'campus': ['', 'Sede Rodrigo Facio'], 'manual_enroll': [False, True],
        'password': [False, True] }]

def test_cancel_the_confirmation(client, section_id, start):
    """ Cancel stores nothing, and goes back to the Settings tab """
    fields = hidden_fields(save(client, section_id, start + WEEK))
    response = client.post(f'/section/{section_id}', data={ **fields, 'cancel': '1' })
    assert response.status_code == 302
    assert response.location.endswith(f'/section/{section_id}#settings')
    assert stored(section_id).start_date == start

def test_sections_without_progress(client, section_id, start, student, make_user):
    """ While no student of the section has progress in it, the dates move without asking, though
    its student has grades of another section, and who is not enrolled has grades in this one """
    with app.app_context():
        db.session.execute(db.update(Progress).values(section_code='2025b00001'))
        db.session.commit()
    store_grade(make_user('other'), 'sum', 100)
    assert save(client, section_id, start + WEEK).status_code == 302
    assert stored(section_id).start_date == start + WEEK
    store_grade(student, 'sum', 100)
    assert save(client, section_id, start).status_code == 200
    assert stored(section_id).start_date == start + WEEK

def test_dates_that_do_not_change(client, section_id, course_repo, start):
    """ The other fields ask nothing, nor does the end date of a course without duration, whose
    contents do not depend on it, nor dates that leave the contents where they were """
    end = start + 8 * WEEK
    assert save(client, section_id, start, weeks='12', archive_date=end + WEEK).status_code == 302
    assert save(client, section_id, start, end_date=end).status_code == 302
    # Another day of the first week
    assert save(client, section_id, start + 2 * DAY).status_code == 302
    assert stored(section_id).start_date == start + 2 * DAY
    # A course without dates
    commit_dates(course_repo)
    assert client.post(f'/section/{section_id}/update', data={ 'confirm': '1' }).status_code == 302
    assert save(client, section_id, start + WEEK).status_code == 302

def test_end_date_of_a_course_with_duration(client, section_id, course_repo, start):
    """ In a course with a duration, the end date alone fits the whole plan again """
    commit_dates(course_repo, DATES, duration=16)
    assert client.post(f'/section/{section_id}/update', data={ 'confirm': '1' }).status_code == 302
    page = save(client, section_id, start, end_date=start + 8 * WEEK - DAY)
    assert page.status_code == 200 and stored(section_id).end_date is None
    # 16 weeks in 8: the week 4 of the course ends with the second one of the section
    assert changed_dates(page)['1 Introduction'] == [start + 4 * WEEK - DAY, start + 2 * WEEK - DAY]

def test_start_date_of_an_indefinite_section(client, section_id, course_repo, start):
    """ The start date of an indefinite section moves the dates without asking, also the first one
    of a section without it, but its end date and a change of its duration ask """
    commit_dates(course_repo, DATES, duration=16)
    assert client.post(f'/section/{section_id}/update', data={ 'confirm': '1' }).status_code == 302
    indefinite = { 'duration': 'indefinite', 'weeks': '' }
    # While its duration is definite, the form that makes it indefinite asks
    assert save(client, section_id, start + WEEK, **indefinite).status_code == 200
    assert save(client, section_id, start, **indefinite).status_code == 302
    assert stored(section_id).duration == 'indefinite'
    assert save(client, section_id, start + WEEK, **indefinite).status_code == 302
    assert stored(section_id).start_date == start + WEEK
    set_start(section_id, None)
    assert save(client, section_id, start, **indefinite).status_code == 302
    assert save(client, section_id, start + WEEK).status_code == 200
    page = save(client, section_id, start + WEEK, end_date=start + 8 * WEEK - DAY, **indefinite)
    assert page.status_code == 200 and changed_dates(page)
    assert (stored(section_id).start_date, stored(section_id).end_date) == (start, None)

def test_invalid_forms_show_their_errors(client, section_id, start):
    """ A form that is not valid shows its errors instead of asking, also a confirmed one """
    for fields in ({}, { 'confirm': '1' }):
        page = save(client, section_id, start + WEEK, end_date=start, **fields)
        assert 'The end date must not be before the start date.' in html.unescape(page.text)
        assert 'section_form' in page.text and not changed_dates(page)
    assert stored(section_id).start_date == start

# What it shows ------------------------------------------------------------------------------------

@pytest.mark.parametrize('weeks, expected', [
    # Closed contents that open again, now or later
    ((5, 2), { 'reopened': MATERIALS }),
    ((5, 0), { 'reopened': MATERIALS }),
    # Open contents that close, or that wait for the new start
    ((2, 5), { 'closed': MATERIALS }),
    ((2, 0), { 'closed': MATERIALS }),
    # Contents that have not opened, and close before they do, or open now
    ((0, 5), { 'closed': MATERIALS }),
    ((0, 2), {})])
def test_contents_that_open_or_close(client, section_id, start, weeks, expected):
    """ The confirmation warns of the closed contents that would open again, and of the ones that
    would close, in a section that started some weeks ago and would have started others ago """
    old_weeks, new_weeks = weeks
    set_start(section_id, start - old_weeks * WEEK)
    page = save(client, section_id, start - new_weeks * WEEK)
    assert page.status_code == 200 and warnings(page) == expected
    assert list(changed_dates(page)) == ['1 Introduction', '1.2 Echo']

def test_section_without_start_date(client, section_id, start):
    """ The form of a section made before the start date was required needs one, which gives dates
    to its contents, so the ones that were open close """
    set_start(section_id, None)
    page = save(client, section_id, None)
    assert page.status_code == 200 and 'This field is required.' in page.text
    assert not warnings(page) and stored(section_id).start_date is None
    page = save(client, section_id, start - 5 * WEEK)
    assert warnings(page) == { 'closed': MATERIALS }
    assert changed_dates(page) == { '1 Introduction': [start - WEEK - DAY],
        '1.2 Echo': [start - 2 * WEEK + 3 * DAY] }

def test_deadlines_by_hand_stay(client, section_id, start):
    """ The deadlines set by hand do not move, though the contents open on another day. The unit
    closes with its last problem, the one of that deadline, so its row does not tell the new
    deadlines of the others, which have theirs """
    by_hand, last = start + 9 * WEEK, start + 4 * WEEK - DAY
    assert set_deadline(client, section_id, 'echo', f'{by_hand}T20:00:00Z').status_code == 200
    page = save(client, section_id, start + WEEK)
    assert changed_dates(page) == { '1 Introduction': [by_hand, by_hand],
        '1.1 Sum of two numbers': [last, last + WEEK], '1.2 Echo': [by_hand, by_hand],
        '1.3 Picture': [last, last + WEEK], '1.4 cursors': [last, last + WEEK] }

def test_another_institution(client, section_id, start):
    """ An institution with another calendar moves the dates too, but not the units of it that
    offer the section """
    support.add_unit(app, 'Universidad de Costa Rica')
    support.add_unit(app, 'Escuela de Computación', 1)
    with app.app_context():
        db.session.add(LessonBreak(institution_id=1, name='Strike', first_day=start + WEEK,
            last_day=start + 2 * WEEK - DAY, yearly=False))
        db.session.commit()
    page = save(client, section_id, start, institution_id='1')
    last = start + 4 * WEEK - DAY
    assert changed_dates(page)['1 Introduction'] == [last, last + WEEK]
    assert stored(section_id).institution_id is None
    assert client.post(f'/section/{section_id}', data=hidden_fields(page)).status_code == 302
    assert stored(section_id).institution_id == 1
    assert save(client, section_id, start, institution_id='1', unit_ids='2').status_code == 302
    assert stored(section_id).unit_ids == [2]

def test_course_that_cannot_be_read(client, section_id, start, monkeypatch):
    """ The professor confirms the dates that cannot be compared too """
    monkeypatch.setattr(CourseController, 'load_course', lambda *_: None)
    page = save(client, section_id, start + WEEK)
    assert page.status_code == 200 and 'could not be read' in page.text
    assert not changed_dates(page) and hidden_fields(page)['confirm'] == '1'
    assert stored(section_id).start_date == start
