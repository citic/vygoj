""" The concepts of the courses where they are taught (#262, src/outlines/course_place.py,
linked_map.py, and map_change.py): the outline in force in the term of a section gives them, instead
of the concept map of the repo of its professor; the courses that the study plan requires; and what
a change of the outlines or of the requisites does to the sections that already assessed their
concepts. See "Concepts of the outlines" in design/readme.adoc """
import datetime
import html
import json

import pytest

import conftest
import support
from test_page_changes import warnings
from test_requisite_assessments import add_assessment
from courses.course_controller import CourseController
from courses.course_grade import CourseGrade, store_grades
from courses.course_section import CourseSection
from courses.repo_course import RepoCourse
from db import db
from degrees.plan_course import InstitutionCourse, PlanCourse
from outlines import linked_map
from outlines.course_outline import CourseOutline
from outlines.linked_map import required_courses

app = conftest.app

# The concepts of the repo of the professor, and the ones of the outlines of the course
REPO_MAP = { 'repo': { 'name': 'Repo', 'concepts': { 'loop': 'Loop', 'goto': 'Goto' } } }
OLD_MAP = { 'old': { 'name': 'Old', 'concepts': { 'loop': 'Old loop', 'array': 'Array' } } }
NEW_MAP = { 'new': { 'name': 'New', 'concepts': { 'loop': 'New loop', 'list': 'List' } } }

def catalog_with(**courses) -> dict:
    """ Return the files of a repo with the sample course, with REPO_MAP, and the given ones """
    return { 'vygoj.json': json.dumps({ 'progra1': { **support.SAMPLE_CATALOG['progra1'],
        'concept_map': REPO_MAP }, **courses }) }

@pytest.fixture(name='repo')
def fixture_repo(course_repo) -> support.CourseRepoBuilder:
    """ The repo of the professor, whose sample course has REPO_MAP """
    course_repo.commit(catalog_with())
    return course_repo

def outline(start: tuple, concept_map: dict | None, course: str = 'CI0112', **fields) -> int:
    """ Add an outline of the course with the map, in force from the year and term """
    return support.add_outline(app, course, start, concept_map=concept_map, **fields)

def concepts_of(section_id: int = None) -> dict:
    """ Return the names of the concepts that the sample course assesses in the section, or in the
    last pull of its repo, {code: name}, as a request gets them """
    with app.test_request_context():
        section = section_id and db.session.get(CourseSection, section_id)
        course = CourseController.section_course(section) if section \
            else CourseController.load_course(RepoCourse.named('CI0112')[0])
        return { code: course.concept_map.name(code, 'en')
            for code in course.concept_map.concepts }

def warnings_of(client) -> list:
    """ Return the warnings of the problem sum about the concept map for the logged user """
    return [text for text in warnings(client.get('/problem/CI0112/sum').text)
        if 'concept_map' in text]

# The outline in force -----------------------------------------------------------------------------

@pytest.mark.usefixtures('repo')
def test_map_of_the_outline():
    """ The sections take the concepts of the outline in force in their term, and the ones of the
    repo before the first outline """
    sections = [support.add_section(app, year=year, term='I', number=1)
        for year in (2024, 2025, 2026)]
    assert [list(concepts_of(section)) for section in sections] == [['loop', 'goto']] * 3
    outline((2025, 'I'), OLD_MAP)
    outline((2026, 'I'), NEW_MAP)
    assert [concepts_of(section) for section in sections] == [{ 'loop': 'Loop', 'goto': 'Goto' },
        { 'loop': 'Old loop', 'array': 'Array' }, { 'loop': 'New loop', 'list': 'List' }]

@pytest.mark.usefixtures('repo')
def test_outline_without_contents():
    """ An outline without contents, or that is not published, leaves the concepts of the repo """
    section_id = support.add_section(app)
    outline((2026, 'I'), None)
    outline((None, ''), NEW_MAP)
    assert list(concepts_of(section_id)) == ['loop', 'goto']

def test_warning_of_two_maps(client, professor, repo):
    """ The professor of a course whose outline replaces the concept map of their repo knows it in
    the pages of its problems, until they remove that map """
    support.add_section(app)
    client.login(professor)
    assert not warnings_of(client)
    outline((2026, 'I'), NEW_MAP)
    shown = warnings_of(client)
    assert len(shown) == 1 and 'in force since 2026-I' in shown[0]
    course = { **support.SAMPLE_CATALOG['progra1'] }
    del course['concept_map']
    repo.commit({ 'vygoj.json': json.dumps({ 'progra1': course }) })
    assert not warnings_of(client)

def test_course_without_sections(professor, units, repo):
    """ The last pull of a course without sections has the concepts of the course of the same code
    in the institution where its professor works, if they work in one """
    assert repo
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705', 'start_year': 2020 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1)])
    outline((2020, ''), NEW_MAP, 'CI-0112')
    assert list(concepts_of()) == ['loop', 'goto']
    support.add_professor(app, units['ECCI'], professor)
    assert list(concepts_of()) == ['loop', 'list']

@pytest.mark.usefixtures('repo')
def test_section_without_repo():
    """ A section without a repo assesses no concepts, also if its course has an outline """
    section_id = support.add_section(app)
    outline((2026, 'I'), NEW_MAP)
    support.take_repo(app, section_id)
    assert not concepts_of(section_id)

# Requisites ---------------------------------------------------------------------------------------

def required(code: str, date: datetime.date = datetime.date(2026, 8, 1)) -> list:
    """ Return the codes of the courses that the one of the code requires on the date """
    with app.app_context():
        course = db.session.scalar(db.select(InstitutionCourse).filter_by(code=code))
        return [other.code for other in required_courses(course.id, date)]

@pytest.mark.usefixtures('database')
def test_required_courses(monkeypatch):
    """ A course requires the ones of its requisites and corequisites in its plan, and the ones
    that these require, the nearest ones first, once each, and never itself, up to a limit. The
    codes that the plan does not have are ignored """
    support.require_courses(app, { 'A': ('', ''), 'B': ('A', ''), 'C': ('A, XX', 'D'),
        'D': ('C', 'B') })
    assert [required(code) for code in 'ABCD'] == [[], ['A'], ['A', 'D', 'B'], ['C', 'B', 'A']]
    monkeypatch.setattr(linked_map, 'MAX_REQUISITES', 2)
    assert required('D') == ['C', 'B']

def test_plan_that_rules(units):
    """ The requisites are the ones of the plan in force on the date, not of the next one """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': 'old', 'start_year': 2010 },
        { 'code': 'new', 'start_year': 2026 }])
    for plan_id, needed in ((1, 'B'), (2, 'C')):
        support.add_plan_courses(app, plan_id, [(f'CI-000{code}', f'Course {code}', 4, 1)
            for code in 'ABC'])
        support.set_requisites(app, plan_id, { 'CI-000A': (f'CI-000{needed}', '') })
    assert required('CI-000A', datetime.date(2025, 8, 1)) == ['CI-000B']
    assert required('CI-000A', datetime.date(2026, 8, 1)) == ['CI-000C']

def test_maps_of_required_courses(repo):
    """ A course reassesses the concepts of the outline of the course that it requires, or else the
    ones of the course of the same name in the repo, with the weight of its own outline """
    repo.commit(catalog_with(progra2={ 'type': 'course', 'name': 'CI0113', 'title': 'Two',
        'concept_map': { 'again': { 'reassess': ['goto', 'list'] } } }))
    section_id = support.add_section(app, 'CI0113')
    support.require_courses(app, { 'CI0112': ('', ''), 'CI0113': ('CI0112', '') })
    assert concepts_of(section_id) == { 'goto': 'Goto' }
    outline((2026, 'I'), NEW_MAP)
    assert concepts_of(section_id) == { 'list': 'List' }
    outline((2026, 'I'), { 'again': { 'name': 'Again', 'reassess': ['loop'] } }, 'CI0113',
        reassess_weight=0.25)
    assert concepts_of(section_id) == { 'loop': 'New loop' }
    with app.test_request_context():
        course = CourseController.section_course(db.session.get(CourseSection, section_id))
        assert course.concept_map.concepts['loop'].weight == 0.25

# Changes ------------------------------------------------------------------------------------------

@pytest.fixture(name='assessed')
def fixture_assessed(client, admin, student, repo) -> int:
    """ A section of 2026-II whose outline has OLD_MAP, where the student was assessed in array,
    with the administrator logged in. Return its id """
    assert repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    outline((2026, 'I'), OLD_MAP)
    add_assessment(section_id, student, 'array', (3, 3, 3), '2026-09-01')
    with app.test_request_context():
        store_grades(section_id)
    support.require_courses(app, { 'CI0112': ('', '') })
    client.login(admin)
    return section_id

def change(client, action: str, outline_id: int, **fields) -> str:
    """ Publish or withdraw the outline of the sample course, and return the text of the message
    that the page of its unit shows """
    with app.app_context():
        plan_id = db.session.scalar(db.select(PlanCourse.plan_id))
    response = client.post(f'/admin/plans/{plan_id}/outlines/{action}',
        data={ 'outline_id': [outline_id], **fields }, follow_redirects=True)
    return html.unescape(response.text)

def grade_of(section_id: int) -> float:
    """ Return the stored grade of the student of the section """
    with app.app_context():
        return db.session.scalar(db.select(CourseGrade.grade).filter_by(section_id=section_id))

def starts() -> list:
    """ Return the starts of the outlines of the sample course """
    with app.app_context():
        return [outline.start_name() for outline in db.session.scalars(
            db.select(CourseOutline).order_by(CourseOutline.id))]

def test_lost_concepts(client, assessed, log_events):
    """ An outline without a concept that a section assessed is not published from its term nor
    from an earlier one, nor is the one that has it withdrawn, and the user knows why. It may be
    published from the next term """
    draft = outline((None, ''), NEW_MAP)
    for term in ('I', 'II'):
        text = change(client, 'publish', draft, start_year=2026, start_term=term)
        assert 'Nothing was changed' in text and 'CI0112 2026b00001 (Array)' in text
    assert 'Nothing was changed' in change(client, 'withdraw', 1)
    assert starts() == ['2026-I', ''] and not log_events('course_outline')
    assert 'array' in concepts_of(assessed)
    assert '1 outline published' in change(client, 'publish', draft, start_year=2027,
        start_term='I')
    assert starts() == ['2026-I', '2027-I'] and 'array' in concepts_of(assessed)

def test_grades_after_a_publication(client, assessed):
    """ The grades of the students follow the concepts of a new outline """
    before = grade_of(assessed)
    draft = outline((None, ''), { 'all': { 'name': 'All', 'concepts': { 'array': 'Array' } } })
    assert '1 outline published' in change(client, 'publish', draft, start_year=2026,
        start_term='II')
    # The half of the concepts was not assessed before
    assert grade_of(assessed) == pytest.approx(2 * before)

def test_cache_of_the_courses(client, assessed):
    """ A change of the outlines, or of the study plan, gives the courses another guid, which every
    worker reads, and the same one answers from the cache meanwhile """
    def version():
        with app.test_request_context():
            return CourseController.section_course(db.session.get(CourseSection, assessed))
    first = version()
    assert version() is first
    draft = outline((None, ''), OLD_MAP)
    second = version()
    assert second is not first
    change(client, 'publish', draft, start_year=2026, start_term='II')
    assert version() is not second

def test_queries_of_the_home_page(client, professor, repo):
    """ The home page finds the places of the courses of a professor at once, whatever their
    number """
    def catalog(count: int) -> dict:
        return catalog_with(**{ f'c{number}': { 'type': 'course', 'name': f'C{number}',
            'title': f'Course {number}' } for number in range(count) })
    client.login(professor)
    counts = []
    for count in (1, 4):
        repo.commit(catalog(count))
        with app.app_context():
            for course in db.session.scalars(db.select(RepoCourse)):
                course.hidden = False
            db.session.commit()
        client.get('/')
        counts.append(support.count_queries(app, lambda: client.get('/')))
    assert counts[0] == counts[1]
