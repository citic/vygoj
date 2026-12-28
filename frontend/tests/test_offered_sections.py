""" The sections of the offers of courses of the academic units (#249), which no professor opened
yet: the forms that add, change, and delete them, with their errors and limits, what they take from
the unit and the offer, the ones that several plans share, the courses that leave their plan, who
sees and changes them, the search of their professors, and the pages of the sections of the
professors, which never show them. See "Sections of an offer" in design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection
from courses.scheme_tree import remove_unused
from courses.assessment_scheme import AssessmentScheme
from db import db
from degrees.plan_course import InstitutionCourse, PlanCourse
from offers import offered_section_controller
from offers.offered_course import OfferedSection
from offers.plan_offer import PlanOffer
from units.academic_unit import AcademicUnit
from users import User

app = conftest.app

@pytest.fixture(name='people')
def fixture_people(units, make_user, professor) -> dict:
    """ The plans 1 and 2 of ECCI, in force, with the published offers 1 and 2 in the same term,
    whose courses are CI-0112, in both, CI-0113, in the first one, and CI-0200, in the second one.
    Return who opens the page: visitor, student, prof, a professor of ECCI, ann, another one, dean,
    who heads ECCI, and eve, another unit """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2010 },
        { 'code': '02', 'start_year': 2020 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2), ('MA-0291', 'Cálculo', 4, 1, units['EF'])])
    support.add_plan_courses(app, 2, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0200', 'Redes', 4, 2)])
    for plan_id in (1, 2):
        support.add_offer(app, plan_id, start_date=datetime.date(2027, 3, 8), weeks=16)
    people = { 'visitor': None, 'student': make_user('student'), 'prof': professor,
        **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
            for name in ('ann', 'dean', 'eve') } }
    support.add_professor(app, units['ECCI'], professor)
    with app.app_context():
        for name, head in (('ECCI', 'dean'), ('FC', 'eve')):
            AcademicUnit.find(units[name]).head_id = people[head].id
        AcademicUnit.find(units['UCR']).campus = 'Rodrigo Facio'
        AcademicUnit.find(units['UCR']).campus_code = 11
        db.session.commit()
    return people

@pytest.fixture(name='manager')
def fixture_manager(client, people):
    """ The head of ECCI logged in """
    client.login(people['dean'])
    return client

def course_id(code: str) -> int | None:
    """ Return the id of the course of the institution of the given code, or None """
    with app.app_context():
        return db.session.scalar(db.select(InstitutionCourse.id).filter_by(code=code))

def add_url(code: str, offer_id: int = 1) -> str:
    """ Return where the form of a new section of the course is sent """
    return f'/admin/offers/{offer_id}/courses/{course_id(code)}/sections/new'

def form(**fields) -> dict:
    """ Return the fields of the form of a section """
    return { 'number': '001', 'virtuality': 'low', 'schedule': 'K-V 17-18:50', 'room': 'Aula 102',
        **fields }

def sections() -> list:
    """ Return the offer, course, and number of the sections of the database """
    with app.app_context():
        return [(section.offer_id, section.offered_course.code, section.number) for section in
            db.session.scalars(db.select(CourseSection).order_by(CourseSection.id))]

def rows(page: str) -> list:
    """ Return the texts of the cells of the sections of an offer, in a page or fragment """
    return [[re.sub(r'\s+', ' ', html.unescape(re.sub('<[^>]*>', '', cell))).strip()
        for cell in re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL)[:5]]
        for row in re.findall(r'<tr class="?offered_section\b.*?</tr>', page, re.DOTALL)]

# Forms --------------------------------------------------------------------------------------------

def test_add_section(manager, people, units, log_events):
    """ A section takes the unit, institution, and campus of the unit, and the dates of the offer.
    The answer is the table of the courses with it, and the next number """
    professors = [people['prof'].id, people['ann'].id]
    page = manager.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert rows(page) == [] and html.unescape(page).count('{"number": "001"}') == 2
    response = manager.post(add_url('CI-0112'), data=form(professor_ids=professors))
    assert response.status_code == 200 and '<html' not in response.text
    assert rows(response.text) == [['001', 'Prof, Ann Mora', 'Tue 17:00-18:50, Fri 17:00-18:50',
        'Aula 102', 'Slightly virtual']]
    assert '"number": "002"' in html.unescape(response.text)
    with app.app_context():
        section = OfferedSection.find(1)
        assert (section.institution_id, section.unit_ids) == (units['UCR'], [units['ECCI']])
        assert (section.campus, section.campus_code) == ('Rodrigo Facio', 11)
        assert (section.period(), section.start_date, section.duration, section.weeks) == \
            ('2027-I', datetime.date(2027, 3, 8), 'semester', 16)
        assert (section.course_id, section.commit, section.assessment_scheme_id) == (None,) * 3
    assert [event['data'] for event in log_events('offered_section')] == [{ 'action': 'add',
        'section_id': 1, 'offer_id': 1, 'course_code': 'CI-0112', 'number': 1,
        'professor_user_ids': professors, 'lessons': [[2, '17:00', '18:50'], [5, '17:00', '18:50']],
        'room': 'Aula 102', 'virtuality': 'low' }]

def test_edit_section(manager, people, log_events):
    """ Only what changed is logged. The professors stay in the order of the form """
    support.add_offered_section(app, 1, 'CI-0112', [people['prof'], people['ann']], 'L 9-12')
    data = form(number='7', schedule='J 10-12, L 9-12', room='', virtuality='in_person',
        professor_ids=[people['ann'].id, people['eve'].id])
    for _ in range(2):
        response = manager.post('/admin/offers/1/sections/1', data=data)
        assert rows(response.text) == [['007', 'Ann Mora, Eve Mora',
            'Mon 9:00-12:00, Thu 10:00-12:00', '', 'In person']]
    assert [event['data'] for event in log_events('offered_section')] == [{ 'action': 'update',
        'section_id': 1, 'course_code': 'CI-0112', 'changes': { 'number': [1, 7],
            'professor_user_ids': [[people['prof'].id, people['ann'].id],
                [people['ann'].id, people['eve'].id]],
            'lessons': [[[1, '09:00', '12:00']],
                [[1, '09:00', '12:00'], [4, '10:00', '12:00']]] } }]
    # A section needs neither professors nor lessons
    response = manager.post('/admin/offers/1/sections/1', data=form(schedule=''))
    assert rows(response.text) == [['001', 'To be assigned', '', 'Aula 102', 'Slightly virtual']]

@pytest.mark.parametrize('fields, name', [
    ({ 'number': '' }, 'number'), ({ 'number': '0' }, 'number'),
    ({ 'number': '1000' }, 'number'), ({ 'number': 'x' }, 'number'), ({ 'number': '2' }, 'number'),
    ({ 'virtuality': 'x' }, 'virtuality'), ({ 'virtuality': '' }, 'virtuality'),
    ({ 'schedule': 'L 9' }, 'schedule'),
    ({ 'schedule': 'L 9-10' + ' ' * 9 + 'x' * 200 }, 'schedule'),
    ({ 'room': 'x' * 101 }, 'room'), ({ 'professor_ids': ['x'] }, 'professor_ids'),
    ({ 'professor_ids': ['9' * 30] }, 'professor_ids'),
    ({ 'professor_ids': [999] }, 'professor_ids')])
def test_invalid_sections(manager, log_events, fields, name):
    """ The errors of the forms are answered by field, and nothing is stored """
    for number in (2, 3):
        support.add_offered_section(app, 1, 'CI-0112', number=number)
    for url in (add_url('CI-0112'), '/admin/offers/1/sections/2'):
        response = manager.post(url, data=form(**fields))
        assert response.status_code == 400 and list(response.json['errors']) == [name]
    assert sections() == [(1, 'CI-0112', 2), (1, 'CI-0112', 3)]
    assert log_events('offered_section') == []

def test_professors_of_a_section(manager, people, make_user):
    """ The professors are up to 5 active users with that role, once each. Who lost the role stays
    in the sections that they had """
    others = [make_user(f'p{number}', roles=('professor',)).id for number in range(5)]
    suspended = make_user('sam', roles=('professor',), status='suspended').id
    for ids in ([people['student'].id], [suspended], [others[0], others[0]],
            [people['prof'].id, *others]):
        response = manager.post(add_url('CI-0112'), data=form(professor_ids=ids))
        assert list(response.json['errors']) == ['professor_ids'], ids
    assert manager.post(add_url('CI-0112'), data=form(professor_ids=others)).status_code == 200
    with app.app_context():
        db.session.get(User, others[0]).roles = ['student']
        db.session.commit()
    url = '/admin/offers/1/sections/1'
    assert manager.post(url, data=form(professor_ids=others[:2])).status_code == 200
    assert manager.post(url, data=form(professor_ids=others[1:])).status_code == 200
    assert manager.post(url, data=form(professor_ids=others[:1])).status_code == 400

def test_limit_of_sections(manager, monkeypatch):
    """ An offer has up to MAX_OFFER_SECTIONS """
    monkeypatch.setattr(offered_section_controller, 'MAX_OFFER_SECTIONS', 1)
    assert manager.post(add_url('CI-0112'), data=form()).status_code == 200
    response = manager.post(add_url('CI-0113'), data=form())
    assert response.json['errors'] == { 'number': 'An offer has at most 1 sections.' }

def test_courses_that_are_not_offered(manager):
    """ A section is of a course that the unit teaches in the plan of the offer """
    for url in (add_url('MA-0291'), add_url('CI-0200'), '/admin/offers/1/courses/999/sections/new',
            add_url('CI-0112', offer_id=9)):
        assert manager.post(url, data=form()).status_code == 404, url
    assert sections() == []

def test_delete_section(manager, log_events):
    """ A deleted section leaves its number for the next one """
    for number in (1, 2):
        support.add_offered_section(app, 1, 'CI-0112', schedule='L 9-12', number=number)
    response = manager.post('/admin/offers/1/sections/1/delete')
    assert response.status_code == 200 and [row[0] for row in rows(response.text)] == ['002']
    assert sections() == [(1, 'CI-0112', 2)]
    assert manager.post('/admin/offers/1/sections/1/delete').status_code == 404
    assert '"number": "001"' in html.unescape(response.text)
    assert [event['data'] for event in log_events('offered_section')] == [{ 'action': 'delete',
        'section_id': 1, 'offer_id': 1, 'course_code': 'CI-0112', 'number': 1,
        'professor_user_ids': [], 'lessons': [[1, '09:00', '12:00']], 'room': '',
        'virtuality': 'in_person' }]

# Offers -------------------------------------------------------------------------------------------

def test_shared_courses(manager, units):
    """ The section of a course that two plans have is in the offers of both, once, and changes from
    any of them """
    support.add_offered_section(app, 1, 'CI-0112')
    support.add_offered_section(app, 1, 'CI-0113')
    url = f'/unit/{units["ECCI"]}?offer='
    assert [len(rows(manager.get(f'{url}{offer_id}').text)) for offer_id in (1, 2)] == [2, 1]
    assert manager.post(add_url('CI-0112', offer_id=2), data=form()).json['errors'] == {
        'number': 'The course has another section with this number.' }
    response = manager.post('/admin/offers/2/sections/1', data=form(room='Lab'))
    assert [row[3] for row in rows(response.text)] == ['Lab']
    # The offer of the plan 2 does not show this one
    assert manager.post('/admin/offers/2/sections/2', data=form()).status_code == 404
    response = manager.post('/admin/offers/2/sections/1/delete')
    assert response.status_code == 200 and rows(response.text) == []
    assert sections() == [(1, 'CI-0113', 1)]

def test_delete_offer_with_sections(manager, log_events):
    """ The sections of a deleted offer are deleted, but the ones of the courses of another offer of
    the unit in the term, which go on in it """
    support.add_offered_section(app, 1, 'CI-0112')
    support.add_offered_section(app, 1, 'CI-0113', schedule='L 9-12')
    support.add_offered_section(app, 2, 'CI-0200')
    assert manager.post('/admin/offers/1/delete').status_code == 302
    assert sections() == [(2, 'CI-0112', 1), (2, 'CI-0200', 1)]
    assert manager.post('/admin/offers/2/delete').status_code == 302
    assert sections() == []
    assert [event['data']['sections'] for event in log_events('plan_offer')] == [1, 2]

def test_offers_beside_the_sections_of_professors(manager, course_repo):
    """ The sections that are of no offer do not keep the unit from adding offers """
    assert course_repo
    support.add_section(app)
    data = { 'year': '2028', 'term': 'I', 'start_date': '', 'duration': 'semester', 'weeks': '' }
    assert manager.post('/admin/plans/1/offers/new', data=data).status_code == 200

def test_edit_offer_with_sections(manager):
    """ The sections follow the dates of their offer, whose term does not change """
    support.add_offered_section(app, 1, 'CI-0112')
    offer = { 'year': '2027', 'term': 'I', 'start_date': '2027-03-15', 'duration': 'quarter',
        'weeks': '12' }
    assert manager.post('/admin/offers/1', data=offer).status_code == 200
    with app.app_context():
        section = OfferedSection.find(1)
        assert (section.start_date, section.duration, section.weeks) == \
            (datetime.date(2027, 3, 15), 'quarter', 12)
    for fields in ({ 'term': 'II' }, { 'year': '2028', 'start_date': '' }):
        response = manager.post('/admin/offers/1', data={ **offer, **fields })
        assert list(response.json['errors']) == ['term'], fields
    assert manager.post('/admin/offers/2', data={ **offer, 'term': 'II' }).status_code == 200

def test_courses_that_leave_the_plan(manager, units):
    """ A course that leaves its plan stays in the offer while it has sections, without new ones,
    and is deleted with the last one """
    support.add_offered_section(app, 1, 'CI-0113')
    url, page_url = add_url('CI-0113'), f'/unit/{units["ECCI"]}?offer=1'
    with app.app_context():
        item_id = db.session.scalar(db.select(PlanCourse.id)
            .filter_by(course_id=course_id('CI-0113')))
    assert manager.post(f'/admin/plan-courses/{item_id}/delete').status_code == 200
    page = html.unescape(manager.get(page_url).text)
    assert 'No longer in the plan · 1 section' in page and url not in page and len(rows(page)) == 1
    assert manager.post(url, data=form()).status_code == 404
    assert manager.post('/admin/offers/1/sections/1', data=form()).status_code == 200
    response = manager.post('/admin/offers/1/sections/1/delete')
    assert response.status_code == 200 and 'CI-0113' not in response.text
    assert course_id('CI-0113') is None

# Curriculum ---------------------------------------------------------------------------------------

def tabs(text: str) -> dict:
    """ Return the texts of the tabs of each course in the curriculum of the page, with the button
    that adds a section between brackets, by the codes of the courses, empty for the ones without
    tabs """
    boxes = re.split(r'<li class="?course"? ', text)[1:]
    return { re.search(r'class="?code"?>([^<]*)<', box)[1]:
        re.findall(r'role="?tab"?\s[^>]*>([^<]*)<', box)
        + [f'[{label}]' for label in re.findall(r'class="?add_section"?[^>]*>([^<]*)<', box)]
        for box in boxes }

def test_curriculum_of_an_offer(manager, units, people):
    """ The courses that the unit teaches have a tab per section, and the one of the next number for
    who changes them, but not the ones of other units, nor the slots """
    support.add_plan_courses(app, 1,
        [('OPT-', 'Optativa', 3, 2), ('CI-0141', 'Seguridad', 3, None)])
    for number in (1, 2, 101):
        support.add_offered_section(app, 1, 'CI-0112', [people['prof']], number=number)
    url = f'/unit/{units["ECCI"]}?offer=1'
    assert tabs(manager.get(url).text) == { 'CI-0112': ['C', '01', '02', '101', '[03]'],
        'MA-0291': [], 'CI-0113': ['C', '[01]'], 'OPT-': [], 'CI-0141': ['C', '[01]'] }
    # The button sends the least data of a section
    data = { 'number': '3', 'virtuality': 'in_person' }
    response = manager.post(add_url('CI-0112'), data=data)
    assert tabs(response.text)['CI-0112'] == ['C', '01', '02', '03', '101', '[04]']
    manager.logout()
    assert tabs(manager.get(url).text) == { 'CI-0112': ['C', '01', '02', '03', '101'],
        'MA-0291': [], 'CI-0113': [], 'OPT-': [], 'CI-0141': [] }

def test_emphases_of_an_offer(manager, units):
    """ The curriculum has the common courses, or the ones of the emphasis of the URL, which the
    changes keep, while the table has every course. A wrong emphasis changes nothing """
    emphasis_id = support.add_emphasis(app, 1, 'Redes', ['CI-0113'])
    other_id = support.add_emphasis(app, 2, 'Otro')
    url = f'/unit/{units["ECCI"]}?offer=1'
    page = manager.get(url).text
    assert set(tabs(page)) == { 'CI-0112', 'MA-0291' } and 'offered_course_' in page
    assert f'offered_course_{course_id("CI-0113")}' in page
    page = html.unescape(manager.get(f'{url}&emphasis={emphasis_id}').text)
    assert set(tabs(page)) == { 'CI-0112', 'MA-0291', 'CI-0113' }
    change_url = f'{add_url("CI-0113")}?emphasis='
    assert f'{change_url}{emphasis_id}' in page
    assert tabs(manager.post(f'{change_url}{emphasis_id}', data=form()).text)['CI-0113'] == \
        ['C', '01', '[02]']
    assert manager.get(f'{url}&emphasis={other_id}').status_code == 404
    for wrong in (other_id, 99, 'x'):
        for path in (add_url('CI-0113'), '/admin/offers/1/sections/1',
                '/admin/offers/1/sections/1/delete'):
            response = manager.post(f'{path}?emphasis={wrong}', data=form(number='7'))
            assert response.status_code == 404, (path, wrong)
    assert sections() == [(1, 'CI-0113', 1)]

def test_sections_out_of_the_curriculum(manager, units):
    """ The curriculum tells the courses that left the plan with sections, which are only in the
    table """
    support.add_offered_section(app, 1, 'CI-0113')
    url = f'/unit/{units["ECCI"]}?offer=1'
    hint = 'their sections are only in the table: CI-0113'
    assert hint not in manager.get(url).text
    with app.app_context():
        db.session.delete(db.session.scalar(db.select(PlanCourse)
            .filter_by(course_id=course_id('CI-0113'))))
        db.session.commit()
    page = manager.get(url).text
    assert hint in page and 'CI-0113' not in tabs(page) and len(rows(page)) == 1

def test_box_of_a_section_of_another_unit(client, units, people, admin):
    """ The box of a section that another unit offers shows it, without its form """
    support.add_degree(app, units['FI'], plans=[{ 'code': '09', 'start_year': 2010 }], code='900')
    support.add_plan_courses(app, 3, [('CI-0112', 'Programación I', 4, 1)])
    support.add_offer(app, 3)
    support.add_offered_section(app, 3, 'CI-0112', [people['prof']], 'L 9-12', number=5)
    url = f'/unit/{units["ECCI"]}?offer=1'
    for user, can_change in ((people['dean'], False), (admin, True)):
        client.login(user)
        page = html.unescape(client.get(url).text)
        assert tabs(page)['CI-0112'] == ['C', '05', '[01]']
        assert ('/admin/offers/1/sections/1' in page) == can_change
        client.logout()

# Week schedule ------------------------------------------------------------------------------------

def scheduled(page: str) -> dict:
    """ Return the courses of the schedule of the page or fragment, by their codes, with the codes
    of their neighbors and corequisites instead of their ids """
    text = re.search(r"data-courses='([^']*)'", page)[1]
    courses = json.loads(html.unescape(text))
    codes = { course['id']: course['code'] for course in courses }
    return { course['code']: { **course, **{ kind: sorted(codes[id_] for id_ in course[kind])
        for kind in ('neighbors', 'corequisites') } } for course in courses }

def test_neighbors_and_corequisites(manager, units):
    """ The neighbors of a course are the ones of its term in some emphasis, also of other units,
    and its corequisites are in both senses, whatever their terms. Slots and electives have no
    neighbors """
    support.add_plan_courses(app, 1, [('OPT-', 'Optativa', 3, 1),
        ('CI-0141', 'Seguridad', 3, None), ('CI-0131', 'Redes I', 3, 2),
        ('CI-0132', 'Software I', 3, 2)])
    support.set_requisites(app, 1, { 'CI-0131': ('CI-0112', 'CI-0113, CI-0999'),
        'CI-0141': ('', 'CI-0112') })
    for name, code in (('Redes', 'CI-0131'), ('Software', 'CI-0132')):
        support.add_emphasis(app, 1, name, [code])
    courses = scheduled(manager.get(f'/unit/{units["ECCI"]}?offer=1').text)
    assert { code: (course['neighbors'], course['corequisites'])
            for code, course in courses.items() } == {
        'CI-0112': (['MA-0291'], ['CI-0141']), 'MA-0291': (['CI-0112'], []),
        'CI-0113': (['CI-0131', 'CI-0132'], ['CI-0131']), 'CI-0131': (['CI-0113'], ['CI-0113']),
        'CI-0132': (['CI-0113'], []), 'CI-0141': ([], ['CI-0112']) }

def test_sections_of_the_schedule(manager, units, people):
    """ The schedule has the lessons of the sections in minutes, and the ones that other units
    published for the courses of the plan, in the term and campus of the offer. A change answers
    them again, and each user gets only what they see """
    support.add_degree(app, units['EF'], plans=[{ 'code': '09', 'start_year': 2010 }], code='900')
    support.add_plan_courses(app, 3, [('MA-0291', 'Cálculo', 4, 1)])
    support.add_offer(app, 3)
    support.add_offer(app, 3, is_published=False, term='II')
    support.add_offered_section(app, 3, 'MA-0291', [people['eve']], 'L 7-8:50', room='FM 1')
    for offer_id, fields in ((3, { 'number': 2, 'campus_code': 21 }), (4, { 'number': 3 })):
        support.add_offered_section(app, offer_id, 'MA-0291', **fields)
    response = manager.post(add_url('CI-0112'), data=form(professor_ids=[people['ann'].id]))
    courses = scheduled(response.text)
    lessons = [[2, 1020, 1130], [5, 1020, 1130]]
    assert courses['CI-0112']['sections'] == [{ 'id': 4, 'number': '001', 'lessons': lessons,
        'details': 'Ann Mora · Aula 102 · Slightly virtual' }]
    assert [(section['number'], section['lessons']) for section in
        courses['MA-0291']['sections']] == [('001', [[1, 420, 530]])]
    # The names of the professors who are not public, as in the table
    is_public = 'Eve Mora' in courses['MA-0291']['sections'][0]['details']
    with app.app_context():
        assert is_public == db.session.get(User, people['eve'].id).has_public_name()
        PlanOffer.find(3).publish(False)
        db.session.commit()
    page = manager.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert scheduled(page)['MA-0291']['sections'] == [] and 'clashes' in page
    manager.logout()
    page = manager.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert scheduled(page)['CI-0112']['sections'][0]['lessons'] == lessons
    assert 'clashes' not in page

# Who sees and changes them ------------------------------------------------------------------------

@pytest.mark.parametrize('name, changes', [('visitor', False), ('student', False), ('eve', False),
    ('prof', False), ('dean', True)])
def test_who_changes_sections(client, units, people, name, changes):
    """ Everybody sees the sections of a published offer, and only who manages the unit changes them
    and searches professors """
    support.add_offered_section(app, 1, 'CI-0112', [people['prof']], 'L 9-12', room='Aula 102')
    if people[name]:
        client.login(people[name])
    page = client.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert rows(page) == [['001', 'Prof', 'Mon 9:00-12:00', 'Aula 102', 'In person']]
    assert ('offered_section_form' in page) == ('data-professors' in page) == changes
    assert ('/user/' in page[page.index('offered_courses_title'):page.index('</main>')]) \
        == (name != 'visitor')
    urls = [add_url('CI-0112'), '/admin/offers/1/sections/1', '/admin/offers/1/sections/1/delete']
    for number, url in enumerate(urls, 5):
        status = client.post(url, data=form(number=number)).status_code
        assert status in ((200,) if changes else (302, 401, 403)), url
    assert (sections() != [(1, 'CI-0112', 1)]) == changes
    response = client.get('/admin/offers/1/professors?q=mora')
    assert (response.status_code == 200) == changes

def test_names_that_are_not_public(client, units, people, make_user):
    """ Only who manages the unit sees a suspended professor, or the username of who has no name """
    sam = make_user('sam', fullname='Sam Mora', roles=('professor',), status='suspended')
    nia = make_user('nia', fullname='', roles=('professor',))
    support.add_offered_section(app, 1, 'CI-0112', [sam, people['ann'], nia])
    support.add_offered_section(app, 1, 'CI-0113', [sam])
    url = f'/unit/{units["ECCI"]}?offer=1'
    for user in (None, people['prof']):
        if user:
            client.login(user)
        page = client.get(url).text
        assert [row[1] for row in rows(page)] == ['Ann Mora', 'To be assigned']
        assert 'Sam Mora' not in page
    client.logout()
    client.login(people['dean'])
    assert [row[1] for row in rows(client.get(url).text)] == ['Sam Mora, Ann Mora, nia', 'Sam Mora']

def test_sections_of_an_offer_in_preparation(client, units, people):
    """ The public offer of a plan does not show the sections that another offer in preparation
    shares with it """
    support.add_offered_section(app, 2, 'CI-0112')
    with app.app_context():
        PlanOffer.find(2).publish(False)
        db.session.commit()
    url = f'/unit/{units["ECCI"]}?offer=1'
    assert rows(client.get(url).text) == []
    for name, count in (('student', 0), ('prof', 1), ('dean', 1)):
        client.login(people[name])
        assert len(rows(client.get(url).text)) == count, name
        client.logout()

def test_search_professors(manager, people, make_user):
    """ The search finds the active professors, the ones of the unit first """
    make_user('mora', fullname='Zoe Mora', roles=('student',))
    make_user('sam', fullname='Sam Mora', roles=('professor',), status='suspended')
    with app.app_context():
        db.session.get(User, people['prof'].id).fullname = 'Zacarías Mora'
        db.session.commit()
    def found(text: str) -> list:
        response = manager.get('/admin/offers/1/professors', query_string={ 'q': text })
        assert response.headers['Cache-Control'] == 'no-store'
        return [user['name'] for user in response.json['users']]
    assert found('MORA') == ['Zacarías Mora', 'Ann Mora', 'Dean Mora', 'Eve Mora']
    assert found('zacarias') == ['Zacarías Mora'] and found('eve')[0] == 'Eve Mora'
    assert found('m') == found('') == found('%%') == []
    assert manager.get('/admin/offers/9/professors?q=mora').status_code == 404

# Sections of professors ---------------------------------------------------------------------------

def test_unopened_sections_are_only_in_the_offer(client, units, people, admin, course_repo): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ A section that no professor opened is in no list of sections, but the one of its professors
    (test_assigned_sections.py), is not found by its id, nor counts in its unit """
    assert course_repo
    support.add_offered_section(app, 1, 'CI-0112', [people['prof']])
    own_id = support.add_section(app, unit_ids=[units['ECCI']], number=2)
    for name in ('ann', 'student'):
        client.login(people[name])
        page = client.get('/').text
        assert 'Programación I' not in page and '2027' not in page
        for path in ('/section/1', '/section/1/delete', '/section/1/signatures'):
            assert client.get(path).status_code in (403, 404), path
        assert client.post('/section/1/enroll').status_code in (302, 404)
        client.logout()
    client.login(admin)
    assert client.get('/section/1/delete').status_code == 404
    for unit in ('UCR', 'ECCI'):
        response = client.get(f'/admin/units/{units[unit]}/sections')
        assert support.cells(response, 'number') == ['002'], unit
    with app.app_context():
        assert CourseSection.find(1) is None and CourseSection.find(own_id).number == 2

def test_schemes_are_removed_beside_unopened_sections(people, course_repo):
    """ The unused assessment schemes are deleted though a section has none """
    assert course_repo and people
    support.add_offered_section(app, 1, 'CI-0112')
    support.add_section(app)
    with app.app_context():
        course = db.session.scalar(db.select(CourseSection.course_id)
            .where(CourseSection.course_id.is_not(None)))
        db.session.add(AssessmentScheme(course_id=course))
        db.session.commit()
        def count() -> int:
            return db.session.scalar(db.select(db.func.count()).select_from(AssessmentScheme))
        assert count() == 2
        remove_unused(course, None)
        assert count() == 1
