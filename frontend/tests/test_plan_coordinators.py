""" Who coordinates each emphasis of a study plan, and the courses that its emphases share (#262):
the form that names them, who sends it and who sees their names, and the copies and deletions. See
"Emphases and electives" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from db import db
from degrees.degree import StudyPlan
from degrees.plan_emphasis import PlanEmphasis
from users import User

app = conftest.app
PLAN_URL = '/admin/plans/1/coordinator'

@pytest.fixture(name='people')
def fixture_people(make_user, units) -> dict:
    """ The plan 1 of ECCI with the emphases 1 and 2 and a course, and the plan 2 without them.
    Return the head of ECCI (dean), the professors ann and eve, and a student """
    people = { **{ name: make_user(name, fullname=f'{name.title()} Mora', roles=('professor',))
        for name in ('dean', 'ann', 'eve') }, 'student': make_user('student') }
    support.set_head(app, units['ECCI'], people['dean'])
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705', 'start_year': 2020 },
        { 'code': '420706' }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1)])
    for name in ('Ciencias', 'Software'):
        support.add_emphasis(app, 1, name)
    support.add_identities(app, units['UCR'], people['ann'], people['eve'])
    return people

@pytest.fixture(name='manager')
def fixture_manager(client, people):
    """ The head of ECCI logged in """
    client.login(people['dean'])
    return client

def send_name(client, url: str, user=None, **fields):
    """ Send the form that names the user, or nobody, as the coordinator, and return the answer """
    return client.post(url, data={ 'coordinator': user.fullname if user else '',
        'coordinator_id': user.id if user else '', **fields })

def shown(page: str) -> list:
    """ Return the texts about the coordinators of the page, in order """
    return [' '.join(html.unescape(re.sub('<[^>]*>', '', text)).split())
        for text in re.findall(r'<p class="?coordinator"?[^>]*>(.*?)</p>', page, re.DOTALL)]

def stored() -> list:
    """ Return the usernames of the coordinators of the plan 1 and its emphases """
    with app.app_context():
        plan = StudyPlan.find(1)
        return [item.coordinator and item.coordinator.username for item in (plan, *plan.emphases)]

def test_name_coordinators(manager, people, log_events):
    """ The head names, changes, and removes who coordinates the common courses and each emphasis,
    all of them at sight below their names, in the emphasis that the page shows """
    page = manager.get('/unit/3?plan=1').text
    assert shown(page) == ['Coordinator: not assigned'] * 3
    response = send_name(manager, f'{PLAN_URL}?emphasis=2', people['ann'])
    assert shown(response.text) == ['Coordinator: Ann Mora', *['Coordinator: not assigned'] * 2]
    assert re.search(r'emphasis=2#curriculum"? aria-current', response.text)
    send_name(manager, '/admin/plan-emphases/2/coordinator', people['eve'])
    send_name(manager, '/admin/plan-emphases/2/coordinator', people['eve'])
    assert stored() == ['ann', None, 'eve']
    send_name(manager, PLAN_URL, remove_coordinator='y')
    assert stored() == [None, None, 'eve']
    ann, eve = people['ann'].id, people['eve'].id
    assert [event['data'] for event in log_events('study_plan', 'plan_emphasis')] == [
        { 'action': 'update', 'plan_id': 1, 'changes': { 'coordinator_user_id': [None, ann] } },
        { 'action': 'update', 'emphasis_id': 2, 'changes': { 'coordinator_user_id': [None, eve] } },
        { 'action': 'update', 'plan_id': 1, 'changes': { 'coordinator_user_id': [ann, None] } }]

def test_wrong_coordinators(manager, people):
    """ Only a professor coordinates, and the common courses of a plan without emphases, which are
    all of them, have no coordinator of their own """
    for user in (people['student'], None):
        assert 'coordinator' in send_name(manager, PLAN_URL, user).json['errors']
    assert send_name(manager, '/admin/plans/2/coordinator', people['ann']).status_code == 404
    assert send_name(manager, f'{PLAN_URL}?emphasis=9', people['ann']).status_code == 404
    response = send_name(manager, '/admin/plan-emphases/9/coordinator', people['ann'])
    assert response.status_code == 404
    assert stored() == [None] * 3 and not shown(manager.get('/unit/3?plan=2').text)

def test_who_names_and_sees_them(client, people):
    """ Only who manages the unit names them and finds professors for it. The others, also
    visitors, see only the names of the ones who coordinate """
    client.login(people['dean'])
    send_name(client, '/admin/plan-emphases/1/coordinator', people['ann'])
    found = client.get('/admin/plans/1/professors?q=eve').json['users']
    assert [user['id'] for user in found] == [people['eve'].id]
    for user in (people['eve'], people['student'], None):
        client.logout()
        if user:
            client.login(user)
        assert send_name(client, PLAN_URL, people['eve']).status_code in (302, 401, 403, 404)
        assert client.get('/admin/plans/1/professors?q=eve').status_code in (302, 401, 403, 404)
        page = client.get('/unit/3?plan=1').text
        assert shown(page) == ['Coordinator: Ann Mora'] and 'plan_coordinator_form' not in page
    assert stored() == [None, 'ann', None]

def test_copy_and_deletion(manager, people):
    """ The copy of a plan keeps its coordinators, and the plans stay without the one whose account
    is deleted """
    send_name(manager, PLAN_URL, people['ann'])
    send_name(manager, '/admin/plan-emphases/1/coordinator', people['eve'])
    assert manager.post('/admin/plans/1/copy', data={ 'code': 'copy' }) \
        .status_code == 200
    with app.app_context():
        plan = db.session.scalar(db.select(StudyPlan).filter_by(code='copy'))
        assert [item.coordinator_id for item in (plan, *plan.emphases)] == [people['ann'].id,
            people['eve'].id, None]
        db.session.delete(db.session.get(User, people['ann'].id))
        db.session.commit()
    assert stored() == [None, 'eve', None] and support.count(app, PlanEmphasis) == 4
