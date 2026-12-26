""" The instructors of a course in its header: the authors that its catalog lists, whose emails show
the names of their accounts. See src/courses/instructor.py """
import html
import json
import re

import pytest

import conftest
import support

app = conftest.app

def shown_instructors(client, course_repo, authors) -> list:
    """ Return the names and the addresses of the links of the instructors in the header of the
    sample course with those authors """
    course = { **support.SAMPLE_CATALOG['progra1'], 'authors': authors }
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': course }) })
    response = client.get('/course/CI0112')
    assert response.status_code == 200
    cell = response.text.partition('<dd class=instructors>')[2].partition('</dd>')[0]
    found = [(html.unescape(name), url)
        for url, name in re.findall('<a href="?([^" >]+)"?>([^<]*)</a>', cell)]
    # Each one follows an icon with a tooltip
    assert cell.count('title=Instructor') == len(found)
    return found

def test_names_of_the_instructors(client, professor, make_user, course_repo):
    """ An email shows the name of its account, by its email or else by its username, whatever its
    case. A name, or an email without account, is shown as it is, and the order is the one of the
    catalog """
    make_user('ada', roles=('professor',), email='ada@example.com', fullname='Ada Lovelace')
    make_user('alan@example.com', roles=('student', 'professor'), fullname='Alan Turing')
    client.login(professor)
    names = [name for name, _ in shown_instructors(client, course_repo, ['alan@example.com',
        'Ada@Example.com', 'Grace <b>Hopper</b>', 'nobody@example.com'])]
    assert names == ['Alan Turing', 'Ada Lovelace', 'Grace <b>Hopper</b>', 'nobody@example.com']

def test_instructors_tell_no_other_names(client, professor, make_user, course_repo):
    """ A catalog does not tell the name of a student by their email """
    make_user('eve', email='eve@example.com', fullname='Eve Secret')
    client.login(professor)
    assert shown_instructors(client, course_repo, ['eve@example.com']) == [
        ('eve@example.com', '/prof/eve%40example.com')]

@pytest.mark.parametrize('authors', ['ada@example.com', [], [3, None, ['a@b.c'], '', ' '],
    ['a\x00@example.com'], { 'a@example.com': 1 }, 7])
def test_invalid_authors(client, professor, course_repo, authors):
    """ Authors that are not a list of texts are not shown, and the page of the course works """
    client.login(professor)
    assert not shown_instructors(client, course_repo, authors)
