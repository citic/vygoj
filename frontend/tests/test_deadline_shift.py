""" The shift of the deadlines that follow the one that the professor of a section changes
(src/courses/deadline_shift.py, #235): which materials shift, their starts, where their dates by
hand are set, the ones that the professor takes back, and the changes that are refused. See "Shift
of the deadlines" in design/readme.adoc """
import datetime
import json

import pytest

import conftest
import support
from test_material_dates import START, fixture_points
from test_section_deadlines import set_deadline
from courses.course_contents import numbered_contents
from courses.course_section import CourseSection
from courses.deadline_shift import DeadlineError, changed_dates
from courses.material_dates import CourseDates
from courses.repo_course import parse_courses
from courses.section_deadline import DeadlineChange, SectionDeadline

app = conftest.app
points_fixture = fixture_points

@pytest.fixture(name='context')
def fixture_context(points):
    """ The context of a request, whose language the messages have, and the points of the materials
    of the courses without repo """
    with app.test_request_context():
        yield points

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

def problem(name: str, **dates) -> dict:
    """ Return the entry of a problem of the catalog """
    return { 'type': 'problem', 'folder': name, **dates }

def section(name: str, *contents, **dates) -> dict:
    """ Return the entry of a section of the contents of the catalog """
    return { 'type': 'section', 'folder': name, 'contents': list(contents), **dates }

# The week 10 goes from Sunday, May 9, to Saturday, May 15, 2027. The exams are at the end of the
# contents, but not of the calendar
CONTENTS = [
    section('loops', problem('for'), problem('while', finish='10 wed'), start=9, finish=10),
    section('arrays', problem('sort'), problem('search', finish='11 wed'), start=11, finish=11),
    section('files', problem('read'), problem('write', finish=13), start=12, finish=12),
    section('exams', problem('exam1', start='5 wed', finish='5 wed'),
        problem('exam2', start='11 wed', finish='11 wed')),
    problem('free'),
]
def moment(text: str, time: str = '23:59') -> datetime.datetime:
    """ Return the month and day of 2027, e.g. 05-15, at the time """
    return datetime.datetime.fromisoformat(f'2027-{text}T{time}-06:00')

def dates_of(*contents, today: str = '05-10', **by_hand) -> CourseDates:
    """ Return the dates of a course with the contents, CONTENTS by default, at the noon of the day,
    with the deadlines by hand, by name """
    catalog = { 'course': { 'type': 'course', 'name': 'CI0112',
        'contents': list(contents or CONTENTS) } }
    course = parse_courses(json.loads(json.dumps(catalog)), '/repo')[0]['CI0112']
    dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1),
        now=moment(today, '12:00'))
    dates.deadlines = { name: moment(day) for name, day in by_hand.items() }
    return dates

def change(dates: CourseDates, name: str, deadline: str | None, days: int, time: str = '23:59') \
        -> CourseDates:
    """ Return the dates after the professor moves the deadline of the material to the day, or takes
    the automatic one, and shifts the ones that follow it """
    return changed_dates(dates, dates.course.find_symbol(name),
        DeadlineChange(name, { 'deadline': deadline and moment(deadline, time) }, days))

def move(dates: CourseDates, name: str, start: str | None, **deadline) -> CourseDates:
    """ Return the dates after the professor opens the material at the beginning of the day, or at
    its automatic date (None), and moves its deadline too, if it is given, without shifting the
    others """
    return changed_dates(dates, dates.course.find_symbol(name), DeadlineChange(name, {
        'start': start and moment(start, '00:00'),
        **{ field: day and moment(day) for field, day in deadline.items() } }))

def reviewed(dates: CourseDates) -> list:
    """ Return the names of the materials with the warning of a deadline that changed without the
    date when they open """
    return [name for name in shown(dates) if dates.keeps_start(dates.course.find_symbol(name))]

def shown(dates: CourseDates, *names) -> dict:
    """ Return the days when the materials open and close, all of them by default, as {name: 'start
    finish'} """
    def day(value) -> str:
        return f'{value:%m-%d}' if value else '-'
    result = {}
    for _, material in numbered_contents(dates.course.contents):
        if not names or material.name in names:
            moments = dates.moments(material)
            result[material.name] = f'{day(moments.start)} {day(moments.last_minute)}'
    return result

def set_by_hand(dates: CourseDates) -> tuple:
    """ Return the names of the materials with start and with deadline by hand """
    return set(dates.starts), set(dates.deadlines)

@pytest.mark.usefixtures('context')
def test_lost_week():
    """ What closes after a unit, by its date, and not by its place, shifts the same days, with its
    start. What closed before stays, and so does what has no dates """
    dates = dates_of()
    assert shown(dates) == { 'loops': '05-02 05-15', 'for': '05-02 05-15', 'while': '05-02 05-12',
        'arrays': '05-16 05-22', 'sort': '05-16 05-22', 'search': '05-16 05-19',
        'files': '05-23 06-05', 'read': '05-23 05-29', 'write': '05-23 06-05',
        'exams': '- 05-19', 'exam1': '04-07 04-07', 'exam2': '05-19 05-19', 'free': '- -' }
    new = change(dates, 'loops', '05-22', 7)
    # The unit opened already, and its problem with its own date shifts too
    assert shown(new) == { 'loops': '05-02 05-22', 'for': '05-02 05-22', 'while': '05-02 05-19',
        'arrays': '05-23 05-29', 'sort': '05-23 05-29', 'search': '05-23 05-26',
        'files': '05-30 06-12', 'read': '05-30 06-05', 'write': '05-30 06-12',
        'exams': '- 05-26', 'exam1': '04-07 04-07', 'exam2': '05-26 05-26', 'free': '- -' }
    # The dates are set where the catalog has them. The unit files closes with its last problem, not
    # with its own finish, so it keeps following it
    assert set_by_hand(new) == ({ 'arrays', 'files', 'exam2' },
        { 'loops', 'while', 'arrays', 'search', 'read', 'write', 'exam2' })
    assert not dates.deadlines and not dates.starts

@pytest.mark.usefixtures('context')
def test_only_later_deadlines_shift():
    """ The others of the unit that close at the same time as a problem stay """
    new = change(dates_of(), 'for', '05-16', 1)
    assert shown(new, 'loops', 'for', 'while', 'sort', 'exam2') == { 'loops': '05-02 05-16',
        'for': '05-02 05-16', 'while': '05-02 05-12', 'sort': '05-17 05-23',
        'exam2': '05-20 05-20' }
    pair = dates_of(section('unit', problem('a'), problem('b'), finish=10), problem('c', finish=11))
    assert shown(change(pair, 'a', '05-22', 7)) == { 'unit': '- 05-22', 'a': '- 05-22',
        'b': '- 05-15', 'c': '- 05-29' }

@pytest.mark.usefixtures('context')
def test_closed_deadlines_stay():
    """ A shift opens again only the material that the professor changes """
    new = change(dates_of(today='05-20'), 'for', '05-22', 7)
    assert shown(new, 'for', 'while', 'sort', 'search', 'exam2', 'read') == {
        'for': '05-02 05-22', 'while': '05-02 05-12', 'sort': '05-16 05-29',
        'search': '05-16 05-19', 'exam2': '05-19 05-19', 'read': '05-30 06-05' }

@pytest.mark.usefixtures('context')
def test_times_of_the_day():
    """ Each deadline keeps the time of its day, whatever the new one of the material that changes,
    also when the clocks change between both """
    dates = dates_of()
    dates.deadlines['sort'] = moment('05-22', '10:00')
    new = change(dates, 'loops', '05-18', 3, time='08:30')
    assert new.deadlines['loops'] == moment('05-18', '08:30')
    assert new.deadlines['sort'] == moment('05-25', '10:00')
    assert new.deadlines['read'] == moment('06-01')
    app.config['TIME_ZONE'] = 'Europe/Madrid'
    dates = dates_of(problem('a', finish=2), problem('b', finish=3), today='03-09')
    madrid = change(dates, 'a', '03-27', 7, time='16:59')
    assert f'{madrid.moments(dates.course.find_symbol("b")).last_minute:%m-%d %H:%M %z}' == (
        '04-03 23:59 +0200')

@pytest.mark.usefixtures('context')
def test_earlier_exam():
    """ An exam that has not opened moves whole, also before the day when it opened. A problem
    that closes the same day as it did stays, with the start of its unit, but not the other one """
    new = change(dates_of(), 'exam2', '05-12', -7)
    assert shown(new, 'exam2', 'search', 'sort', 'files', 'loops') == { 'loops': '05-02 05-15',
        'exam2': '05-12 05-12', 'search': '05-16 05-19', 'sort': '05-09 05-15',
        'files': '05-16 05-29' }
    with pytest.raises(DeadlineError, match='after the date when it opens'):
        change(dates_of(), 'exam2', '05-12', 0)

@pytest.mark.usefixtures('context')
@pytest.mark.parametrize('deadline', [None, '05-15'])
def test_take_back_a_shift(deadline):
    """ The automatic deadline, or the same day typed again, shifts the others back, which lose
    their marks and follow the catalog again """
    dates = dates_of()
    shifted = change(dates, 'loops', '05-22', 7)
    back = change(shifted, 'loops', deadline, -7)
    assert set_by_hand(back) == (set(), set()) and shown(back) == shown(dates)

@pytest.mark.usefixtures('context')
def test_take_back_a_deadline_that_passed():
    """ A lost week that the professor tells after its end is taken back too, since it closes only
    its unit """
    dates = dates_of(today='05-17')
    shifted = change(dates, 'loops', '05-22', 7)
    assert shown(shifted, 'for', 'while', 'sort') == { 'for': '05-02 05-22', 'while': '05-02 05-12',
        'sort': '05-16 05-29' }
    back = change(shifted, 'loops', None, -7)
    assert set_by_hand(back) == (set(), set()) and shown(back) == shown(dates)

@pytest.mark.usefixtures('context')
def test_dates_by_hand_shift():
    """ The deadlines that the professor set before shift as the others, also of a unit, which
    keeps its own, and the ones before the material stay """
    new = change(dates_of(sort='05-25', files='06-02', free='05-14'), 'loops', '05-22', 7)
    assert shown(new, 'sort', 'search', 'files', 'read', 'write', 'free') == {
        'sort': '05-23 06-01', 'search': '05-23 05-26', 'files': '05-30 06-09',
        'read': '05-30 06-09', 'write': '05-30 06-12', 'free': '- 05-14' }

@pytest.mark.usefixtures('context')
def test_units_without_a_name():
    """ The dates of what cannot have its own by hand, a unit without name or the course, are set in
    what is inside it """
    unit = section('', section('inner', problem('b')), problem('c'), start=11, finish=11)
    dates = dates_of(problem('a', finish=10), unit)
    dates.course.contents[1].name = ''
    new = change(dates, 'a', '05-22', 7)
    assert set_by_hand(new) == ({ 'inner', 'c' }, { 'a', 'inner', 'c' })
    assert shown(new, 'inner', 'b', 'c') == { name: '05-23 05-29' for name in ('inner', 'b', 'c') }

@pytest.mark.usefixtures('context')
def test_refused_shifts():
    """ A shift to earlier dates does not close others that are open, and one from other dates than
    the ones of the section is refused, but not a request that arrives twice """
    dates = dates_of()
    # The problem while would close on May 5 or 9, before today
    for deadline, days in (('05-08', -7), ('05-12', -3)):
        with pytest.raises(DeadlineError, match='would have passed'):
            change(dates, 'loops', deadline, days)
    for deadline, days in (('05-22', 3), ('05-22', -7), ('05-18', 7), (None, 7)):
        with pytest.raises(DeadlineError, match='changed meanwhile'):
            change(dates_of(loops='05-16'), 'loops', deadline, days)
    with pytest.raises(DeadlineError, match='changed meanwhile'):
        change(dates, 'free', '05-22', 7)
    new = change(dates, 'loops', '05-16', 1)
    assert change(new, 'loops', '05-16', 1) is new
    assert change(dates, 'loops', None, 7) is dates

@pytest.mark.usefixtures('context')
def test_opening_of_an_exam():
    """ The professor moves an exam that has not opened to later or earlier dates, both at once or
    one by one, and the others stay. Without its own dates by hand, it takes the automatic ones """
    dates = dates_of()
    late = change(dates, 'exam2', '05-26', 0)
    assert shown(late, 'exam2') == { 'exam2': '05-19 05-26' } and reviewed(late) == ['exam2']
    for before in (dates, late):
        new = move(before, 'exam2', '05-26', deadline='05-26')
        assert set_by_hand(new) == ({ 'exam2' }, { 'exam2' }) and not reviewed(new)
        assert shown(new) == { **shown(dates), 'exam2': '05-26 05-26', 'exams': '- 05-26' }
        assert move(new, 'exam2', '05-26', deadline='05-26') is new
    # The professor chose its opening already
    assert not reviewed(change(new, 'exam2', '05-28', 0))
    early = move(new, 'exam2', '05-12', deadline='05-12')
    assert shown(early, 'exam2') == { 'exam2': '05-12 05-12' }
    with pytest.raises(DeadlineError, match='must be after the date when it opens'):
        move(early, 'exam2', None)
    # The opening that moved with the deadline goes back with it, if it would be after it
    assert set_by_hand(change(new, 'exam2', None, 0)) == (set(), set())
    assert set_by_hand(change(early, 'exam2', None, 0)) == ({ 'exam2' }, set())
    assert set_by_hand(move(early, 'exam2', None, deadline=None)) == (set(), set())

@pytest.mark.usefixtures('context')
def test_opening_alone():
    """ What has not opened opens earlier with the same deadline, also a problem that opens with its
    unit, and at once if the date passed, until the professor takes its automatic date back """
    dates = dates_of()
    for name, day, expected in (('exam2', '05-12', '05-12 05-19'), ('sort', '05-12', '05-12 05-22'),
            ('arrays', '05-10', '05-10 05-22')):
        new = move(dates, name, day)
        assert shown(new, name) == { name: expected } and set_by_hand(new) == ({ name }, set())
        assert not reviewed(new)
        assert move(new, name, day) is new and set_by_hand(dates) == (set(), set())
        shown_dates = new.shown(new.course.find_symbol(name))
        assert shown_dates.manual and not shown_dates.manual_deadline
        assert shown_dates.may_change_start
        for back in (None, shown(dates, name)[name].split()[0]):
            assert set_by_hand(move(new, name, back)) == (set(), set()), back
    # The problems of the unit open with it, but not the ones with a start of their own
    assert shown(new, 'arrays', 'sort', 'search') == { 'arrays': '05-10 05-22',
        'sort': '05-10 05-22', 'search': '05-10 05-19' }
    assert new.state(new.moments(new.course.find_symbol('sort'))) == 'open'

@pytest.mark.usefixtures('context')
def test_opening_of_a_unit():
    """ A unit opens later with its problems without their own start, unless one with its own
    deadline would close before it opens """
    new = move(dates_of(), 'arrays', '05-18', deadline='05-24')
    assert shown(new, 'arrays', 'sort', 'search') == { 'arrays': '05-18 05-24',
        'sort': '05-18 05-24', 'search': '05-18 05-19' } and not reviewed(new)
    assert reviewed(change(dates_of(), 'arrays', '05-24', 0)) == ['arrays']
    with pytest.raises(DeadlineError, match='would close before they open'):
        move(dates_of(), 'arrays', '05-21')

@pytest.mark.usefixtures('context')
def test_shift_of_what_opens_by_hand():
    """ A shift moves an opening by hand as the others, unless the professor chooses it too """
    dates = move(dates_of(), 'exam2', '05-17')
    assert shown(change(dates, 'arrays', '05-29', 7), 'exam2') == { 'exam2': '05-17 05-19' }
    assert shown(change(dates, 'exam2', '05-26', 7), 'exam2') == { 'exam2': '05-24 05-26' }
    new = changed_dates(dates, dates.course.find_symbol('exam2'), DeadlineChange('exam2', {
        'deadline': moment('05-26'), 'start': moment('05-25', '08:00') }, 7))
    assert shown(new, 'exam2', 'sort') == { 'exam2': '05-25 05-26', 'sort': '05-23 05-29' }

@pytest.mark.usefixtures('context')
def test_warnings_of_the_openings():
    """ There is no warning after a shift, which moves both dates, also of a unit with the ones
    inside it, nor in what takes the start of its unit, in what opened already, or in another time
    of the same day """
    dates = dates_of()
    assert not reviewed(dates) and not reviewed(change(dates, 'loops', '05-22', 7))
    for name, day in (('sort', '05-29'), ('loops', '05-22'), ('exam1', '05-22')):
        assert not reviewed(change(dates, name, day, 0)), name
    assert not reviewed(change(dates, 'exam2', '05-19', 0, time='10:00'))
    late = change(dates, 'exam2', '05-26', 0)
    late.now = moment('05-19', '00:00')
    assert not reviewed(late)

@pytest.mark.usefixtures('context')
@pytest.mark.parametrize('name', ['loops', 'exam1', 'free'])
def test_openings_that_do_not_move(name):
    """ The date when something opens does not move if it passed, or if there is none """
    with pytest.raises(DeadlineError, match='changed meanwhile'):
        move(dates_of(), name, '05-29', deadline='05-29')

def test_professor_shifts_the_deadlines(client, professor, course_repo, log_events):
    """ The server stores the shift at once, answers the cells that changed, and logs the dates of
    each problem and page before and after """
    course_repo.commit({ 'vygoj.json': json.dumps({ 'course': { 'type': 'course', 'name': 'CI0112',
        'contents': [section('intro', problem('sum'), problem('echo', finish=5), finish=4),
            section('more', problem('picture', start=6, finish=6)),
            section('last', problem('free'))] } }) })
    section_id = support.add_section(app, start_date=datetime.date(2090, 3, 13))
    client.login(professor)
    response = set_deadline(client, section_id, 'sum', '2090-04-15T23:59-06:00', shift_days=7)
    assert response.status_code == 200
    for number, changed in { '1': True, '1.1': True, '1.2': True, '2': True, '2.1': True,
            '3': False, '3.1': False }.items():
        assert (f'data-number="{number}"' in response.text
            or f'data-number={number} ' in response.text
            or f'data-number={number}>' in response.text) == changed, number
    with app.app_context():
        starts, deadlines = SectionDeadline.of_section(section_id)
    assert set(starts) == { 'picture' } and set(deadlines) == { 'sum', 'echo', 'picture' }
    data = log_events('section_deadline')[0]['data']
    assert data['shift_days'] == 7 and data['deadline'][0] is None
    assert data['shifted'] == {
        'echo': { 'deadline': ['2090-04-15T23:59:00-06:00', '2090-04-22T23:59:00-06:00'] },
        'picture': { 'start': ['2090-04-16T00:00:00-06:00', '2090-04-23T00:00:00-06:00'],
            'deadline': ['2090-04-22T23:59:00-06:00', '2090-04-29T23:59:00-06:00'] } }
    # The same request again changes nothing
    assert set_deadline(client, section_id, 'sum', '2090-04-15T23:59-06:00',
        shift_days=7).status_code == 200
    assert len(log_events('section_deadline')) == 1
    response = set_deadline(client, section_id, 'sum', '2090-05-15T23:59-06:00', shift_days=7)
    assert response.status_code == 400 and 'Reload the page' in response.get_json()['error']
    assert set_deadline(client, section_id, 'sum', None, shift_days=-7).status_code == 200
    with app.app_context():
        assert SectionDeadline.of_section(section_id) == ({}, {})
