""" The sections that leave the teaching team of their course, and return to it (#255,
src/courses/team_membership.py), with the box of their form in the offer: a section that leaves
keeps its settings, and gets its own copy of the assessment with the grades of its students, which
its professors configure alone; one that returns takes what the team shares after a question, unless
it would lose grades. See "Sections out of the team" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
# The sections of the team, and its coordinator logged in once they saved the settings of all
from test_courses import apply_assessment, task_row
from test_rubrics import rubric_fields
from test_section_team import (TEAM_CODE, YEAR, add_grade, change_sections, fixture_configured,
    fixture_coordinator, fixture_people, save, stored)
from test_section_repository import renamed_files
from test_team_assessment import WEIGHTS, owners, scheme_ids
from activity_log import log_folder, read_events
from courses.assessment_scheme import AssessmentScheme
from courses.concept_assessment import ConceptAssessment
from courses.course_grade import CourseGrade, store_grades
from courses.course_section import CourseSection
from courses.grade_history import GradeHistory, rebuild
from courses.repo_course import RepoCourse
from courses.rubric import Rubric, Scale
from courses.section_team import SectionTeam, configured_ids, coordinated_sections
from courses.task_grade import TaskGrade, now
from db import db

app = conftest.app
FIXTURES = fixture_people, fixture_coordinator, fixture_configured
MARK = 'Out of the teaching team'
# The assessment of the team: quizzes with a direct grade, and labs with a rubric
RUBRIC = rubric_fields(0, 'rn1', [{ 'name': 'Order', 'weight': 60, 'scale': 'l1' },
    { 'name': 'Style', 'weight': 40, 'scale': 'l1' }], name='Lab rubric')
ROWS = (task_row(2, 'Quizzes', 3, 10), task_row(3, 'Labs', 2, 10, breakdown='rn1'), RUBRIC)

@pytest.fixture(name='graded')
def fixture_graded(configured, people, make_user):
    """ The coordinator logged in, once they applied the assessment of the team, with grades of the
    student of the section 1 in the first lab and in the problem sum, and of sid, of the section 2,
    in the first lab """
    assert apply_assessment(configured, 1, *ROWS, **WEIGHTS).status_code == 302
    people['sid'] = make_user('sid', fullname='Sid Student')
    support.enroll(app, people['sid'], 2)
    labs = components(1)['Labs']
    for professor, student, section_id in (('ann', 'student', 1), ('bob', 'sid', 2)):
        configured.login(people[professor])
        response = configured.post(f'/section/{section_id}/student/{people[student].id}/task/'
            f'{labs}/1', json={ 'criteria': [2, 3], 'student_notes': 'Good' })
        assert response.status_code == 200, response.text
    add_grade(people['student'], 1)
    with app.app_context():
        store_grades(1)
    configured.login(people['prof'])
    return configured

@pytest.fixture(name='unit')
def fixture_unit(graded, people, admin):
    """ An administrator logged in, who changes the offer of the school """
    people['admin'] = admin
    graded.login(admin)
    return graded

def change(client, section_id: int = 1, professors: tuple = (), in_team: bool = False, **fields):
    """ Send the form of the unit for a section, with its professors by default, in the team or
    not """
    number, professor_ids = stored('number', 'professor_ids')[section_id - 1]
    return client.post(f'/admin/offers/1/sections/{section_id}', data={ 'number': str(number),
        'virtuality': 'in_person', 'schedule': '', 'room': '',
        'professor_ids': [user.id for user in professors] or professor_ids,
        **({ 'in_team': 'y' } if in_team else {}), **fields })

def components(section_id: int) -> dict:
    """ Return the ids of the components that the professors added to the scheme of the section, by
    their names """
    with app.app_context():
        return { component.name: component.id for component in db.session.get(CourseSection,
            section_id).assessment_scheme.components if component.name }

def task_rows(model=TaskGrade) -> list:
    """ Return the user, number of the section, component, and score of the grades of the tasks, or
    of their history """
    with app.app_context():
        return sorted((row.user_id, int(row.section_code[-3:]), row.component_id,
            row.score if model is TaskGrade else row.grade)
            for row in db.session.scalars(db.select(model).where(model.component_id.is_not(None))))

def section_grades() -> dict:
    """ Return the stored grades of the students, rounded, by their ids """
    with app.app_context():
        return { row.user_id: round(row.grade, 2)
            for row in db.session.scalars(db.select(CourseGrade)) }

def team_numbers(section_id: int) -> list:
    """ Return the numbers of the sections that share their settings with the given one """
    with app.test_request_context():
        return [section.number for section in
            SectionTeam(db.session.get(CourseSection, section_id)).sections]

def error(response) -> str:
    """ Return the error of the box of the form """
    assert response.status_code == 400, response.text
    return response.json['errors']['in_team']

# Leave --------------------------------------------------------------------------------------------

def test_leave_with_grades(unit, people, log_events):
    """ The section gets its own copies of the assessment of the team, without names, and the
    grades of its students go to them. The other sections keep theirs """
    shared, grades = components(1), section_grades()
    with app.app_context():
        before = db.session.get(CourseSection, 1).assessment_scheme.values()
    response = change(unit)
    assert response.status_code == 200, response.text
    assert stored('in_team', 'course_id', 'cost', 'configured')[:3] == \
        [(False, 1, 20, True), (True, 1, 20, True), (True, 1, 20, False)]
    own, ids = components(1), scheme_ids()
    assert ids[1] == ids[2] != ids[0] and components(2) == shared
    assert owners()[ids[0]] == (1, None) and owners()[ids[1]] == (None, 1)
    assert sorted(map(str, owners(Rubric).values())) == ['(1, None)', '(None, 1)', '(None, None)']
    # The scale of VygOJ is not copied
    assert len(owners(Scale)) == 1
    rows = [(people['student'].id, 1, own['Labs']), (people['sid'].id, 2, shared['Labs'])]
    assert [row[:3] for row in task_rows()] == rows
    assert task_rows(GradeHistory) == task_rows() and section_grades() == grades
    with app.app_context():
        after = db.session.get(CourseSection, 1).assessment_scheme.values()
    for new, old in zip(after['components'], before['components']):
        assert { **new, 'component_id': 0, 'rubric_id': 0 } == \
            { **old, 'component_id': 0, 'rubric_id': 0 }
    event = log_events('assessment_apply')[-1]
    assert event['data']['section_id'] == 1 and 'team_code' not in event['data']
    assert event['data']['moved_components'] == [[shared[name], own[name]]
        for name in ('Quizzes', 'Labs')]
    assert log_events('offered_section')[-1]['data']['changes'] == { 'in_team': [True, False] }

def test_rebuild_of_the_history(unit):
    """ The events of the grades have the components of the team, which are not the ones of the
    section anymore, also after it returns """
    for in_team in (False, True):
        response = change(unit, in_team=in_team, return_to_team='1')
        assert response.status_code == 200, response.text
        rows = task_rows(GradeHistory)
        with app.app_context():
            rebuild(list(read_events(log_folder())))
        assert task_rows(GradeHistory) == rows == task_rows()

def test_its_professors_configure_it(unit, people):
    """ Out of the team, the section is of its professors, and who coordinates the course neither
    opens it nor changes it with the others """
    assert change(unit).status_code == 200
    assert team_numbers(1) == [1] and team_numbers(2) == [2, 3]
    with app.app_context():
        assert [section.number for section in coordinated_sections(people['prof'].id)] == [2, 3]
        assert configured_ids(people['prof'].id, [1, 2, 3]) == { 2, 3 }
        assert configured_ids(people['ann'].id, [1, 2, 3]) == { 1 }
    unit.login(people['prof'])
    for path in ('/section/1', '/section/1/grades'):
        assert unit.get(path).status_code == 403
    assert save(unit, 2, cost='50').status_code == 302
    assert apply_assessment(unit, 2, task_row(2, 'Labs', 2, 20, component_id=components(2)['Labs'],
        breakdown=f'r{rubric_of(2)}'), rubric_fields(0, f'r{rubric_of(2)}', []),
        **WEIGHTS).status_code == 302
    assert stored('cost')[:3] == [20, 50, 50]
    assert sorted(components(1)) == ['Labs', 'Quizzes'] and sorted(components(2)) == ['Labs']
    unit.login(people['ann'])
    assert 'coordinates' not in unit.get('/section/1').text
    assert save(unit, 1, cost='30').status_code == 302
    assert stored('cost')[:3] == [30, 50, 50]

def rubric_of(section_id: int) -> int:
    """ Return the id of the rubric of the labs of the section """
    with app.app_context():
        return next(component.rubric_id for component in db.session.get(CourseSection,
            section_id).assessment_scheme.components if component.name == 'Labs')

def test_the_last_section_leaves(unit):
    """ Nothing uses the assessment of the team once its last section left: the scheme, which has
    no name, is deleted without the grades, and the rubric, which has one, stays """
    for section_id in (1, 2, 3):
        assert change(unit, section_id).status_code == 200
    assert owners() == dict(zip(scheme_ids(), [(section_id, None) for section_id in range(1, 5)]))
    assert len(task_rows()) == 2 and (None, 1) in owners(Rubric).values()

def test_leave_without_coordinator(unit):
    """ The box says nothing while nobody coordinates the course, but the section stops sharing the
    assessment that the team had """
    support.add_team(app, 'CI-0112', None)
    assert change(unit).status_code == 200
    assert len(set(scheme_ids()[:3])) == 2 and team_numbers(1) == [1] and team_numbers(2) == [2]
    before = scheme_ids()
    response = change(unit, in_team=True)
    assert response.status_code == 200 and scheme_ids() == before
    assert stored('in_team') == [True] * 4

def test_assessment_that_nobody_applied(configured, admin):
    """ The scheme that the section made is not copied, and one of another section of the team is,
    since who coordinates the course may change it """
    before = scheme_ids()
    with app.app_context():
        db.session.get(CourseSection, 2).assessment_scheme_id = before[0]
        db.session.commit()
    configured.login(admin)
    assert change(configured, 1).status_code == 200 and scheme_ids()[0] == before[0]
    with app.app_context():
        db.session.get(CourseSection, 2).assessment_scheme_id = before[2]
        db.session.commit()
    assert change(configured, 2).status_code == 200
    assert scheme_ids()[1] not in before and owners()[scheme_ids()[1]] == (2, None)

def test_nested_schemes(unit, people):
    """ The copy has the whole tree, and the grades of the nested components go to it, and come
    back """
    with app.app_context():
        scheme = db.session.get(CourseSection, 2).assessment_scheme
        nested = AssessmentScheme(nested=True, owner_team_id=1)
        nested.update({ 'components': [{ 'component_id': None, 'kind': 'tasks', 'task_count': 2,
            'counted': None, 'name': 'Reports', 'description': '', 'weight': 100 }] })
        values = scheme.values()
        rows = [{ **row, 'rubric': component.rubric, 'scale': None, 'breakdown': nested
            if row['name'] == 'Quizzes' else None, 'kind': 'scheme' if row['name'] == 'Quizzes'
            else row['kind'] } for row, component in zip(values['components'], scheme.components)]
        scheme.update({ **values, 'components': rows })
        db.session.flush()
        nested_id, reports = nested.id, nested.components[0].id
        db.session.add(TaskGrade(user_id=people['student'].id, component_id=reports,
            task_number=2, course='CI0112', section_code=f'{YEAR}a00001', score=70,
            updated=now()))
        db.session.commit()
    assert change(unit).status_code == 200
    with app.app_context():
        own = [scheme.id for scheme, _ in
            db.session.get(CourseSection, 1).assessment_scheme.walk()]
        report = db.session.get(AssessmentScheme, own[1]).components[0]
        assert len(own) == 2 and nested_id not in own and report.name == 'Reports'
        assert (people['student'].id, 1, report.id, 70) in task_rows()
    assert change(unit, in_team=True, return_to_team='1').status_code == 200
    assert (people['student'].id, 1, reports, 70) in task_rows()
    with app.app_context():
        assert db.session.get(AssessmentScheme, own[1]) is None

# Return -------------------------------------------------------------------------------------------

def test_return_with_grades(unit, people, log_events):
    """ The section takes the settings and the assessment of the team once the user accepts it, and
    its grades go back to the components with the same names. Its copies are deleted """
    assert change(unit).status_code == 200
    unit.login(people['prof'])
    assert save(unit, 2, cost='50', modality='adaptive').status_code == 302
    unit.login(people['ann'])
    assert save(unit, 1, cost='30', weeks='18').status_code == 302
    unit.login(people['admin'])
    before, grades = scheme_ids(), section_grades()
    response = change(unit, in_team=True)
    assert response.status_code == 409
    assert response.json['confirm']['values'] == { 'return_to_team': '1' }
    assert 'Section 001 of CI-0112 returns to the team' in response.json['confirm']['question']
    assert stored('in_team')[0] is False and scheme_ids() == before
    response = change(unit, in_team=True, return_to_team='1')
    assert response.status_code == 200, response.text
    # Its period is its own
    assert stored('in_team', 'cost', 'modality', 'weeks')[:2] == \
        [(True, 50, 'adaptive', 18), (True, 50, 'adaptive', 17)]
    assert scheme_ids()[0] == before[1] and before[0] not in owners()
    assert (1, None) not in owners(Rubric).values()
    labs = components(2)['Labs']
    assert [row[1:3] for row in task_rows()] == [(1, labs), (2, labs)]
    assert task_rows(GradeHistory) == task_rows() and section_grades() == grades
    assert team_numbers(1) == [1, 2, 3]
    changes = log_events('section_edit')[-1]['data']['changes']
    assert changes == { 'cost': ['30.00', '50.00'], 'modality': ['regular', 'adaptive'] }
    assert log_events('assessment_apply')[-1]['data']['after']['schemes'][0]['scheme_id'] == \
        before[1]

@pytest.mark.parametrize('change_labs', [
    lambda labs: setattr(labs, 'name', 'Projects'),
    lambda labs: setattr(labs, 'rubric', None),
    lambda labs: setattr(labs.rubric.criteria[0], 'name', 'Clarity'),
    lambda labs: setattr(labs.rubric.criteria[0], 'weight', 50)])
def test_grades_that_would_be_lost(unit, change_labs):
    """ The section stays out if the team has no component that grades the same tasks in the same
    way. The components without grades do not matter """
    assert change(unit).status_code == 200
    with app.app_context():
        scheme = db.session.get(CourseSection, 1).assessment_scheme
        scheme.components[2].name = 'Exams'
        change_labs(scheme.components[3])
        db.session.commit()
    before, rows = scheme_ids(), task_rows()
    text = error(change(unit, in_team=True, return_to_team='1'))
    assert ('Projects' if 'Labs' not in components(1) else 'Labs') in text and 'Exams' not in text
    assert stored('in_team')[0] is False and (scheme_ids(), task_rows()) == (before, rows)

def test_task_that_the_team_does_not_have(unit):
    """ A graded task beyond the ones of the component of the team would be lost """
    assert change(unit).status_code == 200
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        section.assessment_scheme.components[3].task_count = 3
        grade = db.session.scalar(db.select(TaskGrade).where(
            TaskGrade.section_code == f'{YEAR}a00001'))
        grade.task_number = 3
        db.session.commit()
    assert 'Labs' in error(change(unit, in_team=True))

def test_assessed_concepts(unit, people):
    """ The values of the concepts serve only in a rubric with the same criteria """
    assert change(unit).status_code == 200
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        rubric = Rubric(owner_section_id=1)
        rubric.update({ 'name': None, 'description': '', 'criteria': [{ 'name': 'Talk',
            'description': '', 'weight': 100, 'scale': Scale.builtin() }] }, False)
        section.assessment_scheme.concepts_component().rubric = rubric
        db.session.commit()
    assert change(unit, in_team=True).status_code == 409
    add_assessment(people['student'])
    assert 'another rubric' in error(change(unit, in_team=True, return_to_team='1'))
    with app.app_context():
        # As the one of VygOJ, which the team uses
        scheme = db.session.get(CourseSection, 1).assessment_scheme
        builtin = Rubric.builtin()
        scheme.concepts_component().rubric.update({ **builtin.values(), 'criteria': [{ **row,
            'scale': criterion.scale } for row, criterion in zip(builtin.values()['criteria'],
            builtin.criteria)], 'name': None }, False)
        db.session.commit()
    assert change(unit, in_team=True, return_to_team='1').status_code == 200

def add_assessment(user):
    """ Store an assessment of a concept of the student in the section 1 """
    with app.app_context():
        db.session.add(ConceptAssessment(user_id=user.id, course='CI0112',
            section_code=f'{YEAR}a00001', concept_code='loop', created=now(), updated=now(),
            criterion_values=[3, None, None, None]))
        db.session.commit()

def test_repo_without_graded_contents(unit, people, make_repo):
    """ The section stays out if the repo of the team does not have a problem with grades """
    assert change(unit).status_code == 200
    add_grade(people['student'], 1, 'echo')
    section, = support.SAMPLE_CATALOG['progra1']['contents']
    assert make_repo(people['prof'], renamed_files(contents=[{ **section,
        'contents': section['contents'][:1] }]), 'others')
    with app.app_context():
        course = db.session.scalar(db.select(RepoCourse).order_by(RepoCourse.id.desc()))
        course_id = course.id
        for section_id in (2, 3):
            section = db.session.get(CourseSection, section_id)
            section.course, section.commit = course, course.commit
        db.session.commit()
    assert 'Echo' in error(change(unit, in_team=True, return_to_team='1'))
    assert stored('course_id')[:3] == [1, course_id, course_id]

def test_return_to_a_team_without_settings(people, client, admin):
    """ Nothing changes for the section, and nobody is asked, if nobody configured the others nor
    applied an assessment to them """
    assert people
    client.login(admin)
    assert change(client).status_code == 200
    before = scheme_ids()
    assert change(client, in_team=True).status_code == 200
    assert stored('in_team')[0] is True and scheme_ids() == before

def test_both_questions_at_once(unit, people):
    """ The user accepts the professors who lose the section and its return in one question """
    assert change(unit).status_code == 200
    response = change(unit, professors=(people['bob'],), in_team=True)
    confirm = response.json['confirm']
    assert response.status_code == 409
    assert confirm['values'] == { 'remove': '1', 'return_to_team': '1' }
    assert 'Ann Mora will not see it' in confirm['question'] and 'returns' in confirm['question']
    # A question that the user did not see asks again
    assert change(unit, professors=(people['bob'],), in_team=True, remove='1').status_code == 409
    assert change(unit, professors=(people['bob'],), in_team=True,
        **confirm['values']).status_code == 200
    assert stored('in_team', 'professor_ids')[0] == (True, [people['bob'].id])

# Offer --------------------------------------------------------------------------------------------

def test_new_section_out_of_the_team(unit, people):
    """ A new section out of the team takes nothing from it """
    course_id = support.institution_course_id(app, 'CI-0112')
    response = unit.post(f'/admin/offers/1/courses/{course_id}/sections/new', data={
        'number': '9', 'virtuality': 'low', 'professor_ids': [people['ann'].id] })
    assert response.status_code == 200, response.text
    assert stored('in_team', 'course_id', 'cost', 'configured')[-1] == (False, None, 0, False)
    assert owners()[scheme_ids()[-1]] == (5, None)

def test_marks_and_copy(unit, people):
    """ Who manages the unit sees the mark in both views, and the copy of the offer keeps it. The
    others do not see it """
    assert MARK not in html.unescape(unit.get('/unit/2?offer=1').text)
    response = change(unit)
    values = re.findall(r'"in_team": (\[[^\]]*\])', html.unescape(response.text))
    assert response.text.count(MARK + '<') == 2
    assert '[]' in values and '["y"]' in values
    assert unit.post('/admin/offers/1/copy', data={ 'year': str(YEAR + 1), 'term': 'I',
        'start_date': f'{YEAR + 1}-03-07', 'duration': 'semester', 'weeks': '16' }) \
        .status_code == 200
    assert stored('in_team')[4:].count(False) == 1
    for user in (people['ann'], None):
        if user:
            unit.login(user)
        else:
            unit.logout()
        assert MARK not in unit.get('/unit/2?offer=1').text

def test_section_without_professors(manager_of_free, people):
    """ Only who coordinates the course configures a section without a professor, so it does not
    leave the team """
    client = manager_of_free
    assert 'stays in the team' in error(change(client, 1, professors=()))
    assert change(client, 1, professors=(people['ann'],)).status_code == 200
    assert stored('in_team')[0] is False

@pytest.fixture(name='manager_of_free')
def fixture_manager_of_free(people, client, admin):
    """ An administrator logged in, whose sections are free, the first one without professors """
    assert people
    support.open_team_sections(app)
    change_sections((1,), professor_ids=[])
    client.login(admin)
    return client

def test_team_code(unit, log_events):
    """ The code of the team is only in what its coordinator did """
    assert change(unit).status_code == 200
    codes = [event['data'].get('team_code') for event in log_events('assessment_apply')]
    assert codes == [TEAM_CODE] * 3 + [None]
