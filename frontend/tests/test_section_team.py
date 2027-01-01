""" The settings that the sections of a teaching team share (#176): who coordinates a course changes
them, with the repo and its version, in all the sections of the term or in none; the professors of
each section only see them, and change its password; what the coordinator confirms first, by groups
of sections; what they see of the sections that they do not teach; and the new sections of the team.
Their assessment is in test_team_assessment.py, and who names the coordinator in
test_teaching_teams.py. See "Settings of a team" in design/readme.adoc """
import datetime
import html
import re
import threading

import pytest

import conftest
import support
from test_material_dates import DATES, commit_dates
from test_pages import check_page
from test_section_repository import renamed_files
from courses import section_update
from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
from courses.section_team import lock_teams
from db import db
from offers.plan_offer import PlanOffer
from units.academic_unit import AcademicUnit
from users import Progress, User

app = conftest.app
YEAR = support.NEXT_YEAR
START, LATER = datetime.date(YEAR, 3, 8), datetime.date(YEAR, 3, 22)
# The form of the settings, without what the unit decides, nor the password
FORM = { 'duration': 'semester', 'weeks': '17', 'start_date': f'{YEAR}-03-15',
    'end_date': f'{YEAR}-07-17', 'archive_date': '', 'modality': 'regular', 'self_enroll': 'y',
    'cost': '20', 'currency': 'USD', 'course_id': '1', 'share_period': 'y', 'save': 'Save' }
TEAM_CODE = f'UCR-CI0112-{YEAR}a'

@pytest.fixture(name='people')
def fixture_people(make_user, professor, course_repo) -> dict:
    """ The sections of support.add_team_sections(), 1 of ann, and 2 and 3 of bob, and the section
    4, of CI-0113, of ann. prof coordinates CI-0112, teaches none of them, and has the repo course
    1. Return the professors, and a student of the section 1 """
    assert course_repo
    people = { 'prof': professor, 'student': make_user('student', fullname='Sam Student'),
        **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
            for name in ('ann', 'bob') } }
    support.add_team_sections(app, professor, people['ann'], people['bob'])
    support.add_offered_section(app, 1, 'CI-0113', [people['ann']])
    support.enroll(app, people['student'], 1)
    return people

@pytest.fixture(name='coordinator')
def fixture_coordinator(client, people):
    """ The coordinator logged in """
    client.login(people['prof'])
    return client

@pytest.fixture(name='configured')
def fixture_configured(coordinator):
    """ The coordinator logged in, once they configured the sections 1 and 2 with their repo. The
    section 3 has it too, but not its period """
    assert save(coordinator).status_code == 302
    return coordinator

def save(client, section_id: int = 1, **fields):
    """ Send the form of the settings of a section, without the fields that are None """
    data = { name: value for name, value in { **FORM, **fields }.items() if value is not None }
    return client.post(f'/section/{section_id}', data=data)

def stored(*names) -> list:
    """ Return the values of the given names of the sections (support.section_values()) """
    return support.section_values(app, *names)

def change_sections(section_ids: tuple, **fields):
    """ Change the fields of the sections of the given ids in the database """
    with app.app_context():
        for section_id in section_ids:
            section = db.session.get(CourseSection, section_id)
            for name, value in fields.items():
                setattr(section, name, value)
        db.session.commit()

def add_grade(user, section_id: int, evaluation: str = 'sum', course: str = 'CI0112'):
    """ Store a grade of the student in a problem of the section """
    with app.app_context():
        db.session.add(Progress(user_id=user.id, course=course,
            section_code=f'{YEAR}a{section_id:05d}', evaluation=evaluation, grade=80))
        db.session.commit()

def text(response) -> str:
    """ Return the texts of the main part of the page, without elements """
    page = response.text[response.text.index('<main'):response.text.index('</main>')]
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]*>', ' ', page)))

def effects(response) -> list:
    """ Return the numbers of the sections of each group of a page that confirms a change """
    return re.findall(r'<h3 class="?section_numbers"?>(.*?)</h3>', response.text)

# Settings -----------------------------------------------------------------------------------------

def test_coordinator_changes_all(coordinator, log_events):
    """ The form of a section saves the settings and the repo in all the sections of the course in
    the term, and its period in the ones that had the same one: the third one keeps its dates, and
    waits for the coordinator to confirm them. The other courses do not change """
    response = save(coordinator)
    assert response.status_code == 302
    assert response.location.endswith('/#coordinated_courses')
    assert 'Sections 001, 002, 003 of CI0112 saved.' in coordinator.get('/').text
    assert stored('course_id', 'cost', 'configured', 'weeks', 'start_date') == [
        *[(1, 20, True, 17, datetime.date(YEAR, 3, 15))] * 2, (1, 20, False, 16, LATER),
        (None, 0, False, 16, START)]
    with app.app_context():
        assert { section.commit for section in db.session.scalars(db.select(CourseSection)
            .where(CourseSection.course_id == 1)) } == { db.session.get(RepoCourse, 1).commit }
    events = log_events('section_edit')
    assert [event['data']['section_id'] for event in events] == [1, 2, 3]
    assert { event['data']['team_code'] for event in events } == { TEAM_CODE }
    assert 'start_date' in events[1]['data']['changes']
    assert 'start_date' not in events[2]['data']['changes']
    # Later, the third one gets only its own dates
    assert save(coordinator, 3, start_date=str(LATER), end_date='').status_code == 302
    assert stored('configured', 'start_date')[1:3] == [(True, datetime.date(YEAR, 3, 15)),
        (True, LATER)]

def test_period_of_one_section(coordinator):
    """ Without the box, the other sections keep their periods, and the rest changes in all """
    page = text(coordinator.get('/section/1'))
    assert 'Also change the period of section 002, which has the same one' in page
    assert save(coordinator, share_period=None).status_code == 302
    assert stored('configured', 'cost')[:3] == [(True, 20), (False, 20), (False, 20)]
    # The sections 1 and 2 are not equal anymore
    assert 'Also change the period' not in text(coordinator.get('/section/1'))

def test_offer_in_preparation(coordinator, people):
    """ The sections of an offer that is not published yet get the settings too, and nobody is told
    that it has them """
    support.add_degree(app, 2, plans=[{ 'code': '02', 'start_year': 2020 }], code='4208')
    support.add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, 1)])
    support.add_offer(app, 2, is_published=False, year=YEAR, start_date=START, weeks=16)
    section_id = support.add_offered_section(app, 2, 'CI-0112', [people['ann']], number=9)
    assert '009' not in text(coordinator.get('/section/1'))
    assert save(coordinator).status_code == 302
    home = coordinator.get('/')
    # Only its texts: the random tokens of the page may have any digits
    assert '009' not in text(home) and f'/section/{section_id}' not in home.text
    assert stored('course_id', 'cost', 'configured')[section_id - 1] == (1, 20, False)

def test_professors_only_see_the_settings(configured, people, log_events):
    """ The professor of a section sees the settings without changing them, whatever they send, but
    the password, which is only of their section, and nobody logs. The sections of the careers have
    none, so they change nothing """
    assert log_events('section_edit')
    configured.login(people['ann'])
    page = configured.get('/section/1')
    assert 'coordinates CI0112' in text(page)
    assert not re.search(r'name="?(save|self_enroll|password)\b', page.text)
    before = stored('cost', 'self_enroll', 'password')
    assert save(configured, cost='9', self_enroll='y', password='secret').status_code == 302
    assert stored('cost', 'self_enroll', 'password') == before
    support.open_team_sections(app)
    page = configured.get('/section/1')
    assert 'coordinates CI0112' in text(page) and 'password' in page.text
    assert re.search(r'<select(?=[^>]* disabled)[^>]* id="?course_id\b', page.text)
    assert 'name=share_period' not in page.text.replace('"', '')
    before = stored('course_id', 'cost', 'weeks', 'start_date', 'configured')
    response = save(configured, cost='0', weeks='3', start_date='2030-01-01', course_id='',
        self_enroll=None, password='secret')
    assert response.status_code == 302 and response.location.endswith('/#taught_courses')
    assert stored('course_id', 'cost', 'weeks', 'start_date', 'configured') == before
    assert stored('password') == ['secret', None, None, None]
    event = log_events('section_edit')[-1]
    assert event['data'] == { 'section_id': 1, 'changes': { 'password': [False, True] } }

def test_professors_neither_update_nor_archive(configured, people, course_repo):
    """ The professor of a coordinated section neither updates nor archives it, nor sees how """
    course_repo.commit({ 'readme.md': 'New' })
    commits = stored('commit')
    configured.login(people['ann'])
    home = support.course_lists(configured.get('/'))
    assert not home['coordinated_courses']
    row = home['taught_courses'][home['taught_courses'].index('/section/1'):]
    row = row[:row.index('</tr>')]
    assert '/section/1/update' not in row and '/section/1/delete' not in row
    assert '/section/1/update' not in configured.get('/section/1').text
    # The other course of ann, which nobody coordinates
    assert '/section/4/delete' in home['taught_courses']
    assert configured.post('/section/1/update').status_code == 403
    assert configured.get('/section/1/delete').status_code == 403
    assert configured.post('/section/1/archive').status_code == 403
    assert stored('commit') == commits and stored('archive_date')[0] is None

def test_coordinator_archives_one_section(configured, log_events):
    """ The coordinator archives a section, and the others stay open """
    assert configured.get('/section/2/delete').status_code == 200
    assert configured.post('/section/2/archive').status_code == 302
    assert [date is None for date in stored('archive_date')] == [True, False, True, True]
    assert log_events('section_edit')[-1]['data']['team_code'] == TEAM_CODE
    assert configured.post('/section/2/delete').status_code == 403

# Who coordinates ----------------------------------------------------------------------------------

def test_coordinator_sees_no_students(configured, people):
    """ Who coordinates a section without teaching it only sees its settings and its assessment:
    neither its password, nor its students, nor their grades, in any page of the section """
    support.open_team_sections(app)
    change_sections((1,), password='secret')
    page = check_page(configured, '/section/1')
    for hidden in ('secret', 'name="password"', 'name=password', 'Sam Student', 'student@',
            'students_tab', 'exercises_tab', 'id="assistants"', 'id=assistants'):
        assert hidden not in page.text, hidden
    assert 'settings_tab' in page.text and 'Ann Mora' in page.text
    # A password that the page does not have is not stored
    assert save(configured, password='other').status_code == 302
    assert stored('password')[0] == 'secret'
    student = people['student'].id
    for url in (f'/section/1/student/{student}', '/section/1/signatures',
            f'/section/1/student/{student}/problem/sum'):
        assert configured.get(url).status_code == 403, url
    for url in ('/section/1/deadline', '/section/1/assistant', '/section/1/students',
            f'/section/1/student/{student}/task/1/1'):
        assert configured.post(url).status_code in (403, 404), url
    assert stored('password')[0] == 'secret'

def test_coordinator_who_teaches(configured, people):
    """ Who coordinates the course and teaches a section has its whole page, with its password """
    support.add_team(app, 'CI-0112', people['ann'])
    support.open_team_sections(app)
    configured.login(people['ann'])
    change_sections((1, 2), password='secret')
    page = check_page(configured, '/section/1')
    assert 'secret' in page.text and 'Sam Student' in html.unescape(page.text)
    assert 'secret' not in check_page(configured, '/section/2').text
    assert save(configured, cost='30', password='new').status_code == 302
    assert stored('cost', 'password')[:3] == [(30, 'new'), (30, 'secret'), (30, None)]

def test_others_see_nothing(client, people):
    """ Who neither teaches the section nor coordinates its course does not open its page """
    client.login(people['bob'])
    assert client.get('/section/1').status_code == 403
    assert save(client).status_code == 403
    client.login(people['student'])
    assert client.get('/section/1').status_code == 403
    assert not support.course_lists(client.get('/'))['coordinated_courses']

def test_list_of_coordinated_courses(configured, people):
    """ The home page of the coordinator has the sections of the course with their professors, and
    the ones that wait for their settings. They still see the ones of the terms that they
    coordinated, but not the ones of who replaced them in the same term """
    page = check_page(configured, '/')
    card = html.unescape(support.course_lists(page)['coordinated_courses'])
    assert support.cells(page, 'professors') == ['Ann Mora', 'Bob Mora', 'Bob Mora']
    assert '1 section to configure' in card and '/section/4' not in card
    assert '/section/1/delete' in card
    support.add_team(app, 'CI-0112', people['bob'])
    assert not support.course_lists(configured.get('/'))['coordinated_courses']
    assert configured.get('/section/1').status_code == 403
    configured.login(people['bob'])
    assert '/section/1' in support.course_lists(configured.get('/'))['coordinated_courses']
    # Another term has its own coordinator
    support.add_team(app, 'CI-0112', people['prof'], term='II')
    assert configured.get('/section/1').status_code == 200

def test_card_without_images(coordinator, people, make_repo):
    """ The card of a course that the coordinator does not see has no link to it, nor its images,
    which they cannot load """
    repo = make_repo(people['bob'], support.SAMPLE_FILES, 'private')
    change_sections((1, 2, 3), course_id=2, commit=repo.head())
    card = support.course_lists(check_page(coordinator, '/'))['coordinated_courses']
    assert '/section/1' in card and '/course/CI0112' not in card
    assert '/section/2' in check_page(coordinator, '/section/1').text

def test_without_coordinator(configured, people):
    """ If the unit removes the coordinator, or their account is deleted, the professors of each
    section configure it again, alone """
    configured.login(people['ann'])
    support.add_team(app, 'CI-0112', None)
    assert save(configured, cost='5', course_id='1').status_code == 302
    assert stored('cost')[:3] == [5, 20, 20]
    support.add_team(app, 'CI-0112', people['bob'])
    assert save(configured, cost='6').status_code == 302
    assert stored('cost')[:3] == [5, 20, 20]
    with app.app_context():
        db.session.delete(db.session.get(User, people['bob'].id))
        db.session.commit()
    assert save(configured, cost='6').status_code == 302
    assert stored('cost')[:3] == [6, 20, 20]

# Repository ---------------------------------------------------------------------------------------

def test_repo_of_a_colleague_stays_in_their_section(coordinator, people, make_repo):
    """ The repo that a professor chose for their section before the course had a coordinator does
    not reach the others until the coordinator chooses one of their own, which all of them show """
    repo = make_repo(people['bob'], support.SAMPLE_FILES, 'private')
    change_sections((2,), course_id=2, commit=repo.head(), configured=True)
    page = text(coordinator.get('/section/2'))
    assert 'keep it until you choose one of yours here: 001, 003' in page
    assert save(coordinator, 2, course_id='2').status_code == 302
    assert stored('course_id', 'cost')[:3] == [(None, 20), (2, 20), (None, 20)]
    # The repo of bob is not among the ones that the section 1 may choose
    assert save(coordinator, 1, course_id='2').status_code == 200
    # Without a repo in a section that had none, the others keep theirs
    assert save(coordinator, 1, course_id='').status_code == 302
    assert stored('course_id')[:3] == [None, 2, None]
    assert save(coordinator, 1, course_id='1', confirm='1').status_code == 302
    assert stored('course_id')[:3] == [1, 1, 1]

def test_new_coordinator_keeps_the_repo(configured, people, make_repo):
    """ The next coordinator keeps the repo that the sections show, or changes it for one of
    theirs in all of them """
    support.add_team(app, 'CI-0112', people['bob'])
    make_repo(people['bob'], support.SAMPLE_FILES, 'private')
    configured.login(people['bob'])
    assert save(configured, 2, cost='7').status_code == 302
    assert stored('course_id', 'cost')[:3] == [(1, 7)] * 3
    assert save(configured, 2, course_id='2').status_code == 302
    assert stored('course_id')[:3] == [2, 2, 2]

def test_all_or_none(coordinator, people, make_repo):
    """ A repo that a section cannot show changes none of them, nor their other settings """
    make_repo(people['prof'], renamed_files(name='CI-0112'), 'renamed')
    assert save(coordinator).status_code == 302
    support.enroll(app, people['student'], 2)
    response = save(coordinator, 3, course_id='2', cost='99')
    assert response.status_code == 200
    assert 'This repository names the course CI-0112, and sections 001, 002 have or had' \
        in text(response)
    assert stored('course_id', 'cost')[:3] == [(1, 20)] * 3

# Confirmation -------------------------------------------------------------------------------------

def test_confirm_dates_by_groups(configured, people, course_repo):
    """ The coordinator confirms the dates that change for the students with progress of any
    section, the ones with the same changes together """
    commit_dates(course_repo, DATES)
    with app.app_context():
        commit = db.session.get(RepoCourse, 1).commit
    change_sections((1, 2, 3), commit=commit)
    support.enroll(app, people['student'], 2)
    add_grade(people['student'], 1)
    add_grade(people['student'], 2)
    before = stored('start_date', 'cost')
    response = save(configured, start_date=f'{YEAR}-03-29', cost='9')
    assert response.status_code == 200 and stored('start_date', 'cost') == before
    assert effects(response) == ['Sections 001, 002'], text(response)
    # The confirmation sends the form again, with the box of the period
    assert re.search(r'name="?share_period"?', response.text)
    # Only the period of the section 2
    assert effects(save(configured, 2, start_date=f'{YEAR}-03-29', share_period=None)) == \
        ['Section 002']
    assert save(configured, start_date=f'{YEAR}-03-29', cost='9', confirm='1').status_code == 302
    assert stored('start_date', 'cost')[:3] == [(datetime.date(YEAR, 3, 29), 9)] * 2 + [(LATER, 9)]

def test_confirm_lost_grades(configured, people, make_repo):
    """ A repo without what the students of another section solved asks first, and tells which
    section it is """
    contents = support.SAMPLE_CATALOG['progra1']['contents'][0]
    make_repo(people['prof'], renamed_files(contents=[{ **contents,
        'contents': contents['contents'][1:] }]), 'short')
    support.enroll(app, people['student'], 2)
    add_grade(people['student'], 2)
    response = save(configured, course_id='2')
    assert response.status_code == 200 and effects(response) == ['Section 002'], text(response)
    assert 'Sum of two numbers' in text(response)
    assert stored('course_id')[:3] == [1, 1, 1]
    assert save(configured, course_id='2', confirm='1').status_code == 302
    assert stored('course_id')[:3] == [2, 2, 2]

# Update -------------------------------------------------------------------------------------------

def test_update_all(configured, course_repo, log_events):
    """ The coordinator updates from any section all the ones with the same repo, at once, and the
    clone releases the commit that none of them shows """
    old = stored('commit')[0]
    assert course_repo.section_commits() == [old]
    new = course_repo.commit({ 'readme.md': 'New' })
    page = html.unescape(configured.get('/').text)
    assert f'Update the 3 sections of CI0112 that you coordinate in {YEAR}-I' in page
    assert 'Update the 3 sections' in html.unescape(configured.get('/section/2').text)
    response = configured.post('/section/2/update', data={ 'return_to': 'section' })
    assert response.status_code == 302 and response.location.endswith('/section/2')
    assert stored('commit') == [new, new, new, None]
    assert course_repo.section_commits() == [new]
    assert [(event['data']['section_id'], event['data']['commit'], event['data']['team_code'])
        for event in log_events('section_update')] == [(number, [old, new], TEAM_CODE)
        for number in (1, 2, 3)]

def test_confirm_update_by_groups(configured, people, course_repo, monkeypatch):
    """ The update asks first about the sections whose dates it changes, each group with its own
    dates, all of them at the same moment, since they tell how long is left, and none of them
    changes meanwhile """
    moments, dates_of = set(), section_update.CourseDates
    monkeypatch.setattr(section_update, 'CourseDates', lambda course, section, now:
        moments.add(now) or dates_of(course, section, now))
    commits = stored('commit')
    commit_dates(course_repo, DATES)
    add_grade(people['student'], 1)
    response = configured.post('/section/1/update')
    assert response.status_code == 200 and stored('commit') == commits
    assert effects(response) == ['Sections 001, 002', 'Section 003'], text(response)
    assert len(moments) == 1
    response = configured.post('/section/1/update', data={ 'confirm': '1' })
    assert response.status_code == 302 and response.location.endswith('/#coordinated_courses')
    assert len(set(stored('commit')[:3])) == 1 and stored('commit')[0] != commits[0]

# New sections -------------------------------------------------------------------------------------

def test_new_section_joins_the_team(configured, people):
    """ A section that the unit adds later takes the settings and the repo of the others, and waits
    only for the coordinator to confirm its period """
    with app.app_context():
        offer = PlanOffer.find(1)
        AcademicUnit.find(offer.unit.id).head_id = people['prof'].id
        db.session.commit()
    course_id = support.institution_course_id(app, 'CI-0112')
    response = configured.post(f'/admin/offers/1/courses/{course_id}/sections/new', data={
        'number': '005', 'virtuality': 'low', 'schedule': '', 'room': '', 'in_team': 'y',
        'professor_ids': [people['ann'].id] })
    assert response.status_code == 200, response.text
    assert stored('number', 'course_id', 'cost', 'configured', 'password', 'start_date')[-1] == \
        (5, 1, 20, False, None, START)
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection).filter_by(number=5)).one()
        assert section.commit == section.course.commit
        assert section.assessment_scheme.id != CourseSection.find(1).assessment_scheme.id
    assert '1 section to configure' not in configured.get('/').text
    assert '2 sections to configure' in configured.get('/').text

def test_requests_wait_for_each_other(configured, people):
    """ Two changes of the settings of the sections of a team, from different ones, are one after
    the other, so the sections never have settings of both """
    answers = []
    course_id = support.institution_course_id(app, 'CI-0112')
    with app.app_context():
        lock_teams([course_id], PlanOffer.find(1))
        change = threading.Thread(target=lambda: answers.append(save(configured, 2, cost='8')))
        change.start()
        change.join(0.5)
        assert change.is_alive()
        db.session.rollback()
        change.join(10)
        assert not change.is_alive()
    assert answers[0].status_code == 302 and stored('cost')[:3] == [8, 8, 8]
    assert people
