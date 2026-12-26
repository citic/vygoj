""" Students who take an indefinite section of a course and the one of a term at once (#244): who
may enroll in both, and the section that they see, which they choose. See "Two sections at once"
in design/readme.adoc """
import datetime
import json
import re

import pytest

import conftest
import support
from test_repeated_courses import day, enroll, enrolled_card, enrolled_sections, make_section
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import now
from courses.student_sections import StudentSections, sections_at_once
from db import db
from users import Progress

app = conftest.app
COURSE = support.SAMPLE_COURSE

OPEN, TERM = support.OPEN_SECTION, support.TERM_SECTION
OPEN_CODE, TERM_CODE = support.OPEN_CODE, support.TERM_CODE

def indefinite(start: int | None, end: int | None = None) -> CourseSection:
    """ Return an indefinite section, out of the database, as make_section() """
    section = make_section(start, end)
    section.duration = 'indefinite'
    return section

def term(start: int | None, end: int | None) -> CourseSection:
    """ Return a section of a term, out of the database, as make_section() """
    section = make_section(start, end)
    section.duration = 'semester'
    return section

def shown_code(client, log_events) -> str:
    """ Return the code of the section that the course page shows to the logged user """
    assert client.get(f'/course/{COURSE}').status_code == 200
    return log_events('visit')[-1]['section_code']

def choices(client) -> list:
    """ Return the buttons of the sections of the course page, as (label, URL, chosen) """
    page = client.get(f'/course/{COURSE}').text
    nav = re.search(r'<nav class="?section_choice"?.*?</nav>', page, re.DOTALL)
    return [(label.strip(), url, 'aria-current' in attributes) for url, attributes, label in
        re.findall(r'action="?([^" >]*)"?.*?<button([^>]*)>([^<]*)</button>', nav[0], re.DOTALL)
        ] if nav else []

def add_grade(user, section_code: str, grade: float):
    """ Store the grade of the user in the problem sum, in the section of the code """
    with app.app_context():
        db.session.add(Progress(user_id=user.id, course=COURSE, section_code=section_code,
            evaluation='sum', grade=grade))
        db.session.commit()

# Rules --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('first, second, excluded', [
    (indefinite, term, False), (term, indefinite, False), (indefinite, indefinite, True),
    (term, term, True)])
def test_excluded_sections(first, second, excluded):
    """ Nobody takes two sections of the same kind at once, but an indefinite one and another one
    do not exclude each other, whatever their dates """
    with app.app_context():
        assert first(-10, 50).excludes(second(0, 90)) == excluded
        assert not first(-90, -50).excludes(second(0, 90))

@pytest.mark.parametrize('sections, at_once', [
    ([], []), ([term(-200, -80)], [0]), ([indefinite(-400)], [0]),
    # The one of the term goes first, also after it ended, and whichever started later
    ([indefinite(-400), term(-30, 90)], [1, 0]), ([indefinite(-10), term(-30, 90)], [1, 0]),
    ([indefinite(-400), term(-200, -80)], [1, 0]),
    # The last one of each kind that started
    ([indefinite(-400), term(-200, -80), term(-30, 90)], [2, 0]),
    ([indefinite(-400), term(-30, 90), term(100, 220)], [1, 0]),
    ([indefinite(-400), term(100, 220)], [0]), ([indefinite(50), term(100, 220)], [0]),
    # One after the other
    ([indefinite(-10), term(-200, -80)], [0]), ([indefinite(-400, -100), term(-30, 90)], [1])])
def test_sections_at_once(sections, at_once):
    """ A student takes at once the current section, and the last one of the other kind that started
    and overlaps with it """
    with app.app_context():
        for section_id, section in enumerate(sections, 1):
            section.id = section_id
        assert sections_at_once(sections) == [sections[index] for index in at_once]

# Enrollment ---------------------------------------------------------------------------------------

@pytest.mark.parametrize('order', [(OPEN, TERM), (TERM, OPEN)], ids=['open_first', 'term_first'])
def test_enroll_in_both(client, student, course_repo, order):
    """ A student of an open section enrolls in the one of a term, and the other way around, but not
    in another one of the same kind """
    assert course_repo
    first, second = (support.add_section(app, **fields) for fields in order)
    others = [support.add_section(app, **{ **OPEN, 'number': 901 }),
        support.add_section(app, **{ **TERM, 'number': 2 })]
    support.enroll(app, student, first)
    client.login(student)
    assert f'/section/{second}/enroll' in support.course_lists(client.get('/'))['available_courses']
    enroll(client, second)
    assert enrolled_sections(student) == [first, second]
    assert not support.course_lists(client.get('/'))['available_courses']
    for section_id in others:
        enroll(client, section_id)
        assert any('whose dates overlap' in message for _, message in client.flashes())
    assert enrolled_sections(student) == [first, second]

def test_professor_adds_student_of_open_section(client, professor, make_user, course_repo):
    """ The professor adds a student of the open section to the one of the term """
    assert course_repo
    student = make_user('ann@example.com')
    opened = support.add_section(app, **OPEN)
    current = support.add_section(app, manual_enroll=True, **TERM)
    support.enroll(app, student, opened)
    client.login(professor)
    response = client.post(f'/section/{current}/students', data={ 'emails': student.username })
    assert response.status_code == 200
    assert enrolled_sections(student) == [opened, current]

# The section that the student sees ----------------------------------------------------------------

def test_choose_section(client, student, both_sections, log_events):
    """ The student sees the section of the term until they enter the other one, from the buttons of
    the course page, and the judge remembers the last one that they entered """
    opened, current = both_sections
    client.login(student)
    assert shown_code(client, log_events) == TERM_CODE
    assert choices(client) == [('001', f'/section/{current}/enter', True),
        ('900', f'/section/{opened}/enter', False)]
    response = client.post(f'/section/{opened}/enter')
    assert response.status_code == 302 and response.location.endswith(f'/course/{COURSE}')
    assert shown_code(client, log_events) == OPEN_CODE
    assert [chosen for _, _, chosen in choices(client)] == [False, True]
    client.logout()
    client.login(student)
    assert shown_code(client, log_events) == OPEN_CODE
    client.post(f'/section/{current}/enter')
    assert shown_code(client, log_events) == TERM_CODE

def test_versions_of_both_sections(client, student, course_repo):
    """ Each section shows its own version of the course """
    opened = support.add_section(app, **OPEN)
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'][0]['title'] = 'Sum of this term'
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    current = support.add_section(app, **TERM)
    for section_id in (opened, current):
        support.enroll(app, student, section_id)
    client.login(student)
    assert 'Sum of this term' in client.get(f'/course/{COURSE}').text
    client.post(f'/section/{opened}/enter')
    assert 'Sum of this term' not in client.get(f'/course/{COURSE}').text

def test_card_of_both_sections(client, student, both_sections):
    """ The card of the course has the section that the student sees, and below it both, each one
    with its grade and its button """
    add_grade(student, OPEN_CODE, 100)
    client.login(student)
    home = client.get('/')
    assert support.cells(home, 'number', 'th') == ['Section', '001', '900']
    grades = support.cells(home, 'grade')
    assert grades[0] == '0%' and grades[1] != '0%'
    card = support.course_lists(home)['enrolled_courses']
    assert all(f'/section/{section_id}/enter' in card for section_id in both_sections)
    assert 'Section 001 (2026-I)' in enrolled_card(client)
    client.post(f'/section/{both_sections[0]}/enter')
    assert 'Section 900' in enrolled_card(client).partition('Institution and campus')[0]

def test_single_section_without_choice(client, student, course_repo):
    """ Who takes one section sees neither the buttons nor the table of the sections """
    assert course_repo
    support.enroll(app, student, support.add_section(app, **TERM))
    client.login(student)
    assert not choices(client)
    assert '/enter' not in support.course_lists(client.get('/'))['enrolled_courses']

def test_new_term_after_choice(student, both_sections):
    """ The section of a new term is shown first, though the student entered the open one before it
    started, or before they enrolled in it """
    opened, current = both_sections
    with app.app_context():
        enrollments = { enrollment.section_id: enrollment
            for enrollment in Enrollment.of_user(student.id) }
        def shown() -> int:
            return StudentSections(list(enrollments.values())).shown.id
        enrollments[current].enrolled_at = now() - datetime.timedelta(days=60)
        enrollments[opened].entered_at = now() - datetime.timedelta(days=1)
        assert shown() == opened
        enrollments[opened].entered_at = now() - datetime.timedelta(days=40)
        assert shown() == current
        enrollments[opened].entered_at = now() - datetime.timedelta(days=1)
        enrollments[current].enrolled_at = now()
        assert shown() == current

def test_archived_section_of_the_term(client, student, both_sections, log_events):
    """ Once the section of the term is archived, the student sees the open one, where they may
    still solve the course, also if they chose the other one before, unless they enter it again to
    read it (#96) """
    opened, current = both_sections
    client.login(student)
    client.post(f'/section/{current}/enter')
    with app.app_context():
        enrollment = db.session.scalar(db.select(Enrollment).filter_by(section_id=current))
        enrollment.enrolled_at = enrollment.entered_at = now() - datetime.timedelta(days=10)
        section = db.session.get(CourseSection, current)
        section.end_date, section.archive_date = day(-5), day(5)
        db.session.commit()
    assert shown_code(client, log_events) == TERM_CODE
    def archive(section_id: int):
        with app.app_context():
            db.session.get(CourseSection, section_id).archive_date = day(-2)
            db.session.commit()
    archive(current)
    assert shown_code(client, log_events) == OPEN_CODE
    assert [chosen for _, _, chosen in choices(client)] == [False, True]
    client.post(f'/section/{current}/enter')
    assert shown_code(client, log_events) == TERM_CODE
    # Both archived: the one of the term goes first again
    with app.app_context():
        db.session.scalar(db.select(Enrollment).filter_by(section_id=current)).entered_at = None
        db.session.commit()
    archive(opened)
    assert shown_code(client, log_events) == TERM_CODE

def test_enter_other_sections(client, student, make_user, both_sections):
    """ Nobody enters a section where they are not enrolled, nor one that ended before the current
    one, and a GET enters none """
    ended = support.add_section(app, **{ **TERM, 'year': 2025, 'start_date': day(-200),
        'end_date': day(-80) })
    support.enroll(app, student, ended)
    client.login(student)
    assert client.post(f'/section/{ended}/enter').status_code == 404
    assert client.post('/section/99999/enter').status_code == 404
    assert client.get(f'/section/{both_sections[0]}/enter').status_code == 404
    assert [chosen for _, _, chosen in choices(client)] == [True, False]
    client.login(make_user('bob'))
    assert client.post(f'/section/{both_sections[0]}/enter').status_code == 404
    client.logout()
    assert client.post(f'/section/{both_sections[0]}/enter').status_code == 404
