""" The sections that professors offer by themselves, which an academic unit takes into one of its
offers with their students, grades, and repo (#253), and the marks of the open courses in the home
page. See "Sections of professors in an offer" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection, section_code
from db import db
from offers import offered_section_controller
from users import Progress

app = conftest.app

# The section of an open course that a professor offers by themselves, before the units had offers
SECTION = { **support.OPEN_SECTION, 'number': 999, 'modality': 'self_paced', 'self_enroll': True }
FIELDS = ('offer_id', 'offered_course_id', 'kind', 'course_name', 'year', 'term', 'number',
    'campus_code', 'modality', 'configured')

@pytest.fixture(name='people')
def fixture_people(units, make_user, professor, course_repo) -> dict:
    """ ECCI has a permanent offer, 1, of its open courses, with CI-0112, which prof has in a repo,
    and the offer 2, of a degree with the same course, in 2026-II. Return a student, and the
    professors prof and ann """
    assert course_repo
    support.add_degree(app, units['ECCI'], code='420799', level='free', title='Free',
        plans=[{ 'code': '42079901', 'start_year': 2020 }])
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2017 }])
    for plan_id in (1, 2):
        support.add_plan_courses(app, plan_id, [('CI-0112', 'Programación I', 4, 1),
            ('CI-0113', 'Programación II', 4, 2)])
    support.add_offer(app, 1, year=0, term='', duration='indefinite')
    support.add_offer(app, 2, year=2026, term='II')
    return { 'student': make_user('student', fullname='Sam Student'), 'prof': professor,
        'ann': make_user('ann', fullname='Ann Mora', roles=('professor',)) }

@pytest.fixture(name='manager')
def fixture_manager(client, admin, people):
    """ The administrator logged in, who manages the unit """
    assert people
    client.login(admin)
    return client

def adopt(client, section_id: int = 1, offer_id: int = 1):
    """ Take the section into the offer """
    return client.post(f'/admin/offers/{offer_id}/sections/{section_id}/adopt')

def adoptable(response) -> list:
    """ Return the ids of the sections that the page, or the answer of a change, lets add """
    return [int(section_id) for section_id in
        re.findall(r'data-url="?/admin/offers/\d+/sections/(\d+)/adopt', response.text)]

def show_offer(client, units, offer_id: int = 1):
    """ Return the page of ECCI with the offer """
    return client.get(f'/unit/{units["ECCI"]}?offer={offer_id}')

# Adding a section ---------------------------------------------------------------------------------

def test_adopt_a_section(manager, units, people, log_events):
    """ The section goes on with its code, students, grades, repo, and settings, in the offer, whose
    unit decides its number, schedule, and professors since then """
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    support.enroll(app, people['student'], 1)
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        code, commit = section_code(section), section.commit
        db.session.add(Progress(user_id=people['student'].id, course='CI0112', section_code=code,
            evaluation='hello', grade=80))
        db.session.commit()
    page = show_offer(manager, units)
    assert adoptable(page) == [1] and '1 student<' in page.text
    response = adopt(manager)
    assert response.status_code == 200 and not adoptable(response)
    assert 'offered_section_1' in response.text and 'adoptable_sections' not in response.text
    course_id = support.institution_course_id(app, 'CI-0112')
    assert support.section_values(app, *FIELDS) == [(1, course_id, 'free', 'CI0112', 0, '', 999, 0,
        'self_paced', True)]
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        assert (section_code(section), section.commit) == (code, commit)
        assert section.course is not None and section.unit_ids == [units['ECCI']]
        assert db.session.scalar(db.select(Progress.grade)) == 80
    assert log_events('offered_section')[-1]['data'] == { 'action': 'adopt', 'section_id': 1,
        'course_code': 'CI-0112', 'offer_id': 1, 'number': 999,
        'professor_user_ids': [people['prof'].id], 'lessons': [], 'room': '', 'virtuality': '',
        'reserved_degree_ids': [] }
    # The unit changes the section, but not its number, and does not delete it
    data = { 'number': '999', 'virtuality': 'virtual', 'professor_ids': [people['prof'].id,
        people['ann'].id] }
    assert manager.post('/admin/offers/1/sections/1', data=data).status_code == 200
    response = manager.post('/admin/offers/1/sections/1', data={ **data, 'number': '998' })
    assert list(response.json['errors']) == ['number']
    assert manager.post('/admin/offers/1/sections/1/delete').status_code == 400
    # Twice, e.g. a double click
    response = adopt(manager)
    assert response.status_code == 400 and list(response.json['errors']) == ['section']

def test_professor_and_student_go_on(client, admin, units, people):
    """ The professor teaches the section as before, but only archives it and does not change what
    the unit decides, and its student enters the course """
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    support.enroll(app, people['student'], 1)
    client.login(admin)
    assert adopt(client).status_code == 200
    client.login(people['prof'])
    response = client.get('/section/1')
    assert response.status_code == 200 and 'Sam Student' in response.text
    assert 'offers this section of CI-0112' in response.text
    client.post('/section/1', data={ 'duration': 'indefinite', 'start_date': '2026-01-01',
        'modality': 'self_paced', 'number': '5', 'year': '2027', 'self_enroll': 'y',
        'cost': '0', 'currency': 'USD', 'course_id': '1', 'save': 'Save' })
    assert support.section_values(app, 'number', 'year', 'offer_id') == [(999, 0, 1)]
    assert client.post('/section/1/delete').status_code == 403
    client.login(people['student'])
    assert client.get('/course/CI0112').status_code == 200

@pytest.mark.parametrize('fields', [{ 'unit_ids': [] }, { 'unit_ids': ['FC'] },
    { 'year': 2026, 'term': 'I' }, { 'course_name': 'OCI' },
    { 'archive_date': datetime.date(2026, 1, 1) }, { 'end_date': datetime.date(2026, 1, 1) }])
def test_other_sections(manager, units, fields):
    """ The offer takes only the sections in progress of its courses and term whose professors chose
    the unit """
    values = { **SECTION, 'unit_ids': ['ECCI'], **fields }
    name = values.pop('course_name', None)
    values['unit_ids'] = [units[unit] for unit in values['unit_ids']]
    support.add_section(app, **values)
    if name:
        with app.app_context():
            db.session.get(CourseSection, 1).course_name = name
            db.session.commit()
    assert adoptable(show_offer(manager, units)) == []
    response = adopt(manager)
    assert response.status_code == 400 and list(response.json['errors']) == ['section']
    assert support.section_values(app, 'offer_id') == [None]

def test_offer_of_a_degree(manager, units):
    """ The offer of a term takes the sections of that term, which are not of open courses """
    support.add_section(app, unit_ids=[units['FC'], units['ECCI']], number=7)
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    assert adoptable(show_offer(manager, units, 2)) == [1]
    assert adoptable(show_offer(manager, units, 1)) == [2]
    assert adopt(manager, 2, offer_id=2).status_code == 400
    assert adopt(manager, 1, offer_id=2).status_code == 200
    assert support.section_values(app, 'offer_id', 'kind') == [(2, 'regular'), (None, 'regular')]

def test_offer_in_preparation(manager, units):
    """ An offer in preparation shows the sections, but takes none, since their students would lose
    them """
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    manager.post('/admin/offers/1/publish', data={ 'published': '0' })
    page = show_offer(manager, units)
    assert 'adoptable_section' in page.text and not adoptable(page)
    assert 'Publish the offer first' in page.text
    response = adopt(manager)
    assert response.status_code == 400 and 'Publish the offer' in response.json['errors']['section']
    assert support.section_values(app, 'offer_id') == [None]

def test_limits(manager, units, monkeypatch):
    """ A full offer takes no more sections, nor one whose number another section of the course has,
    which only happens when the repo names the course in another way """
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    monkeypatch.setattr(offered_section_controller, 'MAX_OFFER_SECTIONS', 0)
    assert 'at most 0 sections' in adopt(manager).json['errors']['section']
    monkeypatch.undo()
    with app.app_context():
        db.session.get(CourseSection, 1).course_name = 'ci-0112'
        db.session.commit()
    support.add_offered_section(app, 1, 'CI-0112', number=999, campus_code=0)
    assert adoptable(show_offer(manager, units)) == [1]
    assert 'already has a section 999' in adopt(manager).json['errors']['section']
    assert support.section_values(app, 'offer_id') == [None, 1]

def test_coordinated_course(manager, units, people):
    """ The question tells who coordinates the course, who changes the settings of the section since
    then, instead of its professor """
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    support.add_team(app, 'CI-0112', people['ann'], year=0, term='', kind='free')
    page = html.unescape(show_offer(manager, units).text)
    assert 'Ann Mora coordinates the course' in page
    assert adopt(manager).status_code == 200
    manager.login(people['ann'])
    page = manager.get('/section/1')
    assert page.status_code == 200 and 'Sam Student' not in page.text

def test_permissions(client, units, people, make_user):
    """ Only who manages the unit sees the sections and adds them """
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    client.login(people['prof'])
    assert 'adoptable_section' not in show_offer(client, units).text
    for user in (people['prof'], people['student'], make_user('eve')):
        client.login(user)
        assert adopt(client).status_code == 403
    client.logout()
    assert 'adoptable_section' not in show_offer(client, units).text
    assert adopt(client).status_code in (302, 401, 403)
    assert support.section_values(app, 'offer_id') == [None]

# Home page ----------------------------------------------------------------------------------------

def test_marks_of_open_courses(client, admin, units, people):
    """ The card of a course tells that it is an open one, or its rows if only some of its sections
    are, as the ones that a professor teaches. The open courses are apart from the others where the
    user is enrolled or may enroll, so their cards have only open sections """
    def marks(user) -> dict:
        client.login(user)
        return { name: found for name, text in support.course_lists(client.get('/')).items()
            if (found := set(re.findall(r'<(li|small) class="?course_kind', text))) }
    support.add_section(app, number=3)
    support.add_section(app, unit_ids=[units['ECCI']], **SECTION)
    support.enroll(app, people['student'], 2)
    assert marks(people['prof']) == marks(people['student']) == {}
    client.login(admin)
    assert adopt(client, 2).status_code == 200
    # The professor may also enroll in the section
    assert marks(people['prof']) == { 'taught_courses': { 'small' }, 'free_courses': { 'li' } }
    assert marks(people['student']) == { 'free_courses': { 'li' } }
