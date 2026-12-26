""" The Profile tab of the page of a student of a section for its professor: who the student is,
their activity in the section, the other sections that they take with the professor, and their
résumé, whose breadcrumbs go back to the tab. See "Page of a user" in design/readme.adoc """
import datetime
import json
import re

import pytest

import conftest
import support
from test_user_activity import add_activity
from courses.course_section import Enrollment
from db import db
from resumes.resume import Resume
from users import User

app = conftest.app
FIGURE = re.compile('<figure.*?</figure>', re.DOTALL)

@pytest.fixture(name='sections')
def fixture_sections(student, make_user, make_repo, course_repo) -> list:
    """ The ids of three sections of the student: the current one of the professor, an earlier one
    of theirs, and one of another professor """
    assert course_repo
    make_repo(make_user('other', roles=('professor',)), { 'vygoj.json': json.dumps({ 'progra2': {
        'type': 'course', 'name': 'CI0113', 'title': 'Programming II', 'contents': [] } }) })
    today = datetime.date.today()
    sections = [support.add_section(app, **support.TERM_SECTION),
        support.add_section(app, number=7, start_date=today - datetime.timedelta(days=400),
            end_date=today - datetime.timedelta(days=300)),
        support.add_section(app, 'CI0113', **support.TERM_SECTION)]
    for section_id in sections:
        support.enroll(app, student, section_id)
    return sections

def share_resume(student, *roles):
    """ Share the résumé of the student with the users of the roles """
    with app.app_context():
        Resume.store_sharing(student.id, shared_roles=list(roles))
        db.session.commit()

def page_url(section_id: int, student) -> str:
    """ Return the URL of the page of the student in the section """
    return f'/section/{section_id}/student/{student.id}'

def resume_url(section_id, student) -> str:
    """ Return the URL of the résumé of the student from their Profile tab in the section """
    return f'/user/{student.id}/resume?section={section_id}'

def profile(response) -> str:
    """ Return the HTML of the Profile tab, the last one of the page """
    assert response.status_code == 200
    return re.search(r'<section class="?student_profile\b.*</main>', response.text, re.DOTALL)[0]

def breadcrumbs(response) -> list:
    """ Return the URLs of the breadcrumbs of the page, without the one of the home page """
    assert response.status_code == 200
    links = re.search(r'<nav class="?breadcrumbs.*?</nav>', response.text, re.DOTALL)[0]
    return re.findall(r'href="?([^" >]+)', links)[1:]

def test_profile_of_a_student(client, professor, student, make_user, sections):
    """ The tab has the email of the student, their activity in the section of the page, beside its
    median, and the other sections of the same professor, with links to their tabs, and nothing of
    the ones of other professors """
    bob = make_user('bob')
    support.enroll(app, bob, sections[0])
    for user, visits in ((student, 5), (bob, 2)):
        add_activity(user, 3, visits=visits)
    add_activity(student, 350, '0000x00007', visits=77)
    with app.app_context():
        db.session.get(User, student.id).email = 'ann@example.com'
        db.session.commit()
    client.login(professor)
    text = profile(client.get(page_url(sections[0], student)))
    assert 'ann@example.com' in text and '3 days ago' in text
    [figure] = FIGURE.findall(text)
    assert '<svg' in figure and 'Visits: 5, ' in figure and 'Median of the section: 3.5' in figure
    # The header of the page already tells the section
    assert '<h4>' not in figure and 'Visits: 77' not in text
    links = re.findall(r'href="?(/section/[^" >]+)', text)
    assert links == [f'{page_url(sections[1], student)}#profile']
    assert 'Programming II' not in text and '/resume' not in text

def test_only_section_of_a_student(client, professor, student, course_repo):
    """ A student without activity, email, nor other sections with the professor """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    client.login(professor)
    text = profile(client.get(page_url(section_id, student)))
    assert 'No activity yet.' in text and 'never' in text
    for absent in ('Email', '<svg', 'Other courses', 'profile_facts'):
        assert absent not in text, absent

def test_resume_of_the_profile(client, professor, student, sections):
    """ The tab links the résumé only if the student shares it with the professors, and its
    breadcrumbs go back to the tab and to the students of the section """
    client.login(professor)
    url = page_url(sections[0], student)
    for roles, shown in (((), False), (('student', 'staff'), False), (('professor',), True)):
        share_resume(student, *roles)
        assert (resume_url(sections[0], student) in profile(client.get(url))) == shown, roles
    assert breadcrumbs(client.get(resume_url(sections[0], student))) == ['/#taught_courses',
        f'/section/{sections[0]}#students', f'{url}#profile']

def test_forged_sections_of_the_resume(client, professor, student, make_user, sections):
    """ The section of the address of the résumé only tells the user where they come from if it is
    theirs and has the student. Else the breadcrumbs go to the page of the user, as without it """
    share_resume(student, 'professor', 'student')
    alone = support.add_section(app, number=8)
    expected = [f'/user/{student.id}']
    client.login(professor)
    for section in (sections[2], alone, 999, 10 ** 30, -1, 'x', ''):
        assert breadcrumbs(client.get(resume_url(section, student))) == expected, section
    for viewer in (student, make_user('bob')):
        client.login(viewer)
        assert breadcrumbs(client.get(resume_url(sections[0], student))) == expected
    with app.app_context():
        db.session.execute(db.delete(Enrollment).where(Enrollment.section_id == sections[0]))
        db.session.commit()
    client.login(professor)
    assert breadcrumbs(client.get(resume_url(sections[0], student))) == expected

def test_names_of_the_students_tab(client, professor, student, sections):
    """ The names of the Students tab of a section open the profiles, and the page of the student
    does not send the professor to the page of the user """
    client.login(professor)
    page = client.get(f'/section/{sections[0]}')
    assert re.search(rf'href="?{page_url(sections[0], student)}#profile[" >]', page.text)
    assert not re.search(rf'href="?/user/{student.id}[" >]',
        client.get(page_url(sections[0], student)).text)
