""" The sections that the academic units assign to their professors in the offers of courses (#249,
#176): they exist once the offer is published, in the home page of their professors, who configure
them, with a repo or without it, but for what the unit decided, which nobody else changes; what the
students see; and what happens to the section when the unit removes the professor, or deletes the
section or the offer, or when the user of the professor is deleted. See "Sections of an offer for
their professors" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from courses.assessment_scheme import AssessmentScheme
from courses.course_section import CourseSection, Enrollment
from courses.repo_course import RepoCourse
from courses.section_assistant import SectionAssistant, section_copy
from courses.section_calendar import today
from courses.section_invitation import SectionInvitation
from db import db
from offers.offered_course import OfferedSection
from offers.plan_offer import PlanOffer
from units.academic_unit import AcademicUnit
from units.unit_professor import teacher_ids
from users import Progress, User

app = conftest.app
YEAR = support.NEXT_YEAR
START = datetime.date(YEAR, 3, 8)
SCHEDULE_TEXT = 'Tue 17:00-18:50, Fri 17:00-18:50 · Aula 102 · Slightly virtual'
# The form of the professor, without the fields that the unit decides, which the browser does not
# send or sends as they are
FORM = { 'duration': 'semester', 'weeks': '18', 'start_date': f'{YEAR}-03-15',
    'end_date': f'{YEAR}-07-17', 'archive_date': '', 'modality': 'regular', 'self_enroll': 'y',
    'password': 'open sesame', 'cost': '0', 'currency': 'USD', 'save': 'Save' }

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

@pytest.fixture(name='configured')
def fixture_configured(teaching, people) -> dict:
    """ The people, once prof configured the section with their repo, with nobody logged in """
    assert teaching.post('/section/1', data={ **FORM, 'course_id': '1' }).status_code == 302
    teaching.logout()
    return people

def stored(section_id: int = 1) -> dict | None:
    """ Return what the database has of the section, or None without it """
    with app.test_request_context():
        section = db.session.get(CourseSection, section_id)
        return section and { 'offer': section.offer_id, 'number': section.number,
            'repo': section.course and section.course.repo.folder,
            'professors': section.professor_ids, 'schedule': section.schedule() }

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

# Before the settings ------------------------------------------------------------------------------

def test_home_page(client, people):
    """ The professors of a section of a published offer have it in their home page, with what the
    unit decided, without a repo, and to configure """
    for name in ('prof', 'ann'):
        client.login(people[name])
        page = taught(client)
        assert shown_schedules(page) == [SCHEDULE_TEXT]
        assert 'Programación I' in page and 'CI0112' in page and '/section/1#settings' in page
        assert 'No repository' in page and '1 section to configure' in page
        assert '/section/1/update' not in page
        client.logout()
    for name in ('bob', 'dean', 'student'):
        client.login(people[name])
        assert 'Programación I' not in client.get('/').text
        client.logout()

def test_selected_list(client, people):
    """ The sections are the first list of who has no prepared courses """
    client.login(people['ann'])
    assert re.search(r'<button[^>]*id="?taught_courses_tab"?[^>]*aria-selected="?true',
        client.get('/').text)

@pytest.mark.parametrize('fields, teaches', [({ 'published_at': None }, False),
    ({ 'year': YEAR - 1, 'start_date': None }, True),
    ({ 'year': YEAR - 2, 'start_date': None }, False),
    ({ 'year': YEAR - 2, 'term': 'III', 'start_date': None }, True),
    # Until twice their weeks: 32 of them
    ({ 'start_date': datetime.date.today() - datetime.timedelta(weeks=31) }, True),
    ({ 'start_date': datetime.date.today() - datetime.timedelta(weeks=33) }, False),
    # The 20 of a semester
    ({ 'weeks': None, 'start_date': datetime.date.today() - datetime.timedelta(weeks=39) }, True),
    ({ 'weeks': None, 'start_date': datetime.date.today() - datetime.timedelta(weeks=41) }, False)])
def test_professors_of_the_unit(teaching, units, people, fields, teaches):
    """ The sections of an offer in preparation, and the ones of past terms that nobody configured,
    do not make their professors teach in the unit. Only the former hide from them """
    with app.app_context():
        for row in (PlanOffer.find(1), OfferedSection.find(1)):
            for name, value in fields.items():
                if name != 'published_at' or isinstance(row, PlanOffer):
                    setattr(row, name, value)
        db.session.commit()
        teachers = teacher_ids(AcademicUnit.find(units['ECCI']))
        assert teachers == ({ people['prof'].id, people['ann'].id } if teaches else set())
        assert teacher_ids(AcademicUnit.find(units['FC'])) == set()
    assert ('/section/1' in taught(teaching)) == ('published_at' not in fields)

def test_page_of_a_new_section(teaching, units, people):
    """ The page of a section that nobody configured opens in its settings, with the dates of the
    offer and what the unit decided, read only, and has no exercises nor concepts """
    assert units and people
    page = html.unescape(teaching.get('/section/1').text)
    assert 'Check these settings and save them.' in page and 'data-unconfigured' in page
    assert re.search(r'id="?settings_tab"?[^>]*aria-selected="?true', page)
    assert 'exercises_tab' not in page and 'concepts_tab' not in page
    assert START.isoformat() in page and 'Tue 17:00-18:50' in page and 'data-new' not in page
    assert 'offers this section of CI-0112' in page and 'data-fixed' in page
    # What a unit without campus leaves empty has no example, which would look like a value
    with app.app_context():
        OfferedSection.find(1).campus = ''
        db.session.commit()
    assert 'placeholder="Sede Rodrigo Facio"' not in teaching.get('/section/1').text

def test_students_wait_for_the_settings(client, people):
    """ Nobody enrolls by themselves until a professor saves the settings of the section, but the
    professor adds students since the offer is published """
    with app.app_context():
        OfferedSection.find(1).start_date = today()
        db.session.commit()
    client.login(people['student'])
    assert not support.course_lists(client.get('/'))['available_courses']
    assert client.post('/section/1/enroll').status_code == 404
    support.enroll(app, people['student'], 1)
    page = client.get('/course/CI0112')
    assert page.status_code == 200 and 'has not added assessments yet' in page.text
    assert 'Programación I' in page.text and 'Prof' in page.text

def test_offer_in_preparation(client, people):
    """ The sections of an offer in preparation do not exist for their professors """
    with app.app_context():
        PlanOffer.find(1).publish(False)
        db.session.commit()
    client.login(people['prof'])
    for path in ('/section/1', '/section/1/delete', '/section/1/signatures'):
        assert client.get(path).status_code == 404, path
    assert client.post('/section/1', data=FORM).status_code == 404

# Settings -----------------------------------------------------------------------------------------

def test_configure_without_repo(teaching, units, people, log_events):
    """ The section gets what the form changes, but not what the unit decided, whatever the request
    sends, and needs no repo """
    data = { **FORM, 'course_id': '', 'year': '2030', 'term': 'III', 'number': '9 10',
        'campus': 'X', 'campus_code': 'x', 'institution_id': str(units['UNA']),
        'unit_ids': [units['EF']] }
    response = teaching.post('/section/1', data=data)
    assert response.status_code == 302 and response.location.endswith('/#taught_courses')
    with app.app_context():
        section = CourseSection.find(1)
        assert (section.period(), section.number, section.campus, section.campus_code) == \
            (f'{YEAR}-I', 1, 'Rodrigo Facio', 11)
        assert (section.institution_id, section.unit_ids) == (units['UCR'], [units['ECCI']])
        assert (section.start_date.isoformat(), section.weeks, section.password) == \
            (f'{YEAR}-03-15', 18, None)
        assert section.configured and section.course is None and section.offer_id == 1
        assert section.assessment_scheme.owner_section == section
        assert [part.weight for part in section.assessment_scheme.components] == [0, 0]
    event, = log_events('section_edit')
    assert (event['course'], event['section_code']) == ('CI0112', f'{YEAR}a11001')
    assert event['data']['changes']['configured'] == [False, True]
    assert 'open sesame' not in str(event)
    page = taught(teaching)
    assert 'to configure' not in page and shown_schedules(page) == [SCHEDULE_TEXT]
    # The other professor teaches the section too, already configured
    teaching.logout()
    teaching.login(people['ann'])
    page = html.unescape(teaching.get('/section/1').text)
    assert 'Prof, Ann Mora' in page and 'data-unconfigured' not in page
    assert re.search(r'id="?students_tab"?[^>]*aria-selected="?true', page)

def test_errors_of_the_form(teaching, people):
    """ A form with errors configures nothing """
    assert people
    response = teaching.post('/section/1', data={ **FORM, 'start_date': '' })
    assert response.status_code == 200
    with app.app_context():
        assert not CourseSection.find(1).configured

def test_edit_configured_section(client, configured):
    """ The professor changes their part of the section, never the one of the unit """
    client.login(configured['prof'])
    response = client.post('/section/1', data={ **FORM, 'year': '2030', 'number': '7',
        'term': '', 'institution_id': '', 'weeks': '15' })
    assert response.status_code == 302
    with app.app_context():
        section = CourseSection.find(1)
        assert (section.weeks, section.number, section.year) == (15, 1, YEAR)
        assert section.institution_id is not None and len(section.unit_ids) == 1
    # A request without the repo keeps it
    assert stored()['repo'] is not None

@pytest.mark.parametrize('name, status', [('bob', 403), ('dean', 403), ('student', 403)])
def test_who_configures_sections(client, people, name, status):
    """ Only the professors of the section configure it """
    client.login(people[name])
    assert client.get('/section/1').status_code == status
    assert client.post('/section/1', data=FORM).status_code == status

def test_students_see_the_schedule(client, configured):
    """ The students see when and where the lessons are, before and after they enroll """
    support.add_plan_student(app, 1, 'B1', 'Sam', user=configured['student'])
    with app.app_context():
        CourseSection.find(1).start_date = today()
        db.session.commit()
    client.login(configured['student'])
    assert support.cells(client.get('/'), 'schedule') == [SCHEDULE_TEXT]
    support.enroll(app, configured['student'], 1)
    for url, tag in (('/', 'li'), ('/course/CI0112', 'dd')):
        assert support.cells(client.get(url), 'schedule', tag)[0].endswith(SCHEDULE_TEXT), url

# Changes of the unit ------------------------------------------------------------------------------

def test_unit_changes_configured_section(client, configured):
    """ The unit changes the schedule of a configured section at any time, and its number until it
    has students """
    client.login(configured['dean'])
    ids = [configured['prof'].id, configured['ann'].id]
    data = edit_form(schedule='L 7-9', number='2', professor_ids=ids)
    response = client.post('/admin/offers/1/sections/1', data=data)
    assert response.status_code == 200 and '/courses' in response.text
    assert stored() == { 'offer': 1, 'number': 2, 'repo': 'courses', 'professors': ids,
        'schedule': 'Mon 7:00-9:00' }
    support.enroll(app, configured['student'], 1)
    response = client.post('/admin/offers/1/sections/1', data={ **data, 'number': '3' })
    assert response.json['errors'] == {
        'number': 'The section has or had students, so its number does not change.' }
    assert client.post('/admin/offers/1/sections/1', data={ **data,
        'schedule': '' }).status_code == 200
    assert (stored()['schedule'], stored()['number']) == ('', 2)

def test_import_changes_configured_section(client, configured):
    """ A file that the unit imports changes a configured section as the form does. The professor
    who configured it stays, also if the file names others """
    client.login(configured['dean'])
    text = 'code\tnumber\tprofessors\troom\nCI-0112\t1\tMora Bob\tLab 1\n'
    before = stored()
    page = client.post('/admin/offers/1/import', data={ 'text': text, 'confirm': '1' },
        follow_redirects=True)
    assert '1 section updated.' in page.text
    assert stored() == { **before,
        'professors': [configured[name].id for name in ('prof', 'ann', 'bob')] }
    client.login(configured['prof'])
    assert 'Lab 1' in taught(client)

def test_assistants_of_configured_section(client, configured):
    """ The résumés of the assistants of the section get the number and the professors that the unit
    changes """
    with app.test_request_context():
        section = CourseSection.find(1)
        db.session.add(SectionAssistant(user_id=configured['student'].id, section_id=1,
            **section_copy(section)))
        db.session.commit()
    client.login(configured['dean'])
    assert client.post('/admin/offers/1/sections/1', data=edit_form(number='6',
        professor_ids=[configured['prof'].id, configured['bob'].id], remove='1')).status_code == 200
    with app.app_context():
        assistant = SectionAssistant.of_section(1)[0]
        assert (assistant.number, assistant.professor_names) == (6, 'Prof, Bob Mora')

def test_number_of_another_section_of_the_professor(client, configured):
    """ The number is not the one of a section that the professor offered by themselves """
    support.add_section(app, year=YEAR, term='I', campus_code=11, number=5)
    client.login(configured['dean'])
    response = client.post('/admin/offers/1/sections/1', data=edit_form(number='5',
        professor_ids=[configured['prof'].id]))
    assert response.json['errors'] == {
        'number': 'The course CI0112 has another section with this number.' }

def test_replace_the_professor(client, configured, log_events):
    """ The unit accepts first that the professor who configured the section loses it: it stays in
    the offer, with its settings and students, for the professor who takes their place """
    support.enroll(app, configured['student'], 1)
    client.login(configured['dean'])
    before = stored()
    data = edit_form(professor_ids=[configured['bob'].id])
    response = client.post('/admin/offers/1/sections/1', data=data)
    assert response.status_code == 409 and response.json['confirm']['values'] == { 'remove': '1' }
    question = response.json['confirm']['question']
    assert 'CI-0112 is already configured. Prof, Ann Mora will not see it' in question
    assert 'stay for its other professors' in question
    assert stored() == before
    response = client.post('/admin/offers/1/sections/1', data={ **data, 'remove': '1' })
    assert response.status_code == 200 and section_ids() == [1]
    assert stored() == { **before, 'professors': [configured['bob'].id] }
    with app.app_context():
        assert Enrollment.exists(CourseSection.find(1), configured['student'].id)
    changes = log_events('offered_section')[-1]['data']['changes']
    assert changes['professor_user_ids'] == [before['professors'], [configured['bob'].id]]
    for name, status in (('prof', 403), ('ann', 403), ('bob', 200)):
        client.logout()
        client.login(configured[name])
        assert client.get('/section/1').status_code == status, name
        assert client.get(f'/section/1/student/{configured["student"].id}').status_code == status

def test_section_without_professors(client, configured):
    """ A section that loses every professor waits for another one in its offer """
    client.login(configured['dean'])
    response = client.post('/admin/offers/1/sections/1', data=edit_form())
    assert 'nobody attends them until' in response.json['confirm']['question']
    assert client.post('/admin/offers/1/sections/1', data=edit_form(remove='1')).status_code == 200
    assert stored()['professors'] == [] and stored()['repo'] == 'courses'

def test_unit_deletes_configured_section(client, configured, log_events):
    """ The unit deletes a section without students, also configured, with its scheme, after a
    question that tells it """
    client.login(configured['dean'])
    page = html.unescape(client.get('/unit/3?offer=1').text)
    assert 'It is already configured' in page
    assert client.post('/admin/offers/1/sections/1/delete').status_code == 200
    assert section_ids() == [] and log_events('offered_section')[-1]['data']['action'] == 'delete'
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(AssessmentScheme.id))) == 0

@pytest.mark.parametrize('kind', ['student', 'invitation', 'work'])
def test_used_section_stays_in_its_offer(client, configured, kind):
    """ A section with students, invited ones, or work of the ones who withdrew is not deleted by
    its offer, which is neither deleted nor taken back to its preparation """
    if kind == 'student':
        support.enroll(app, configured['student'], 1)
    else:
        with app.app_context():
            db.session.add(SectionInvitation(section_id=1, email='new@ucr.ac.cr')
                if kind == 'invitation' else Progress(user_id=configured['student'].id,
                    course='CI0112', section_code=f'{YEAR}a11001', evaluation='sum', grade=80))
            db.session.commit()
    support.add_offered_section(app, 1, 'CI-0113')
    client.login(configured['dean'])
    before = stored()
    response = client.post('/admin/offers/1/sections/1/delete')
    assert response.status_code == 400
    assert 'has or had students, so it stays in the offer' in response.json['errors']['section']
    for url, data, text in (('/admin/offers/1/delete', {}, 'was not deleted, because these'),
            ('/admin/offers/1/publish', { 'published': '0' }, 'goes on published, because these')):
        page = html.unescape(client.post(url, data=data, follow_redirects=True).text)
        assert text in page and 'have or had students: CI-0112 001.' in page
    assert section_ids() == [1, 2] and stored() == before
    with app.app_context():
        assert PlanOffer.find(1).is_published()

def test_delete_offer_with_configured_sections(client, configured, log_events):
    """ An offer whose sections have no students is deleted with them, and releases the commits that
    they show """
    support.add_offered_section(app, 1, 'CI-0113')
    client.login(configured['dean'])
    assert client.post('/admin/offers/1/delete').status_code == 302
    assert section_ids() == [] and log_events('plan_offer')[-1]['data']['sections'] == 2
    with app.app_context():
        assert PlanOffer.find(1) is None
        assert db.session.get(RepoCourse, 1).repo.clone().section_commits() == []

def test_offer_dates_do_not_change_configured_sections(client, configured):
    """ The professor decides the dates of the section since they configure it """
    client.login(configured['dean'])
    assert client.post('/admin/offers/1', data={ 'year': str(YEAR), 'term': 'I',
        'start_date': f'{YEAR}-04-01', 'duration': 'quarter', 'weeks': '10' }).status_code == 200
    with app.app_context():
        assert CourseSection.find(1).start_date.isoformat() == f'{YEAR}-03-15'

# Deletions out of the offer -----------------------------------------------------------------------

def test_who_deletes_the_section(client, configured, log_events):
    """ The professors of a section of an offer only archive it. Who manages its unit deletes it,
    with its row in the offer """
    client.login(configured['prof'])
    page = html.unescape(client.get('/section/1/delete').text)
    assert 'only who manages the unit deletes it' in page
    assert not re.search(r'action="?/section/1/delete', page)
    assert client.post('/section/1/delete').status_code == 403 and section_ids() == [1]
    client.logout()
    client.login(configured['dean'])
    assert 'The section leaves the offer of ECCI too.' in client.get('/section/1/delete').text
    assert client.post('/section/1/delete').status_code == 302
    assert section_ids() == []
    data = log_events('section_delete')[0]['data']
    assert (data['section_id'], data['offer_id']) == (1, 1)

def test_section_with_work_is_not_deleted(client, configured):
    """ Nobody deletes a section with work of its students, which stays in its offer too """
    with app.app_context():
        db.session.add(Progress(user_id=configured['student'].id, course='CI0112',
            section_code=f'{YEAR}a11001', evaluation='sum', grade=80))
        db.session.commit()
    client.login(configured['dean'])
    assert client.post('/section/1/delete').status_code == 302
    assert section_ids() == [1] and stored()['offer'] == 1

def set_professors(section_id: int, *users):
    """ Make the users the professors of the section """
    with app.app_context():
        db.session.get(CourseSection, section_id).professor_ids = [user.id for user in users]
        db.session.commit()

def exists(user) -> bool:
    """ Return whether the user is in the database """
    with app.app_context():
        return db.session.get(User, user.id) is not None

@pytest.mark.parametrize('names', [('prof', 'ann'), ('ann',), ()])
def test_owner_of_the_course_of_others_is_not_deleted(client, configured, admin, names):
    """ The user whose course other professors teach with, or will, is not deleted, since their
    section, with its students, would be deleted too """
    set_professors(1, *(configured[name] for name in names))
    client.login(admin)
    assert client.post(f'/admin/users/{configured["prof"].id}/delete').status_code == 302
    page = client.get('/admin/users').text
    assert 'User prof was not deleted' in page and f'CI0112 {YEAR}a11001' in page
    assert exists(configured['prof']) and section_ids() == [1]
    assert stored()['repo'] == 'courses'

def test_delete_the_only_professor(client, configured, admin):
    """ The offer keeps the section of a deleted user who taught it alone with their course, with
    its students, but without the repo """
    support.enroll(app, configured['student'], 1)
    set_professors(1, configured['prof'])
    client.login(admin)
    assert client.post(f'/admin/users/{configured["prof"].id}/delete').status_code == 302
    assert not exists(configured['prof']) and section_ids() == [1]
    assert stored() == { 'offer': 1, 'number': 1, 'repo': None, 'professors': [],
        'schedule': 'Tue 17:00-18:50, Fri 17:00-18:50' }
    with app.app_context():
        section = CourseSection.find(1)
        assert section.configured and section.course_name == 'CI0112'
        assert Enrollment.exists(section, configured['student'].id)

def test_delete_a_professor_of_the_course_of_another(client, configured, admin):
    """ The section of a deleted professor with the course of another one waits in its offer for a
    professor, and one that no unit offers passes to the owner of the course, with its scheme """
    free_id = support.add_section(app, year=YEAR, term='II')
    for section_id in (1, free_id):
        set_professors(section_id, configured['ann'])
    client.login(admin)
    assert client.post(f'/admin/users/{configured["ann"].id}/delete').status_code == 302
    assert not exists(configured['ann']) and section_ids() == [1, free_id]
    assert stored()['professors'] == []
    assert stored(free_id)['professors'] == [configured['prof'].id]
