""" The calendar of an institution in its page (#91): the form where administrators write its
Holy Week and breaks, its errors, and the confirmation of the changes that move the dates of the
contents of its sections. How the calendar moves them is in test_section_calendar.py. See "Calendar
of an institution" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from test_material_dates import DATES, commit_dates
from test_section_deadlines import set_deadline
from courses import calendar_changes
from courses.section_calendar import WEEK, today, week_start
from db import db
from units.academic_unit import AcademicUnit
from units.institution_calendar import MAX_BREAK_DAYS, MAX_BREAKS, InstitutionCalendar, LessonBreak

app = conftest.app
CALENDAR = '/admin/institutions/1/calendar'
LABOR_DAY = ('Labor day', '2027-05-01', '2027-05-01', True)

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in, with an institution (1) and a unit inside it (2) """
    support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    support.add_unit(app, 'Escuela de Computación', 1, acronym='ECCI')
    client.login(admin)
    return client

def fields(*breaks, holy_week: bool = False, **others) -> dict:
    """ Return the fields of the form with the breaks, as (name, first day, last day, yearly) """
    data = { 'skips_holy_week': 'y' } if holy_week else {}
    for number, (name, first, last, yearly) in enumerate(breaks):
        data |= { f'breaks-{number}-name': name, f'breaks-{number}-first_day': str(first),
            f'breaks-{number}-last_day': str(last) }
        if yearly:
            data[f'breaks-{number}-yearly'] = 'y'
    return { **data, **others }

def stored() -> tuple:
    """ Return the calendar of the institution of the database, as fields() takes it """
    with app.app_context():
        calendar = InstitutionCalendar.of_unit(db.session.get(AcademicUnit, 1))
        return calendar.skips_holy_week, [tuple(item.values().values())
            for item in calendar.breaks]

def rows(response, kind: str = r'\w+') -> dict:
    """ Return the values of the fields of the breaks in the page, by their names, but the ones of
    the checkboxes, or only the fields of the type """
    return { name: html.unescape(value) for name, value in re.findall(rf'<input [^>]*?type="?{kind}'
        r'"? name="?(breaks-[^" ]*)"? value(?:="?([^">]*))?', re.sub(
        r'(name="?breaks-[^" ]*"?) (type="?\w+"?)', r'\2 \1', response.text))
        if not name.endswith('yearly') or kind == 'hidden' }

def errors(response) -> list:
    """ Return the errors of the fields of the form """
    return re.findall(r'class="?field_error"?>([^<]*)<', response.text)

# Form ---------------------------------------------------------------------------------------------

def test_save_the_calendar(manager, log_events):
    """ The administrator writes the calendar, whose empty rows are ignored, and a break without
    last day has one. The log keeps what changed """
    assert rows(manager.get('/admin/institutions/1')) == fields(('', '', '', False))
    response = manager.post(CALENDAR, data=fields(('Vacations', '2027-06-28', '2027-07-09', False),
        ('', '', '', False), ('Labor day', '2027-05-01', '', True), holy_week=True))
    assert response.status_code == 302 and response.location.endswith('/institutions/1#calendar')
    vacations = ('Vacations', '2027-06-28', '2027-07-09', False)
    assert stored() == (True, [LABOR_DAY, vacations])
    # The stored breaks by their dates, and an empty row
    assert rows(manager.get('/admin/institutions/1')) == fields((*LABOR_DAY[:3], False), vacations,
        ('', '', '', False))
    assert manager.post(CALENDAR, data=fields(vacations, holy_week=True)).status_code == 302
    # The same calendar again changes nothing
    assert manager.post(CALENDAR, data=fields(vacations, holy_week=True)).status_code == 302
    first, second = (event['data'] for event in log_events('academic_unit'))
    labor = { 'name': 'Labor day', 'first_day': '2027-05-01', 'last_day': '2027-05-01',
        'yearly': True }
    assert (first['action'], first['unit_id']) == ('calendar', 1)
    assert first['changes']['skips_holy_week'] == [False, True]
    assert first['changes']['breaks'][0] == [] and first['changes']['breaks'][1][0] == labor
    assert second['changes'] == { 'breaks': [[labor], []] }

@pytest.mark.parametrize('row, error', [
    (('', '2027-05-01', '', False), 'Write a name.'),
    (('a' * 65, '2027-05-01', '', False), 'Field cannot be longer than 64 characters.'),
    (('Labor day', '', '', False), 'Write a date.'),
    (('Labor day', '', '2027-05-01', False), 'Write a date.'),
    (('Labor day', 'May 1', '', False), 'Not a valid date value.'),
    (('Labor day', '1999-05-01', '', False), 'Write a year from 2000 to 2100.'),
    (('Labor day', '2027-05-02', '2027-05-01', False),
        'The last day must not be before the first one.'),
    (('Vacations', '2027-01-01', '2027-05-01', True),
        f'A break has at most {MAX_BREAK_DAYS} days.')])
def test_invalid_breaks(manager, row, error):
    """ The form shows the error of each row with what the administrator wrote, and stores
    nothing """
    response = manager.post(CALENDAR, data=fields(LABOR_DAY, row, holy_week=True))
    assert response.status_code == 200 and errors(response) == [error]
    assert rows(response) == fields((*LABOR_DAY[:3], False), (*row[:3], False))
    assert re.search('checked id="?skips_holy_week', response.text)
    assert stored() == (False, [])

def test_longest_break(manager):
    """ A break has at most MAX_BREAK_DAYS days, both ends included """
    last = datetime.date(2027, 1, 1) + datetime.timedelta(days=MAX_BREAK_DAYS - 1)
    vacations = ('Vacations', '2027-01-01', last.isoformat(), True)
    assert manager.post(CALENDAR, data=fields(vacations)).status_code == 302
    assert stored() == (False, [vacations])

def test_too_many_breaks(manager):
    """ An institution has at most MAX_BREAKS breaks """
    response = manager.post(CALENDAR, data=fields(*[LABOR_DAY] * (MAX_BREAKS + 1)))
    assert errors(response) == [f'An institution has at most {MAX_BREAKS} breaks.']
    assert manager.post(CALENDAR, data=fields(*[LABOR_DAY] * MAX_BREAKS)).status_code == 302
    assert len(stored()[1]) == MAX_BREAKS

def test_calendars_are_of_institutions(manager):
    """ A unit inside an institution has no calendar of its own, and a deleted institution takes its
    calendar with it """
    assert manager.post('/admin/institutions/2/calendar', data=fields()).status_code == 404
    assert manager.post(CALENDAR, data=fields(LABOR_DAY, holy_week=True)).status_code == 302
    with app.app_context():
        assert InstitutionCalendar.of_unit(db.session.get(AcademicUnit, 2)).skips_holy_week
    for unit_id in (2, 1):
        assert manager.post(f'/admin/units/{unit_id}/delete').status_code == 302
    with app.app_context():
        assert not db.session.scalar(db.select(db.func.count()).select_from(LessonBreak))

# Changes of the sections --------------------------------------------------------------------------

@pytest.fixture(name='dated_section')
def fixture_dated_section(manager, course_repo) -> dict:
    """ A section of the school that starts this week, whose course opens its unit in the week 3 and
    closes it in the week 4, and its problem echo on the Wednesday, and a break in the week 2 """
    assert manager
    commit_dates(course_repo, DATES)
    with app.app_context():
        start = week_start(today())
    section_id = support.add_section(app, unit_ids=[2], start_date=start)
    return { 'id': section_id, 'start': start,
        'break': ('Strike', start + WEEK, start + WEEK + datetime.timedelta(days=6), False) }

def test_changes_are_confirmed_first(manager, dated_section, log_events):
    """ A calendar that moves the dates of a section shows the old and the new ones, and is stored
    when the administrator confirms it. Holidays move nothing, so they are stored at once """
    holiday = ('Holiday', dated_section['start'] + WEEK, dated_section['start'] + WEEK, False)
    assert manager.post(CALENDAR, data=fields(holiday)).status_code == 302
    page = manager.post(CALENDAR, data=fields(holiday, dated_section['break']))
    assert page.status_code == 200 and len(stored()[1]) == 1
    assert 'CI0112, section 001' in page.text and 'open again' not in page.text
    dates = re.findall(r'<time datetime="?([^" >]*)', page.text)
    # The start and the finish of the unit, before and after the break
    old, new = (datetime.datetime.fromisoformat(date).date() for date in (dates[1], dates[3]))
    assert new - old == WEEK and old == dated_section['start'] + 4 * WEEK - datetime.timedelta(1)
    # The hidden fields of the confirmation are the calendar that was sent
    hidden = rows(page, 'hidden')
    assert hidden == fields(holiday, dated_section['break'])
    back = manager.post(CALENDAR, data={ **hidden, 'confirm': '1', 'edit': '1' })
    assert back.status_code == 200 and rows(back) == hidden and len(stored()[1]) == 1
    assert manager.post(CALENDAR, data={ **hidden, 'confirm': '1' }).status_code == 302
    assert len(stored()[1]) == 2 and len(log_events('academic_unit')) == 2

def test_contents_that_open_again(manager, dated_section):
    """ The confirmation warns of the contents already closed that the calendar opens again """
    with app.app_context():
        section = db.session.get(calendar_changes.CourseSection, dated_section['id'])
        # The week 4 ended yesterday or before
        section.start_date = dated_section['start'] - 4 * WEEK
        db.session.commit()
    strike = ('Strike', dated_section['start'] - 3 * WEEK, dated_section['start'] - 2 * WEEK,
        False)
    page = manager.post(CALENDAR, data=fields(strike)).text
    assert 'would open again' in page
    warning = page.partition('reopened')[2].partition('</ul>')[0]
    assert '1.1 Sum of two numbers' in warning and '1 Introduction' not in warning

def test_contents_after_the_end_of_the_section(manager, dated_section):
    """ A course without duration may plan contents after the end date of a section, whose changes
    are confirmed too """
    with app.app_context():
        section = db.session.get(calendar_changes.CourseSection, dated_section['id'])
        section.end_date = dated_section['start'] + datetime.timedelta(days=6)
        db.session.commit()
    page = manager.post(CALENDAR, data=fields(dated_section['break']))
    assert page.status_code == 200 and 'CI0112, section 001' in page.text and not stored()[1]

def test_sections_that_are_listed(manager, dated_section, monkeypatch):
    """ Only the sections of the institution with dates that did not end long ago are compared, and
    at most MAX_COMPARED_SECTIONS of them; the others are counted """
    start = dated_section['start']
    other = support.add_unit(app, 'Universidad Nacional')
    for number, data in enumerate(({ 'institution_id': other, 'start_date': start },
            { 'institution_id': 1, 'start_date': start - 80 * WEEK, 'end_date': start - 60 * WEEK },
            { 'institution_id': 1 }, { 'start_date': start }), 2):
        support.add_section(app, number=number, **data)
    always = fields(('Yearly', '2000-01-02', '2000-04-29', True), ('Yearly', '2000-04-30',
        '2000-08-26', True), ('Yearly', '2000-08-27', '2000-12-23', True))
    page = manager.post(CALENDAR, data=always).text
    assert re.findall('CI0112, section [0-9]+', page) == ['CI0112, section 001']
    monkeypatch.setattr(calendar_changes, 'MAX_COMPARED_SECTIONS', 0)
    page = manager.post(CALENDAR, data=always).text
    assert 'CI0112, section' not in page and 'The dates of one more section may change' in page

def test_courses_that_cannot_be_compared(manager, dated_section, monkeypatch):
    """ The confirmation tells the sections whose version of the course cannot be loaded """
    monkeypatch.setattr(calendar_changes.CourseController, 'load_course', lambda *_: None)
    page = manager.post(CALENDAR, data=fields(dated_section['break'])).text
    assert 'Its course could not be loaded, so its dates may change.' in page

def test_dates_of_the_students(manager, dated_section, professor):
    """ The course page has the dates of the calendar of the institution of the section """
    url = f'/course/CI0112?section={dated_section["id"]}'
    def last_date() -> datetime.date:
        manager.login(professor)
        page = manager.get(url).text
        return max(datetime.datetime.fromisoformat(date).date()
            for date in re.findall(r'<time datetime="?([^" >]*)', page))
    before = last_date()
    with app.app_context():
        name, first, last, yearly = dated_section['break']
        db.session.add(LessonBreak(institution_id=1, name=name, first_day=first, last_day=last,
            yearly=yearly))
        db.session.commit()
    assert last_date() - before == WEEK

def test_lessons_in_a_break(manager, dated_section, professor):
    """ A section that has lessons in a break of its institution, e.g. after an emergency, shifts
    its dates to the days that it skipped: the calendar gives only the automatic dates """
    def dates() -> list:
        page = manager.get(f'/course/CI0112?section={dated_section["id"]}').text
        return [datetime.datetime.fromisoformat(date)
            for date in re.findall(r'<time datetime="?([^" >]*)', page)]
    manager.post(CALENDAR, data={ **fields(dated_section['break']), 'confirm': '1' })
    manager.login(professor)
    skipped = dates()
    # The unit has the latest date, and its problems close with it or before
    finish = max(skipped) - WEEK
    answer = set_deadline(manager, dated_section['id'], 'intro', finish.isoformat(),
        shift_days=-7)
    assert answer.status_code == 200
    assert dates() == [date - WEEK for date in skipped]
