""" Students who take a course again in another section (#93): the periods of the sections that
overlap, in which nobody enrolls twice, the current section of a student, which their pages show,
and the pages of the section that they took before. See "Sections" in design/readme.adoc """
import datetime
import json
import re
import threading

import pytest

import conftest
import support
from courses.course_section import CourseSection, Enrollment, current_section
from db import db
from users import Progress, User

app = conftest.app
COURSE = support.SAMPLE_COURSE

def day(days: int) -> datetime.date:
    """ Return the date some days after today """
    return datetime.date.today() + datetime.timedelta(days=days)

# The terms of a year: one that ended, though its section is archived months later, the one of
# today, and the next one
LAST = { 'year': 2025, 'term': 'II', 'start_date': day(-200), 'end_date': day(-80),
    'archive_date': day(40) }
NOW = { 'year': 2026, 'term': 'I', 'start_date': day(-30), 'end_date': day(90) }
NEXT = { 'year': 2026, 'term': 'II', 'start_date': day(100), 'end_date': day(220) }

def make_section(start: int | None, end: int | None) -> CourseSection:
    """ Return a section, out of the database, from the start day to the end day, counted from
    today, or None """
    return CourseSection(course_id=1, start_date=None if start is None else day(start),
        end_date=None if end is None else day(end))

def enroll(client, section_id: int):
    """ Send the enrollment of the logged user in the section """
    return client.post(f'/section/{section_id}/enroll')

def enrolled_sections(user) -> list:
    """ Return the ids of the sections where the user is enrolled, in order """
    with app.app_context():
        return db.session.scalars(db.select(Enrollment.section_id).filter_by(user_id=user.id)
            .order_by(Enrollment.section_id)).all()

def enrolled_card(client) -> str:
    """ Return the text of the lists of the courses where the logged user is enrolled, also in the
    free ones """
    lists = support.course_lists(client.get('/'))
    text = lists['enrolled_courses'] + lists.get('free_courses', '')
    return ' '.join(re.sub(r'<[^>]*>', ' ', text).split())

def may_enroll(client, section_id: int = None) -> bool:
    """ Return whether the home page offers the logged user to enroll in the free section, or in
    any one """
    url = '/enroll' if section_id is None else f'/section/{section_id}/enroll'
    return url in support.course_lists(client.get('/')).get('free_courses', '')

# Periods ------------------------------------------------------------------------------------------

@pytest.mark.parametrize('first, second, overlap', [
    ((0, 10), (11, 20), False), ((0, 10), (10, 20), True), ((0, 30), (10, 20), True),
    ((0, 10), (0, 10), True), ((None, 10), (11, 20), False), ((None, 10), (5, None), True),
    ((0, None), (100, 200), True), ((None, None), (100, 200), True), ((50, None), (0, 10), False)])
def test_overlapping_periods(first, second, overlap):
    """ Sections overlap when their periods share a day, whatever the order. The ones without
    dates started always, or never end """
    with app.app_context():
        sections = make_section(*first), make_section(*second)
        assert sections[0].overlaps(sections[1]) == overlap
        assert sections[1].overlaps(sections[0]) == overlap

@pytest.mark.parametrize('periods, current', [
    ([], None), ([(-200, -80)], 0), ([(-200, -80), (-30, 90)], 1), ([(-30, 90), (-200, -80)], 0),
    ([(-200, -80), (100, 220)], 0), ([(100, 220), (50, 90)], 1), ([(None, -80), (-30, 90)], 1),
    ([(-30, None), (None, None)], 0), ([(-200, -80), (0, 90)], 1)])
def test_current_section(periods, current):
    """ The current section is the last one that started, also after it ended, or else the first one
    that will start """
    with app.app_context():
        sections = [make_section(*period) for period in periods]
        for section_id, section in enumerate(sections, 1):
            section.id = section_id
        assert current_section(sections) is (None if current is None else sections[current])

# Enrollment ---------------------------------------------------------------------------------------

def test_enroll_again(client, student, course_repo, log_events):
    """ A student whose section ended enrolls by themselves in another one, though the old one is
    not archived yet, and sees the version of the new one, without their old grades """
    old = support.add_section(app, self_enroll=True, **LAST)
    support.enroll(app, student, old)
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course=COURSE, section_code='2025b00001',
            evaluation='sum', grade=100))
        db.session.commit()
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['contents'][0]['contents'][0]['title'] = 'Sum of this term'
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    new = support.add_section(app, self_enroll=True, **NOW)
    client.login(student)
    assert 'Sum of this term' not in client.get(f'/course/{COURSE}').text
    assert 'Section 001 (2025-II)' in enrolled_card(client)
    assert may_enroll(client, new)
    assert enroll(client, new).location.endswith('/#free_courses')
    assert enrolled_sections(student) == [old, new]
    assert 'Sum of this term' in client.get(f'/course/{COURSE}').text
    assert [event['section_code'] for event in log_events('visit')
        if event['course'] == COURSE] == ['2025b00001', '2026a00001']
    card = enrolled_card(client)
    assert 'Section 001 (2026-I)' in card and '2025-II' not in card and '0%' in card
    assert not may_enroll(client)

@pytest.mark.parametrize('dates', [{}, { 'end_date': day(5) }, { 'start_date': day(-300) }],
    ids=['undated', 'ends', 'starts'])
def test_two_sections_at_once(client, student, course_repo, dates):
    """ A student does not enroll in a section that overlaps with another one of the course where
    they are enrolled, which the page names, nor may enroll in it from the home page """
    assert course_repo
    first = support.add_section(app, self_enroll=True, number=900, **dates)
    second = support.add_section(app, self_enroll=True, **NOW)
    support.enroll(app, student, first)
    client.login(student)
    assert not may_enroll(client)
    assert enroll(client, second).location.endswith('/#free_courses')
    assert enrolled_sections(student) == [first]
    assert any('section 2026b00900 of CI0112, whose dates overlap' in message
        and '2026a00001' in message for _, message in client.flashes())
    enroll(client, first)
    assert any('You are enrolled in CI0112 already' in message for _, message in client.flashes())

def test_next_section(client, student, course_repo, log_events):
    """ A student enrolled in the section of the next term goes on in the current one until it
    starts, and the card of the course tells both """
    assert course_repo
    current, following = (support.add_section(app, **fields) for fields in (NOW, NEXT))
    for section_id in (following, current):
        support.enroll(app, student, section_id)
    client.login(student)
    client.get(f'/course/{COURSE}')
    assert log_events('visit')[-1]['section_code'] == '2026a00001'
    card = enrolled_card(client)
    start = NEXT['start_date'].isoformat()
    assert 'Section 001 (2026-I)' in card and f'From {start}: Section 001 (2026-II)' in card

def test_simultaneous_enrollments(student, course_repo):
    """ Two requests at once do not enroll a student in two sections that overlap: the second one
    waits for the first one, and finds its section """
    assert course_repo
    first, second = (support.add_section(app, number=number) for number in (1, 2))
    results = []
    def enroll_in_second():
        with app.app_context():
            results.append(Enrollment.add(db.session.get(CourseSection, second), student.id))
    with app.app_context():
        # The first request, before its commit
        db.session.execute(db.select(User.id).filter_by(id=student.id).with_for_update())
        thread = threading.Thread(target=enroll_in_second)
        thread.start()
        thread.join(timeout=0.5)
        assert thread.is_alive() and not results
        assert Enrollment.add(db.session.get(CourseSection, first), student.id)
    thread.join(timeout=10)
    assert results == [False] and enrolled_sections(student) == [first]

# Pages of the professor ---------------------------------------------------------------------------

def test_students_of_both_sections(client, professor, student, make_user, course_repo):
    """ The professor still sees the progress and the page of the students in the section that
    ended, and the cards of the course count once the ones who repeat it """
    assert course_repo
    old, new = (support.add_section(app, **fields) for fields in (LAST, NOW))
    for section_id in (old, new):
        support.enroll(app, student, section_id)
    other = make_user('bob')
    support.enroll(app, other, new)
    client.login(professor)
    for section_id in (old, new):
        assert client.get(f'/section/{section_id}/student/{student.id}').status_code == 200
        assert student.username in client.get(f'/section/{section_id}').text
    assert client.get(f'/section/{old}/student/{other.id}').status_code == 404
    lists = support.course_lists(client.get('/'))
    assert '2 students' in lists['prepared_courses'] and '2 students' in lists['taught_courses']

def test_academic_record(client, student, course_repo):
    """ The résumé of a student who repeats a course has both sections """
    assert course_repo
    for fields in (LAST, NOW):
        support.enroll(app, student, support.add_section(app, **fields))
    client.login(student)
    grades = support.cells(client.get('/user/resume'), 'grade')
    assert len(grades) == 2 and grades[0] == 'In progress' and grades[1].endswith('%')
