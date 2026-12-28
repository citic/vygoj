""" The teaching teams of the courses that the academic units offer (#176): the form that names the
coordinator of each one, with its errors, who names them and who sees them, the team that several
offers share, and what happens to it when an offer is copied, moved to another term, or deleted. See
"Teaching teams" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection
from db import db
from degrees.plan_course import InstitutionCourse
from offers.plan_offer import PlanOffer
from offers.teaching_team import TeachingTeam
from units.academic_unit import AcademicUnit
from users import User

app = conftest.app

@pytest.fixture(name='people')
def fixture_people(units, make_user) -> dict:
    """ The offers 1 and 2 of ECCI (support.add_shared_offers()). Return who opens the page:
    visitor, student, ann and bob, professors, dean, who heads ECCI, and eve, another unit """
    support.add_shared_offers(app, units)
    people = { 'visitor': None, 'student': make_user('student'),
        **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
            for name in ('ann', 'bob', 'dean', 'eve') } }
    with app.app_context():
        for name, head in (('ECCI', 'dean'), ('FC', 'eve')):
            AcademicUnit.find(units[name]).head_id = people[head].id
        db.session.commit()
    return people

def team_url(code: str, offer_id: int = 1) -> str:
    """ Return where the form of the coordinator of the course is sent """
    course_id = support.institution_course_id(app, code)
    return f'/admin/offers/{offer_id}/courses/{course_id}/coordinator'

def name_coordinator(client, code: str, user, offer_id: int = 1):
    """ Send the form that names the user as the coordinator of the course, and return the
    response """
    return client.post(team_url(code, offer_id), data={ 'coordinator': user.fullname,
        'coordinator_id': user.id })

def teams() -> list:
    """ Return the course, term, and username of the coordinator of the teams of the database """
    with app.app_context():
        return sorted((team.course.code, f'{team.year}-{team.term}',
            team.coordinator and team.coordinator.username)
            for team in db.session.scalars(db.select(TeachingTeam)))

def coordinators(page: str) -> list:
    """ Return the text about the coordinator of each course of the table of a page, in order """
    return [html.unescape(re.sub(r'<[^>]*>', '', cell)).strip()
        for cell in re.findall(r'<td class="?coordinator"?>(.*?)</td>', page, re.DOTALL)]

@pytest.fixture(name='manager')
def fixture_manager(client, people):
    """ The head of ECCI logged in """
    client.login(people['dean'])
    return client

# Form ---------------------------------------------------------------------------------------------

def test_name_coordinator(manager, units, people, log_events):
    """ The form names the coordinator of a course, who may teach none of its sections, changes
    them, and removes them. Both views show them, and each change is logged once """
    page = manager.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert coordinators(page) == ['Coordinator: not assigned'] * 2
    response = name_coordinator(manager, 'CI-0112', people['ann'])
    assert response.status_code == 200
    assert coordinators(response.text) == ['Coordinator: Ann Mora', 'Coordinator: not assigned']
    assert response.text.count('>Ann Mora</button>') == 2
    assert teams() == [('CI-0112', '2027-I', 'ann')]
    # The same one again changes nothing
    assert name_coordinator(manager, 'CI-0112', people['ann']).status_code == 200
    response = name_coordinator(manager, 'CI-0112', people['bob'])
    assert coordinators(response.text)[0] == 'Coordinator: Bob Mora'
    # The box wins over the name of the field
    response = manager.post(team_url('CI-0112'), data={ 'coordinator_id': people['ann'].id,
        'remove_coordinator': 'y' })
    assert coordinators(response.text) == ['Coordinator: not assigned'] * 2
    assert teams() == [('CI-0112', '2027-I', None)]
    ann_id, bob_id = people['ann'].id, people['bob'].id
    assert [event['data'] for event in log_events('teaching_team')] == [{ 'action': 'update',
        'team_id': 1, 'team_code': 'UCR-CI0112-2027a',
        'changes': { 'coordinator_user_id': change } }
        for change in ([None, ann_id], [ann_id, bob_id], [bob_id, None])]

@pytest.mark.parametrize('value', ['', '0', '-1', 'ann', '9' * 30, '999', 'student', 'sam'])
def test_coordinator_errors(manager, people, make_user, value):
    """ Only an active professor coordinates a course """
    people['sam'] = make_user('sam', fullname='Sam Mora', roles=('professor',), status='suspended')
    if value in ('student', 'sam'):
        value = str(people[value].id)
    response = manager.post(team_url('CI-0112'), data={ 'coordinator_id': value })
    assert response.status_code == 400 and response.json['errors']
    assert teams() == []

def test_coordinator_who_is_no_longer_a_professor(manager, people):
    """ The coordinator that a course has may stay, but no other course takes them """
    name_coordinator(manager, 'CI-0112', people['ann'])
    with app.app_context():
        db.session.get(User, people['ann'].id).status = 'suspended'
        db.session.commit()
    assert name_coordinator(manager, 'CI-0112', people['ann']).status_code == 200
    assert name_coordinator(manager, 'CI-0113', people['ann']).json['errors'] == {
        'coordinator': 'Choose a professor in the list.' }

def test_courses_that_the_offer_does_not_have(manager, people):
    """ An offer only names the coordinators of its courses """
    assert name_coordinator(manager, 'MA-0291', people['ann']).status_code == 404
    assert name_coordinator(manager, 'CI-0200', people['ann']).status_code == 404
    assert name_coordinator(manager, 'CI-0112', people['ann'], offer_id=9).status_code == 404
    url = team_url('CI-0112')
    assert manager.post(f'{url}?emphasis=9', data={ 'coordinator_id': people['ann'].id }) \
        .status_code == 404
    assert teams() == []

# Who sees and names them --------------------------------------------------------------------------

@pytest.mark.parametrize('user, changes', [('visitor', False), ('student', False), ('eve', False),
    ('ann', False), ('dean', True)])
def test_who_names_coordinators(client, units, people, user, changes):
    """ Everybody sees who coordinates a course, and only who manages its unit names them. The
    others do not see the courses that nobody coordinates """
    with app.app_context():
        db.session.add(TeachingTeam(course_id=PlanOffer.find(1).plan.courses[0].course_id,
            year=2027, term='I', coordinator_id=people['ann'].id))
        db.session.commit()
    if people[user]:
        client.login(people[user])
    page = client.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert coordinators(page) == ['Coordinator: Ann Mora',
        'Coordinator: not assigned' if changes else '']
    assert ('coordinator_form' in page) == changes
    # Visitors cannot open her page, and who names the coordinators has a button there
    assert bool(re.search(r'href="?/user/\d+"?>Ann Mora</a>', page)) == \
        (user not in ('visitor', 'dean'))
    status = name_coordinator(client, 'CI-0112', people['bob']).status_code
    assert status in ((200,) if changes else (302, 401, 403))
    assert teams() == [('CI-0112', '2027-I', 'bob' if changes else 'ann')]

def test_names_that_are_not_public(client, units, people):
    """ Only who manages the unit sees a coordinator whose account is suspended """
    client.login(people['dean'])
    name_coordinator(client, 'CI-0112', people['ann'])
    with app.app_context():
        db.session.get(User, people['ann'].id).status = 'suspended'
        db.session.commit()
    url = f'/unit/{units["ECCI"]}?offer=1'
    assert coordinators(client.get(url).text)[0] == 'Coordinator: Ann Mora'
    client.logout()
    page = client.get(url).text
    assert coordinators(page) == ['', ''] and 'Ann Mora' not in page

# Offers -------------------------------------------------------------------------------------------

def test_shared_course(manager, units, people):
    """ A course has one team in a term, whatever plan offers it, and another one in other terms """
    name_coordinator(manager, 'CI-0112', people['ann'])
    support.add_offer(app, 1, term='II')
    url = f'/unit/{units["ECCI"]}?offer='
    assert [coordinators(manager.get(f'{url}{offer_id}').text)[0] for offer_id in (2, 3)] == \
        ['Coordinator: Ann Mora', 'Coordinator: not assigned']
    name_coordinator(manager, 'CI-0112', people['bob'], offer_id=2)
    name_coordinator(manager, 'CI-0112', people['ann'], offer_id=3)
    assert teams() == [('CI-0112', '2027-I', 'bob'), ('CI-0112', '2027-II', 'ann')]

def test_copy_offer(manager, people):
    """ The copy of an offer has its coordinators, but the ones who no longer are professors, and
    the ones of the courses that already have a team in the term """
    support.add_offered_section(app, 1, 'CI-0113', [people['ann']])
    name_coordinator(manager, 'CI-0112', people['ann'])
    name_coordinator(manager, 'CI-0113', people['bob'])
    name_coordinator(manager, 'CI-0200', people['eve'], offer_id=2)
    data = { 'year': '2028', 'term': 'I', 'start_date': '', 'duration': 'semester', 'weeks': '' }
    assert manager.post('/admin/offers/1/copy', data=data).status_code == 200
    copied = [('CI-0112', '2028-I', 'ann'), ('CI-0113', '2028-I', 'bob')]
    assert [team for team in teams() if team[1] == '2028-I'] == copied
    name_coordinator(manager, 'CI-0112', people['bob'])
    with app.app_context():
        db.session.get(User, people['eve'].id).status = 'suspended'
        db.session.commit()
    assert manager.post('/admin/offers/2/copy', data=data).status_code == 200
    assert [team for team in teams() if team[1] == '2028-I'] == copied

def test_delete_offer(manager, people):
    """ The teams go with the last offer of the term that has their course """
    for code, offer_id in (('CI-0112', 1), ('CI-0113', 1), ('CI-0200', 2)):
        name_coordinator(manager, code, people['ann'], offer_id)
    support.add_offered_section(app, 1, 'CI-0113')
    assert manager.post('/admin/offers/1/delete').status_code == 302
    assert teams() == [('CI-0112', '2027-I', 'ann'), ('CI-0200', '2027-I', 'ann')]
    assert manager.post('/admin/offers/2/delete').status_code == 302
    assert teams() == []

def test_change_the_term_of_an_offer(manager, people):
    """ The teams that only the offer has go with it to another term, unless their course has one
    there """
    for code in ('CI-0112', 'CI-0113'):
        name_coordinator(manager, code, people['ann'])
    data = { 'year': '2027', 'term': 'I', 'start_date': '', 'duration': 'quarter', 'weeks': '' }
    assert manager.post('/admin/offers/1', data=data).status_code == 200
    assert teams() == [('CI-0112', '2027-I', 'ann'), ('CI-0113', '2027-I', 'ann')]
    # The offer 2 stays with CI-0112 in the first term
    assert manager.post('/admin/offers/1', data={ **data, 'term': 'II' }).status_code == 200
    assert teams() == [('CI-0112', '2027-I', 'ann'), ('CI-0113', '2027-II', 'ann')]
    name_coordinator(manager, 'CI-0112', people['bob'])
    assert manager.post('/admin/offers/2', data={ **data, 'term': 'II' }).status_code == 200
    assert teams() == [('CI-0112', '2027-II', 'bob'), ('CI-0113', '2027-II', 'ann')]

def test_courses_that_leave_the_plan(manager, people):
    """ A course that left the plan keeps its coordinator while it has sections, and its team is
    deleted with it """
    section_id = support.add_offered_section(app, 1, 'CI-0113')
    with app.app_context():
        item_id = next(item.id for item in PlanOffer.find(1).plan.courses if item.code == 'CI-0113')
    assert manager.post(f'/admin/plan-courses/{item_id}/delete').status_code == 200
    response = name_coordinator(manager, 'CI-0113', people['ann'])
    assert coordinators(response.text) == ['Coordinator: not assigned', 'Coordinator: Ann Mora']
    assert manager.post(f'/admin/offers/1/sections/{section_id}/delete').status_code == 200
    assert teams() == []

def test_course_taught_by_another_unit(manager, units, people):
    """ Who manages the offer, but not the unit that teaches the course now, does not name its
    coordinator """
    support.add_offered_section(app, 1, 'CI-0113')
    url = team_url('CI-0113')
    with app.app_context():
        db.session.scalar(db.select(InstitutionCourse).filter_by(code='CI-0113')).unit_id = \
            units['EF']
        db.session.commit()
        assert db.session.scalar(db.select(CourseSection.id)) == 1
    page = manager.get(f'/unit/{units["ECCI"]}?offer=1').text
    assert 'CI-0113' in page and url not in page
    assert name_coordinator(manager, 'CI-0113', people['ann']).status_code == 403
