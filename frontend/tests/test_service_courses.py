""" The service courses of the academic units (#252), the ones that a unit teaches for the careers
of other units: the degree that every unit has for them, stored with its first study plan and
deleted with the last one, its plans, with levels instead of terms, which only take courses that the
unit teaches, and their offers, which share the sections and coordinators of the courses that are
also in a career of the unit. See "Service courses" in design/readme.adoc """
import html
import io
import json
import re

import pytest

import conftest
import support
from courses.section_calendar import today
from db import db
from degrees.degree import Degree, StudyPlan
from degrees.plan_course import InstitutionCourse
from units.academic_unit import AcademicUnit

app = conftest.app

SERVICE = { 'code': '420798', 'level': 'service', 'title': 'Service courses of Escuela de'
    ' Computación' }
PLAN = { 'code': '42079801', 'title': '', 'start_year': '2026', 'start_term': '' }
# The service plan of the school. CI-0112 is in its career too, and CI-0203 follows CI-0202
SERVICE_COURSES = [('CI-0112', 'Programación I', 4, None), ('CI-0202', 'Informática', 4, 1),
    ('CI-0101', 'Microcomputadores', 3, 1), ('CI-0203', 'Informática II', 4, 2)]

@pytest.fixture(name='school')
def fixture_school(units) -> int:
    """ The id of ECCI, whose code is 4207, with a career, whose plan 1 has CI-0112 and CI-0113 """
    with app.app_context():
        AcademicUnit.find(units['ECCI']).code = '4207'
        db.session.commit()
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705', 'start_year': 2017 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2)])
    return units['ECCI']

@pytest.fixture(name='plan_id')
def fixture_plan_id(school) -> int:
    """ The study plan in force of the service courses of the school, whose id is 2 """
    support.add_degree(app, school, plans=[{ 'code': '42079801', 'start_year': 2020 }], **SERVICE)
    support.add_plan_courses(app, 2, SERVICE_COURSES)
    return 2

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

def plans_url(unit_id: int) -> str:
    """ Return the URL that adds a plan to the service courses of the unit """
    return f'/admin/units/{unit_id}/service-plans/new'

def stored() -> dict:
    """ Return the codes of the plans of each degree of the database, by its level """
    with app.app_context():
        return { degree.level: sorted(plan.code for plan in degree.plans)
            for degree in db.session.scalars(db.select(Degree)) }

def suggested(page: str, url: str) -> dict:
    """ Return what the button of the page with the URL suggests """
    button = re.search(f'data-url="?{re.escape(url)}[^"\\s]*"? data-values=\'([^\']*)\'', page)
    return json.loads(html.unescape(button[1]))

def plain_text(page: str) -> str:
    """ Return the texts of the page, without its tags """
    return ' '.join(html.unescape(re.sub('<[^>]*>', '', page)).split())

def add_url(offer_id: int, code: str) -> str:
    """ Return the URL that adds a section of the course to the offer """
    course_id = support.institution_course_id(app, code)
    return f'/admin/offers/{offer_id}/courses/{course_id}/sections/new'

def shown_numbers(response) -> list:
    """ Return the numbers of the sections of the table of an offer """
    return re.findall(r'<button [^>]*class="choose code"[^>]*>(\d+)</button>', response.text)

# Degree -------------------------------------------------------------------------------------------

def test_degree_and_its_plans(client, admin, school, log_events):
    """ Who manages a unit sees the degree of its service courses between its careers and its free
    courses. Its first plan stores it, and the last one deletes it, both logged """
    url = f'/unit/{school}'
    assert '420798' not in client.get(url).text
    client.login(admin)
    page = client.get(url).text
    assert '420798 Service courses Service courses' in plain_text(page)
    assert page.index('degree_1') < page.index('degree_service') < page.index('degree_free')
    with app.app_context():
        year = today().year
    assert suggested(page, plans_url(school)) == { 'code': '42079801', 'start_year': year }
    response = client.post(plans_url(school), data=PLAN)
    assert response.status_code == 200 and 'degree_service' not in response.text
    # The free courses go on without plans
    assert 'degree_free' in response.text
    assert stored() == { 'bachelor': ['420705'], 'service': ['42079801'] }
    assert suggested(response.text, plans_url(school))['code'] == '42079802'
    client.logout()
    assert '420798 Service courses Service courses' in plain_text(client.get(url).text)
    client.login(admin)
    assert client.post('/admin/plans/2/delete').status_code == 302
    assert stored() == { 'bachelor': ['420705'] }
    assert [(event['data']['action'], event['data'].get('code'))
        for event in log_events('degree', 'study_plan')] == [('add', '420798'),
            ('add', '42079801'), ('delete', '42079801'), ('delete', '420798')]

def test_refused_plans(manager, units, school):
    """ The degree needs its code, and only these two degrees have plans of this kind """
    support.add_degree(app, units['EF'], code='420798')
    response = manager.post(plans_url(school), data=PLAN)
    assert response.status_code == 400
    assert '“Service courses” needs the code 420798' in response.json['errors']['code']
    assert 'service' not in stored()
    for level in ('bachelor', 'x'):
        url = f'/admin/units/{school}/{level}-plans/new'
        assert manager.post(url, data=PLAN).status_code in (404, 405)
    # Nobody chooses the level of a degree
    response = manager.post(f'/admin/units/{school}/degrees/new', data={ **SERVICE, 'code': '9' })
    assert response.status_code == 400 and list(response.json['errors']) == ['level']

# Curriculum ---------------------------------------------------------------------------------------

def test_levels(client, admin, school, plan_id):
    """ The courses are in levels, or without one, with their credits, which nobody sums because
    nobody takes all of them """
    for user in (None, admin):
        if user:
            client.login(user)
        page = client.get(f'/unit/{school}?plan={plan_id}').text
        # Without the list of the careers, whose courses have terms
        page = re.sub(r'<section class="?service_careers\b.*?</section>', '', page, flags=re.DOTALL)
        texts = plain_text(re.search(r'<section class="?curriculum\b.*?</section>', page,
            re.DOTALL)[0])
        assert all(text in texts for text in ('Level I CI-0202 4 Informática', 'Level II CI-0203 4',
            'Without a level CI-0112 4', 'the courses that the unit teaches for the degrees'))
        assert not [text for text in ('credits', 'Term I', 'Electives', 'OPT-',
            'Escuela de Computación:', 'Add an emphasis') if text in texts]
    # A new course has no suggested credits, since the service ones have some
    assert 'credits' not in suggested(client.get(f'/unit/{school}?plan={plan_id}').text,
        f'/admin/plans/{plan_id}/courses/new')

def test_courses(manager, units, school, plan_id, log_events):
    """ The plan only has courses that the unit, or a unit inside it, teaches, and neither slots nor
    emphases """
    section_id = support.add_unit(app, 'Sección de Servicio', school)
    support.add_degree(app, units['EF'], code='1', plans=[{ 'code': '1' }])
    support.add_plan_courses(app, 3, [('FS-0100', 'Física', 3, 1)])
    course = { 'code': 'CI-0108', 'name': 'Computación para economistas', 'credits': '4',
        'unit_id': str(school), 'term': '3', 'requisites': 'CI-0202' }
    url = f'/admin/plans/{plan_id}/courses/new'
    # A code alone takes the course that the institution has, with its unit
    for fields, field in (({ 'unit_id': units['EF'] }, 'unit'), ({ 'unit_id': units['FI'] },
            'unit'), ({ 'code': 'FS-0100', 'name': '' }, 'unit'), ({ 'code': 'OPT-' }, 'code')):
        response = manager.post(url, data={ **course, **fields })
        assert response.status_code == 400 and list(response.json['errors']) == [field], fields
    assert manager.post(f'/admin/plans/{plan_id}/emphases/new', data={ 'name': 'A' }) \
        .status_code == 404
    assert not log_events('plan_course', 'plan_emphasis')
    response = manager.post(url, data=course)
    assert response.status_code == 200 and 'Level III' in response.text
    assert manager.post(url, data={ **course, 'code': 'CI-0109', 'unit_id': section_id }) \
        .status_code == 200

def test_import(manager, units, plan_id):
    """ A file of courses follows the same rules """
    with app.app_context():
        AcademicUnit.find(units['EF']).course_prefixes = ['FS']
        db.session.add(StudyPlan(id=9, degree_id=StudyPlan.find(plan_id).degree_id,
            code='42079802'))
        db.session.commit()
    def send(text: str):
        return manager.post('/admin/plans/9/import', data={ 'courses': (io.BytesIO(text.encode()),
            'courses.csv') })
    page = send('code,name,credits,term\nCI-0202,,4,I\nFS-0100,Física,3,\n')
    result, = support.cells(page, 'result')
    assert 'The service courses of Escuela de Computación (ECCI) are the ones' in result
    page = send('code,name,credits,term\nCI-0202,,4,I\nCI-0101,,3,\n')
    assert support.cells(page, 'term') == ['Level I', 'Without a level']

# Careers ------------------------------------------------------------------------------------------

@pytest.fixture(name='career_id')
def fixture_career_id(units, plan_id) -> int:
    """ The study plan of a career of EF, in preparation, without courses, whose id is 3. The other
    one of its degree, 4, is in force """
    assert plan_id == 2
    support.add_degree(app, units['EF'], code='9', title='Física', plans=[{ 'code': '900' },
        { 'code': '899', 'start_year': 2020 }])
    return 3

def test_plans_take_service_courses(manager, units, school, plan_id, career_id):
    """ A plan takes a course of another unit only if it is one of its service courses, also when
    an administrator adds it """
    url = f'/admin/plans/{career_id}/courses/new'
    course = { 'code': 'CI-0113', 'name': '', 'credits': '4', 'term': '1',
        'unit_id': str(units['EF']) }
    new = { **course, 'code': 'CI-0999', 'name': 'Nuevo', 'unit_id': str(school) }
    # A course of a career of the other unit, with its data or not, and one that it does not have
    for fields in (course, { **course, 'name': 'Programación II', 'unit_id': str(school) }, new):
        response = manager.post(url, data=fields)
        assert response.status_code == 400 and list(response.json['errors']) == ['code'], fields
        assert 'is not a service course of Escuela de Computación (ECCI)' in \
            response.json['errors']['code']
    response = manager.post(url, data={ **course, 'code': 'ci-0202' })
    assert response.status_code == 200 and 'Informática' in response.text
    # Nor changing another course of the plan. Its slots may be of any unit
    with app.app_context():
        item_id = StudyPlan.find(career_id).courses[0].id
    response = manager.post(f'/admin/plan-courses/{item_id}', data=course)
    assert response.status_code == 400 and list(response.json['errors']) == ['code']
    assert manager.post(url, data={ **new, 'code': 'OPT-' }).status_code == 200
    # A course that is no longer a service one stays in the plans, and in their copies
    assert manager.post(f'/admin/plans/{plan_id}/delete').status_code == 302
    fields = { 'name': 'Informática', 'unit_id': str(school), 'credits': '3' }
    assert manager.post(f'/admin/plan-courses/{item_id}', data={ **course, 'code': 'CI-0202',
        **fields }).status_code == 200
    response = manager.post(f'/admin/plans/{career_id}/copy', data={ **PLAN, 'code': '901' })
    assert response.status_code == 200
    with app.app_context():
        copy, = (plan for plan in db.session.scalars(db.select(StudyPlan)) if plan.code == '901')
        assert sorted(item.code for item in copy.courses) == ['CI-0202', 'OPT-']

@pytest.mark.parametrize('start_year, is_offered', [(None, False), (2015, False), (2020, True),
    (2999, True)])
def test_plans_whose_courses_are_offered(manager, units, school, start_year, is_offered):
    """ The service courses are the ones of the plans that are, or will be, in force, of the unit
    that teaches them, or of one that contains it """
    support.add_degree(app, units['EF'], code='9', plans=[{ 'code': '9' }])
    support.add_degree(app, units['FI'], code='8', level='service', title='Servicio', plans=[
        { 'code': '8', 'start_year': 2018 }, { 'code': '7', 'start_year': start_year }])
    support.add_plan_courses(app, 4, [('CI-0112', '', 4, 1)])
    response = manager.post('/admin/plans/2/courses/new', data={ 'code': 'CI-0112', 'name': '',
        'credits': '4', 'term': '1', 'unit_id': str(units['EF']) })
    assert (response.status_code == 200) == is_offered
    response = manager.get(f'/admin/units/{units["EF"]}/courses?q=ci-0112')
    assert len(response.json['courses']) == is_offered and school

def test_import_of_a_career(manager, units, career_id):
    """ The file of the courses of a career follows the same rule, also for the courses whose
    letters tell another unit """
    with app.app_context():
        AcademicUnit.find(units['ECCI']).course_prefixes = ['CI']
        db.session.commit()
    def send(text: str):
        content = f'code,name,credits,term\n{text}'.encode()
        return manager.post(f'/admin/plans/{career_id}/import', data={
            'courses': (io.BytesIO(content), 'courses.csv') })
    page = send('FS-0100,Física,3,1\nCI-0113,,4,1\nCI-0999,Nuevo,4,2\nCI-0202,,4,2\n')
    assert support.cells(page, 'line', 'th') == ['3', '4']
    assert all('is not a service course' in text for text in support.cells(page, 'result'))
    page = send('FS-0100,Física,3,1\nCI-0202,,4,2\n')
    assert support.cells(page, 'unit') == ['Escuela de Física', 'Escuela de Computación']

def careers(page: str) -> list:
    """ Return the texts of the rows of the careers below the curriculum """
    section = re.search(r'<section class="?service_careers\b.*?</section>', page, re.DOTALL)[0]
    return [plain_text(row) for row in re.findall(r'<tr>.*?</tr>', section, re.DOTALL)[1:]]

def test_careers_with_the_courses(manager, units, school, plan_id, career_id):
    """ The plan of the service courses lists the careers that have them, by itself, for everybody,
    only in their plans that are, or will be, in force """
    url = f'/unit/{school}?plan={plan_id}'
    own = 'CI-0112 Programación I Plan 420705 Computación e Informática Term I Escuela de' \
        ' Computación'
    assert careers(manager.get(url).text) == [own]
    support.add_plan_courses(app, 4, [('CI-0112', '', 4, None), ('CI-0101', '', 3, 2),
        ('FS-0100', 'Física', 3, 1)])
    # Neither the plans in preparation, nor the ones of the free courses
    support.add_plan_courses(app, career_id, [('CI-0202', '', 4, 1)])
    support.add_degree(app, units['EIE'], code='7', level='free', plans=[{ 'code': '7',
        'start_year': 2020 }])
    support.add_plan_courses(app, 5, [('CI-0203', '', 4, 1)])
    expected = ['CI-0101 Microcomputadores Plan 899 Física Term II Escuela de Física', own,
        'CI-0112 Programación I Plan 899 Física Electives Escuela de Física']
    assert careers(manager.get(url).text) == expected
    manager.logout()
    page = manager.get(url).text
    assert careers(page) == expected and f'/unit/{units["EF"]}?plan=4#curriculum' in page
    # The plans of the careers have no list, and a change of the courses answers it again
    assert 'service_careers' not in manager.get(f'/unit/{units["EF"]}?plan=4').text

def test_changes_of_the_careers(manager, school, plan_id):
    """ A change of the courses of the plan answers its careers again """
    with app.app_context():
        item_id = next(item.id for item in StudyPlan.find(plan_id).courses
            if item.code == 'CI-0112')
    page = manager.post(f'/admin/plan-courses/{item_id}/delete').text
    assert not careers(page) and 'No degree has these courses in its study plan yet.' in page
    page = manager.post(f'/admin/plans/{plan_id}/courses/new', data={ 'code': 'CI-0113',
        'name': '', 'credits': '4', 'term': '1', 'unit_id': str(school) }).text
    assert careers(page) == ['CI-0113 Programación II Plan 420705 Computación e Informática'
        ' Term II Escuela de Computación']

# Offers -------------------------------------------------------------------------------------------

def test_offers_of_a_term(manager, plan_id):
    """ The service courses are offered in a term, as the ones of the careers, and never permanently
    """
    url = f'/admin/plans/{plan_id}/offers/new'
    response = manager.post(url, data={ 'year': '', 'term': '', 'duration': 'indefinite' })
    assert response.status_code == 400
    assert set(response.json['errors']) == { 'year', 'term', 'duration' }
    response = manager.post(url, data={ 'year': '2027', 'term': 'I', 'duration': 'semester' })
    assert response.status_code == 200 and 'Plan 42079801 Service courses' in \
        plain_text(response.text)
    assert suggested(response.text, url)['term'] in ('I', 'II')

def test_sections_shared_with_a_career(client, manager, school, plan_id, make_user):
    """ A course that is also in a career of the unit has the same sections, numbers, and
    coordinator in the offers of both. The other ones are only in the offer of the service courses
    """
    ann = make_user('ann', fullname='Ann Mora', roles=('professor',))
    career_id, service_id = support.add_offer(app, 1), support.add_offer(app, plan_id)
    page = manager.get(f'/unit/{school}?offer={service_id}')
    assert [text.partition(' · ')[0] for text in support.cells(page, 'term')] == ['Level I',
        'Level I', 'Level II', 'Without a level']
    data = { 'virtuality': 'in_person', 'schedule': 'L 7-9' }
    for offer_id, code, number in ((career_id, 'CI-0112', 1), (service_id, 'CI-0112', 2),
            (service_id, 'CI-0202', 1)):
        page = manager.get(f'/unit/{school}?offer={offer_id}').text
        assert suggested(page, add_url(offer_id, code)) == { 'number': f'{number:03}' }
        assert manager.post(add_url(offer_id, code), data={ **data, 'number': number }) \
            .status_code == 200
    course_id = support.institution_course_id(app, 'CI-0112')
    assert manager.post(f'/admin/offers/{service_id}/courses/{course_id}/coordinator',
        data={ 'coordinator': 'Ann Mora', 'coordinator_id': ann.id }).status_code == 200
    client.logout()
    for offer_id, numbers in ((career_id, ['001', '002']), (service_id, ['001', '001', '002'])):
        page = client.get(f'/unit/{school}?offer={offer_id}')
        # In the table and in the curriculum
        assert shown_numbers(page) == numbers and page.text.count('>Ann Mora</span>') == 2
    # The sections of a service course are as the ones of a career, not as the free ones
    assert support.section_values(app, 'kind', 'modality') == [('regular', 'regular')] * 3

@pytest.mark.parametrize('level', ['service', 'free'])
def test_schedule_without_neighbors(client, school, level):
    """ Nobody takes at once the courses of a level, so their lessons may be at the same time. Their
    corequisites may not """
    support.add_degree(app, school, plans=[{ 'code': '1', 'start_year': 2020 }],
        **{ **SERVICE, 'level': level })
    support.add_plan_courses(app, 2, SERVICE_COURSES)
    support.set_requisites(app, 2, { 'CI-0203': ('', 'CI-0202') })
    offer_id = support.add_offer(app, 2)
    page = client.get(f'/unit/{school}?offer={offer_id}').text
    courses = json.loads(html.unescape(re.search(r"data-courses='([^']*)'", page)[1]))
    assert not any(course['neighbors'] for course in courses)
    assert { course['code'] for course in courses if course['corequisites'] } == { 'CI-0202',
        'CI-0203' }

def test_course_that_no_career_has(manager, school, plan_id):
    """ A course of the plan stays in the institution, though no career has it, until the plan
    leaves it """
    with app.app_context():
        item_id = next(item.id for item in StudyPlan.find(plan_id).courses
            if item.code == 'CI-0101')
    assert manager.post('/admin/plans/1/delete').status_code == 302
    assert support.count(app, InstitutionCourse) == len(SERVICE_COURSES) and school
    assert manager.post(f'/admin/plan-courses/{item_id}/delete').status_code == 200
    assert support.institution_course_id(app, 'CI-0101') is None

# Offers of the other units ------------------------------------------------------------------------

@pytest.fixture(name='elective')
def fixture_elective(units, plan_id) -> dict:
    """ The career 3 of EF, whose plan has CI-0112 as an elective and FS-0100, and its offer, and
    the ones of the service courses of the school in the same term and in the next one, the first
    two published. Return the ids of the unit and of its offer, and of the ones of the school """
    support.add_degree(app, units['EF'], code='9', plans=[{ 'code': '9', 'start_year': 2020 }])
    support.add_plan_courses(app, 3, [('FS-0100', 'Física', 3, 1),
        ('CI-0112', 'Programación I', 4, None, units['ECCI'])])
    return { 'unit': units['EF'], 'own': support.add_offer(app, 3),
        'service': support.add_offer(app, plan_id),
        'next': support.add_offer(app, plan_id, term='II', is_published=False) }

def table_rows(page: str) -> list:
    """ Return the texts of the rows of the table of the offer, without the ones of its header """
    table = re.search(r'<div class="?table_view\b.*?</table>', page, re.DOTALL)[0]
    return [plain_text(row).replace(' edit', '').replace(' delete', '')
        for row in re.findall(r'<tr class="?offered_.*?</tr>', table, re.DOTALL)]

def test_sections_of_other_units(client, elective, school, make_user, admin):
    """ The offer of a career has the courses that other units teach, with the sections that they
    published in its term and campus, and a link to their offer, but nobody changes them there """
    ann = make_user('ann', fullname='Ann Mora', roles=('professor',))
    sam = make_user('sam', fullname='Sam Mora', roles=('professor',), status='suspended')
    support.add_team(app, 'CI-0112', ann, year=2027)
    support.add_offered_section(app, elective['service'], 'CI-0112', [ann, sam], 'L 7-9')
    support.add_offered_section(app, elective['service'], 'CI-0112', number=2, campus_code=21)
    support.add_offered_section(app, elective['next'], 'CI-0112', number=3)
    url = f'/unit/{elective["unit"]}?offer={elective["own"]}'
    texts = ['FS-0100 Física Term I · No sections', 'CI-0112 Programación I Coordinator: Ann Mora'
        ' Electives · 1 section · Escuela de Computación', '001 Ann Mora Mon 7:00-9:00 In person']
    for user in (None, ann, admin):
        if user:
            client.login(user)
        page = client.get(url).text
        rows = table_rows(page)
        # Who reads the letter of a section has the icon that opens it
        assert [re.sub('Coordinator: not assigned | add_circle| description', '', row)
            for row in rows] == texts, user
        assert ('/section/1/syllabus' in page) == bool(user)
        assert f'/unit/{school}?offer={elective["service"]}#offered_courses' in html.unescape(page)
        # Not even who may change them in the offer of the other unit
        assert '/sections/1' not in page and add_url(elective['own'], 'CI-0112') not in page
        assert (add_url(elective['own'], 'FS-0100') in page) == (user is admin)
        box = re.split(r'<li class="?course"? ', page)[2]
        assert re.findall(r'role="?tab"?\s[^>]*>([^<]*)<', box) == ['C', '01']
        assert 'Sam Mora' not in page
        if user:
            client.logout()
    # The offer of the unit that teaches them does not have the courses of the career
    assert 'FS-0100' not in client.get(f'/unit/{school}?offer={elective["service"]}').text

def test_changes_of_the_sections_of_other_units(manager, elective, log_events):
    """ The offer of a career does not add, change, delete, nor coordinate the sections of the
    courses that other units teach """
    support.add_offered_section(app, elective['service'], 'CI-0112')
    course_id = support.institution_course_id(app, 'CI-0112')
    url = f'/admin/offers/{elective["own"]}'
    data = { 'number': '2', 'virtuality': 'in_person', 'coordinator': '', 'coordinator_id': '' }
    for path in ('/sections/1', '/sections/1/delete', f'/courses/{course_id}/sections/new',
            f'/courses/{course_id}/coordinator'):
        assert manager.post(url + path, data=data).status_code == 404, path
    assert not log_events('offered_section', 'teaching_team')
    # A copy of the offer has only its own sections
    assert manager.post(f'{url}/copy', data={ 'year': '2031', 'term': 'I',
        'duration': 'semester' }).status_code == 200
    assert support.section_values(app, 'number') == [1]

def test_sections_that_other_units_did_not_publish(manager, elective):
    """ The courses of other units without published sections are only in the curriculum """
    url = f'/unit/{elective["unit"]}?offer={elective["own"]}'
    assert [row[:7] for row in table_rows(manager.get(url).text)] == ['FS-0100']
    support.add_offered_section(app, elective['service'], 'CI-0112')
    assert len(table_rows(manager.get(url).text)) == 3
    manager.post(f'/admin/offers/{elective["service"]}/publish', data={ 'published': '0' })
    page = manager.get(url).text
    assert [row[:7] for row in table_rows(page)] == ['FS-0100'] and 'Programación I' in page

def test_offer_with_only_courses_of_other_units(manager, units, elective):
    """ A plan without courses of its unit shows the ones of the others, in both views """
    support.add_degree(app, units['EIE'], code='8', plans=[{ 'code': '8', 'start_year': 2020 }])
    support.add_plan_courses(app, 4, [('CI-0112', 'Programación I', 4, 1)])
    url = f'/unit/{units["EIE"]}?offer={support.add_offer(app, 4)}'
    page = manager.get(url).text
    assert 'The plan has no courses taught by the unit.' in page and 'table_view' not in page
    support.add_offered_section(app, elective['service'], 'CI-0112')
    page = manager.get(url).text
    assert len(table_rows(page)) == 2 and 'curriculum_view' in page
    # There is nothing to import without courses of the unit
    assert not re.search(r'/admin/offers/\d+/import', page)
