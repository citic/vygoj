""" The deadlines that the professor of a section sets by hand in the contents of the course
(src/courses/section_deadline.py and src/courses/deadline_controller.py, #214): which materials take
them, their changes, who makes them, and the pages that show them. The other dates of the materials
are in test_material_dates.py """
import datetime
import json
import re

import pytest

import conftest
import support
from test_material_dates import (DATES, FUTURE, NOW, PAST, START, catalog, commit_dates, course_of,
    deadlines, fixture_points, states)
from courses.course_section import CourseSection
from courses.material_dates import CourseDates
from courses.repo_course import parse_courses
from courses.section_deadline import (MAX_MATERIAL_LENGTH, SectionDeadline, accepts_deadline,
    check_deadline)
from db import db

app = conftest.app
# The points of the materials of the courses without repo
points_fixture = fixture_points

# An offset of 6 hours is the time zone of the calendars of the tests, Costa Rica
ZONE = datetime.timezone(datetime.timedelta(hours=-6))
MORNING = datetime.datetime(2027, 3, 30, 10, 0, tzinfo=ZONE)

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

def change_body(material, deadline, shift_days=0, **start) -> dict:
    """ Return the body of the change of the deadline of the material, which may shift the ones that
    follow it some days, and maybe of when it opens (start) """
    return { 'material': material, 'deadline': deadline, 'shift_days': shift_days, **start }

def start_body(material, start) -> dict:
    """ Return the body of the change of only when the material opens """
    return { 'material': material, 'start': start, 'shift_days': 0 }

def set_deadline(client, section_id: int, material, deadline, **shift):
    """ Send the deadline by hand of the material in the section, as the course page does
    (change_body()) """
    return client.post_json(f'/section/{section_id}/deadline',
        change_body(material, deadline, **shift))

def stored() -> dict:
    """ Return the deadlines by hand of the database, as {material: UTC time in ISO 8601} """
    with app.app_context():
        return { row.material: f'{row.deadline.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M}'
            for row in db.session.scalars(db.select(SectionDeadline)) }

def pins(response) -> int:
    """ Return the number of deadlines with the mark of the ones set by hand """
    return len(re.findall(r'class="?manual ', response.text))

# Values and dates ---------------------------------------------------------------------------------

def test_values_of_a_deadline():
    """ A change has the name of a material, its deadline, when it opens, or both, with their time
    zone, in whole minutes, or None to take the automatic one, and the days that the next ones
    shift """
    assert check_deadline(change_body('sum', None, -366)) == ('sum', { 'deadline': None }, -366)
    late = '2027-03-30T10:00:59.5-06:00'
    change = check_deadline(change_body('1.1_io', late, start=None))
    assert change == ('1.1_io', { 'deadline': MORNING, 'start': None }, 0)
    assert change.dates['deadline'].second == 0
    assert check_deadline(start_body('sum', late)) == ('sum', { 'start': MORNING }, 0)

@pytest.mark.parametrize('body', [None, [], 'sum', {}, { 'material': 'sum' }, { 'deadline': None },
    { 'material': 'sum', 'shift_days': 0 }, { 'material': 'sum', 'deadline': None },
    # The others shift with the deadline, not with the opening
    { **start_body('sum', '2027-03-30T10:00+00:00'), 'shift_days': 7 },
    { **change_body('sum', None), 'other': 1 }, change_body(5, None),
    change_body(None, '2027-03-30T10:00+00:00')] + [
    change_body('sum', '2027-03-30T10:00+00:00', days)
        for days in (None, '7', 1.5, True, [], 367, -367, 10 ** 30)] + [
    body('sum', date) for body in (change_body, start_body) for date in ('', 'tomorrow', 5, True,
        [], '2027-03-30T10:00', '2027-03-30', '2027-02-30T10:00+00:00', '1999-12-31T10:00+00:00',
        '2101-01-01T10:00+00:00', '0001-01-01T00:00+14:00', '9999-12-31T23:59-12:00',
        f'2027-03-30T10:00:00.{"0" * 40}+00:00')])
def test_invalid_values_of_a_deadline(body):
    """ Other values are not valid, also a date without time zone or out of the years of the
    sections, or too many days """
    with pytest.raises(ValueError):
        check_deadline(body)

def test_materials_with_deadlines_by_hand():
    """ A deadline by hand is stored by the name of its material: a section of the contents
    without one, or with a value that is not a text or is too long, has none """
    course = course_of()
    material = course.find_symbol('sum')
    assert accepts_deadline(material) and accepts_deadline(course.find_symbol('intro'))
    for name in ('', 5, None, 'a' * (MAX_MATERIAL_LENGTH + 1)):
        material.name = name
        assert not accepts_deadline(material)

@pytest.mark.usefixtures('points')
def test_nearest_deadline_wins():
    """ A material takes the nearest deadline, from its own to the ones of the sections that
    contain it, and by hand before the one of the catalog. Without its own by hand, it tells the
    automatic one """
    with app.test_request_context():
        course = course_of(DATES)
        dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1))
        dates.now = NOW
        def shown() -> dict:
            """ Return the deadline of the unit, of a problem that takes it, and of the one that
            sets its own in the catalog """
            return { name: f'{dates.moments(course.find_symbol(name)).last_minute:%m-%d %H:%M}'
                for name in ('intro', 'sum', 'echo') }
        assert shown() == { 'intro': '04-03 23:59', 'sum': '04-03 23:59', 'echo': '03-31 23:59' }
        dates.deadlines = { 'intro': MORNING }
        # echo sets its own in the catalog, which is nearer than the one by hand of its unit
        assert shown() == { 'intro': '03-30 10:00', 'sum': '03-30 10:00', 'echo': '03-31 23:59' }
        dates.deadlines['echo'] = MORNING + datetime.timedelta(hours=2)
        assert shown()['echo'] == '03-30 12:00'
        unit, problem, echo = (dates.shown(course.find_symbol(name))
            for name in ('intro', 'sum', 'echo'))
        assert (unit.manual, problem.manual, echo.manual) == (True, False, True)
        assert unit.automatic == '2027-04-03T23:59:00-06:00' and problem.automatic is None
        assert echo.automatic == '2027-03-31T23:59:00-06:00'
        # The automatic deadline of a material may be the one by hand of its section
        dates.deadlines = { 'intro': MORNING, 'sum': MORNING + datetime.timedelta(days=1) }
        assert dates.shown(course.find_symbol('sum')).automatic == '2027-03-30T10:00:00-06:00'

def nested_course(dates: dict = None):
    """ Return the sample course with the dates and with its problems echo and picture in a section,
    inner, inside its unit, intro """
    entries = catalog(dates)
    unit = entries['progra1']['contents'][0]
    problem, *inner, page = unit['contents']
    unit['contents'] = [problem, { 'type': 'section', 'folder': 'inner', 'name': 'inner',
        'contents': inner }, page]
    return parse_courses(entries, '/repo')[0]['CI0112']

@pytest.mark.parametrize('by_hand, unit, inner', [
    ({}, '04-03', '04-03'),
    # The last activity moves the sections that contain it, not the others
    ({ 'sum': 10 }, '04-10', '04-03'), ({ 'echo': 20 }, '04-20', '04-20'),
    ({ 'sum': 10, 'echo': 20 }, '04-20', '04-20'),
    # An earlier date moves them only when no other activity closes later
    ({ 'echo': 1 }, '04-03', '04-03'), ({ 'echo': 1, 'picture': 2 }, '04-03', '04-02'),
    # The page has no questions, so it does not count
    ({ 'sum': 1, 'echo': 1, 'picture': 2 }, '04-02', '04-02'),
    ({ 'cursors': 20 }, '04-03', '04-03'),
    # A deadline by hand of a section stays, and is the one of its activities without their own
    ({ 'intro': 5, 'sum': 10 }, '04-05', '04-05'), ({ 'inner': 7 }, '04-07', '04-07'),
    ({ 'inner': 7, 'echo': 20 }, '04-20', '04-07')])
@pytest.mark.usefixtures('points')
def test_sections_follow_their_last_activity(by_hand, unit, inner):
    """ A section of the contents closes with the last of its activities, whatever contains them,
    unless it has a deadline by hand """
    with app.test_request_context():
        course = nested_course(DATES | { 'echo': {} })
        dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1))
        dates.deadlines = { name: datetime.datetime(2027, 4, day, 23, 59, tzinfo=ZONE)
            for name, day in by_hand.items() }
        shown = { name: dates.shown(course.find_symbol(name)) for name in ('intro', 'inner') }
        assert [f'{dates.finish.iso[5:10]}' for dates in shown.values()] == [unit, inner]
        assert [dates.manual for dates in shown.values()] == [name in by_hand for name in shown]

def test_activities_of_a_section(points):
    """ A section has a deadline when each of its exercises has one: its problems, also without
    points, and its pages with questions, but not its drafts, or else its other pages. Its
    automatic deadline is the one of its last activity """
    with app.test_request_context():
        course = nested_course()
        dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1))
        unit = course.find_symbol('intro')
        def finish(material=unit) -> str | None:
            """ Return the day of the deadline of the material, found again """
            vars(dates).pop('values', None)
            shown = dates.shown(material)
            return shown and shown.finish.iso[5:10]
        dates.deadlines = { 'sum': MORNING }
        assert finish() is None and finish(course.find_symbol('sum')) == '03-30'
        dates.deadlines |= { 'echo': MORNING, 'picture': MORNING + datetime.timedelta(days=1) }
        assert finish() == '03-31'
        points['picture'] = None
        assert finish() == '03-30'
        points['picture'] = 0
        assert finish() == '03-31'
        points['cursors'] = 2
        assert finish() is None
        points.update(sum=None, echo=None, picture=None, cursors=0)
        assert finish() is None
        dates.deadlines['cursors'] = MORNING + datetime.timedelta(days=2)
        assert finish() == '04-01'
        dates.deadlines['intro'] = MORNING - datetime.timedelta(days=9)
        assert finish() == '03-21' and dates.shown(unit).automatic == '2027-04-01T10:00:00-06:00'
        course.find_symbol('inner').contents.clear()
        assert finish(course.find_symbol('inner')) == '03-21'

@pytest.mark.usefixtures('points')
def test_deadline_is_open_during_its_minute():
    """ A material closes when the minute of its deadline ends, and the time of a deadline that is
    not at the end of its day always shows """
    with app.test_request_context():
        course = course_of(DATES)
        dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1))
        dates.deadlines = { 'sum': MORNING }
        problem = course.find_symbol('sum')
        for seconds, state in ((59, 'soon'), (60, 'closed')):
            dates.now = MORNING + datetime.timedelta(seconds=seconds)
            assert dates.shown(problem).state == state
        compact = dates.shown(problem).finish.compact
        assert (compact.time, compact.timed) == ('10:00', True)
        dates.now = datetime.datetime(2027, 3, 10, tzinfo=ZONE)
        unit = dates.shown(course.find_symbol('intro'))
        assert (unit.finish.compact.time, unit.finish.compact.timed) == ('23:59', False)
        assert (unit.start.compact.time, unit.start.compact.timed) == ('00:00', False)
        # The day alone of a deadline at the beginning of a day would read as its end
        dates.deadlines = { 'sum': MORNING.replace(hour=0) }
        assert dates.shown(problem).finish.compact.timed

# Changes ------------------------------------------------------------------------------------------

def test_professor_sets_a_deadline(client, professor, student, course_repo, log_events):
    """ The deadline by hand of a unit is the one of its problems without their own, and the server
    answers the cells of all of them. The students see it, without its mark. Without a date, the
    unit takes the automatic one again """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    support.enroll(app, student, section_id)
    client.login(professor)
    response = set_deadline(client, section_id, 'intro', '2090-04-05T16:00+00:00')
    assert response.status_code == 200 and stored() == { 'intro': '2090-04-05T16:00' }
    assert re.findall(r'data-number="?([\d.]+)', response.text) == ['1', '1.1', '1.2', '1.3', '1.4']
    assert states(response) == ['open', 'open', 'closed', 'open', 'open'] and pins(response) == 1
    assert re.search(r'data-automatic="?2020-04-04T23:59:00-06:00', response.text)
    page = client.get(f'/course/CI0112?section={section_id}')
    assert deadlines(page)[0].startswith('Wed Apr-05 10:00') and pins(page) == 1
    assert states(page) == states(response)
    events = log_events('section_deadline')
    assert [event['data'] for event in events] == [{ 'section_id': section_id,
        'deadline': [None, '2090-04-05T16:00:00+00:00'] }]
    assert (events[0]['course'], events[0]['section_code'], events[0]['material'],
        events[0]['type']) == ('CI0112', '2026b00001', 'intro', 'section')
    # The same deadline changes nothing, also in another time zone
    assert set_deadline(client, section_id, 'intro', '2090-04-05T10:00-06:00').status_code == 200
    assert len(log_events('section_deadline')) == 1
    client.logout()
    client.login(student)
    page = client.get('/course/CI0112')
    assert deadlines(page)[:3] == ['Wed Apr-05 10:00', 'Wed Apr-05 10:00', 'Wed Apr-01 23:59']
    assert pins(page) == 0 and 'edit_deadline' not in page.text
    problem = client.get('/problem/CI0112/sum').text.replace('\u202f', ' ')
    assert 'Wed, Apr 5, 10:00 AM' in problem
    client.logout()
    client.login(professor)
    response = set_deadline(client, section_id, 'intro', None)
    assert states(response) == ['closed'] * 5 and pins(response) == 0 and stored() == {}
    previous, new = log_events('section_deadline')[1]['data']['deadline']
    assert datetime.datetime.fromisoformat(previous) == datetime.datetime(2090, 4, 5, 16,
        tzinfo=datetime.timezone.utc) and new is None
    assert set_deadline(client, section_id, 'intro', None).status_code == 200
    assert len(log_events('section_deadline')) == 2

def test_unit_follows_its_last_problem(client, professor, student, course_repo):
    """ The answer to a new deadline of the last problem of a unit has the cell of the unit, which
    follows it, for the students too, but not of the other problems """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    support.enroll(app, student, section_id)
    client.login(professor)
    response = set_deadline(client, section_id, 'sum', '2090-04-05T16:00+00:00')
    assert re.findall(r'data-number="?([\d.]+)', response.text) == ['1', '1.1']
    assert states(response) == ['open', 'open'] and pins(response) == 1
    assert stored() == { 'sum': '2090-04-05T16:00' }
    client.logout()
    client.login(student)
    page = client.get('/course/CI0112')
    assert deadlines(page)[:3] == ['Wed Apr-05 10:00', 'Wed Apr-05 10:00', 'Wed Apr-01 23:59']
    # The date of the unit is not the one of its other problems, which closed
    assert states(page) == ['open', 'open', 'closed', 'closed', 'closed']
    client.logout()
    client.login(professor)
    assert states(set_deadline(client, section_id, 'sum', None)) == ['closed', 'closed']

def test_deadlines_of_each_section(client, professor, course_repo):
    """ A deadline is of a section: the others and the plan of the course keep theirs. Deleting the
    section deletes it """
    commit_dates(course_repo, DATES)
    first, second = support.add_section(app, **PAST), support.add_section(app, **FUTURE)
    client.login(professor)
    before = deadlines(client.get(f'/course/CI0112?section={second}'))
    assert set_deadline(client, first, 'sum', '2090-01-01T12:00+00:00').status_code == 200
    assert deadlines(client.get(f'/course/CI0112?section={second}')) == before
    assert deadlines(client.get('/course/CI0112'))[1] == 'Week 4'
    with app.app_context():
        db.session.delete(db.session.get(CourseSection, first))
        db.session.commit()
    assert stored() == {}

def test_section_without_start_date(client, professor, student, course_repo):
    """ A section without start date has only the deadlines by hand, also in a course without
    dates, whose professor sees the column to set them, but not its students until there are
    some """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    assert not deadlines(client.get('/course/CI0112'))
    client.logout()
    client.login(professor)
    assert not deadlines(client.get('/course/CI0112'))
    page = client.get(f'/course/CI0112?section={section_id}')
    assert len(re.findall(r'class="?edit_deadline', page.text)) == 5
    assert 'toggle_dates' not in page.text and 'no deadlines but the ones set by hand' in page.text
    response = set_deadline(client, section_id, 'sum', '2090-04-05T16:00+00:00')
    assert states(response) == ['open'] and re.search(r'data-automatic(=""|[ >])', response.text)
    client.logout()
    client.login(student)
    assert deadlines(client.get('/course/CI0112')) == ['', 'Wed Apr-05 10:00', '', '', '']

def test_invalid_changes(client, professor, course_repo, log_events):
    """ A deadline that is not valid, or that ends before the material opens, gets 400 with its
    reason, and a material that the version of the section does not have 404. None is stored """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    client.login(professor)
    response = set_deadline(client, section_id, 'sum', 'tomorrow')
    assert response.status_code == 400
    assert response.get_json() == { 'error': 'The deadline is not valid.' }
    assert client.post_json(f'/section/{section_id}/deadline', []).status_code == 400
    # The unit opens on Sunday, March 22
    response = set_deadline(client, section_id, 'sum', '2020-03-21T23:59-06:00')
    assert response.status_code == 400
    assert response.get_json() == { 'error': 'The deadline must be after the date when it opens.' }
    for name in ('other', '', 'CI0112', 'SUM', 'a' * 10000):
        assert set_deadline(client, section_id, name, None).status_code == 404, name
    assert set_deadline(client, 999, 'sum', None).status_code == 404
    assert stored() == {} and not log_events('section_deadline')
    assert set_deadline(client, section_id, 'sum', '2020-03-22T00:00-06:00').status_code == 200

def test_who_sets_deadlines(client, professor, student, make_user, course_repo):
    """ Only the professor of the course changes the deadlines of its sections: its students,
    other professors, administrators, and visitors cannot. Administrators see which ones are by
    hand """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    support.enroll(app, student, section_id)
    client.login(professor)
    assert set_deadline(client, section_id, 'sum', '2090-01-01T12:00+00:00').status_code == 200
    page = client.get(f'/course/CI0112?section={section_id}').text
    assert 'data-deadline-url' in page and 'deadline_editor' in page
    assert 'data-deadline-url' not in client.get('/course/CI0112').text
    client.logout()
    before = stored()
    for user, marks in ((student, 0), (make_user('root', roles=('admin',)), 1)):
        client.login(user)
        assert set_deadline(client, section_id, 'sum', None).status_code == 403
        page = client.get(f'/course/CI0112?section={section_id}')
        assert page.status_code == 200 and pins(page) == marks
        assert 'edit_deadline' not in page.text and 'deadline_editor' not in page.text
        client.logout()
    client.login(make_user('eve', roles=('professor',)))
    assert set_deadline(client, section_id, 'sum', None).status_code == 403
    client.logout()
    assert set_deadline(client, section_id, 'sum', None).status_code == 404
    assert stored() == before

def test_update_keeps_the_deadlines(client, professor, course_repo, log_events):
    """ An update of the section does not change the deadlines by hand, so it does not ask to
    confirm them, and a material that the new version does not have keeps its own """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    client.login(professor)
    for name in ('intro', 'echo'):
        assert set_deadline(client, section_id, name, '2090-01-01T12:00+00:00').status_code == 200
    entries = catalog({ 'intro': { 'start': 3, 'finish': 6 } })
    unit = entries['progra1']['contents'][0]
    unit['contents'] = [entry for entry in unit['contents'] if entry.get('folder') != 'echo']
    course_repo.commit({ 'vygoj.json': json.dumps(entries) })
    assert client.post(f'/section/{section_id}/update').status_code == 302
    assert len(log_events('section_update')) == 1
    assert set(stored()) == { 'intro', 'echo' }
    page = client.get(f'/course/CI0112?section={section_id}')
    assert states(page) == ['open'] * 4 and pins(page) == 1
