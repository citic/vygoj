""" The page of a user: who opens it, what each one sees in it, and the links to it. See "Page of a
user" in design/readme.adoc """
import re

import pytest

import conftest
import support

app = conftest.app

@pytest.fixture(name='people')
def fixture_people(student, professor, admin, make_user, course_repo) -> dict:
    """ The users of the tests, by their names: ann, a student of the section 1 of prof and of the
    one of other, whose course is another one, bob, a student of the section 2 of prof, and root,
    an administrator. ann and prof have an email """
    assert course_repo
    with app.app_context():
        for user in (student, professor):
            row = conftest.db.session.get(conftest.users.User, user.id)
            row.email = f'{user.username}@example.com'
        conftest.db.session.commit()
    people = { 'ann': student, 'prof': professor, 'root': admin, 'bob': make_user('bob'),
        'other': make_user('other', roles=('professor',)),
        'new': make_user('new', roles=('student', 'professor')) }
    people['sections'] = [support.add_section(app, number=number) for number in (1, 2)]
    support.enroll(app, student, people['sections'][0])
    support.enroll(app, people['bob'], people['sections'][1])
    return people

def heading(response) -> str:
    """ Return the name that the page of a user shows """
    assert response.status_code == 200
    return re.search(r'<main class="?user_page"?>.*?<h2>(.*?)</h2>', response.text, re.DOTALL)[1]

def test_who_opens_the_page(client, people):
    """ Everybody opens the page of an active professor, and only the user, their professors, and
    the administrators the one of a student. The others get 403 without the name """
    allowed = { 'ann': 'ann prof root', 'bob': 'bob prof root',
        'prof': 'ann bob prof other new root', 'root': 'root' }
    for viewer in ('ann', 'bob', 'prof', 'other', 'new', 'root'):
        client.login(people[viewer])
        for name, viewers in allowed.items():
            response = client.get(f'/user/{people[name].id}')
            if viewer in viewers.split():
                assert heading(response) == people[name].fullname, (viewer, name)
            else:
                assert response.status_code == 403, (viewer, name)
                assert people[name].fullname not in response.text

def test_ids_tell_nothing(client, people):
    """ An id that no user has answers as the one of a user whom the logged one may not see, so
    walking the ids does not tell who exists. Administrators get 404 """
    client.login(people['ann'])
    hidden = client.get(f'/user/{people["bob"].id}')
    for user_id in (999, 0, 2 ** 31, 10 ** 30):
        response = client.get(f'/user/{user_id}')
        assert (response.status_code, response.text) == (403, hidden.text)
    client.login(people['root'])
    assert client.get('/user/999').status_code == 404

def test_visitors_log_in_first(client, people):
    """ Visitors go to the login, which brings them back, also for ids that no user has """
    for user_id in (people['prof'].id, 999):
        response = client.get(f'/user/{user_id}')
        assert response.status_code == 302
        assert response.headers['Location'] == f'/user?next=/user/{user_id}'

def test_data_of_a_student(client, people):
    """ The professor of a student sees their username and email, and only the sections of theirs,
    with links to the pages of the student in them, while the student and the administrators see
    them all, with links to the courses """
    ann, section_id = people['ann'], people['sections'][0]
    links = { 'prof': f'/section/{section_id}/student/{ann.id}', 'ann': '/course/CI0112',
        'root': f'/course/CI0112?section={section_id}' }
    for viewer, link in links.items():
        client.login(people[viewer])
        response = client.get(f'/user/{ann.id}')
        assert 'ann@example.com' in response.text
        assert support.cells(response, 'number') == ['001']
        assert re.findall(r'<th scope="?row"? class="?course"?.*?href="?([^" >]+)',
            response.text) == [link]
        assert client.get(link).status_code == 200
        assert ('Courses taken with you' in response.text) == (viewer == 'prof')

def test_data_of_a_professor(client, people):
    """ Everybody sees the courses of a professor with students, but neither their username nor
    their email nor their other roles, but for the user and the administrators """
    prof = people['prof']
    client.login(people['bob'])
    response = client.get(f'/user/{prof.id}')
    assert support.cells(response, 'number') == ['002', '001']
    assert support.cells(response, 'role', 'li') == ['Professor']
    assert 'prof@example.com' not in response.text and 'class=username' not in response.text
    assert '/admin/users' not in response.text and 'Courses taken' not in response.text
    # Somebody who teaches nothing yet
    response = client.get(f'/user/{people["new"].id}')
    assert support.cells(response, 'role', 'li') == ['Professor']
    assert 'Has not taught any course' in response.text
    client.login(people['new'])
    response = client.get(f'/user/{people["new"].id}')
    assert support.cells(response, 'role', 'li') == ['Student', 'Professor']
    client.login(people['root'])
    response = client.get(f'/user/{prof.id}')
    assert 'prof@example.com' in response.text and f'/admin/users/{prof.id}' in response.text

def test_professors_who_are_not_anymore(client, people):
    """ The page of a suspended professor is only for administrators, and a professor without the
    role does not see their students """
    client.login(people['root'])
    client.post(f'/admin/users/{people["other"].id}/suspend')
    assert heading(client.get(f'/user/{people["other"].id}')) == 'Other'
    client.login(people['ann'])
    assert client.get(f'/user/{people["other"].id}').status_code == 403
    with app.app_context():
        conftest.db.session.get(conftest.users.User, people['prof'].id).roles = ['student']
        conftest.db.session.commit()
    client.login(people['prof'])
    assert client.get(f'/user/{people["ann"].id}').status_code == 403

def test_withdrawn_students(client, people):
    """ A professor does not see the page of a student whom they withdrew """
    client.login(people['prof'])
    client.post(f'/section/{people["sections"][0]}/student/{people["ann"].id}/withdraw')
    assert client.get(f'/user/{people["ann"].id}').status_code == 403

def test_log_of_the_page(client, people, log_events):
    """ The log tells who opened the page of whom, and not the pages that were not shown """
    client.login(people['prof'])
    client.get(f'/user/{people["ann"].id}')
    client.get(f'/user/{people["root"].id}')
    visits = [event for event in log_events('visit') if event['path'].startswith('/user/')]
    assert [(event['user'], event['data']) for event in visits] == [
        ('prof', { 'page_user_id': people['ann'].id })]

def test_links_to_the_page(client, people):
    """ The preferences, the page of a student in a section, and the form of the administrators link
    the page of the user """
    ann = people['ann']
    for viewer, url in (('ann', '/user'), ('root', f'/admin/users/{ann.id}'),
            ('prof', f'/section/{people["sections"][0]}/student/{ann.id}')):
        client.login(people[viewer])
        page = client.get(url).text.partition('<main')[2]
        assert re.search(rf'href="?/user/{ann.id}[" >]', page), url
