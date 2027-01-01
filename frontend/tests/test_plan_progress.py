""" The grades of the students of a study plan in its courses (#256), in the Students tab of the
page of its academic unit: the courses of the table, in the terms of the plan, the last grade of
each student in each course, the sections that count, and who sees them. The table itself is in
tests/browser/test_plan_progress.py. See "Grades of the students of the degrees" in
design/readme.adoc """
import datetime

import pytest

import conftest
import support
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import now
from db import db
from students.course_attempt import CourseAttempt

app = conftest.app
TODAY = datetime.date.today()
PAST, LAST, CURRENT = 2020, 2021, TODAY.year

def dates(year: int) -> dict:
    """ Return the dates of a section of a year: of a term that ended, or of one that goes on """
    if year != CURRENT:
        return { 'start_date': datetime.date(year, 3, 1), 'end_date': datetime.date(year, 7, 1) }
    return { 'start_date': TODAY - datetime.timedelta(days=30),
        'end_date': TODAY + datetime.timedelta(days=60) }

@pytest.fixture(name='school')
def fixture_school(make_user) -> dict:
    """ ECCI, headed by dean, with the plan 1 of its degree 01: CI-0112 and OPT- in the first term,
    CI-0113 in the second one, and the elective CI-0200. Its students are ann (B1) and bob (B2),
    with an account, and Eva (B3), without one. Return the users and the id of the unit """
    people = { name: make_user(name, roles=roles) for name, roles in (('dean', ('staff',)),
        ('ann', ('student',)), ('bob', ('student',)), ('eve', ('student',))) }
    unit_id = support.add_school(app)
    support.add_plan_courses(app, 1, [('OPT-', 'Optativa', 3, 1),
        ('CI-0200', 'Electiva', 3, None)])
    with app.app_context():
        support.AcademicUnit.find(unit_id).head_id = people['dean'].id
        db.session.commit()
    for code, name in (('B1', 'ann'), ('B2', 'bob')):
        support.add_plan_student(app, 1, code, name.title(), user=people[name])
    support.add_plan_student(app, 1, 'B3', 'Eva')
    return { **people, 'unit': unit_id }

def add_section(year: int, code: str = 'CI-0112', offers: dict = None, **fields) -> int:
    """ Add a section of the course to an offer of the plan in the first term of the year, a new one
    unless the given offers have it, as {year: id} """
    offers = {} if offers is None else offers
    if year not in offers:
        offers[year] = support.add_offer(app, 1, year=year, term='I')
    return support.add_offered_section(app, offers[year], code, **{ **dates(year), **fields })

def progress(client, user, unit_id: int) -> dict:
    """ Return the data of the table of the students that the user sees """
    client.login(user)
    return support.progress_data(client.get(f'/unit/{unit_id}'))

def grades(client, school, name: str = 'ann') -> dict:
    """ Return the grades that the dean sees of the student, by the codes of the courses, as {code:
    (grade, title, whether they take the course now)} """
    data = progress(client, school['dean'], school['unit'])
    codes = { row['name']: row['number'] for row in data['contents'] if row['type'] == 'course' }
    row = next(row for row in data['students'] if row['fullname'] == name.title())
    assert row['grades'].keys() == row['attempts'].keys()
    sections = { key: data['sections'][position] for key, position in row['attempts'].items() }
    return { codes[key]: (row['grades'][key], section['title'], section['current'])
        for key, section in sections.items() }

# Table --------------------------------------------------------------------------------------------

def test_courses_of_the_table(client, school):
    """ The table has the courses of the plan in their terms, without the slots, with their credits,
    and all the students, also the ones without an account nor grades. An elective is only in it
    once a student takes it """
    data = progress(client, school['dean'], school['unit'])
    assert [(row['type'], row['number'], row['title'], row.get('weight'))
        for row in data['contents']] == [('term', 'Term I', '', None),
        ('course', 'CI-0112', 'Programación I', 4), ('term', 'Term II', '', None),
        ('course', 'CI-0113', 'Programación II', 4)]
    assert [(row['username'], row['fullname'], row['email'], row['account'], row['grades'])
        for row in data['students']] == [('B1', 'Ann', 'ann', True, {}),
        ('B2', 'Bob', 'bob', True, {}), ('B3', 'Eva', 'b3@example.com', False, {})]
    support.add_course_grade(app, school['bob'], add_section(PAST, 'CI-0200'), 90)
    rows = progress(client, school['dean'], school['unit'])['contents'][-2:]
    assert [row['number'] for row in rows] == ['Electives', 'CI-0200']

def test_courses_of_the_emphases(client, school):
    """ The table has the courses of all the emphases, each one once, in its first term """
    support.add_emphasis(app, 1, 'Redes', ('CI-0113',))
    support.add_plan_courses(app, 1, [('CI-0113', 'Programación II', 4, 5)])
    data = progress(client, school['dean'], school['unit'])
    assert [row['number'] for row in data['contents']] == ['Term I', 'CI-0112', 'Term II',
        'CI-0113']

def test_last_grades(client, school):
    """ The grade of a student in a course is the one of the last section that started where they
    have one, and it tells the section, and whether they take it now """
    ann, offers = school['ann'], {}
    first, last = (add_section(year, offers=offers) for year in (LAST, PAST))
    support.add_course_grade(app, ann, first, 80.125)
    support.add_course_grade(app, ann, last, 50)
    assert grades(client, school) == { 'CI-0112': (80.125, f'Section {LAST}a00001', False) }
    current = add_section(CURRENT, offers=offers)
    # Without a grade yet, it does not hide the last one
    support.add_course_grade(app, ann, current, None)
    assert grades(client, school)['CI-0112'][0] == 80.125
    support.add_course_grade(app, ann, current, 12)
    assert grades(client, school) == { 'CI-0112': (12, f'Section {CURRENT}a00001, in progress',
        True) }
    assert not grades(client, school, 'bob')

# Sections that count ------------------------------------------------------------------------------

def test_sections_that_do_not_count(client, school):
    """ The sections that the student withdrew from, the ones of the free courses, and the ones of
    other institutions are out of the table """
    ann, offers = school['ann'], {}
    withdrawn = add_section(PAST, offers=offers)
    free = add_section(PAST, 'CI-0113', offers)
    foreign = add_section(LAST, offers=offers)
    other_id = support.add_unit(app, 'Universidad Nacional', acronym='UNA')
    for section_id in (withdrawn, free, foreign):
        support.add_course_grade(app, ann, section_id, 90)
    assert grades(client, school).keys() == { 'CI-0112', 'CI-0113' }
    with app.app_context():
        db.session.execute(db.update(Enrollment).where(Enrollment.section_id == withdrawn)
            .values(withdrawn_at=now()))
        db.session.get(CourseSection, free).kind = 'free'
        db.session.get(CourseSection, foreign).institution_id = other_id
        db.session.commit()
    assert not grades(client, school)

def test_sections_of_the_professors(client, school, course_repo):
    """ A section that a professor offers by themself is of the course with its code, however they
    write it, only if it is of the institution of the plan. Once it is deleted, its grade stays """
    assert course_repo
    ann = school['ann']
    alone = support.add_section(app, year=PAST, term='I', **dates(PAST))
    support.add_course_grade(app, ann, alone, 70)
    assert not grades(client, school)
    own = support.add_section(app, year=LAST, term='I', unit_ids=[school['unit']], **dates(LAST))
    support.add_course_grade(app, ann, own, 75)
    expected = { 'CI-0112': (75, f'Section {LAST}a00001', False) }
    assert grades(client, school) == expected
    with app.app_context():
        db.session.execute(db.delete(CourseSection).filter_by(id=own))
        db.session.commit()
    assert grades(client, school) == expected

@pytest.mark.parametrize('grade, year, state', [(None, CURRENT, 'current'),
    (90, CURRENT, 'current'), (67.5, PAST, 'passed'), (67.49, PAST, 'failed'),
    (None, PAST, 'ungraded')])
def test_states(grade, year, state):
    """ A course is passed from 67.5, once its section ended, and a section where nobody graded the
    student is not a failure """
    with app.app_context():
        section = CourseSection(year=year, term='I', campus_code=0, number=1,
            course_name='CI0112', **dates(year))
        assert CourseAttempt(1, grade, section).state() == state

# Privacy ------------------------------------------------------------------------------------------

def test_who_sees_the_grades(client, school, make_user, admin):
    """ Only who heads the unit sees the grades of its students (#255): neither the administrators
    nor the heads of the units that contain it, though they see and change the students, nor its
    professors, the students themselves, and visitors, who do not see the tab """
    section_id = add_section(PAST)
    support.add_course_grade(app, school['ann'], section_id, 81.0625)
    professor = make_user('teacher', roles=('professor',))
    support.add_professor(app, school['unit'], professor)
    rector = make_user('rector', roles=('staff',))
    with app.app_context():
        support.AcademicUnit.find(1).head_id = rector.id
        db.session.commit()
    url = f'/unit/{school["unit"]}?students=1'
    client.login(school['dean'])
    assert '81.0625' in client.get(url).text
    student = { 'student_code': 'B1', 'fullname': 'Ann', 'email': 'ann' }
    for user in (admin, rector):
        client.login(user)
        # A change answers the students again, and neither answer has the grades
        for response in (client.get(url), client.post('/admin/plan-students/1', data={ **student,
                'email': 'ann@example.com' })):
            assert response.status_code == 200 and 'plan_students_table' in response.text
            assert 'Eva' in response.text
            assert not any(text in response.text for text in ('81.0625', '81.06', 'data-progress'))
    # An administrator who heads the unit sees them as its head
    with app.app_context():
        support.AcademicUnit.find(school['unit']).head_id = admin.id
        db.session.commit()
    client.login(admin)
    assert 'data-progress' in client.get(url).text
    client.login(school['dean'])
    assert 'data-progress' not in client.get(url).text
    for user in (professor, school['ann'], school['eve'], None):
        client.logout()
        if user:
            client.login(user)
        for url in (f'/unit/{school["unit"]}', f'/unit/{school["unit"]}?students=1'):
            page = client.get(url).text
            assert '81.0625' not in page and 'data-progress' not in page
