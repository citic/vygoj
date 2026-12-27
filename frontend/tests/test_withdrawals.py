""" The students who withdraw from a section (#97): the ones who enrolled by themselves, whenever
they want, but not the ones that their professor enrolled; what they lose and keep, and what the
professor sees of them. See "Students who withdraw" in design/readme.adoc """
import re

import pytest

import conftest
import support
from test_repeated_courses import enroll, enrolled_card, enrolled_sections
from test_section_students import add, report, students
from test_user_activity import add_activity
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment
from courses.section_average import section_average
from courses.section_progress import has_progress, section_students
from daily_activity import DailyActivity
from db import db
from users import Progress

app = conftest.app
COURSE = support.SAMPLE_COURSE
OPEN_CODE, TERM_CODE = support.OPEN_CODE, support.TERM_CODE

@pytest.fixture(name='section_id')
def fixture_section_id(course_repo) -> int:
    """ An open section of the term, where the professor also adds students """
    assert course_repo
    return support.add_section(app, manual_enroll=True, **support.TERM_SECTION)

def leave(client, section_id: int, **options):
    """ Send the withdrawal of the logged user from the section """
    return client.post(f'/section/{section_id}/leave', **options)

def enrollment(user, section_id: int) -> Enrollment:
    """ Return the row of the enrollment of the user in the section, also after they withdrew """
    with app.app_context():
        return db.session.scalars(db.select(Enrollment)
            .filter_by(user_id=user.id, section_id=section_id)).one()

def leave_buttons(client) -> list:
    """ Return the buttons that withdraw the logged user from their courses, as (URL, enabled) """
    page = support.course_lists(client.get('/'))['enrolled_courses']
    return [(url, 'disabled' not in button) for url, button in re.findall(
        r'<form class="?leave"?[^>]*action="?([^" >]+)"?.*?<button([^>]*)>', page, re.DOTALL)]

def test_leave_and_come_back(client, student, section_id, log_events):
    """ A student who enrolled by themselves withdraws, and does not see the course anymore. If they
    enroll again, they get their grades back """
    client.login(student)
    enroll(client, section_id)
    assert enrollment(student, section_id).self_enrolled
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course=COURSE, section_code=TERM_CODE,
            evaluation='sum', grade=100))
        db.session.commit()
    assert leave_buttons(client) == [(f'/section/{section_id}/leave', True)]
    response = leave(client, section_id)
    assert response.location.endswith('/#enrolled_courses')
    assert ('success', 'You withdrew from CI0112, section 001.') in client.flashes()
    row = enrollment(student, section_id)
    assert row.withdrawn_at and row.self_withdrawn
    [event] = log_events('course_withdraw')
    assert (event['course'], event['section_code'], event['data']) == (COURSE, TERM_CODE,
        { 'section_id': section_id })
    assert client.get(f'/course/{COURSE}').status_code != 200
    assert client.post(f'/section/{section_id}/enter').status_code == 404
    page = client.get('/')
    assert not leave_buttons(client)
    assert f'/section/{section_id}/enroll' in support.course_lists(page)['available_courses']
    assert leave(client, section_id).status_code == 404
    enroll(client, section_id)
    again = enrollment(student, section_id)
    assert again.withdrawn_at is None and not again.self_withdrawn and again.self_enrolled
    assert again.enrolled_at > row.enrolled_at
    assert ' 0%' not in enrolled_card(client)

def test_students_of_the_professor_do_not_leave(client, professor, make_user, section_id):
    """ Who was enrolled by the professor asks them to withdraw, and the button tells it """
    student = make_user('bob@example.com')
    client.login(professor)
    assert report(add(client, section_id, student.username))[0][-1] == 'Enrolled'
    client.login(student)
    assert leave_buttons(client) == [(f'/section/{section_id}/leave', False)]
    assert 'Your professor enrolled you: ask them to withdraw you' in client.get('/').text
    assert leave(client, section_id).status_code == 403
    assert enrolled_sections(student) == [section_id]
    assert enrollment(student, section_id).withdrawn_at is None

def test_the_list_takes_who_enrolled_alone(client, professor, make_user, section_id):
    """ A student who enrolled by themselves and is later in the list of the professor is one of
    theirs, who does not withdraw anymore, and the report tells it once """
    student = make_user('bob@example.com')
    client.login(student)
    enroll(client, section_id)
    client.login(professor)
    reason = 'they had enrolled by themselves, and now only you withdraw them'
    assert reason in report(add(client, section_id, student.username))[0][-1]
    assert not enrollment(student, section_id).self_enrolled
    assert reason not in report(add(client, section_id, student.username))[0][-1]
    client.login(student)
    assert leave(client, section_id).status_code == 403

def test_the_professor_adds_again_who_left(client, professor, make_user, section_id):
    """ The professor adds again a student who withdrew, with what an earlier list told of them """
    student = make_user('bob@example.com')
    client.login(professor)
    add(client, section_id, 'email,carné\nbob@example.com,B12345\n')
    client.post(f'/section/{section_id}/student/{student.id}/withdraw')
    assert not enrollment(student, section_id).self_withdrawn
    assert report(add(client, section_id, student.username))[0][-1] == 'Enrolled'
    row = enrollment(student, section_id)
    assert (row.withdrawn_at, row.student_code, row.self_enrolled) == (None, 'B12345', False)
    assert [status for *_, status in students(client, section_id)] == ['Enrolled']

def test_professor_withdraws_who_enrolled_alone(client, professor, student, section_id):
    """ The professor withdraws any student, who may enroll again if the section is open """
    client.login(student)
    enroll(client, section_id)
    client.login(professor)
    client.post(f'/section/{section_id}/student/{student.id}/withdraw')
    client.login(student)
    assert not enrolled_card(client).count('Section 001')
    enroll(client, section_id)
    assert enrollment(student, section_id).withdrawn_at is None

def test_leave_requests(client, student, make_user, section_id):
    """ Only the logged student leaves, with the token of the page, and nobody finds out which
    sections exist """
    client.login(student)
    enroll(client, section_id)
    leave(client, section_id, csrf=False)
    client.logout()
    assert leave(client, section_id).status_code in (401, 403)
    client.login(make_user('eve'))
    assert leave(client, section_id).status_code == 404
    assert leave(client, 999999).status_code == 404
    assert enrollment(student, section_id).withdrawn_at is None

def test_who_left_is_not_a_student(client, professor, student, make_user, section_id):
    """ The progress, the average, the counts, the medians, and the signature sheets of a section
    leave out who withdrew, whom only its Students tab shows """
    other = make_user('bob')
    for user, grade in ((student, 100), (other, 50)):
        client.login(user)
        enroll(client, section_id)
        add_activity(user, 1, runs=4)
        with app.app_context():
            db.session.add(Progress(user_id=user.id, course=COURSE, section_code=TERM_CODE,
                evaluation='sum', grade=grade))
            db.session.commit()
    def seen() -> tuple:
        """ Return the students, and whether each part of the pages counts any """
        with app.test_request_context():
            section = CourseSection.find(section_id)
            from_day = DailyActivity.period(student.id, section)[0]
            course = CourseController.load_course(section.course, section)
            return ([user.id for user in section_students(section_id)],
                CourseSection.student_counts([section]).get(section_id, 0), has_progress(section),
                section_average(section, course)['value'] > 0,
                bool(DailyActivity.weekly_medians(section, from_day)))
    assert seen() == ([student.id, other.id], 2, True, True, True)
    leave(client, section_id)
    assert seen() == ([student.id], 1, True, True, False)
    client.login(student)
    leave(client, section_id)
    assert seen() == ([], 0, False, False, False)
    client.login(professor)
    assert 'Bob' not in client.get(f'/section/{section_id}/signatures?count=5').text
    assert { status.split(',')[0] for *_, status in students(client, section_id) } == {
        'Withdrawn: by themselves' }

def test_leave_one_of_two_sections(client, student, both_sections, log_events):
    """ Who takes two sections at once leaves one of them, and goes on in the other one """
    open_id, term_id = both_sections
    with app.app_context():
        db.session.execute(db.update(Enrollment).values(self_enrolled=True))
        db.session.commit()
    client.login(student)
    assert sorted(leave_buttons(client)) == [(f'/section/{key}/leave', True)
        for key in sorted(both_sections)]
    leave(client, term_id)
    assert leave_buttons(client) == [(f'/section/{open_id}/leave', True)]
    client.get(f'/course/{COURSE}')
    assert log_events('visit')[-1]['section_code'] == OPEN_CODE

def test_leave_after_the_end(client, student, section_id):
    """ There is no deadline to withdraw: also from a section that ended, or that is archived """
    client.login(student)
    enroll(client, section_id)
    with app.app_context():
        section = CourseSection.find(section_id)
        section.end_date = section.archive_date = section.start_date
        db.session.commit()
    assert leave_buttons(client) == [(f'/section/{section_id}/leave', True)]
    assert leave(client, section_id).status_code == 302
    assert not enrolled_card(client).count('Section 001')

def test_course_taken_out_of_the_resume(client, student, section_id):
    """ The résumé does not have the course of a section that the student left """
    client.login(student)
    enroll(client, section_id)
    page = f'/user/{student.id}/resume'
    assert COURSE in client.get(page).text
    leave(client, section_id)
    # The next page has the message of the withdrawal, with the name of the course
    client.get('/')
    assert COURSE not in client.get(page).text
