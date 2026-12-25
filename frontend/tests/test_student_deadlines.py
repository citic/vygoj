""" The extensions of the deadlines that the professor of a section gives to a student
(src/courses/student_dates.py, src/courses/student_deadline.py, and the route of
src/courses/deadline_controller.py, #234): the dates that win, never before the ones of the
section, the shift of the ones that follow, who gives them, and what the student may do with them.
Their fields are tested in browser/test_student_deadlines.py """
import datetime
import re

import pytest

import conftest
import support
from test_courses import section_progress
from test_deadline_shift import (change, dates_of, fixture_context, moment, move, reviewed,
    set_by_hand, shown)
from test_material_dates import (DATES, FUTURE, PAST, commit_dates, deadlines, fixture_points,
    states)
from test_problems import age_runs, run, runs
from test_section_deadlines import change_body, pins, set_deadline
from courses.course_contents import list_materials
from courses.course_section import CourseSection
from courses.deadline_shift import DeadlineError
from courses.student_dates import StudentDates
from courses.student_deadline import StudentDeadline
from db import db

app = conftest.app
points_fixture = fixture_points
context_fixture = fixture_context

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

def student_of(section_dates=None, **by_hand) -> StudentDates:
    """ Return the dates of a student with the given deadlines ({name: day}) in the section of the
    dates, the one of dates_of() by default """
    return StudentDates(section_dates or dates_of(),
        ({}, { name: moment(day) for name, day in by_hand.items() }))

def manual(dates: StudentDates) -> list:
    """ Return the names of the materials with the mark of an extension """
    return [name for name in shown(dates) if dates.is_manual(dates.course.find_symbol(name))]

def extensions(dates: StudentDates) -> dict:
    """ Return the states of the extensions of the problems and pages of a student, by name """
    materials = [material for _, material in list_materials(dates.course.contents)]
    return { material.name: extension['state'] for material in materials
        if (extension := dates.extension(material)) }

def extend(client, enrolled: tuple, material, deadline, **shift):
    """ Send the deadline of the material for a student, (section id, user), as their page does
    (change_body()) """
    section_id, student = enrolled
    return client.post_json(f'/section/{section_id}/student/{student.id}/deadline',
        change_body(material, deadline, **shift))

def stored() -> dict:
    """ Return the deadlines of the students in the database, {(user id, material): UTC time} """
    with app.app_context():
        return { (row.user_id, row.material):
                f'{row.deadline.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M}'
            for row in db.session.scalars(db.select(StudentDeadline)) }

@pytest.fixture(name='zoe')
def fixture_zoe(make_user):
    """ Another student of the section """
    return make_user('zoe')

@pytest.fixture(name='section_id')
def fixture_section(client, professor, student, zoe, course_repo) -> int:
    """ The id of a section that finished, with two students, and its professor logged in """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    for user in (student, zoe):
        support.enroll(app, user, section_id)
    client.login(professor)
    return section_id

# Dates that win -----------------------------------------------------------------------------------

@pytest.mark.usefixtures('context')
def test_nearest_date_wins():
    """ The date of a unit for the student reaches its problems without their own dates, in the
    section or in the catalog, and in the same material the one of the student wins """
    assert shown(student_of()) == shown(dates_of()) and not manual(student_of())
    dates = student_of(loops='05-20')
    assert shown(dates, 'loops', 'for', 'while') == { 'loops': '05-02 05-20',
        'for': '05-02 05-20', 'while': '05-02 05-12' }
    assert manual(dates) == ['loops']
    dates = student_of(dates_of(loops='05-18', sort='05-25'), sort='05-28', **{ 'while': '05-25' })
    # The unit with a deadline by hand in the section keeps it, and the other follows its last one
    assert shown(dates, 'loops', 'for', 'while', 'arrays', 'sort', 'search') == {
        'loops': '05-02 05-18', 'for': '05-02 05-18', 'while': '05-02 05-25',
        'arrays': '05-16 05-28', 'sort': '05-16 05-28', 'search': '05-16 05-19' }
    assert manual(dates) == ['while', 'sort']

@pytest.mark.usefixtures('context')
def test_never_before_the_section():
    """ A later date of the section wins over the one of the student, whose mark goes away, and
    neither closes nor opens before the section """
    dates = student_of(dates_of(loops='05-21'), **{ 'for': '05-18' })
    assert shown(dates, 'loops', 'for') == { 'loops': '05-02 05-21', 'for': '05-02 05-21' }
    assert not manual(dates)
    dates = student_of(dates_of(**{ 'while': '05-20' }), loops='05-17')
    assert shown(dates, 'loops', 'for', 'while') == { 'loops': '05-02 05-20',
        'for': '05-02 05-17', 'while': '05-02 05-20' }
    section_dates = dates_of()
    own = { 'exam2': moment('05-26', '00:00') }, { 'exam2': moment('05-26') }
    assert shown(StudentDates(section_dates, own), 'exam2') == { 'exam2': '05-26 05-26' }
    section_dates.starts = { 'exam2': moment('06-02', '00:00') }
    section_dates.deadlines = { 'exam2': moment('06-02') }
    dates = StudentDates(section_dates, own)
    assert shown(dates, 'exam2') == { 'exam2': '06-02 06-02' } and not manual(dates)

@pytest.mark.usefixtures('context')
def test_what_never_closes_has_no_extension():
    """ The student does not get a deadline where the section has none """
    dates = student_of(free='05-20')
    assert shown(dates, 'free') == { 'free': '- -' } and not manual(dates)
    accepted = { name: dates.accepts_deadline(dates.course.find_symbol(name))
        for name in ('free', 'for', 'loops') }
    assert accepted == { 'free': False, 'for': True, 'loops': True }

@pytest.mark.usefixtures('context')
def test_extensions_of_the_exercises():
    """ The extension of a unit is the one of its problems without their own dates, until it
    expires, also of an exam that has not opened. A later date of the section leaves none """
    assert not extensions(student_of())
    own = { 'today': '05-18', 'while': '05-14' }
    dates = student_of(dates_of(**own), loops='05-20', exam2='05-26')
    assert extensions(dates) == { 'for': 'current', 'exam2': 'current' }
    assert dates.extension(dates.course.find_symbol('for')) == { 'state': 'current',
        'deadline': '2027-05-20T23:59:00-06:00' }
    dates = student_of(dates_of(**own), loops='05-17', **{ 'while': '05-18' })
    assert extensions(dates) == { 'for': 'expired', 'while': 'current' }
    assert not extensions(student_of(dates_of(loops='05-21'), **{ 'for': '05-18' }))

# Changes and shifts -------------------------------------------------------------------------------

@pytest.mark.usefixtures('context')
def test_changes_of_an_extension():
    """ A deadline before the one of the section is refused, and the same one is no extension """
    dates = student_of()
    with pytest.raises(DeadlineError, match='before the one of the section'):
        change(dates, 'for', '05-15', 0, time='23:58')
    assert change(dates, 'for', '05-15', 0) is dates
    extended = change(dates, 'for', '05-18', 0)
    assert set_by_hand(extended) == (set(), { 'for' }) and not dates.deadlines
    shown_dates = extended.shown(extended.course.find_symbol('for'))
    assert shown_dates.manual and shown_dates.automatic == shown_dates.restored == (
        shown_dates.least) == '2027-05-15T23:59:00-06:00'
    for deadline in ('05-15', None):
        assert set_by_hand(change(extended, 'for', deadline, 0)) == (set(), set())
    # The date of the section is an extension less than the one of the unit for the student
    dates = student_of(loops='05-20')
    assert shown(change(dates, 'for', '05-15', 0), 'loops', 'for') == { 'loops': '05-02 05-20',
        'for': '05-02 05-15' }

@pytest.mark.usefixtures('context')
def test_shift_for_a_student():
    """ The deadlines that follow shift as the ones of a section, also what has not opened, without
    changing the ones of the section, and go back to them """
    section_dates = dates_of(sort='05-25')
    before = shown(section_dates)
    dates = student_of(section_dates)
    shifted = change(dates, 'loops', '05-22', 7)
    assert shown(shifted) == shown(change(section_dates, 'loops', '05-22', 7))
    assert shown(section_dates) == before != shown(shifted)
    assert shown(change(shifted, 'loops', '05-20', -2), 'for', 'while', 'sort', 'exam2') == {
        'for': '05-02 05-20', 'while': '05-02 05-17', 'sort': '05-21 05-30',
        'exam2': '05-24 05-24' }
    for deadline in (None, '05-15'):
        back = change(shifted, 'loops', deadline, -7)
        assert set_by_hand(back) == (set(), set()) and shown(back) == before

@pytest.mark.usefixtures('context')
def test_shift_to_earlier_dates_stops_in_the_section():
    """ A shift to earlier dates takes the ones that were not extended nowhere, nor the others
    before the section """
    dates = student_of(exam2='05-26', read='05-31')
    back = change(dates, 'exam2', '05-21', -5)
    assert set_by_hand(back) == (set(), { 'exam2' })
    assert shown(back, 'exam2', 'read', 'write', 'files') == shown(
        student_of(exam2='05-21'), 'exam2', 'read', 'write', 'files')

@pytest.mark.usefixtures('context')
def test_shift_from_a_closed_problem():
    """ The professor opens a problem again for a student who was sick, and shifts what is open """
    new = change(student_of(dates_of(today='05-20')), 'for', '05-22', 7)
    assert shown(new, 'for', 'while', 'sort', 'exam2') == { 'for': '05-02 05-22',
        'while': '05-02 05-12', 'sort': '05-16 05-29', 'exam2': '05-19 05-19' }

@pytest.mark.usefixtures('context')
def test_opening_of_an_exam_for_a_student():
    """ The exam of a student moves whole, from the dates of the section, which stay, and has a
    warning while only its deadline moved """
    section_dates = move(dates_of(), 'exam2', '05-20')
    late = change(student_of(section_dates), 'exam2', '05-26', 0)
    assert shown(late, 'exam2') == { 'exam2': '05-20 05-26' } and reviewed(late) == ['exam2']
    new = move(late, 'exam2', '05-26')
    assert shown(new, 'exam2') == { 'exam2': '05-26 05-26' } and not reviewed(new)
    assert manual(new) == ['exam2'] and not reviewed(section_dates)
    assert shown(section_dates, 'exam2') == { 'exam2': '05-20 05-20' }
    assert set_by_hand(change(new, 'exam2', None, 0)) == (set(), set())

# Requests -----------------------------------------------------------------------------------------

def test_professor_extends_a_deadline(client, section_id, student, zoe, log_events):
    """ The professor sees the extension with its mark only in the page of that student, and the
    one of the exercise in the page of the section. The button of the section takes it back """
    response = extend(client, (section_id, student), 'sum', '2090-04-05T16:00+00:00')
    assert response.status_code == 200 and stored() == { (student.id, 'sum'): '2090-04-05T16:00' }
    assert re.findall(r'data-number="?([\d.]+)', response.text) == ['1', '1.1']
    assert states(response) == ['open', 'open'] and pins(response) == 1
    assert 'Extended for this student' in response.text and 'class="plan"' not in response.text
    assert re.search(r'data-least="?2020-04-04T23:59:00-06:00', response.text)
    page = client.get(f'/section/{section_id}/student/{student.id}')
    unit, extended, *_ = deadlines(page)
    assert unit.startswith('Wed Apr-05 10:00') and not unit.endswith('push_pin')
    assert extended.startswith('Wed Apr-05 10:00') and extended.endswith('push_pin')
    assert pins(page) == 1 and len(re.findall(r'class="?edit_deadline', page.text)) == 5
    assert f'/section/{section_id}/student/{student.id}/deadline' in page.text
    review = client.get(f'/section/{section_id}/student/{student.id}/problem/sum')
    assert 'Wed, Apr 5, 10:00 AM' in review.text.replace('\u202f', ' ')
    for path in (f'/section/{section_id}/student/{zoe.id}', f'/course/CI0112?section={section_id}'):
        page = client.get(path)
        assert pins(page) == 0 and set(states(page)) == { 'closed' }, path
    rows = section_progress(client.get(f'/section/{section_id}'))['students']
    assert { row['id']: row.get('extensions') for row in rows } == { zoe.id: None, student.id: {
        'sum': { 'deadline': '2090-04-05T10:00:00-06:00', 'state': 'current' } } }
    # The same request again changes nothing
    again = extend(client, (section_id, student), 'sum', '2090-04-05T10:00-06:00')
    assert again.status_code == 200 and pins(again) == 1
    response = extend(client, (section_id, student), 'sum', None)
    assert states(response) == ['closed'] * 2 and pins(response) == 0 and stored() == {}
    events = log_events('student_deadline')
    assert len(events) == 2 and not log_events('section_deadline')
    assert events[0]['data'] == { 'section_id': section_id, 'review_user_id': student.id,
        'deadline': [None, '2090-04-05T16:00:00+00:00'] }
    assert [events[0][cell] for cell in ('course', 'section_code', 'material', 'type')] == [
        'CI0112', '2026b00001', 'sum', 'problem']

@pytest.mark.usefixtures('backend')
def test_student_solves_until_their_deadline(client, section_id, student, zoe, log_events):
    """ The student with the extension solves the problem, and sees their date as any other, and
    the others of the section do not. After the extension passes, their runs are rejected with
    the date that they had """
    assert extend(client, (section_id, student), 'sum', '2090-04-05T16:00+00:00').status_code == 200
    client.logout()
    client.login(zoe)
    assert states(client.get('/course/CI0112')) == ['closed'] * 5
    assert run(client).status_code == 403 and not runs()
    client.logout()
    client.login(student)
    page = client.get('/course/CI0112')
    assert deadlines(page)[:3] == ['Wed Apr-05 10:00', 'Wed Apr-05 10:00', 'Wed Apr-01 23:59']
    assert pins(page) == 0 and 'edit_deadline' not in page.text and 'Extended' not in page.text
    assert 'data-least' not in page.text
    assert run(client).status_code == 200 and len(runs()) == 1
    age_runs()
    assert run(client, 'echo').status_code == 403
    with app.app_context():
        StudentDeadline.store(section_id, student.id, { 'sum': (None,
            datetime.datetime(2020, 4, 10, 16, tzinfo=datetime.timezone.utc)) })
    assert run(client).status_code == 403
    assert log_events('run_rejected')[-1]['data']['deadline'] == '2020-04-10T10:00:00-06:00'

def test_later_date_of_the_section(client, section_id, student):
    """ The date of the section wins over an extension that it passes, whose marks go away, until
    it goes back """
    assert extend(client, (section_id, student), 'sum', '2090-04-05T16:00+00:00').status_code == 200
    for deadline, extended in (('2091-01-01T12:00+00:00', None), (None, True)):
        assert set_deadline(client, section_id, 'sum', deadline).status_code == 200
        page = client.get(f'/section/{section_id}/student/{student.id}')
        assert pins(page) == bool(extended)
        rows = section_progress(client.get(f'/section/{section_id}'))['students']
        assert any('extensions' in row for row in rows) == bool(extended)

def test_shift_is_stored_for_the_student(client, professor, student, course_repo, log_events):
    """ The openings and deadlines that shift are stored at once, only for the student, and the
    log has the ones of each problem and page """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **FUTURE)
    support.enroll(app, student, section_id)
    client.login(professor)
    response = extend(client, (section_id, student), 'echo', '2090-04-12T23:59-06:00', shift_days=7)
    assert response.status_code == 200, response.text
    with app.app_context():
        starts, own_deadlines = StudentDeadline.of_student(section_id, student.id)
        assert StudentDeadline.of_section(section_id) == { student.id: (starts, own_deadlines) }
    # The unit has the start in the catalog, and gives it and its deadline to the other materials
    assert set(own_deadlines) == { 'echo', 'intro' } and set(starts) == { 'intro' }
    data = log_events('student_deadline')[0]['data']
    assert data['shift_days'] == 7 and set(data['shifted']) == { 'sum', 'picture', 'cursors' }

def test_opening_with_the_deadline(client, professor, student, course_repo, log_events):
    """ The professor extends a unit that has not opened, with a warning until it opens later too.
    The student sees both dates without it, and the log keeps them """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **FUTURE)
    support.enroll(app, student, section_id)
    client.login(professor)
    warning = 'The deadline changed, but not the opening date'
    path = f'/section/{section_id}/student/{student.id}'
    assert 'data-may-shift-start' in client.get(path).text
    for shift_start in (False, True):
        response = extend(client, (section_id, student), 'intro', '2090-04-15T23:59-06:00',
            shift_start=shift_start)
        assert response.status_code == 200, response.text
        assert (warning in response.text) == (warning in client.get(path).text) != shift_start
        if not shift_start:
            client.login(student)
            page = client.get('/course/CI0112').text
            assert warning not in page and 'data-may-shift-start' not in page
            client.login(professor)
    assert 'Opens' in response.text and 'Apr-02' in response.text
    first, second = (row['data'] for row in log_events('student_deadline'))
    assert 'start' not in first and second['start'] == [None, '2090-04-02T00:00:00-06:00']

def test_refused_extensions(client, section_id, student, course_repo, log_events):
    """ A deadline that is not valid, or that is before the one of the section, gets 400 with its
    reason, and a material without deadline, or that is not in the course, 404 """
    response = extend(client, (section_id, student), 'sum', 'tomorrow')
    assert (response.status_code, response.get_json()) == (400,
        { 'error': 'The deadline is not valid.' })
    response = extend(client, (section_id, student), 'sum', '2020-04-03T23:59-06:00')
    assert (response.status_code, response.get_json()) == (400,
        { 'error': 'The deadline of a student cannot be before the one of the section.' })
    for name in ('other', '', 'CI0112'):
        assert extend(client, (section_id, student), name, None).status_code == 404, name
    commit_dates(course_repo)
    undated = support.add_section(app, number=2)
    with app.app_context():
        db.session.execute(db.text('UPDATE enrollments SET section_id = :id WHERE user_id = :user'),
            { 'id': undated, 'user': student.id })
        db.session.commit()
    assert extend(client, (undated, student), 'sum', '2090-01-01T12:00+00:00').status_code == 404
    # Without deadlines there is nothing to extend, so the page has no column for them
    page = client.get(f'/section/{undated}/student/{student.id}').text
    assert 'data-deadline-url' not in page and 'id="deadline_editor"' not in page
    assert stored() == {} and not log_events('student_deadline')

def test_who_extends_deadlines(client, section_id, student, zoe, make_user):
    """ Only the professor of the course extends the deadlines, of the students of the section """
    outsider = make_user('ivan')
    assert extend(client, (section_id, outsider), 'sum', None).status_code == 404
    assert extend(client, (999, student), 'sum', None).status_code == 404
    client.logout()
    for user in (student, zoe, make_user('root', roles=('admin',)),
            make_user('eve', roles=('professor',))):
        client.login(user)
        response = extend(client, (section_id, student), 'sum', '2090-01-01T12:00+00:00')
        assert response.status_code == 403, user.username
        client.logout()
    assert extend(client, (section_id, student), 'sum', None).status_code == 404
    assert stored() == {}

@pytest.mark.parametrize('model', ['user', 'section'])
def test_deleted_with_their_owner(client, section_id, student, zoe, model):
    """ Deleting a student deletes only their extensions, and deleting the section all of them """
    for user in (student, zoe):
        response = extend(client, (section_id, user), 'sum', '2090-01-01T12:00+00:00')
        assert response.status_code == 200, user.username
    with app.app_context():
        if model == 'user':
            db.session.execute(db.text('DELETE FROM users WHERE id = :id'), { 'id': student.id })
        else:
            db.session.delete(db.session.get(CourseSection, section_id))
        db.session.commit()
    assert set(stored()) == ({ (zoe.id, 'sum') } if model == 'user' else set())
