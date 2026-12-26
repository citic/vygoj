""" The activity of the users (#226): what counts each day, also in the other section that a student
takes at once, how it is made again from the activity log, the weeks, medians, and geometry of the
charts, and who sees them in the page of a user. See "Activity of the users" in
design/readme.adoc """
import datetime
import json
import re

import pytest
from sqlalchemy.exc import OperationalError

import conftest
import support
from test_activity_log import manage_command
from test_problems import run
from test_saves import save
import daily_activity
from activity_log import log_event, log_folder, read_events
from courses.course_section import CourseSection, Enrollment
from courses.section_calendar import WEEK, local_date, today, week_start
from daily_activity import KINDS, DailyActivity, LastActivity, days_ago, rebuild
from db import db
from profiles.activity_chart import ActivityChart, Week, tick_step
from profiles.user_activity import shown_weeks

app = conftest.app
OPEN_CODE, TERM_CODE = support.OPEN_CODE, support.TERM_CODE
UTC = datetime.timezone.utc

def stored() -> list:
    """ Return the rows of the activity, as (user id, day, course, section code, shared, {kind:
    number} without zeros), sorted """
    with app.app_context():
        return sorted((row.user_id, row.day, row.course, row.section_code, row.shared,
            { kind: getattr(row, kind) for kind in KINDS if getattr(row, kind) })
            for row in db.session.scalars(db.select(DailyActivity)))

def add_activity(user, days_before: int = 0, code: str = TERM_CODE, course: str = 'CI0112',
        shared: bool = False, **counts):
    """ Store what the user did some days before today, at noon """
    day = datetime.datetime.combine(datetime.date.today(), datetime.time(12), UTC)
    moment = day - datetime.timedelta(days=days_before)
    with app.app_context():
        db.session.add(DailyActivity(user_id=user.id, day=local_date(moment), course=course,
            section_code=code, shared=shared, last_active=moment,
            **{ **dict.fromkeys(KINDS, 0), **counts }))
        db.session.commit()

# Counting -----------------------------------------------------------------------------------------

def test_events_count_in_their_section(client, student, course_repo, backend):
    """ The visits, runs, and saves of a student count in the day and the section of the course,
    and the visits to other pages out of the courses. The rejected runs do not count """
    assert course_repo and backend
    support.enroll(app, student, support.add_section(app, **support.TERM_SECTION))
    client.login(student)
    for url in ('/', '/course/CI0112', '/problem/CI0112/sum', '/problem/CI0112/sum'):
        assert client.get(url).status_code == 200
    assert run(client).status_code == 200
    # The same solution is answered without running it, and another one is too soon
    assert run(client).status_code == 200
    assert run(client, files={ 'solution.c': 'int main() { return 1; }' }).status_code == 429
    assert save(client).status_code == 200
    with app.app_context():
        day = today()
    assert stored() == [(student.id, day, '', '', False, { 'visits': 1 }),
        (student.id, day, 'CI0112', TERM_CODE, False, { 'visits': 3, 'runs': 2, 'saves': 1 })]

def test_shared_work_counts_in_both_sections(client, student, both_sections, backend):
    """ The runs of a student who takes two sections at once count in both, since their grade does,
    but once in all VygOJ """
    assert both_sections and backend
    client.login(student)
    assert run(client).status_code == 200
    with app.app_context():
        day = today()
        assert stored() == [(student.id, day, 'CI0112', OPEN_CODE, True, { 'runs': 1 }),
            (student.id, day, 'CI0112', TERM_CODE, False, { 'runs': 1 })]
        week = week_start(day)
        assert DailyActivity.weekly_counts(student.id, None, week)[week]['runs'] == 1
        for section_id in both_sections:
            section = CourseSection.find(section_id)
            assert DailyActivity.weekly_counts(student.id, section, week)[week]['runs'] == 1

def test_nobody_fills_the_table(client, student, course_repo):
    """ The visits to courses that do not exist, or that the user may not enter, add no rows, and
    the ones of visitors do not count """
    assert course_repo
    client.get('/')
    client.login(student)
    for name in ('CI0112', 'none', 'other', 'x' * 300):
        client.get(f'/course/{name}')
    with app.app_context():
        assert stored() == [(student.id, today(), '', '', False, { 'visits': 4 })]

def test_days_in_the_time_zone(client, student, monkeypatch): # pylint: disable=unused-argument
    """ The days are the ones of the time zone of the sections, and the last activity the latest
    one, also if an older event is logged later, as the runs that take long """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    moments = [datetime.datetime(2026, 11, 9, hour, tzinfo=UTC) for hour in (5, 9, 7)]
    with app.app_context():
        for moment in moments:
            log_event('visit', when=moment, user=student.username)
    assert [row[1] for row in stored()] == [datetime.date(2026, 11, 8), datetime.date(2026, 11, 9)]
    with app.app_context():
        assert DailyActivity.period(student.id, None) == (datetime.date(2026, 11, 8), moments[1])

def test_errors_do_not_stop_the_request(client, student, monkeypatch, caplog):
    """ The page is shown though its visit cannot be counted, which is logged """
    client.login(student)
    def fail(_statement):
        raise OperationalError('INSERT', {}, Exception('connection lost'))
    monkeypatch.setattr(daily_activity, 'execute_apart', fail)
    assert client.get('/').status_code == 200
    assert not stored()
    assert 'could not count a visit event' in caplog.text

def test_deleted_users(client, student, make_user):
    """ Deleting a user deletes their activity, and an event of a user who does not exist counts
    nothing """
    add_activity(student, visits=1)
    add_activity(make_user('bob'), visits=2)
    with app.app_context():
        db.session.delete(db.session.get(conftest.users.User, student.id))
        db.session.commit()
        log_event('visit', user='ann')
    assert [row[-1] for row in stored()] == [{ 'visits': 2 }]
    assert client.get('/').status_code == 200

# The log ------------------------------------------------------------------------------------------

def test_rebuild_from_the_log(client, student, both_sections, backend, data_folder):
    """ The command makes the same rows again from the log, whatever the table has """
    assert both_sections and backend
    client.login(student)
    client.get('/')
    client.get('/problem/CI0112/sum')
    assert run(client).status_code == 200
    rows = stored()
    assert len(rows) == 3
    add_activity(student, 400, visits=1000)
    for _ in range(2):
        process = manage_command(data_folder, 'activity')
        assert process.returncode == 0, process.stderr
        assert 'activity counted from the log: 3 rows' in process.stdout
        assert stored() == rows

def test_rebuild_of_deleted_users_and_forged_logs(student, make_user):
    """ What a deleted user did is not of the one who got their username later. The log may be
    edited by hand: the rows without a valid time are skipped, and the ones with a wrong section
    count out of the courses """
    make_user('bob')
    section = { 'course': 'CI0112', 'section_code': TERM_CODE }
    with app.app_context():
        for username in ('ann', 'bob', 'nobody', None):
            log_event('visit', user=username, **section)
        log_event('user_delete', { 'username': 'ann' }, user='root')
        log_event('answer', user='ann', **section)
        log_event('answer', { 'shared_section_code': '../../x' }, user='ann', **section)
        log_event('login', user='ann')
        events = list(read_events(log_folder()))
        events += [{ **events[0], 'time': time } for time in ('', None, '2026-13-01', '0001-01-01')]
        events += [{ **events[1], 'course': 'x' * 65 }, { **events[1], 'section_code': 'hack' }]
        assert rebuild(events) == 3
        day = today()
    rows = stored()
    assert [row[1:] for row in rows if row[0] == student.id] == [
        (day, 'CI0112', TERM_CODE, False, { 'answers': 2 })]
    assert [row[1:] for row in rows if row[0] != student.id] == [
        (day, '', '', False, { 'visits': 2 }), (day, 'CI0112', TERM_CODE, False, { 'visits': 1 })]

# Weeks and medians --------------------------------------------------------------------------------

@pytest.mark.parametrize('first_weekday', ['monday', 'sunday', 'thursday'])
def test_weeks_start_as_the_calendar(student, monkeypatch, first_weekday):
    """ The database adds the days of each week from the weekday of the calendar of the sections """
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', first_weekday)
    for days_before in range(21):
        add_activity(student, days_before, visits=1, runs=days_before % 2)
    with app.app_context():
        days = [today() - datetime.timedelta(days=number) for number in range(21)]
        weeks = { week_start(day) for day in days }
        counts = DailyActivity.weekly_counts(student.id, None, min(weeks))
        assert { week: values['visits'] for week, values in counts.items() } == {
            week: sum(week_start(day) == week for day in days) for week in weeks }

@pytest.mark.parametrize('totals, median', [((4, 2), 3), ((9, 5, 1), 5), ((9, 5, 0, 0), 2.5),
    ((9, 0, 0), 0), ((7,), None), ((1, 2, 3, 10), 2.5)])
def test_median_of_the_section(make_user, course_repo, totals, median):
    """ The median has every student of the section, also the ones who did nothing, but neither
    the professor nor the students who were withdrawn. A single student has nobody to compare """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    others = [make_user('withdrawn'), make_user('teacher', roles=('professor',))]
    for number, total in enumerate(totals):
        user = make_user(f'student{number}')
        support.enroll(app, user, section_id)
        # In two days, and with several kinds, which are added
        if total:
            add_activity(user, 0, visits=1)
            add_activity(user, 0, shared=True, runs=total - 1)
    for user in others:
        add_activity(user, visits=100)
    with app.app_context():
        week = week_start(today())
        medians = DailyActivity.weekly_medians(CourseSection.find(section_id), week)
        assert medians.get(week) == (median or None)

def test_weeks_of_the_chart(course_repo):
    """ The chart of a section has all its weeks, also the next ones, and the one without dates the
    last ones, never more than a year """
    assert course_repo
    with app.app_context():
        week = week_start(today())
        section = CourseSection(start_date=week, end_date=week + 15 * WEEK)
        assert shown_weeks(section, None) == [week + number * WEEK for number in range(16)]
        assert len(shown_weeks(None, None)) == len(shown_weeks(None, today())) == 12
        assert shown_weeks(None, today() - 20 * WEEK)[0] == week - 20 * WEEK
        endless = CourseSection(start_date=week - 200 * WEEK)
        for weeks in (shown_weeks(endless, None), shown_weeks(None, week - 100 * WEEK)):
            assert (len(weeks), weeks[-1]) == (53, week)
        # Dates that the form of the section does not take, but the database may have
        wrong = CourseSection(start_date=week, end_date=week - WEEK)
        assert shown_weeks(wrong, None) == [week - WEEK]

# The chart ----------------------------------------------------------------------------------------

@pytest.mark.parametrize('top, step', [(0, 1), (1, 1), (4, 1), (5, 2), (8, 2), (9, 5), (21, 10),
    (41, 20), (1000, 500), (123456, 50000)])
def test_lines_of_the_axis(top, step):
    """ The axis has few lines, in round numbers """
    assert tick_step(top) == step

def chart(*rows) -> ActivityChart:
    """ Return a chart of the weeks of the given rows, as (visits, runs, median) """
    first = datetime.date(2026, 8, 3)
    return ActivityChart([Week(first + index * WEEK, { **dict.fromkeys(KINDS, 0),
        'visits': visits, 'runs': runs }, median)
        for index, (visits, runs, median) in enumerate(rows)])

def test_geometry_of_the_chart():
    """ The columns are inside the chart, their parts one above the other with a gap, and the line
    of the median ends in the last week that has it """
    drawn = chart((6, 4, 5), (0, 0, 0), (1, 1, 2.5), (0, 0, None))
    assert [value for _, value in drawn.ticks()] == [0, 5, 10]
    assert drawn.ticks()[0][0] == drawn.area()['bottom']
    (x, width, _, parts), empty, *_ = drawn.columns()
    assert (x, width) == (40, 148) and not empty[3]
    assert [kind for kind, _ in parts] == ['visits', 'runs']
    # The top of the first part and the bottom of the second one
    ends = [float(number) for _, path in parts
        for number in re.search(r'^M[\d.]+,([\d.]+) V([\d.]+)', path).groups()]
    assert ends[0] == drawn.area()['bottom'] and ends[1] - ends[2] == pytest.approx(2, abs=0.11)
    assert drawn.median_path().count('H') == 3
    assert drawn.has_medians() and not chart((1, 1, None)).has_medians()

@pytest.mark.parametrize('count, dates', [(1, 1), (8, 8), (9, 5), (53, 8)])
def test_dates_of_the_axis(count, dates):
    """ The axis has the dates that fit """
    with app.test_request_context():
        assert len(chart(*[(1, 0, None)] * count).dates()) == dates

def test_empty_chart():
    """ A chart without activity has an axis, and no columns """
    drawn = chart((0, 0, None))
    assert [value for _, value in drawn.ticks()] == [0, 1]
    assert drawn.columns()[0][3] == [] and drawn.median_path() == ''

def test_days_since_the_last_activity():
    """ The pages tell how many days ago the user was active, and the months of the ones who left
    long ago """
    with app.test_request_context():
        assert [days_ago(days) for days in (-1, 0, 1, 2, 30, 90)] == ['today', 'today', 'yesterday',
            '2 days ago', '30 days ago', '3 months ago']
        assert LastActivity.of(None) is None
    with app.test_request_context(headers={ 'Accept-Language': 'es' }):
        assert [days_ago(days) for days in (0, 1, 30, 90)] == ['hoy', 'ayer', 'hace 30 días',
            'hace 3 meses']

# The page of a user -------------------------------------------------------------------------------

def figures(response) -> list:
    """ Return the charts of the page of a user, as (title, whether it has the median, whether it
    is drawn) """
    assert response.status_code == 200
    return [(re.sub('<[^>]*>', '', re.search('<h4>(.*?)</h4>', figure, re.DOTALL)[1]),
        'Median of the section' in figure, '<svg' in figure)
        for figure in re.findall('<figure.*?</figure>', response.text, re.DOTALL)]

def test_who_sees_the_activity(site, make_user):
    """ The student sees their activity without the medians of the others, their professor only the
    one of their section, and the administrators everything. The page of a professor tells their
    activity only to them and to the administrators """
    client, student, professor, admin = (site[name]
        for name in ('client', 'student', 'professor', 'admin'))
    section_id = site['section_id']
    bob = make_user('bob')
    support.enroll(app, bob, section_id)
    for user in (student, bob):
        add_activity(user, 3, '2026b00001', visits=5, runs=2)
    title, everywhere = 'Programming I, section 001', 'In all VygOJ'
    expected = [(student, [(everywhere, False, True), (title, False, True)]),
        (professor, [(title, True, True)]),
        (admin, [(everywhere, False, True), (title, True, True)])]
    for viewer, charts in expected:
        client.login(viewer)
        response = client.get(f'/user/{student.id}')
        assert figures(response) == charts, viewer.username
        assert '3 days ago' in response.text
    client.login(student)
    assert client.get(f'/user/{bob.id}').status_code == 403
    assert not figures(client.get(f'/user/{professor.id}'))
    client.login(professor)
    assert [title for title, *_ in figures(client.get(f'/user/{professor.id}'))] == [everywhere]

def test_activity_of_other_professors(client, student, make_user, make_repo, course_repo):
    """ A professor does not see what their student does in the courses of others """
    assert course_repo
    other = make_user('other', roles=('professor',))
    make_repo(other, { 'vygoj.json': json.dumps({ 'progra2': { 'type': 'course',
        'name': 'CI0113', 'title': 'Programming II', 'contents': [] } }) })
    support.enroll(app, student, support.add_section(app, **support.TERM_SECTION))
    support.enroll(app, student, support.add_section(app, 'CI0113', **support.TERM_SECTION))
    add_activity(student, 1, visits=5)
    client.login(other)
    response = client.get(f'/user/{student.id}')
    assert figures(response) == [('Programming II, section 001', False, False)]
    assert 'never' in response.text and 'No activity yet.' in response.text
    assert not support.cells(response, 'count')

def test_table_of_the_chart(client, student, professor, make_user, course_repo):
    """ The numbers of the chart are also in a table, for who cannot see it, until this week """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    for user, visits in ((student, 5), (make_user('bob'), 2)):
        support.enroll(app, user, section_id)
        add_activity(user, visits=visits, answers=1)
    client.login(professor)
    response = client.get(f'/user/{student.id}')
    numbers = support.cells(response, 'count')
    with app.app_context():
        weeks = shown_weeks(CourseSection.find(section_id), None)
        rows = [week for week in weeks if week <= today()]
    assert len(numbers) == 6 * len(rows)
    assert numbers[-6:] == ['5', '0', '0', '1', '6', '4.5']
    assert 'Visits: 5, Runs: 0, Saves: 0, Answers: 1. Median of the section: 4.5' in response.text

def test_charts_of_the_last_sections(client, admin, student, course_repo):
    """ The page has the charts of the last sections that started, and not of all of them """
    assert course_repo
    for number in range(1, 8):
        start = datetime.date.today() - datetime.timedelta(days=200 * number - 300)
        support.enroll(app, student, support.add_section(app, number=number, start_date=start,
            end_date=start + datetime.timedelta(days=100)))
    client.login(admin)
    titles = [title for title, *_ in figures(client.get(f'/user/{student.id}'))]
    assert titles == ['In all VygOJ', *(f'Programming I, section 00{number}'
        for number in (2, 3, 4, 5))]

def test_enrollments_are_not_needed(client, student, professor, course_repo):
    """ A student who was withdrawn keeps their activity, which nobody but them and the
    administrators sees """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    add_activity(student, visits=5)
    with app.app_context():
        db.session.execute(db.delete(Enrollment))
        db.session.commit()
    client.login(professor)
    assert client.get(f'/user/{student.id}').status_code == 403
    client.login(student)
    assert figures(client.get(f'/user/{student.id}')) == [('In all VygOJ', False, True)]
