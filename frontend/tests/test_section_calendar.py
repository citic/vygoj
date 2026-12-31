""" The calendar of a section (src/courses/section_calendar.py, #214), which turns the weeks or days
when the materials of a course open and close, in its catalog, into the dates of a section: the
days of a week, the fit of the weeks planned to the ones of the section, the weeks without lessons,
the time zone, and the dates that materials take from the ones that contain them. See "Dates of the
contents" in design/readme.adoc """
import datetime

import pytest

import conftest
import support
from content.material_warnings import warning_text
from courses.course_section import CourseSection
from courses.material_dates import CourseDates
from courses.repo_course import parse_courses
from courses.section_calendar import (MaterialDates, SectionCalendar, easter, form_calendar,
    holy_week, is_skipped, today, week_start)
from db import db
from problems.problem_config import MAX_TIME, ProblemConfig
from units.academic_unit import AcademicUnit
from units.institution_calendar import InstitutionCalendar, LessonBreak

app = conftest.app

# The first term of 2027: 16 weeks, or 17 with Holy Week, from March 21 to 27
START, END, END_AFTER_HOLY_WEEK = '2027-03-08', '2027-06-26', '2027-07-03'

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica, which the tests change, in the context of the
    app, whose settings the calendars read """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')
    with app.app_context():
        yield

def course_of(*contents, **fields):
    """ Return the course of the catalog with the contents and fields """
    courses, invalid = parse_courses({ 'course': { 'type': 'course', 'name': 'CI0112',
        'contents': list(contents), **fields } }, '/repo')
    assert invalid == 0
    return courses['CI0112']

def calendar(start: str = START, end: str | None = END, institution: InstitutionCalendar = None,
        **fields) -> SectionCalendar:
    """ Return the calendar of a section with the dates of a course with the fields, in an
    institution with the given calendar """
    return SectionCalendar(datetime.date.fromisoformat(start),
        end and datetime.date.fromisoformat(end), course_of(**fields), institution)

def lesson_break(first: str, last: str = None, yearly: bool = False) -> LessonBreak:
    """ Return a break with the days, or of one day """
    return LessonBreak(name='Break', first_day=datetime.date.fromisoformat(first),
        last_day=datetime.date.fromisoformat(last or first), yearly=yearly)

def skipped(institution: InstitutionCalendar, first_year: int, last_year: int = None) -> list:
    """ Return the first days of the weeks that an institution with the calendar skips in the
    years """
    week = week_start(datetime.date(first_year, 1, 1))
    weeks = []
    while week.year <= (last_year or first_year):
        if week.year >= first_year and is_skipped(week, institution):
            weeks.append(week.isoformat())
        week += datetime.timedelta(weeks=1)
    return weeks

def text(moment: datetime.datetime) -> str:
    """ Return the weekday, date, and time of the moment, e.g. Sat 2027-04-03 23:59 """
    return moment.strftime('%a %Y-%m-%d %H:%M')

def last_minute(dates: SectionCalendar, time: int | str) -> str:
    """ Return the last minute when a material whose finish is the time is open, as text() """
    return text(MaterialDates(None, dates.finish(time)).last_minute)

@pytest.mark.parametrize('time, start, finish', [
    # The section starts on a Monday, so its first week opens then, not on Sunday
    (1, 'Mon 2027-03-08 00:00', 'Sat 2027-03-13 23:59'),
    (4, 'Sun 2027-03-28 00:00', 'Sat 2027-04-03 23:59'),
    # Each weekday is a whole day of its week, from the first one to the last one
    ('4 sun', 'Sun 2027-03-28 00:00', 'Sun 2027-03-28 23:59'),
    ('4 mon', 'Mon 2027-03-29 00:00', 'Mon 2027-03-29 23:59'),
    ('4 tue', 'Tue 2027-03-30 00:00', 'Tue 2027-03-30 23:59'),
    ('4 wed', 'Wed 2027-03-31 00:00', 'Wed 2027-03-31 23:59'),
    ('4 thu', 'Thu 2027-04-01 00:00', 'Thu 2027-04-01 23:59'),
    ('4 fri', 'Fri 2027-04-02 00:00', 'Fri 2027-04-02 23:59'),
    ('4 sat', 'Sat 2027-04-03 00:00', 'Sat 2027-04-03 23:59'),
    (16, 'Sun 2027-06-20 00:00', 'Sat 2027-06-26 23:59'),
    # Weeks after the end of the lessons go on
    (17, 'Sun 2027-06-27 00:00', 'Sat 2027-07-03 23:59'),
])
def test_weeks(time, start, finish):
    """ A material opens the first day of its week and closes the last one, the same with the
    duration of the course when the section has as many weeks, or without it, also in a section
    without end """
    for dates in (calendar(duration=16), calendar(), calendar(end=None, duration=16)):
        assert (text(dates.start(time)), last_minute(dates, time)) == (start, finish)

def test_the_finish_is_not_included():
    """ A material closes when the day after its finish begins, so it never overlaps the one that
    opens then, and the pages show its last minute """
    dates = calendar()
    assert dates.finish(4) == dates.start(5) and dates.finish('4 tue') == dates.start('4 wed')
    assert text(dates.finish(4)) == 'Sun 2027-04-04 00:00'
    assert MaterialDates(None, None).last_minute is None

def test_dates_never_precede_the_section():
    """ The days of the first week before the start date of the section are not dates of it """
    dates = calendar('2027-03-11')
    assert text(dates.start(1)) == 'Thu 2027-03-11 00:00'
    assert last_minute(dates, '1 mon') == 'Thu 2027-03-11 23:59'
    assert last_minute(dates, '1 fri') == 'Fri 2027-03-12 23:59'

def test_days():
    """ The unit of a course may be the day """
    dates = calendar(time_unit='day')
    # The day 1 is the first one of the week 1, the Sunday before the start of the section
    assert last_minute(dates, 7) == 'Sat 2027-03-13 23:59'
    assert text(dates.start(8)) == 'Sun 2027-03-14 00:00'
    assert last_minute(dates, 8) == 'Sun 2027-03-14 23:59'

@pytest.mark.parametrize('time, start, finish', [
    (2, 'Wed 2027-01-06 00:00', 'Sat 2027-01-09 23:59'),
    (3, 'Sun 2027-01-10 00:00', 'Wed 2027-01-13 23:59'),
    (4, 'Wed 2027-01-13 00:00', 'Sat 2027-01-16 23:59'),
    # The weekdays scale with the plan: each day of the section has two of them
    ('4 sun', 'Wed 2027-01-13 00:00', 'Wed 2027-01-13 23:59'),
    ('4 mon', 'Thu 2027-01-14 00:00', 'Thu 2027-01-14 23:59'),
    ('4 tue', 'Thu 2027-01-14 00:00', 'Thu 2027-01-14 23:59'),
    ('4 wed', 'Fri 2027-01-15 00:00', 'Fri 2027-01-15 23:59'),
    ('4 sat', 'Sat 2027-01-16 00:00', 'Sat 2027-01-16 23:59'),
    (16, 'Wed 2027-02-24 00:00', 'Sat 2027-02-27 23:59'),
])
def test_a_shorter_section(time, start, finish):
    """ The 16 weeks planned for a course fit in the 8 weeks of a summer section """
    dates = calendar('2027-01-04', '2027-02-27', duration=16)
    assert (text(dates.start(time)), last_minute(dates, time)) == (start, finish)

def test_a_longer_section():
    """ A course planned for 8 weeks fills the 16 of a section """
    dates = calendar(duration=8)
    assert last_minute(dates, 1) == 'Sat 2027-03-20 23:59'
    assert last_minute(dates, 8) == 'Sat 2027-06-26 23:59'
    # Each day of the plan takes two of the section
    assert text(dates.start('1 wed')) == 'Sat 2027-03-13 00:00'
    assert last_minute(dates, '1 wed') == 'Sun 2027-03-14 23:59'

@pytest.mark.parametrize('year, date', [(2000, '2000-04-23'), (2008, '2008-03-23'),
    (2024, '2024-03-31'), (2025, '2025-04-20'), (2026, '2026-04-05'), (2027, '2027-03-28'),
    (2038, '2038-04-25'), (2049, '2049-04-18'), (2076, '2076-04-19'), (2100, '2100-03-28')])
def test_easter(year, date):
    """ The Easter Sundays of the Gregorian calendar, also the earliest and latest ones and the
    exceptions of its rule """
    assert easter(year) == datetime.date.fromisoformat(date)

def test_holy_week_is_skipped():
    """ If the institution keeps Holy Week, the weeks after it move one week later, and the section
    has a week less to fill """
    holy = InstitutionCalendar(skips_holy_week=True)
    for dates in (calendar(end=END_AFTER_HOLY_WEEK, institution=holy, duration=16),
            calendar(institution=holy)):
        # The last day before Holy Week closes at its end, not after the weeks skipped
        assert last_minute(dates, 2) == 'Sat 2027-03-20 23:59'
        assert text(dates.start(3)) == 'Sun 2027-03-28 00:00'
        assert last_minute(dates, '4 wed') == 'Wed 2027-04-07 23:59'
        assert last_minute(dates, 4) == 'Sat 2027-04-10 23:59'
        assert last_minute(dates, 16) == 'Sat 2027-07-03 23:59'
    # A section that starts in Holy Week has its first lessons the week after, and one of several
    # years skips each one
    assert text(calendar('2027-03-22', institution=holy).start(1)) == 'Sun 2027-03-28 00:00'
    assert last_minute(calendar(end=None, institution=holy), 100) == 'Sat 2029-02-17 23:59'
    # A section that only has Holy Week still has a week to fill
    assert calendar('2027-03-22', '2027-03-26', holy, duration=16).unit_days == 7 / 16

@pytest.mark.parametrize('breaks, weeks', [
    # A holiday, or four days of a week, are not enough to skip it
    ([('2027-05-03',)], []),
    ([('2027-05-03', '2027-05-06')], []),
    # The working days are, of one break or of several ones, whose days count once
    ([('2027-05-03', '2027-05-07')], ['2027-05-02']),
    ([('2027-05-03', '2027-05-05'), ('2027-05-04', '2027-05-06'), ('2027-05-07',)],
        ['2027-05-02']),
    # A week of days in two weeks of the calendar leaves lessons in both of them
    ([('2027-05-05', '2027-05-11')], []),
    ([('2027-06-28', '2027-07-16')], ['2027-06-27', '2027-07-04', '2027-07-11'])])
def test_weeks_without_lessons(breaks, weeks):
    """ A week is skipped if at least 5 of its days are in breaks """
    assert skipped(InstitutionCalendar(breaks=[lesson_break(*days) for days in breaks]),
        2027) == weeks

def test_yearly_breaks():
    """ A yearly break repeats on the same days from its first year on, also across the end of a
    year, and has the leap days inside it """
    vacations = InstitutionCalendar(breaks=[lesson_break('2026-12-21', '2027-01-08', yearly=True)])
    assert skipped(vacations, 2025, 2026) == ['2026-12-20', '2026-12-27']
    assert skipped(vacations, 2027, 2028) == ['2027-01-03', '2027-12-19', '2027-12-26',
        '2028-01-02', '2028-12-24', '2028-12-31']
    once = InstitutionCalendar(breaks=[lesson_break('2026-12-21', '2027-01-08')])
    assert skipped(once, 2026, 2028) == ['2026-12-20', '2026-12-27', '2027-01-03']
    february = InstitutionCalendar(breaks=[lesson_break('2027-02-26', '2027-03-02', yearly=True)])
    days = [datetime.date(2028, 2, 26) + datetime.timedelta(days=number) for number in range(-1, 7)]
    assert [february.is_free(day) for day in days] == [False] + [True] * 6 + [False]
    assert not february.is_free(datetime.date(2026, 3, 1))

def test_breaks_move_the_dates():
    """ The weeks after the vacations of the middle of the year move after them, the section has
    less weeks to fill, and a calendar without lessons never ends the search of a week """
    institution = InstitutionCalendar(True, [lesson_break('2027-05-03', '2027-05-14'),
        lesson_break('2027-04-12')])
    dates = calendar(institution=institution)
    assert last_minute(dates, 7) == 'Sat 2027-05-01 23:59'
    assert text(dates.start(8)) == 'Sun 2027-05-16 00:00'
    assert calendar(institution=institution, duration=13).unit_days == 7
    always = InstitutionCalendar(breaks=[lesson_break(*days, yearly=True) for days in (
        ('2027-01-01', '2027-04-30'), ('2027-05-01', '2027-08-28'), ('2027-08-29', '2027-12-26'),
        ('2027-12-27', '2027-12-31'))])
    assert calendar(institution=always, duration=16).unit_days == 7 / 16
    assert calendar(institution=always).finish(4) is None

@pytest.mark.parametrize('weekday, first_day, finish, sunday', [
    ('sunday', '2027-03-21', 'Sat 2027-04-03 23:59', 'Sun 2027-03-28 23:59'),
    ('monday', '2027-03-22', 'Sun 2027-04-04 23:59', 'Sun 2027-04-04 23:59'),
    ('saturday', '2027-03-20', 'Fri 2027-04-02 23:59', 'Sun 2027-03-28 23:59')])
def test_first_weekday(monkeypatch, weekday, first_day, finish, sunday):
    """ Weeks start on the FIRST_WEEKDAY of the judge, which tells whether the Sunday of a week is
    its first day or its last one, and Holy Week is the one with the Good Friday """
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', weekday)
    assert last_minute(calendar(), 4) == finish
    assert last_minute(calendar(), '4 sun') == sunday
    assert last_minute(calendar(), '4 wed') == 'Wed 2027-03-31 23:59'
    assert holy_week(2027) == datetime.date.fromisoformat(first_day)

def test_calendar_of_the_form(monkeypatch, database):
    """ The form of a section gets the weekday as JavaScript numbers it, the weeks of Good Friday,
    and the calendar of the institution of the section """
    assert database
    ucr = support.add_unit(app, 'Universidad de Costa Rica', skips_holy_week=True)
    una = support.add_unit(app, 'Universidad Nacional')
    labor = lesson_break('2027-05-01', yearly=True)
    labor.institution_id = una
    db.session.add(labor)
    db.session.commit()
    def calendar_of(unit_id: int, first: int, last: int) -> dict:
        with app.test_request_context():
            return form_calendar(AcademicUnit.find(unit_id), first, last)
    form = calendar_of(ucr, 2027, 2028)
    assert (form['skips_holy_week'], form['breaks']) == (True, [])
    assert (form['first_weekday'], form['skipped_week_days']) == (0, 5)
    assert form['holy_weeks'] == ['2027-03-21', '2028-04-09']
    form = calendar_of(una, 2027, 2028)
    assert (form['skips_holy_week'], form['breaks']) == (False, [{ 'name': 'Break',
        'first_day': '2027-05-01', 'last_day': '2027-05-01', 'yearly': True }])
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'monday')
    form = calendar_of(ucr, 2027, 2027)
    assert (form['first_weekday'], form['holy_weeks']) == (1, ['2027-03-22'])
    # The context of the tests keeps its transaction, for which the next test would wait
    db.session.rollback()

def test_time_zone(monkeypatch):
    """ The dates are in the TIME_ZONE of the judge, or else in the one of the server """
    utc = datetime.timezone.utc
    assert calendar().finish(4).astimezone(utc).isoformat() == '2027-04-04T06:00:00+00:00'
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'Asia/Tokyo')
    assert calendar().finish(4).astimezone(utc).isoformat() == '2027-04-03T15:00:00+00:00'
    assert today() == datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()
    monkeypatch.setitem(app.config, 'TIME_ZONE', '')
    finish = calendar().finish(4)
    assert finish.tzinfo and text(finish) == 'Sun 2027-04-04 00:00'
    assert today() == datetime.date.today()

def test_dates_beyond_the_calendar():
    """ The largest number of a course never fails: a date beyond the last year is no date """
    assert calendar('2000-01-01', '2100-12-31', duration=1).finish(MAX_TIME) is None
    assert calendar('2000-01-01', '2100-12-31', duration=1).start(MAX_TIME) is None
    assert calendar('2100-12-31', None).finish(MAX_TIME).year == 2120

def test_materials_take_the_nearest_dates():
    """ A material takes the start, finish, and overdue policy of the nearest section that contains
    it, one by one, unless its entry sets its own, and the ones without any are always open """
    course = course_of({ 'type': 'section', 'folder': 'io', 'start': 2, 'finish': 4,
        'overdue_policy': 'hidden', 'contents': [
            { 'type': 'problem', 'folder': 'sum' },
            { 'type': 'problem', 'folder': 'max', 'finish': '4 wed',
                'overdue_policy': 'disabled' },
            { 'type': 'section', 'folder': 'more', 'finish': 5, 'contents': [
                { 'type': 'page', 'file': 'files.adoc', 'start': 3 }] }] },
        { 'type': 'problem', 'folder': 'fibonacci' })
    assert not course.get_warnings()
    materials = { name: course.find_symbol(name) for name in ('io', 'sum', 'max', 'more', 'files',
        'fibonacci') }
    assert { name: (material.get_start(), material.get_finish(), material.get_overdue_policy())
            for name, material in materials.items() } == {
        'io': (2, 4, 'hidden'), 'sum': (2, 4, 'hidden'), 'max': (2, '4 wed', 'disabled'),
        'more': (2, 5, 'hidden'), 'files': (3, 5, 'hidden'),
        'fibonacci': (None, None, 'disabled') }
    section = CourseSection(start_date=datetime.date.fromisoformat(START), assessment_scheme_id=1)
    dates = CourseDates(course, section)
    files = dates.moments(materials['files'])
    assert [text(files.start), text(files.last_minute)] == [
        'Sun 2027-03-21 00:00', 'Sat 2027-04-10 23:59']
    assert dates.moments(materials['fibonacci']) == (None, None)
    assert SectionCalendar.of_section(CourseSection(assessment_scheme_id=1), course) is None

def test_invalid_dates_of_the_catalog():
    """ The judge ignores the dates that are not valid, with a warning for the professor in the
    material whose entry has them, so the material takes the ones of its section """
    course = course_of({ 'type': 'section', 'folder': 'io', 'finish': 4, 'start': '2027-03-15',
        'contents': [{ 'type': 'page', 'file': 'files.adoc', 'finish': '4 wed\n' }] },
        time_unit='month', duration=0)
    section, page = course.contents[0], course.find_symbol('files')
    def warnings(material) -> list:
        return [(params['material'], params['field']) for code, params in material.get_warnings()
            if code == 'invalid_entry_field']
    assert (course.time_unit, course.duration) == ('week', None)
    assert warnings(course) == [('CI0112', 'time_unit'), ('CI0112', 'duration')]
    assert warnings(section) == [('io', 'start')] and warnings(page) == [('files.adoc', 'finish')]
    assert (page.get_start(), page.get_finish()) == (None, 4)
    with app.test_request_context():
        assert warning_text(*section.get_warnings()[0]).endswith('ignored the field start of io, '
            'which must be a week from 1 to 1000, alone or with a weekday, e.g. 4 or "4 wed"')

def test_courses_in_days_have_no_weekdays():
    """ A weekday needs weeks, so a course whose time unit is the day ignores it with a warning,
    but the ones whose time unit is not valid take the week """
    page = { 'type': 'page', 'file': 'files.adoc', 'start': 3, 'finish': '4 wed' }
    course = course_of({ 'type': 'section', 'folder': 'io', 'contents': [dict(page)] },
        time_unit='day')
    material = course.find_symbol('files')
    assert (material.get_start(), material.get_finish()) == (3, None)
    assert [params['kind'] for _, params in material.get_warnings()] == ['unit']
    material = course_of(dict(page), time_unit='month').find_symbol('files')
    assert (material.get_start(), material.get_finish()) == (3, '4 wed')
    assert not material.get_warnings()

def test_dates_are_not_of_the_problem():
    """ The configuration file of a problem cannot set its dates, which each course sets """
    config = ProblemConfig(None)
    assert not config.interpret({ 'start': 1, 'finish': 2, 'overdue_policy': 'half' })
    assert [(code, params['field']) for code, params in config.warnings] == [
        ('fixed_field', 'start'), ('fixed_field', 'finish'), ('fixed_field', 'overdue_policy')]
