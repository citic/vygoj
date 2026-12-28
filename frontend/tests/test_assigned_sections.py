""" The sections that the academic units assign to their professors in the offers of courses (#249):
the home page of the professor, the pages that open one with a prepared course, what the unit
decided, which nobody else changes, who may open it, what the students see, and what happens to the
section and to the offer when the unit removes the professor, or deletes the section or the offer,
or when the professor or their user is deleted. See "Opening a section of an offer" in
design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection, Enrollment
from courses.section_assistant import SectionAssistant, section_copy
from courses.section_calendar import today
from db import db
from offers.offered_course import OfferedSection
from offers.plan_offer import PlanOffer
from units.academic_unit import AcademicUnit
from units.unit_professor import teacher_ids
from users import Progress, User

app = conftest.app
YEAR = support.NEXT_YEAR
START = datetime.date(YEAR, 3, 8)
ANOTHER_COURSE = { 'vygoj.json': json.dumps({ 'another': {
    'type': 'course', 'name': 'AA0001', 'title': 'Another', 'contents': [] } }) }
OPEN_URL = '/section/1/offer/CI0112'
SCHEDULE_TEXT = 'Tue 17:00-18:50, Fri 17:00-18:50 · Aula 102 · Slightly virtual'
# The form of the professor, without the fields that the unit decides, which the browser does not
# send or sends as they are
FORM = { 'duration': 'semester', 'weeks': '18', 'start_date': f'{YEAR}-03-15',
    'end_date': f'{YEAR}-07-17', 'archive_date': '', 'modality': 'regular', 'self_enroll': 'y',
    'password': 'abc', 'cost': '0', 'currency': 'USD', 'save': 'Offer' }

@pytest.fixture(name='people')
def fixture_people(units, make_user, professor, course_repo) -> dict:
    """ The section 1 of the offer 1 of ECCI, published, of CI-0112, assigned to prof, who prepared
    the course CI0112, and ann. Return the users: prof, ann, dean, who heads ECCI, bob, another
    professor, and student """
    assert course_repo
    people = { 'prof': professor, 'student': make_user('student'),
        **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
            for name in ('ann', 'dean', 'bob') } }
    with app.app_context():
        unit = AcademicUnit.find(units['ECCI'])
        unit.head_id, unit.campus, unit.campus_code = people['dean'].id, 'Rodrigo Facio', 11
        db.session.commit()
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2010 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    support.add_offer(app, 1, year=YEAR, start_date=START, weeks=16)
    support.add_offered_section(app, 1, 'CI-0112', [people['prof'], people['ann']],
        'K-V 17-18:50', room='Aula 102', virtuality='low')
    return people

@pytest.fixture(name='teaching')
def fixture_teaching(client, people):
    """ The professor who prepared the course, logged in """
    client.login(people['prof'])
    return client

@pytest.fixture(name='opened')
def fixture_opened(teaching, people) -> dict:
    """ The people, once prof opened the section, with nobody logged in """
    assert teaching.post(OPEN_URL, data=FORM).status_code == 302
    teaching.logout()
    return people

def stored(section_id: int = 1) -> dict | None:
    """ Return what the database has of the section, or None without it """
    with app.test_request_context():
        section = db.session.get(CourseSection, section_id)
        return section and { 'offer': section.offer_id, 'number': section.number,
            'course': section.course and section.course.name, 'professors': section.professor_ids,
            'schedule': section.schedule() }

def section_ids() -> list:
    """ Return the ids of the sections of the database """
    with app.app_context():
        return db.session.scalars(db.select(CourseSection.id).order_by(CourseSection.id)).all()

def taught(client) -> str:
    """ Return the list of the taught sections of the home page """
    return html.unescape(support.course_lists(client.get('/'))['taught_courses'])

def shown_schedules(page: str) -> list:
    """ Return the texts of the cells with the schedules of a list of sections """
    return [re.sub('<[^>]*>', '', cell)
        for cell in re.findall(r'<td class="?schedule"?>(.*?)</td>', page, re.DOTALL)]

def edit_form(**fields) -> dict:
    """ Return the fields of the form of the unit for the section """
    return { 'number': '1', 'virtuality': 'low', 'schedule': 'K-V 17-18:50', 'room': 'Aula 102',
        **fields }

# Home page ----------------------------------------------------------------------------------------

def test_home_page(client, people):
    """ The professors of a section of a published offer have it in their home page, with what the
    unit decided and Offer """
    for name in ('prof', 'ann'):
        client.login(people[name])
        page = taught(client)
        assert shown_schedules(page) == [SCHEDULE_TEXT]
        assert 'Programación I' in page and '/section/1/offer' in page
        client.logout()
    for name in ('bob', 'dean', 'student'):
        client.login(people[name])
        assert '/section/1/offer' not in client.get('/').text
        client.logout()

def test_selected_list(client, people):
    """ The sections to offer are the first list of who has no prepared courses """
    client.login(people['ann'])
    assert re.search(r'<button[^>]*id="?taught_courses_tab"?[^>]*aria-selected="?true',
        client.get('/').text)

@pytest.mark.parametrize('fields, shown', [({ 'published_at': None }, False),
    ({ 'year': YEAR - 1, 'start_date': None }, True),
    ({ 'year': YEAR - 2, 'start_date': None }, False),
    ({ 'year': YEAR - 2, 'term': 'III', 'start_date': None }, True),
    # Until twice their weeks: 32 of them
    ({ 'start_date': datetime.date.today() - datetime.timedelta(weeks=31) }, True),
    ({ 'start_date': datetime.date.today() - datetime.timedelta(weeks=33) }, False),
    # The 20 of a semester
    ({ 'weeks': None, 'start_date': datetime.date.today() - datetime.timedelta(weeks=39) }, True),
    ({ 'weeks': None, 'start_date': datetime.date.today() - datetime.timedelta(weeks=41) }, False)])
def test_sections_to_open(teaching, units, people, fields, shown):
    """ The sections of an offer in preparation, and the ones of past terms, are not to open, nor
    make their professors teach in the unit """
    with app.app_context():
        for row in (PlanOffer.find(1), OfferedSection.find(1)):
            for name, value in fields.items():
                if name != 'published_at' or isinstance(row, PlanOffer):
                    setattr(row, name, value)
        db.session.commit()
        teachers = teacher_ids(AcademicUnit.find(units['ECCI']))
        assert teachers == ({ people['prof'].id, people['ann'].id } if shown else set())
        assert teacher_ids(AcademicUnit.find(units['FC'])) == set()
    assert ('/section/1/offer' in taught(teaching)) == shown

# Opening ------------------------------------------------------------------------------------------

def test_choose_course(teaching, people, make_repo):
    """ The page has the prepared courses of the professor, the one with the code of the course of
    the section first """
    make_repo(people['prof'], ANOTHER_COURSE, 'more')
    page = teaching.get('/section/1/offer')
    assert page.status_code == 200 and 'Offer section 001 of CI-0112' in page.text
    assert re.findall(r'/section/1/offer/(\w+)', page.text) == ['CI0112', 'AA0001']
    teaching.logout()
    teaching.login(people['ann'])
    page = teaching.get('/section/1/offer').text
    assert 'You have no prepared courses yet' in page and '/section/1/offer/' not in page

def test_open_section(teaching, units, people, log_events):
    """ The section gets the course and what the form changes, but not what the unit decided,
    whatever the request sends """
    page = teaching.get(OPEN_URL).text
    assert f'value="{START.isoformat()}"' in page.replace('value=' + START.isoformat(),
        f'value="{START.isoformat()}"')
    assert 'Tue 17:00-18:50' in page and 'data-opened' in page and 'data-new' not in page
    data = { **FORM, 'year': '2030', 'term': 'III', 'number': '9 10', 'campus': 'X',
        'campus_code': 'x', 'institution_id': str(units['UNA']), 'unit_ids': [units['EF']] }
    response = teaching.post(OPEN_URL, data=data)
    assert response.status_code == 302 and response.location.endswith('/#taught_courses')
    with app.app_context():
        section = CourseSection.find(1)
        assert (section.period(), section.number, section.campus, section.campus_code) == \
            (f'{YEAR}-I', 1, 'Rodrigo Facio', 11)
        assert (section.institution_id, section.unit_ids) == (units['UCR'], [units['ECCI']])
        assert (section.start_date.isoformat(), section.weeks, section.password) == \
            (f'{YEAR}-03-15', 18, 'abc')
        assert section.commit == section.course.commit and section.offer_id == 1
        assert section.assessment_scheme.owner_section == section
    events = log_events('section_create')
    assert len(events) == 1 and events[0]['course'] == 'CI0112'
    assert events[0]['section_code'] == f'{YEAR}a11001'
    assert (events[0]['data']['section_id'], events[0]['data']['offer_id']) == (1, 1)
    assert 'abc' not in str(events)
    page = taught(teaching)
    assert '/section/1/offer' not in page and shown_schedules(page) == [SCHEDULE_TEXT]
    # The other professor has nothing to open, and no permissions
    teaching.logout()
    teaching.login(people['ann'])
    assert 'section/1' not in taught(teaching)
    assert teaching.get('/section/1').status_code == 403

def test_edit_opened_section(client, opened):
    """ The professor changes their part of the section, never the one of the unit """
    client.login(opened['prof'])
    page = client.get('/section/1').text
    assert 'offers this section of CI-0112' in page and 'data-fixed' in page
    response = client.post('/section/1', data={ **FORM, 'year': '2030', 'number': '7',
        'term': '', 'institution_id': '', 'weeks': '15', 'save': 'Save' })
    assert response.status_code == 302
    with app.app_context():
        section = CourseSection.find(1)
        assert (section.weeks, section.number, section.year) == (15, 1, YEAR)
        assert section.institution_id is not None and len(section.unit_ids) == 1

def test_unit_without_campus(teaching, units):
    """ An empty field that only the unit changes has no example, which would look like a value """
    placeholder = 'Sede Rodrigo Facio'
    assert f'placeholder="{placeholder}"' in teaching.get('/course/CI0112/section/new').text
    with app.app_context():
        AcademicUnit.find(units['ECCI']).campus = ''
        OfferedSection.find(1).campus = ''
        db.session.commit()
    assert f'placeholder="{placeholder}"' not in teaching.get(OPEN_URL).text

def test_open_twice(teaching, people, make_repo):
    """ Only one professor opens a section: the others are told that somebody did """
    make_repo(people['ann'], ANOTHER_COURSE)
    assert teaching.post(OPEN_URL, data=FORM).status_code == 302
    teaching.logout()
    teaching.login(people['ann'])
    for response in (teaching.get('/section/1/offer'), teaching.get('/section/1/offer/AA0001'),
            teaching.post('/section/1/offer/AA0001', data=FORM)):
        assert response.status_code == 302
    assert 'Section 001 of CI-0112 was already offered.' in teaching.get('/').text
    assert stored()['course'] == 'CI0112'

def test_errors_of_the_form(teaching, people):
    """ A form with errors, or a course with another section of the same code, open nothing """
    assert people
    response = teaching.post(OPEN_URL, data={ **FORM, 'start_date': '' })
    assert response.status_code == 200 and stored()['course'] is None
    support.add_section(app, year=YEAR, term='I', campus_code=11, number=1)
    response = teaching.post(OPEN_URL, data=FORM)
    assert 'The course has another section with the number 001' in response.text
    assert stored()['course'] is None

def test_course_with_too_many_sections(teaching, monkeypatch):
    """ A course of a repo has a limit of sections, also with the ones of the units """
    monkeypatch.setattr('offers.assigned_section_controller.MAX_SECTIONS_PER_COURSE', 0)
    assert teaching.post(OPEN_URL, data=FORM).status_code == 302
    assert 'The course CI0112 has too many sections.' in teaching.get('/').text
    assert stored()['course'] is None

@pytest.mark.parametrize('name, status', [('bob', 404), ('dean', 404), ('student', 403)])
def test_who_opens_sections(client, people, name, status):
    """ Only the professors of the section open it, with a course of their own repos """
    client.login(people[name])
    assert client.get('/section/1/offer').status_code == status
    for method in (client.get, client.post):
        assert method(OPEN_URL).status_code == 403
    client.logout()
    assert client.get('/section/1/offer').status_code == 302
    client.login(people['prof'])
    for path in ('/section/9/offer', '/section/9/offer/CI0112', '/section/1/offer/none'):
        assert client.get(path).status_code == 404, path
    with app.app_context():
        PlanOffer.find(1).publish(False)
        db.session.commit()
    for path in ('/section/1/offer', OPEN_URL):
        assert client.get(path).status_code == 404, path

def test_students_see_the_schedule(client, opened):
    """ The students see when and where the lessons are, before and after they enroll """
    with app.app_context():
        CourseSection.find(1).start_date = today()
        db.session.commit()
    client.login(opened['student'])
    assert support.cells(client.get('/'), 'schedule') == [SCHEDULE_TEXT]
    support.enroll(app, opened['student'], 1)
    for url, tag in (('/', 'li'), ('/course/CI0112', 'dd')):
        assert support.cells(client.get(url), 'schedule', tag)[0].endswith(SCHEDULE_TEXT), url

# Changes of the unit ------------------------------------------------------------------------------

def test_unit_changes_opened_section(client, opened):
    """ The unit changes the schedule of an opened section at any time, and its number until it has
    students """
    client.login(opened['dean'])
    ids = [opened['prof'].id]
    data = edit_form(schedule='L 7-9', number='2', professor_ids=ids)
    response = client.post('/admin/offers/1/sections/1', data=data)
    assert response.status_code == 200 and 'CI0112' in response.text
    assert stored() == { 'offer': 1, 'number': 2, 'course': 'CI0112', 'professors': ids,
        'schedule': 'Mon 7:00-9:00' }
    support.enroll(app, opened['student'], 1)
    response = client.post('/admin/offers/1/sections/1', data={ **data, 'number': '3' })
    assert response.json['errors'] == {
        'number': 'The section has or had students, so its number does not change.' }
    assert client.post('/admin/offers/1/sections/1', data={ **data,
        'schedule': '' }).status_code == 200
    assert (stored()['schedule'], stored()['number']) == ('', 2)

def test_import_changes_opened_section(client, opened):
    """ A file that the unit imports changes an opened section as the form does. The professor who
    opened it stays, also if the file names others """
    client.login(opened['dean'])
    text = 'code\tnumber\tprofessors\troom\nCI-0112\t1\tMora Bob\tLab 1\n'
    before = stored()
    page = client.post('/admin/offers/1/import', data={ 'text': text, 'confirm': '1' },
        follow_redirects=True)
    assert '1 section updated.' in page.text
    assert stored() == { **before,
        'professors': [opened[name].id for name in ('prof', 'ann', 'bob')] }
    client.login(opened['prof'])
    assert 'Lab 1' in taught(client)

def test_assistants_of_opened_section(client, opened):
    """ The résumés of the assistants of the section get the number that the unit changes """
    with app.test_request_context():
        section = CourseSection.find(1)
        db.session.add(SectionAssistant(user_id=opened['student'].id, section_id=1,
            **section_copy(section)))
        db.session.commit()
    client.login(opened['dean'])
    assert client.post('/admin/offers/1/sections/1', data=edit_form(number='6',
        professor_ids=[opened['prof'].id])).status_code == 200
    with app.app_context():
        assert SectionAssistant.of_section(1)[0].number == 6

def test_number_of_another_section_of_the_professor(client, opened):
    """ The number is not the one of a section that the professor offered by themselves """
    support.add_section(app, year=YEAR, term='I', campus_code=11, number=5)
    client.login(opened['dean'])
    response = client.post('/admin/offers/1/sections/1', data=edit_form(number='5',
        professor_ids=[opened['prof'].id]))
    assert response.json['errors'] == {
        'number': 'The course CI0112 has another section with this number.' }

def test_remove_the_professor(client, opened, log_events):
    """ The unit accepts first that the professor who opened the section keeps it with its students,
    out of the offer, where another section takes its place """
    support.enroll(app, opened['student'], 1)
    client.login(opened['dean'])
    data = edit_form(number='4', professor_ids=[opened['ann'].id])
    response = client.post('/admin/offers/1/sections/1', data=data)
    assert response.status_code == 409 and response.json['confirm']['values'] == { 'detach': '1' }
    assert 'Prof offered this section with the course CI0112' in \
        response.json['confirm']['question']
    assert section_ids() == [1]
    response = client.post('/admin/offers/1/sections/1', data={ **data, 'detach': '1' })
    assert response.status_code == 200 and 'CI0112' not in response.text
    assert section_ids() == [1, 2]
    assert stored(1) == { 'offer': None, 'number': 1, 'course': 'CI0112', 'professors': [],
        'schedule': 'Tue 17:00-18:50, Fri 17:00-18:50' }
    assert stored(2) == { 'offer': 1, 'number': 4, 'course': None,
        'professors': [opened['ann'].id], 'schedule': 'Tue 17:00-18:50, Fri 17:00-18:50' }
    with app.app_context():
        assert Enrollment.exists(CourseSection.find(1), opened['student'].id)
        assert OfferedSection.find(2).start_date == START
    event = log_events('offered_section')[-1]['data']
    assert (event['section_id'], event['detached_section_id']) == (2, 1)
    # Its professor changes every field again
    client.logout()
    client.login(opened['prof'])
    assert 'data-fixed' not in client.get('/section/1').text

@pytest.mark.parametrize('url', ['/admin/offers/1/sections/1/delete', '/admin/offers/1/delete'])
def test_unit_deletes_opened_section(client, opened, log_events, url):
    """ An opened section that leaves its offer, or whose offer is deleted, stays with its professor
    and students """
    support.enroll(app, opened['student'], 1)
    support.add_offered_section(app, 1, 'CI-0113')
    client.login(opened['dean'])
    page = html.unescape(client.get('/unit/3?offer=1').text)
    assert 'Delete section 001 of CI-0112 from the offer?' in page
    assert client.post(url).status_code == (200 if 'sections' in url else 302)
    assert stored(1)['course'] == 'CI0112' and stored(1)['offer'] is None
    assert (stored(2) is None) == url.endswith('offers/1/delete')
    with app.app_context():
        assert Enrollment.exists(CourseSection.find(1), opened['student'].id)
    if 'sections' in url:
        assert log_events('offered_section')[-1]['data']['detached_section_id'] == 1
    else:
        assert log_events('plan_offer')[-1]['data']['sections'] == 1

def test_offer_dates_do_not_change_opened_sections(client, opened):
    """ The professor decides the dates of the section since they open it """
    client.login(opened['dean'])
    assert client.post('/admin/offers/1', data={ 'year': str(YEAR), 'term': 'I',
        'start_date': f'{YEAR}-04-01', 'duration': 'quarter', 'weeks': '10' }).status_code == 200
    with app.app_context():
        assert CourseSection.find(1).start_date.isoformat() == f'{YEAR}-03-15'

# Deletions out of the offer -----------------------------------------------------------------------

def test_professor_deletes_the_section(client, opened, log_events):
    """ A section that its professor deletes stays in the offer, to open again """
    client.login(opened['prof'])
    assert 'The section stays in the offer of ECCI' in client.get('/section/1/delete').text
    assert client.post('/section/1/delete').status_code == 302
    assert section_ids() == [2]
    assert stored(2) == { 'offer': 1, 'number': 1, 'course': None,
        'professors': [opened['prof'].id, opened['ann'].id],
        'schedule': 'Tue 17:00-18:50, Fri 17:00-18:50' }
    data = log_events('section_delete')[0]['data']
    assert (data['section_id'], data['offer_id'], data['offered_section_id']) == (1, 1, 2)
    assert client.post('/section/2/offer/CI0112', data=FORM).status_code == 302
    assert stored(2)['course'] == 'CI0112'

def test_section_with_work_is_not_deleted(client, opened):
    """ A section with work of its students stays, and in its offer too """
    with app.app_context():
        db.session.add(Progress(user_id=opened['student'].id, course='CI0112',
            section_code=f'{YEAR}a11001', evaluation='sum', grade=80))
        db.session.commit()
    client.login(opened['prof'])
    assert client.post('/section/1/delete').status_code == 302
    assert section_ids() == [1] and stored()['offer'] == 1

def test_delete_the_user_of_the_professor(client, opened, admin):
    """ The offer keeps the section of a deleted user, without them """
    client.login(admin)
    assert client.post(f'/admin/users/{opened["prof"].id}/delete').status_code == 302
    with app.app_context():
        assert db.session.get(User, opened['prof'].id) is None
    assert section_ids() == [2]
    assert stored(2) == { 'offer': 1, 'number': 1, 'course': None,
        'professors': [opened['ann'].id], 'schedule': 'Tue 17:00-18:50, Fri 17:00-18:50' }
