""" The instructors of a course in its header: the authors that its catalog lists, whose emails show
the names of their accounts, with links to their pages, also in the cards of the home page. See
src/courses/instructor.py """
import html
import json
import re

import pytest

import conftest
import support

app = conftest.app

def offer(course_repo, authors):
    """ Change the authors of the sample course """
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1':
        { **support.SAMPLE_CATALOG['progra1'], 'authors': authors } }) })

def shown_instructors(client, course_repo, authors) -> list:
    """ Return the names of the instructors in the header of the sample course with those authors,
    and the addresses of their links, empty without one """
    offer(course_repo, authors)
    response = client.get('/course/CI0112')
    assert response.status_code == 200
    cell = response.text.partition('<dd class=instructors>')[2].partition('</dd>')[0]
    found = [(html.unescape(name), url)
        for url, name in re.findall(
            'contact_emergency</span> (?:<a href="?([^" >]+)"?>)?([^<]*)', cell)]
    # Each one follows an icon with a tooltip
    assert cell.count('title=Instructor') == len(found)
    return found

def test_names_of_the_instructors(client, professor, make_user, course_repo):
    """ An email shows the name of its account, by its email or else by its username, whatever its
    case, with a link to their page. A name, or an email without account, is shown as it is,
    without link, and the order is the one of the catalog """
    ada = make_user('ada', roles=('professor',), email='ada@example.com', fullname='Ada Lovelace')
    alan = make_user('alan@example.com', roles=('student', 'professor'), fullname='Alan Turing')
    client.login(professor)
    assert shown_instructors(client, course_repo, ['alan@example.com', 'Ada@Example.com',
        'Grace <b>Hopper</b>', 'nobody@example.com']) == [('Alan Turing', f'/user/{alan.id}'),
        ('Ada Lovelace', f'/user/{ada.id}'), ('Grace <b>Hopper</b>', ''),
        ('nobody@example.com', '')]
    assert client.get(f'/user/{ada.id}').status_code == 200

def test_instructors_tell_no_other_names(client, professor, make_user, course_repo):
    """ A catalog does not tell the name nor the page of a student by their email, and the page of a
    suspended professor is not linked, since nobody opens it """
    make_user('eve', email='eve@example.com', fullname='Eve Secret')
    make_user('old', roles=('professor',), email='old@example.com', status='suspended')
    client.login(professor)
    assert shown_instructors(client, course_repo, ['eve@example.com', 'old@example.com']) == [
        ('eve@example.com', ''), ('Old', '')]

def test_instructors_in_the_cards(client, professor, student, make_user, course_repo):
    """ The cards of the home page show the instructors as the header of the course """
    ada = make_user('ada', roles=('professor',), email='ada@example.com', fullname='Ada Lovelace')
    offer(course_repo, ['ada@example.com', 'Grace Hopper'])
    support.enroll(app, student, support.add_section(app))
    for user in (professor, student):
        client.login(user)
        text = client.get('/').text
        assert f'href=/user/{ada.id}>Ada Lovelace</a>, <span class=instructor>Grace Hopper' in text
        assert 'ada@example.com' not in text

@pytest.mark.parametrize('authors', ['ada@example.com', [], [3, None, ['a@b.c'], '', ' '],
    ['a\x00@example.com'], { 'a@example.com': 1 }, 7])
def test_invalid_authors(client, professor, course_repo, authors):
    """ Authors that are not a list of texts are not shown, and the page of the course works """
    client.login(professor)
    assert not shown_instructors(client, course_repo, authors)
