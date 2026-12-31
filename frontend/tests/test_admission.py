""" Who enrolls by themselves in the open sections (#260): the students of a study plan in its
courses, the students of the institution in the complementary courses, and everybody in the free
ones, the warning of the requisites that they lack, and the settings of the sections whose students
the plans tell. The sections that are reserved for some careers are in test_reserved_sections.py.
See "Enrollment by study plan" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from test_free_degree import plain_text
from test_pages import check_page
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import now
from courses.section_audience import OPEN_LISTS
from db import db
from degrees.degree import DEGREE_LEVELS

app = conftest.app
TODAY = datetime.date.today()
DAY = datetime.timedelta(days=1)
# The sections of the school, by their courses
REGULAR, SECOND, OTHER, COMPLEMENTARY, FREE = 1, 2, 3, 4, 5

def add_open_section(offer_id: int, code: str, **fields) -> int:
    """ Add an open section of the course to the offer, whose settings somebody saved, and return
    its id """
    section_id = support.add_offered_section(app, offer_id, code, **{ 'start_date': TODAY - DAY,
        'end_date': TODAY + 60 * DAY, **fields })
    with app.app_context():
        db.session.get(CourseSection, section_id).configured = True
        db.session.commit()
    return section_id

@pytest.fixture(name='school')
def fixture_school(make_user) -> dict:
    """ ECCI, with an open section of CI-0112 and CI-0113, which needs it, of its career, one of
    MA-1001 of another career, one of the complementary course CO-1, and one of the free course
    PY-1. Return the ids of the unit and of its institution, and the users ann, a student of the
    career, ben, a student of the other one, and zoe, of none """
    unit_id = support.add_school(app)
    support.set_requisites(app, 1, { 'CI-0113': ('CI-0112', '') })
    support.add_degree(app, unit_id, code='2', title='Matemática', plans=[{ 'code': '01',
        'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('MA-1001', 'Cálculo', 4, 1)])
    for plan_id, (level, code, name) in enumerate((('complementary', 'CO-1', 'Oratoria'),
            ('free', 'PY-1', 'Python')), start=3):
        support.add_degree(app, unit_id, code=level[:5], level=level, title=level,
            plans=[{ 'code': '01', 'start_year': 2017 }])
        support.add_plan_courses(app, plan_id, [(code, name, 0, 1)])
    for plan_id in (1, 2, 3, 4):
        support.add_offer(app, plan_id, year=TODAY.year, term='I')
    for offer_id, code in ((1, 'CI-0112'), (1, 'CI-0113'), (2, 'MA-1001'), (3, 'CO-1'),
            (4, 'PY-1')):
        add_open_section(offer_id, code)
    people = { name: make_user(name) for name in ('ann', 'ben', 'zoe') }
    support.add_plan_student(app, 1, 'B1', 'Ann', user=people['ann'])
    support.add_plan_student(app, 2, 'B2', 'Ben', user=people['ben'])
    with app.app_context():
        institution_id = db.session.get(CourseSection, 1).institution_id
    return { **people, 'unit': unit_id, 'institution': institution_id }

def offered(client) -> dict:
    """ Return the ids of the sections with the button that enrolls the user, by the lists of the
    home page that have some """
    return { name: ids for name, text in support.course_lists(check_page(client, '/')).items()
        if (ids := sorted(map(int, re.findall(r'/section/(\d+)/enroll', text)))) }

def enrolled(user) -> list:
    """ Return the ids of the sections where the user is enrolled """
    with app.app_context():
        return list(db.session.scalars(db.select(Enrollment.section_id).where(
            Enrollment.user_id == user.id, Enrollment.is_active()).order_by(Enrollment.section_id)))

# Who enrolls --------------------------------------------------------------------------------------

@pytest.mark.parametrize('name, allowed', [('ann', (REGULAR, SECOND, COMPLEMENTARY, FREE)),
    ('ben', (OTHER, COMPLEMENTARY, FREE)), ('zoe', (FREE,))])
def test_who_enrolls(client, school, log_events, name, allowed):
    """ The home page offers each user only the sections where they may enroll, in the list of their
    kind, and the server refuses the others, whatever they send """
    kinds = { REGULAR: 'regular', SECOND: 'regular', OTHER: 'regular',
        COMPLEMENTARY: 'complementary', FREE: 'free' }
    client.login(school[name])
    lists = offered(client)
    assert sorted(id_ for ids in lists.values() for id_ in ids) == list(allowed)
    assert all(kinds[id_] and OPEN_LISTS[kinds[id_]] == list_name
        for list_name, ids in lists.items() for id_ in ids)
    for section_id in kinds:
        assert client.post(f'/section/{section_id}/enroll').status_code == 302
    assert enrolled(school[name]) == list(allowed)
    failed = log_events('course_enroll_failed')
    assert [event['data']['section_id'] for event in failed] == \
        [section_id for section_id in kinds if section_id not in allowed]
    assert { event['data']['obstacle'] for event in failed } <= { 'not_in_plan', 'not_student' }

@pytest.mark.parametrize('name, section_id, reason', [
    ('zoe', REGULAR, 'CI0112 is not in your study plan'),
    ('zoe', COMPLEMENTARY, 'CO1 is a complementary course, only for the students of its')])
def test_reasons(client, school, name, section_id, reason):
    """ Who cannot enroll reads why, in the home page """
    client.login(school[name])
    response = client.post(f'/section/{section_id}/enroll', follow_redirects=True)
    assert reason in plain_text(response.text)

def test_student_of_two_degrees(client, school):
    """ Who studies two degrees takes the courses of both """
    support.add_plan_student(app, 2, 'B1', 'Ann', user=school['ann'])
    client.login(school['ann'])
    assert offered(client)['available_courses'] == [REGULAR, SECOND, OTHER]

def test_students_of_another_institution(client, school, make_user):
    """ The complementary courses are only for the students of the institution that offers them """
    other_id = support.add_unit(app, 'Universidad Nacional', acronym='UNA')
    unit_id = support.add_unit(app, 'Escuela de Informática', other_id, acronym='EI')
    support.add_degree(app, unit_id, plans=[{ 'code': '01', 'start_year': 2017 }])
    eva = make_user('eva')
    support.add_plan_student(app, 5, 'U1', 'Eva', user=eva)
    client.login(eva)
    assert school and offered(client) == { 'free_courses': [FREE] }

def test_sections_of_professors(client, school, course_repo):
    """ A section that a professor offers by themself does not follow the plans: its settings tell
    who enrolls """
    assert course_repo
    section_id = support.add_section(app, start_date=TODAY - DAY, self_enroll=True)
    client.login(school['zoe'])
    assert offered(client)['available_courses'] == [section_id]
    assert client.post(f'/section/{section_id}/enroll').status_code == 302
    assert enrolled(school['zoe']) == [section_id]

def test_enrolled_students_stay(client, school):
    """ The students whom a professor added stay, though their plan does not have the course. Once
    they withdraw, only the professor may add them again """
    support.enroll(app, school['zoe'], REGULAR)
    client.login(school['zoe'])
    assert 'CI0112' in support.course_lists(client.get('/'))['enrolled_courses']
    with app.app_context():
        db.session.execute(db.update(Enrollment).values(withdrawn_at=now()))
        db.session.commit()
    client.post(f'/section/{REGULAR}/enroll')
    assert not enrolled(school['zoe'])

def test_lists_after_enrolling(client, school):
    """ The complementary courses have both lists in one, and the buttons go back to it """
    client.login(school['ann'])
    for section_id, before, after in ((COMPLEMENTARY, 'complementary_courses',
            'complementary_courses'), (REGULAR, 'available_courses', 'enrolled_courses')):
        assert section_id in offered(client)[before]
        response = client.post(f'/section/{section_id}/enroll')
        assert response.location.endswith(f'/#{after}')
        response = client.post(f'/section/{section_id}/leave')
        assert response.location.endswith(f'/#{after}')

def test_removed_plan_hides_the_course(client, school):
    """ Who is no longer in the plan does not find its courses """
    with app.app_context():
        db.session.execute(db.text('DELETE FROM plan_students'))
        db.session.commit()
    client.login(school['ann'])
    assert 'available_courses' not in offered(client)

# Hidden courses and requisites --------------------------------------------------------------------

@pytest.mark.parametrize('name, note', [
    ('ann', '1 more course has open sections, but it is not in your study plan'),
    ('ben', '2 more courses have open sections, but they are not in your study plan'),
    ('zoe', '3 courses have open sections only for the students of the degrees')])
def test_hidden_courses(client, school, name, note):
    """ The list of the available courses tells how many ones the user does not find, and whom to
    ask, also when it is empty """
    client.login(school[name])
    assert note in plain_text(support.course_lists(client.get('/'))['available_courses'])

def test_professors_miss_no_course(client, school, professor):
    """ A professor who studies nothing has no note, and nobody has one without hidden courses """
    client.login(professor)
    assert school and not support.course_lists(client.get('/'))['available_courses']

def test_lacking_requisites(client, school):
    """ The section of a course whose requisites the student lacks warns them, and lets them
    enroll """
    client.login(school['ann'])
    available = plain_text(support.course_lists(client.get('/'))['available_courses'])
    assert available.count('According to VygOJ, you lack') == 1
    assert 'you lack CI-0112' in available
    assert client.post(f'/section/{SECOND}/enroll').status_code == 302
    assert enrolled(school['ann']) == [SECOND]

# Settings of the sections -------------------------------------------------------------------------

def test_settings_by_plan(client, school, professor):
    """ The professor of a section whose students the plans tell has neither the box nor the
    password of the self-enrollment, and storing them changes nothing. The one of a complementary
    course has both """
    with app.app_context():
        for section_id in (REGULAR, COMPLEMENTARY):
            db.session.get(CourseSection, section_id).professor_ids = [professor.id]
        db.session.commit()
    assert school
    client.login(professor)
    data = { 'duration': 'semester', 'weeks': '16', 'start_date': TODAY.isoformat(),
        'modality': 'regular', 'cost': '0', 'currency': 'USD', 'self_enroll': 'y',
        'password': 'secret', 'save': 'Save' }
    for section_id, stored in ((REGULAR, (False, None)), (COMPLEMENTARY, (True, 'secret'))):
        page = check_page(client, f'/section/{section_id}').text
        has_password = section_id == COMPLEMENTARY
        assert bool(re.search(r'name="?password\b', page)) == has_password
        assert bool(re.search(r'name="?self_enroll\b', page)) == has_password
        assert ('enroll by themselves if their study plan has the course' in html.unescape(page)) \
            != has_password
        assert client.post(f'/section/{section_id}', data=data).status_code == 302
        with app.app_context():
            section = db.session.get(CourseSection, section_id)
            assert (section.self_enroll, section.password) == stored

def test_adopted_section_loses_its_password(client, school, admin, course_repo):
    """ A section that a unit takes into the offer of a career no longer lets everybody enroll """
    assert course_repo
    section_id = support.add_section(app, year=TODAY.year, term='I', number=7, password='secret',
        self_enroll=True, unit_ids=[school['unit']], start_date=TODAY - DAY)
    client.login(admin)
    page = html.unescape(client.get(f'/unit/{school["unit"]}?offer=1').text)
    assert 'enroll in it by themselves, without a password' in page
    assert client.post(f'/admin/offers/1/sections/{section_id}/adopt').status_code == 200
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        assert (section.kind, section.self_enroll, section.password) == ('regular', False, None)
    client.login(school['zoe'])
    client.post(f'/section/{section_id}/enroll', data={ 'password': 'secret' })
    assert not enrolled(school['zoe'])

# Degree of the complementary courses --------------------------------------------------------------

def test_degree_of_the_complementary_courses(client, admin, units):
    """ Every unit has them, as its free courses, with the first plan that somebody adds. Visitors
    see them then, with a name of their own """
    client.login(admin)
    page = client.get(f'/unit/{units["ECCI"]}')
    assert str(DEGREE_LEVELS['complementary']) in plain_text(page.text)
    response = client.post(f'/admin/units/{units["ECCI"]}/complementary-plans/new',
        data={ 'code': '01', 'title': '', 'start_year': '2020', 'start_term': '' })
    assert response.status_code == 200, response.text
    support.add_plan_courses(app, 1, [('CO-1', 'Oratoria', 0, 1)])
    # Their offers may be permanent, and their sections take the numbers from 999 down
    support.add_offer(app, 1, year=0, term='', duration='indefinite')
    client.logout()
    assert 'Complementary courses' in plain_text(client.get(f'/unit/{units["ECCI"]}').text)
    client.login(admin)
    assert '"number": "999"' in html.unescape(client.get(f'/unit/{units["ECCI"]}?offer=1').text)
