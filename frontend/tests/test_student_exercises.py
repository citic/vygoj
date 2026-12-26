""" The Exercises tab of the page of a student for the professor of their section (#234,
src/courses/section_student.py, src/courses/contents_view.py): the contents of the course as the
student sees them in the course page, with their grades and dates, whose links open the reviews of
the student. Its script is tested in browser/test_student_exercises.py """
import json
import re

import pytest

import conftest
import support
from test_courses import store_grade
from test_material_dates import DATES, FUTURE, PAST, commit_dates, deadlines, states

app = conftest.app

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='classmates')
def fixture_classmates(student, make_user) -> tuple:
    """ Two students of the same section """
    return student, make_user('zoe')

def pages(client, professor, student, section_id: int, query: str = '') -> tuple:
    """ Return the course page of the student, and the page of the student for the professor, who
    ends logged in """
    client.login(student)
    course_page = client.get(f'/course/CI0112{query}')
    client.login(professor)
    student_page = client.get(f'/section/{section_id}/student/{student.id}{query}')
    assert (course_page.status_code, student_page.status_code) == (200, 200)
    return course_page, student_page

def rows(response) -> list:
    """ Return the texts of the names of the rows of the contents """
    contents = re.split(r'<tbody id="?contents_rows"?>', response.text)[1].partition('<tfoot>')[0]
    icon_or_tag = r'<(button|span) [^>]*material_icon.*?</\1>|<[^>]+>'
    return [' '.join(re.sub(icon_or_tag, ' ', text).split())
        for text in re.findall(r'<t[dh] [^>]*class="?name"?[^>]*>(.*?)</t[dh]>', contents,
            re.DOTALL)]

@pytest.mark.parametrize('period', [PAST, FUTURE])
def test_contents_as_the_student_sees_them(client, professor, classmates, course_repo, period):
    """ The page of a student starts in the tab of the contents of the course, with the same rows,
    points, dates, and grades as their course page, never the ones of the professor nor of another
    student """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **{ **period, 'number': 1 })
    student, _ = classmates
    for user, grade in zip(classmates, (40, 90)):
        support.enroll(app, user, section_id)
        store_grade(user, 'sum', grade)
    course_page, student_page = pages(client, professor, student, section_id)
    assert re.findall(r'<button [^>]*id="?(\w+)_tab"? [^>]*aria-selected="?(\w+)',
        student_page.text) == [('exercises', 'true'), ('concepts', 'false'), ('profile', 'false')]
    assert rows(student_page) == rows(course_page) == ['1. Introduction',
        '1.1 Sum of two numbers', '1.2 Echo', '1.3 Picture', '1.4 cursors']
    assert deadlines(student_page) == deadlines(course_page)
    assert states(student_page) == states(course_page) and len(states(student_page)) == 5
    for page in (course_page, student_page):
        assert re.findall(r'data-grade="?([\d.]+)', page.text) == ['40.0'], page.request.path
        assert support.cells(page, 'points') == support.cells(course_page, 'points')
    assert 'edit_deadline' not in course_page.text

@pytest.mark.parametrize('period', [PAST, FUTURE])
def test_links_to_the_reviews(client, professor, student, course_repo, period):
    """ The problems and pages link to their reviews for the student, also the ones that have not
    opened, which the student may not open """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **period)
    support.enroll(app, student, section_id)
    course_page, student_page = pages(client, professor, student, section_id)
    assert ('class="unopened"' in course_page.text
        or 'class=unopened' in course_page.text) == (period is FUTURE)
    links = re.findall(rf'href="?(/section/{section_id}/student/{student.id}/[^" >]+)',
        student_page.text)
    assert links == [f'/section/{section_id}/student/{student.id}/{material}' for material in (
        'problem/sum', 'problem/echo', 'problem/picture', 'page/cursors')]
    assert 'unopened' not in student_page.text
    assert not re.search(r'href="?/(problem|page)/', student_page.text)
    for link in links[:3]:
        assert client.get(link).status_code == 200, link

def test_drafts_and_search(client, professor, student, course_repo):
    """ The drafts are left out, as for the student, and the others keep their numbers. The search
    of the URL is in its field, whose X goes back to the page of the student """
    course_repo.commit({ 'intro/echo/info.json': json.dumps({ 'status': 'draft' }) })
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    course_page, student_page = pages(client, professor, student, section_id, '?q=1.3')
    assert rows(student_page) == rows(course_page) == ['1. Introduction',
        '1.1 Sum of two numbers', '1.3 Picture', '1.4 cursors']
    assert re.search(r'id="?q_search"?[^>]* value="?1\.3', student_page.text)
    assert re.search(rf'class="?clear"? href="?/section/{section_id}/student/{student.id}[" ]',
        student_page.text)
