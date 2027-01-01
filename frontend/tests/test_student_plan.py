""" The study plans of a student in their home page (#256): the state of each course, with the times
that they took it, the requisites that they lack, the emphasis that shows, the schedule of their
terms, who sees the plans, and the list of the free courses. The grid and the schedule of the page
are in tests/browser/test_student_plan.py. See "Study plans of a student" in design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import now
from db import db
from degrees.degree import StudyPlan

app = conftest.app
TODAY = datetime.date.today()
DAY = datetime.timedelta(days=1)

@pytest.fixture(name='school')
def fixture_school(student) -> dict:
    """ ECCI, with the plan 1, where the student is: CI-0112 in the first term, CI-0113, which needs
    it, in the second one, CI-0114, which needs CI-0113, and has
    CI-0115 as a corequisite, OPT-, and the elective CI-0200 """
    unit_id = support.add_school(app)
    support.add_plan_courses(app, 1, [('CI-0114', 'Estructuras', 4, 3),
        ('CI-0115', 'Ensamblador', 4, 3), ('OPT-', 'Optativa', 3, 3),
        ('CI-0200', 'Electiva', 3, None)])
    support.set_requisites(app, 1, { 'CI-0113': ('CI-0112', ''),
        'CI-0114': ('CI-0113', 'CI-0115') })
    support.add_plan_student(app, 1, 'B1', 'Stu', user=student)
    return { 'unit': unit_id, 'student': student, 'offers': {} }

def take(school: dict, year: int, code: str, grade: float | None, **fields) -> int:
    """ Enroll the student in a section of the course in the first term of the year, which ended
    unless it is the one of today, with a grade, or none, and return its id """
    offers = school['offers']
    if year not in offers:
        offers[year] = support.add_offer(app, 1, year=year, term='I')
    dates = ({ 'start_date': TODAY - DAY, 'end_date': TODAY + 60 * DAY } if year == TODAY.year
        else { 'start_date': datetime.date(year, 3, 1), 'end_date': datetime.date(year, 7, 1) })
    section_id = support.add_offered_section(app, offers[year], code, **{ **dates, **fields })
    support.add_course_grade(app, school['student'], section_id, grade)
    return section_id

def boxes(page) -> dict:
    """ Return the boxes of the courses of the plan in the home page, as {code: [(tab, or None,
    state, title)]}, with a box for each time that the student took the course """
    text = page.text.partition('student_plan ')[2].partition('</ol>')[0]
    found = {}
    for course in re.split(r'<li class="?course"? ', text)[1:]:
        tabs = re.findall(r'role="?tab"? [^>]*>([^<]*)<', course)
        titles = re.findall(r'<div class="?box"?[^>]*?(?: data-state="?(\w+)"?)? '
            r'title="([^"]*)"', course)
        code = re.search(r'class="?code"?>([^<]*)<', course)[1]
        assert not tabs or len(tabs) == len(titles)
        found[code] = [(tab, state, html.unescape(title))
            for tab, (state, title) in zip(tabs or [None], titles)]
    return found

def states(client) -> dict:
    """ Return the states of the courses of the plan in the home page, the last one of each """
    return { code: found[-1][1] for code, found in boxes(client.get('/')).items() }

# States -------------------------------------------------------------------------------------------

def test_states_of_the_courses(client, school):
    """ A course that the student did not take tells whether they have its requisites, and the
    others the state of the last time. Only a passed course gives a requisite """
    client.login(school['student'])
    assert states(client) == { 'CI-0112': 'ready', 'CI-0113': 'locked', 'CI-0114': 'locked',
        'CI-0115': 'ready', 'OPT-': '', 'CI-0200': 'ready' }
    current = take(school, TODAY.year, 'CI-0112', 100)
    assert (states(client)['CI-0112'], states(client)['CI-0113']) == ('current', 'locked')
    with app.app_context():
        db.session.get(CourseSection, current).end_date = TODAY - DAY
        db.session.commit()
    assert (states(client)['CI-0112'], states(client)['CI-0113']) == ('passed', 'ready')
    assert 'You passed 4 of 19 credits' in client.get('/').text

@pytest.mark.parametrize('grade, state, following', [(67.5, 'passed', 'ready'),
    (67.49, 'failed', 'locked'), (None, 'ungraded', 'locked')])
def test_finished_courses(client, school, grade, state, following):
    """ A finished course is passed from 67.5, and one without a grade is not failed """
    take(school, 2020, 'CI-0112', grade)
    client.login(school['student'])
    assert states(client)['CI-0112'] == state and states(client)['CI-0113'] == following

@pytest.mark.parametrize('requisites, corequisites, state, lacking', [
    ('CI-0112', '', 'ready', None), ('CI-0112, CI-0113', '', 'locked', 'CI-0113'),
    ('CI-0113 | CI-0112', '', 'ready', None), ('CI-0113 & CI-0112', '', 'locked', 'CI-0113'),
    ('CI-0115 | CI-0200', '', 'locked', 'CI-0115, CI-0200'),
    # Neither the courses that the plan does not have nor its slots are the fault of the student
    ('MA-1001', '', 'ready', None), ('OPT-', '', 'ready', None),
    # A corequisite may be taken at once, unless its own requisites lack
    ('', 'CI-0115', 'ready', None), ('', 'CI-0113', 'ready', None),
    ('CI-0200', 'CI-0200', 'locked', 'CI-0200')])
def test_requisites(client, school, requisites, corequisites, state, lacking): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ The box of a course names the requisites that the student lacks, who passed CI-0112 """
    take(school, 2020, 'CI-0112', 80)
    support.set_requisites(app, 1, { 'CI-0114': (requisites, corequisites) })
    client.login(school['student'])
    [(_, shown, title)] = boxes(client.get('/'))['CI-0114']
    assert shown == state
    assert ('You lack: ' in title) == bool(lacking)
    assert not lacking or title.startswith(f'You lack: {lacking} · Estructuras')

def test_corequisite_without_its_requisites(client, school):
    """ A corequisite that the student may not take yet is one that they lack """
    support.set_requisites(app, 1, { 'CI-0113': ('CI-0112', ''), 'CI-0114': ('', 'CI-0113') })
    client.login(school['student'])
    [(_, state, title)] = boxes(client.get('/'))['CI-0114']
    assert state == 'locked' and title.startswith('You lack: CI-0113 ·')

def test_requisite_of_another_plan(client, school):
    """ A failed course that only another plan has is a requisite that the student lacks """
    support.add_degree(app, school['unit'], code='4208', plans=[{ 'code': '09',
        'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('MA-1001', 'Cálculo', 3, 1)])
    support.set_requisites(app, 1, { 'CI-0115': ('MA-1001', '') })
    client.login(school['student'])
    assert states(client)['CI-0115'] == 'ready'
    school['offers'][2020] = support.add_offer(app, 2, year=2020, term='I')
    take(school, 2020, 'MA-1001', 40)
    assert states(client)['CI-0115'] == 'locked'

# Attempts -----------------------------------------------------------------------------------------

def test_times_that_the_course_was_taken(client, school):
    """ A course has a tab for each time that the student took it, from the first one to the last,
    with its grade, but the sections that they withdrew from. They enter the last one """
    client.login(school['student'])
    for year, grade in ((2021, 60.125), (2020, 30), (2022, 88)):
        section_id = take(school, year, 'CI-0112', grade)
    page = client.get('/')
    assert [(tab, state) for tab, state, _ in boxes(page)['CI-0112']] == [('20a', 'failed'),
        ('21a', 'failed'), ('22a', 'passed')]
    assert boxes(page)['CI-0112'][1][2].startswith(
        'Failed course · Section 2021a00001 · Grade: 60.13 · Programación I')
    panel = page.text.partition('student_plan ')[2].partition('enrolled_courses')[0]
    assert panel.count('class="enter"') + panel.count('class=enter') == 1
    assert '/course/CI0112' in panel
    with app.app_context():
        db.session.execute(db.update(Enrollment).where(Enrollment.section_id == section_id)
            .values(withdrawn_at=now()))
        db.session.commit()
    assert [tab for tab, *_ in boxes(client.get('/'))['CI-0112']] == ['20a', '21a']

def test_two_sections_at_once(client, school, course_repo):
    """ Who takes an indefinite section and the one of a term at once enters each one from its tab,
    and the page of the course shows that one from then on """
    assert course_repo
    for fields in (support.OPEN_SECTION, support.TERM_SECTION):
        support.enroll(app, school['student'], support.add_section(app,
            **{ **fields, 'unit_ids': [school['unit']] }))
    client.login(school['student'])
    page = client.get('/')
    assert [(tab, state) for tab, state, _ in boxes(page)['CI-0112']] == [('900', 'current'),
        ('26a', 'current')]
    panel = page.text.partition('student_plan ')[2].partition('</ol>')[0]
    assert panel.count('/course/CI0112') == 1 and '/section/1/enter' in panel
    assert client.post('/section/1/enter').location.endswith('/course/CI0112')
    assert '/section/2/enter' in client.get('/').text.partition('</ol>')[0]

# Schedule -----------------------------------------------------------------------------------------

def schedule(client) -> dict | None:
    """ Return the data of the schedule of the plan 1 in the home page, or None without it """
    found = re.search(r"data-schedule='([^']*)'", client.get('/').text)
    return found and json.loads(html.unescape(found[1]))

def term_courses(data: dict) -> dict:
    """ Return the codes of the courses of each term of the schedule, as {name: [codes]} """
    codes = { attempt['id']: attempt['code'] for attempt in data['attempts'] }
    return { term['name']: [codes[id_] for id_ in term['attempts']] for term in data['terms'] }

def shown_name(data: dict) -> str:
    """ Return the name of the term that the schedule shows at first """
    return data['terms'][data['shown']]['name']

def test_schedule_of_the_terms(client, school, make_user):
    """ The schedule has the lessons of each term where the student took courses, also the ones that
    their plan does not have, and starts with the current one. Only the professors with a public
    name show, and the sections that the student withdrew from do not """
    client.login(school['student'])
    assert schedule(client) is None
    support.add_degree(app, school['unit'], code='4208', plans=[{ 'code': '09',
        'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('MA-1001', 'Cálculo', 3, 1)])
    ana = make_user('ana', roles=['professor'], fullname='Ana Mora')
    nameless = make_user('nameless', roles=['professor'], fullname='')
    failed = take(school, 2020, 'CI-0112', 30, schedule='L 7-8:50')
    current = take(school, TODAY.year, 'CI-0112', None, schedule='K-V 9-10:50', number=2,
        room='Lab 1', professors=(ana, nameless))
    school['offers'][TODAY.year] = support.add_offer(app, 2, year=TODAY.year, term='I')
    take(school, TODAY.year, 'MA-1001', None)
    withdrawn = take(school, 2020, 'CI-0113', None, schedule='L 9-11')
    with app.app_context():
        db.session.execute(db.update(Enrollment).where(Enrollment.section_id == withdrawn)
            .values(withdrawn_at=now()))
        db.session.commit()
    data = schedule(client)
    assert term_courses(data) == { '2020-I': ['CI-0112'],
        f'{TODAY.year}-I': ['CI-0112', 'MA-1001'] }
    assert shown_name(data) == f'{TODAY.year}-I'
    attempts = { attempt['id']: attempt for attempt in data['attempts'] }
    assert attempts[f'section_{current}'] == { 'id': f'section_{current}', 'code': 'CI-0112',
        'number': '002', 'details': 'Ana Mora · Lab 1 · In person', 'state': 'current',
        'state_name': 'Course in progress', 'lessons': [[2, 540, 650], [5, 540, 650]] }
    assert attempts[f'section_{failed}']['state'] == 'failed'
    # The tabs of the course have the ids of the schedule
    assert re.findall(r'data-attempt="?(\w+)', client.get('/').text) == [f'section_{failed}',
        f'section_{current}']

@pytest.mark.parametrize('periods, shown', [
    # The last one in progress, though another one follows
    ([(-400, -300), (-20, 20), (30, 90)], '2002-I'),
    # Between two terms, the next one, or else the last one
    ([(-400, -300), (-200, -100), (30, 90), (200, 300)], '2003-I'),
    ([(-400, -300), (-200, -100)], '2002-I')])
def test_term_that_shows_at_first(client, school, periods, shown):
    """ The schedule starts with the term that the student takes now, or the nearest one """
    for year, (start, end) in enumerate(periods, 2001):
        take(school, year, 'CI-0112', None, start_date=TODAY + start * DAY,
            end_date=TODAY + end * DAY)
    client.login(school['student'])
    assert shown_name(schedule(client)) == shown

def test_sections_without_a_term(client, school):
    """ An annual section is in the terms that share days with it, or else in its year. It does not
    make current a term that ended """
    dates = { 'start_date': datetime.date(2021, 3, 1), 'end_date': datetime.date(2021, 11, 30) }
    take(school, 2021, 'CI-0112', 80, term='', **dates)
    client.login(school['student'])
    assert term_courses(schedule(client)) == { '2021': ['CI-0112'] }
    take(school, 2021, 'CI-0113', 80)
    take(school, 2021, 'CI-0114', 80, term='II', start_date=datetime.date(2021, 8, 1),
        end_date=datetime.date(2021, 11, 30))
    take(school, 2022, 'CI-0115', 80)
    assert term_courses(schedule(client)) == { '2021-I': ['CI-0113', 'CI-0112'],
        '2021-II': ['CI-0114', 'CI-0112'], '2022-I': ['CI-0115'] }

def test_schedule_of_a_deleted_section(client, school):
    """ A deleted section stays in its term, without lessons, which its grade does not keep """
    section_id = take(school, 2020, 'CI-0112', 80, schedule='L 7-8:50')
    with app.app_context():
        db.session.delete(db.session.get(CourseSection, section_id))
        db.session.commit()
    client.login(school['student'])
    data = schedule(client)
    assert term_courses(data) == { '2020-I': ['CI-0112'] }
    [attempt] = data['attempts']
    assert (attempt['number'], attempt['lessons'], attempt['state']) == ('001', [], 'passed')

def test_queries_do_not_grow_with_the_sections(client, school, make_user):
    """ The schedule loads the lessons and professors of all the sections at once """
    professors = [make_user(f'professor{number}', roles=['professor'], fullname=f'P {number}')
        for number in range(3)]
    client.login(school['student'])
    take(school, 2015, 'CI-0112', 30, schedule='L 7-9', professors=professors[:1])
    schedule(client) # The first request may load what the worker keeps
    few = support.count_queries(app, lambda: schedule(client))
    for year, professor in zip((2016, 2017), professors[1:]):
        take(school, year, 'CI-0112', 30, schedule='L 7-9', professors=(professor,))
    assert few and support.count_queries(app, lambda: schedule(client)) == few

# Free courses -------------------------------------------------------------------------------------

def test_free_courses(client, school, make_user):
    """ The free courses have a list of their own, with the ones where the user is enrolled and
    then the ones where they may enroll, and their buttons go back to it """
    support.add_degree(app, school['unit'], code='99', level='free', title='Cursos libres',
        plans=[{ 'code': '01', 'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('PY-1', 'Python', 0, 1), ('GO-1', 'Go', 0, 1)])
    offer_id = support.add_offer(app, 2, year=0, term='', duration='indefinite')
    for code in ('PY-1', 'GO-1'):
        support.add_offered_section(app, offer_id, code, number=999, self_enroll=True,
            start_date=TODAY - DAY)
    with app.app_context():
        db.session.execute(db.update(CourseSection).values(configured=True))
        db.session.commit()
    take(school, TODAY.year, 'CI-0112', None)
    for user, enrolled in ((school['student'], 1), (make_user('visitor'), 0)):
        client.login(user)
        lists = support.course_lists(client.get('/'))
        assert lists['free_courses'].count('/enroll') == 2 and not lists['available_courses']
        assert client.post('/section/1/enroll').location.endswith('/#free_courses')
        lists = support.course_lists(client.get('/'))
        assert lists['free_courses'].count('/enroll') == 1 and 'PY1' in lists['free_courses']
        assert lists['free_courses'].index('PY1') < lists['free_courses'].index('GO1')
        assert 'PY1' not in lists['enrolled_courses']
        assert ('CI0112' in lists['enrolled_courses']) == bool(enrolled)
        assert ('any course of a degree' in lists['enrolled_courses']) != bool(enrolled)
        assert client.post('/section/1/leave').location.endswith('/#free_courses')
        assert support.course_lists(client.get('/'))['free_courses'].count('/enroll') == 2

# Emphases -----------------------------------------------------------------------------------------

def test_emphases(client, school):
    """ The page shows the common courses, or the emphasis with most courses that the student took,
    or the one of the URL """
    networks = support.add_emphasis(app, 1, 'Redes', ('CI-0113',))
    support.add_emphasis(app, 1, 'Software', ('CI-0115',))
    client.login(school['student'])
    assert not { 'CI-0113', 'CI-0115' } & states(client).keys()
    take(school, 2020, 'CI-0113', 80)
    assert 'CI-0113' in states(client) and 'CI-0115' not in states(client)
    assert 'CI-0113' not in boxes(client.get('/?emphasis=0'))
    assert 'CI-0115' in boxes(client.get(f'/?emphasis={networks + 1}'))
    for unknown in ('99', 'x', str(2**70)):
        assert 'CI-0113' in boxes(client.get(f'/?emphasis={unknown}')), unknown

# Privacy ------------------------------------------------------------------------------------------

def test_who_sees_the_plans(client, school, make_user, admin):
    """ Each user sees only their own plans, with their own grades, and not the ones in
    preparation, which only the unit sees """
    take(school, 2020, 'CI-0112', 91.875)
    other = make_user('other')
    support.add_plan_student(app, 1, 'B2', 'Other', user=other)
    client.login(other)
    assert states(client)['CI-0112'] == 'ready' and '91.88' not in client.get('/').text
    for user in (make_user('visitor'), admin):
        client.login(user)
        assert 'student_plan' not in client.get('/').text
    client.login(school['student'])
    page = client.get('/').text
    # The student finds out who else sees them (#255)
    assert '91.88' in page and 'Who heads Escuela de Computación (ECCI) sees' in page
    with app.app_context():
        StudyPlan.find(1).start_year = None
        db.session.commit()
    assert 'student_plan' not in client.get('/').text

def test_selected_tab(client, school):
    """ The tab of the first plan is selected for a student, who may have several, and a plan
    without courses says it """
    support.add_degree(app, school['unit'], code='4208', title='Matemática',
        plans=[{ 'code': '09', 'start_year': 2017 }])
    support.add_plan_student(app, 2, 'B1', 'Stu', user=school['student'])
    client.login(school['student'])
    page = client.get('/').text
    tabs = re.findall(r'id="?(\w+)_tab"? role="?tab"? [^>]*aria-selected="?(\w+)', page)
    assert tabs[:3] == [('plan_1', 'true'), ('plan_2', 'false'), ('enrolled_courses', 'false')]
    assert 'The study plan has no courses yet.' in page
