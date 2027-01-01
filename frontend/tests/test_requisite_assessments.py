""" How a student did in the concepts that their course takes from the courses that it requires
(#239, src/courses/requisite_assessments.py): the courses that assess each concept, the buttons of
the page of the student for the professor, only for the concepts with assessments in the sections
that they teach, and the fragment of the side panel, with the rubric of each section, the earlier
assessments, no notes, and the link to the page of the student there; its event of the activity log,
and who gets nothing: the student, other professors, and the ones with a copy of the repo of
another. The panel in a browser is in browser/test_concept_prerequisites.py. See "Assessment of
concepts" in design/readme.adoc """
import datetime
import html
import json
import re

import pytest

import conftest
import support
from support import linked_courses
from test_concept_assessment import scale_of
from test_concept_prerequisites import MAP, assess
from courses.concept_assessment import ConceptAssessment
from courses.course_section import CourseSection, section_code
from courses.rubric import CONTINUOUS, Rubric, RubricCriterion
from db import db

app = conftest.app

# A course that requires the sample course, with the concepts of MAP: it reassesses the condition,
# and its iterator depends on it, and on the loop, which it does not reassess
SECOND = { 'type': 'course', 'name': 'CI0113', 'title': 'Programming II',
    'concept_map': { 'generics': { 'name': 'Generics',
        'reassess': ['condition'], 'concepts': { 'iterator': { 'name': 'Iterator',
            'depends_on': ['condition', 'loop'] } } } } }

def catalog_with(**courses) -> str:
    """ Return the catalog of the sample course with the concepts of MAP, and the given courses """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['concept_map'] = MAP
    return json.dumps({ **catalog, **courses })

def add_assessment(section_id: int, student, concept: str, values: tuple, created: str, **notes):
    """ Add an assessment of the concept of the student in the section, opened at noon of the given
    day (ISO) in UTC, with the values of the criteria (none without them) and the notes """
    time = datetime.datetime.fromisoformat(f'{created}T18:00:00+00:00')
    with app.app_context():
        section = db.session.get(CourseSection, section_id)
        db.session.add(ConceptAssessment(user_id=student.id, course=section.course.name,
            section_code=section_code(section), concept_code=concept, created=time, updated=time,
            criterion_values=list(values) or None, **notes))
        db.session.commit()

def enroll_in_both(course_repo, student) -> tuple[int, int]:
    """ Add SECOND to the repo of the sample course, enroll the student in a section of each
    course, and return the ids of both sections """
    course_repo.commit({ 'vygoj.json': catalog_with(progra2=SECOND) })
    sections = (support.add_section(app, term='I', number=2), support.add_section(app, 'CI0113'))
    support.require_courses(app, { 'CI0112': ('', ''), 'CI0113': ('CI0112', '') })
    for section_id in sections:
        support.enroll(app, student, section_id)
    return sections

@pytest.fixture(name='sections')
def fixture_sections(student, course_repo) -> tuple[int, int]:
    """ The ids of the sections of both courses where the student is enrolled """
    return enroll_in_both(course_repo, student)

@pytest.fixture(name='first_section')
def fixture_first_section(sections) -> int:
    """ The id of the section of the student in the sample course """
    return sections[0]

@pytest.fixture(name='second_page')
def fixture_second_page(client, professor, student, sections) -> str:
    """ The URL of the page of the student in the section of SECOND, with its professor logged
    in """
    client.login(professor)
    return f'/section/{sections[1]}/student/{student.id}'

def panel_urls(page: str) -> dict:
    """ Return the URLs of the buttons of the HTML that show the assessments of a concept in other
    courses, by the class of the button """
    return { name: html.unescape(url) for name, url in re.findall(
        r'<button type="?button"? class="?([^">]*?requisite\w*)"? data-panel-url="?([^" >]+)',
        page) }

def panel_text(response) -> str:
    """ Return the text of the fragment of the panel, without tags """
    assert response.status_code == 200
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', response.text)).split())

# Courses that assess a concept --------------------------------------------------------------------

def test_courses_that_assess_a_concept():
    """ A map knows which of the required courses assess each concept that it takes from them: the
    one that defines it, and the ones that reassess it, also through other courses. A code that
    several courses define names a different concept in each one, so only the course of the known
    one counts, and none for the concepts that the map defines """
    def course(name: str, topic: dict) -> dict:
        return { 'type': 'course', 'name': name, 'title': f'Course {name}',
            'concept_map': { 'all': topic } }
    maps = { name: value.concept_map for name, value in linked_courses({
        'c1': course('C1', { 'concepts': dict.fromkeys(['a', 'b', 'shared', 'own']) }),
        'c2': course('C2', { 'reassess': ['a'], 'concepts': { 'shared': None } }),
        'c3': course('C3', { 'reassess': ['shared', 'a'] }),
        'c4': course('C4', { 'reassess': ['a'], 'concepts': { 'own': None } }),
    }, requisites={ 'C2': ['C1'], 'C3': ['C2', 'C1'], 'C4': ['C3', 'C2', 'C1'] }).items() }
    assert { code: [course.name for course in courses]
        for code, courses in maps['C4'].assessed_in.items() } == { 'a': ['C1', 'C3', 'C2'],
            'b': ['C1'], 'shared': ['C2'] }
    assert maps['C4'].assessed_in['b'][0].title == 'Course C1'
    assert not maps['C1'].assessed_in

# Page of a student --------------------------------------------------------------------------------

def test_buttons_of_the_page(client, second_page, first_section, student):
    """ The page of a student shows a button in the concepts that the course reassesses, and in the
    prerequisites that it does not assess, only if the student has assessments with values of them
    in a course that it requires. The answers of the changes have the ones of the prerequisites,
    and the course page of the student has none """
    assert not panel_urls(client.get(second_page).text)
    add_assessment(first_section, student, 'condition', (), '2026-04-30')
    assert assess(client, second_page, 'iterator', (0, 0, 0)) == { 'iterator': 'Review first: '
        'Condition <b> (not assessed yet) · Loop (not assessed in this course)' }
    assert not panel_urls(client.get(second_page).text)
    add_assessment(first_section, student, 'condition', (1, None, None), '2026-05-30')
    add_assessment(first_section, student, 'loop', (1, 1, 1), '2026-06-14')
    # An assessment of a concept that the course does not take from the other one
    add_assessment(first_section, student, 'iterator', (1, 1, 1), '2026-06-14')
    page = client.get(second_page).text
    urls = panel_urls(page)
    assert urls == { 'requisite': f'{second_page}/concept/loop/requisites',
        'small quiet neutral material-symbols-outlined requisites_info':
            f'{second_page}/concept/condition/requisites' }
    answer = client.post_json(f'{second_page}/concept/iterator', { 'criteria': [1, 0, 0] })
    assert panel_urls(answer.get_json()['suggestions']) == { 'requisite': urls['requisite'] }
    client.login(student)
    page = client.get('/course/CI0113').text
    assert 'not assessed in this course' in page and not panel_urls(page)
    assert '/requisites' not in page

def test_assessments_in_another_course(client, second_page, first_section, student, log_events):
    """ The panel shows the assessments of the student in the course that this one requires: the
    section, the date of the last one, the achievement, the last value of each criterion with its
    level, also of an earlier assessment, and the achievement after each earlier one, never the
    notes, with a link to the concept in the page of the student there. It logs who looked at them,
    and changes neither the grade nor the suggestions """
    before = client.get(second_page).text
    add_assessment(first_section, student, 'condition', (0, None, 3), '2026-04-30',
        student_notes='Read chapter 3', professor_notes='Nervous')
    add_assessment(first_section, student, 'condition', (1, 2, None), '2026-06-14')
    add_assessment(first_section, student, 'condition', (), '2026-06-20')
    response = client.get(f'{second_page}/concept/condition/requisites')
    assert response.mimetype == 'text/html' and 'Condition &lt;b' in response.text
    text = panel_text(response)
    assert text.startswith('Condition <b> Programming I CI0112 · Section 002 (2026-I), '
        'Test Institute Achievement 67% Jun 14, 2026 Explains (30%) 1 · ')
    assert re.search(r'Applies \(40%\) 2 · .+ Transfers \(30%\) 3 · ', text)
    assert 'Earlier assessments Apr 30, 2026 30% Open the page of Ann in that section' in text
    assert text.endswith('These assessments do not count in the grade of this course.')
    assert 'chapter' not in response.text and 'Nervous' not in response.text
    url = re.search(r'<a href="?([^" >]+)', response.text)[1]
    assert url == f'/section/{first_section}/student/{student.id}#concept=condition'
    assert client.get(url).status_code == 200
    event, = log_events('concept_lookup')
    assert (event['course'], event['section_code']) == ('CI0113', '2026b00001')
    assert event['data'] == { 'assessed_user_id': student.id, 'concept': 'condition',
        'sections': [{ 'course': 'CI0112', 'section_code': '2026a00002' }] }
    grade = r'id="?section_grade"?.*?</data>'
    assert re.search(grade, client.get(second_page).text)[0] == re.search(grade, before)[0]

def test_assessments_in_several_sections(client, second_page, first_section, student):
    """ A student who repeated the other course has the assessments of each section, the ones with
    the last assessment first, each one with the rubric of its section, and the link only to the
    one where they are enrolled now """
    repeated = support.add_section(app, year=2025, term='II', number=7)
    with app.app_context():
        section = db.session.get(CourseSection, repeated)
        scale = scale_of(CONTINUOUS, [('Insufficient', 0), ('Sufficient', 67.5)])
        scale.owner_section_id = repeated
        section.assessment_scheme.concepts_component().rubric = Rubric(description='',
            owner_section_id=repeated,
            criteria=[RubricCriterion(position=position, name=name, weight=50, description='',
                scale=scale) for position, name in enumerate(('Theory', 'Practice <i>'))])
        db.session.commit()
    add_assessment(repeated, student, 'loop', (70.5, None), '2025-11-20')
    add_assessment(first_section, student, 'loop', (3, 3, 3), '2026-06-14')
    response = client.get(f'{second_page}/concept/loop/requisites')
    text = panel_text(response)
    first, last = text.split('Open the page of Ann in that section')
    assert 'Section 002 (2026-I), Test Institute Achievement 100% Jun 14, 2026' in first
    assert last.startswith(' Programming I CI0112 · Section 007 (2025-II), Test Institute '
        'Achievement 35% Nov 20, 2025 Theory (50%) 70.5 · Sufficient Practice <i> (50%) not'
        ' assessed yet')
    assert 'Earlier assessments' not in text

def test_panel_in_the_language_of_the_user(client, second_page, first_section, student):
    """ The panel is in the language of the user, with the name of the concept, the date, and the
    texts of the rubric of VygOJ in it """
    add_assessment(first_section, student, 'condition', (1, 1, 1), '2026-06-14')
    text = panel_text(client.get(f'{second_page}/concept/condition/requisites',
        headers={ 'Accept-Language': 'es' }))
    assert text.startswith('Condición <b> Programming I CI0112 · ')
    assert '33% 14 jun 2026 Explica (30%) 1 · ' in text
    assert 'Abrir la página de Ann en ese grupo' in text

# Who sees them ------------------------------------------------------------------------------------

def test_concepts_without_assessments(client, second_page):
    """ A concept of another course without assessments has an empty panel, e.g. of a page that was
    open before, and there is none for a concept that the course defines or does not know """
    text = panel_text(client.get(f'{second_page}/concept/loop/requisites'))
    assert text == 'Loop The student has no assessments of this concept in other courses.'
    for code in ('iterator', 'unknown'):
        assert client.get(f'{second_page}/concept/{code}/requisites').status_code == 404

def test_only_the_professor_of_the_section(client, second_page, first_section, student, make_user):
    """ Only the professor of the section sees the assessments of its students in other courses,
    neither the student, nor other professors or administrators, nor for a user who is not enrolled
    in the section """
    add_assessment(first_section, student, 'loop', (1, 1, 1), '2026-06-14')
    outsider = make_user('zoe')
    support.enroll(app, outsider, first_section)
    page = second_page.rsplit('/', 1)[0]
    assert client.get(f'{page}/{outsider.id}/concept/loop/requisites').status_code == 404
    for user in (student, make_user('root', ('admin',)), make_user('other', ('professor',))):
        client.login(user)
        assert client.get(f'{second_page}/concept/loop/requisites').status_code == 403

def test_copy_of_the_repo_of_another_professor(client, first_section, student, make_user,
        make_repo):
    """ A professor with a copy of the repo of another, whose courses keep their names, sees nothing
    of the students of the other one, since the courses of the copy are not theirs """
    add_assessment(first_section, student, 'condition', (1, 1, 1), '2026-06-14')
    add_assessment(first_section, student, 'loop', (1, 1, 1), '2026-06-14')
    other = make_user('eve', ('professor',))
    make_repo(other, { **support.SAMPLE_FILES,
        'vygoj.json': catalog_with(copy={ **SECOND, 'name': 'CI0114' }) })
    support.require_courses(app, { 'CI0114': ('CI0112', '') })
    section_id = support.add_section(app, 'CI0114')
    support.enroll(app, student, section_id)
    client.login(other)
    page = f'/section/{section_id}/student/{student.id}'
    assert assess(client, page, 'iterator', (0, 0, 0))
    assert not panel_urls(client.get(page).text)
    for code in ('condition', 'loop'):
        text = panel_text(client.get(f'{page}/concept/{code}/requisites'))
        assert 'no assessments' in text and 'CI0112' not in text
