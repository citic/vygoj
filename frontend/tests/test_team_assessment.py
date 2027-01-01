""" The assessment that the sections of a teaching team share (#176, src/courses/scheme_owner.py):
who coordinates a course applies its assessment scheme, with its rubrics and scales, to all the
sections of the term or to none, which keep the grades that they have; the professors of the
sections only read it; the schemes with a name serve in the course in other terms; the ones that
grade sections that a professor does not configure are read only until they are copied; and the new
sections of the team. The settings that they share are in test_section_team.py. See "Assessment of
a team" in design/readme.adoc """
import html
import re
import threading

import pytest

import conftest
import support
# The sections of the team, and its coordinator logged in once they saved the settings of all
from test_section_team import (START, TEAM_CODE, YEAR, fixture_configured, fixture_coordinator,
    fixture_people, text)
from test_courses import apply_assessment, task_row
from test_pages import check_page
from test_rubrics import rubric_fields
from test_task_grades import add_component
from courses.assessment_scheme import AssessmentScheme
from courses.concept_assessment import ConceptAssessment
from courses.course_section import CourseSection, Enrollment
from courses.rubric import Rubric, Scale
from courses.section_team import lock_teams
from courses.task_grade import TaskGrade, now
from db import db
from offers.plan_offer import PlanOffer
from offers.teaching_team import TeachingTeam

app = conftest.app
FIXTURES = fixture_people, fixture_coordinator, fixture_configured
# The weights of the exercises and concepts beside a component of 20%
WEIGHTS = { 'components-0-weight': '30', 'components-1-weight': '50' }
QUIZZES = task_row(2, 'Quizzes', 2, 20)

def apply_quizzes(client, section_id: int = 1, **fields):
    """ Send the form of the assessment of a section with a new component, Quizzes """
    return apply_assessment(client, section_id, QUIZZES, **{ **WEIGHTS, **fields })

def scheme_ids() -> list:
    """ Return the ids of the schemes of the sections, by the ids of the sections """
    with app.app_context():
        return list(db.session.scalars(db.select(CourseSection.assessment_scheme_id)
            .order_by(CourseSection.id)))

def owners(model=AssessmentScheme) -> dict:
    """ Return the owners of the schemes, rubrics, or scales, as {id: (section id, team id)} """
    with app.app_context():
        return { item.id: (item.owner_section_id, item.owner_team_id)
            for item in db.session.scalars(db.select(model)) }

def names_of(section_id: int = 1) -> list:
    """ Return the names of the components that the professor added to the scheme of the section """
    with app.app_context():
        return [component.name for component
            in db.session.get(CourseSection, section_id).assessment_scheme.components[2:]]

def grade_task(user, section_id: int, component_id: int):
    """ Store a grade of the student in the first task of the component, in the section """
    with app.app_context():
        db.session.add(TaskGrade(user_id=user.id, component_id=component_id, task_number=1,
            course='CI0112', section_code=f'{YEAR}a{section_id:05d}', score=90, updated=now()))
        db.session.commit()

def use_scheme(client, section_id: int, scheme_id: int):
    """ Make the section, or its team, use the scheme of the given id """
    return client.post(f'/section/{section_id}/assessment/use', data={ 'scheme_id': scheme_id })

def assessment_tab(response) -> str:
    """ Return the HTML of the Assessment tab of the page of a section """
    return html.unescape(response.text[re.search('<section id="?assessment"? ',
        response.text).start():])

# Apply --------------------------------------------------------------------------------------------

def test_coordinator_applies_to_all(configured, log_events):
    """ The form of a section makes its scheme the one of all the sections of the course in the
    term, which the team owns, and deletes the ones that they had. The other courses keep theirs """
    before = scheme_ids()
    assert len(set(before)) == 4
    tab = assessment_tab(check_page(configured, '/section/1'))
    assert 'Sections 002, 003 still have other assessments.' in tab
    assert 'data-unapplied' in tab and 'Replace the assessments of sections 002, 003' in tab
    response = apply_quizzes(configured)
    assert response.status_code == 302 and response.location.endswith('/section/1#assessment')
    assert ('success', 'Assessment of sections 001, 002, 003 of CI0112 applied.') in \
        configured.flashes()
    assert scheme_ids() == [before[0]] * 3 + [before[3]]
    assert owners() == { before[0]: (None, 1), before[3]: (4, None) }
    events = log_events('assessment_apply')
    assert [event['data']['section_id'] for event in events] == [1, 2, 3]
    assert { event['data']['team_code'] for event in events } == { TEAM_CODE }
    assert len({ event['section_code'] for event in events }) == 3
    # From any section, also without changing its name nor its students
    page = check_page(configured, '/section/3')
    tab = assessment_tab(page)
    assert 'this assessment is the one of all its sections, 001, 002, 003.' in tab
    assert 'still have' not in tab and 'data-unapplied' not in tab
    assert 'value=Quizzes' in tab.replace('"', '') and 'Sam Student' not in page.text
    assert apply_assessment(configured, 3).status_code == 302
    assert not names_of(1) and scheme_ids()[:3] == [before[0]] * 3

def test_apply_without_changes(configured):
    """ The scheme of a section, as it is, may be the one of all of them """
    before = scheme_ids()
    assert apply_assessment(configured, 2).status_code == 302
    assert scheme_ids() == [before[1]] * 3 + [before[3]]
    assert owners()[before[1]] == (None, 1)

def test_errors_change_nothing(configured):
    """ A form with errors shows them, to who does not teach the section too, and no section
    changes """
    before = scheme_ids(), owners()
    response = apply_quizzes(configured, **{ 'components-0-weight': '10' })
    assert response.status_code == 200
    assert 'The weights of the components must sum 100%.' in response.text
    assert re.search(r'id="?assessment_tab"?[^>]*aria-selected="?true', response.text)
    assert 'Sam Student' not in response.text
    assert (scheme_ids(), owners()) == before

def test_sections_with_and_without_repo(configured):
    """ The exercises and concepts weigh in the assessment of a team if some of its sections has
    them, also from the page of one that has no repo """
    with app.app_context():
        section = db.session.get(CourseSection, 3)
        section.course = section.commit = None
        db.session.commit()
    tab = assessment_tab(check_page(configured, '/section/3'))
    assert 'has no repository' not in tab
    assert apply_quizzes(configured, 3).status_code == 302
    with app.app_context():
        scheme = db.session.get(CourseSection, 1).assessment_scheme
        assert [component.weight for component in scheme.components] == [30, 50, 20]

def test_rubrics_and_scales_of_the_team(configured):
    """ The rubrics and scales of the scheme of a team are of the team too, new ones and the ones
    that a section made """
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        scale = Scale(name='Help', kind='discrete', owner_section_id=1, description='')
        scale.update({ **Scale.builtin().values(), 'name': 'Help' }, False)
        rubric = Rubric(owner_section_id=1, description='')
        rubric.update({ 'name': 'Talk', 'description': '', 'criteria': [{ 'name': 'Clarity',
            'description': '', 'weight': 100, 'scale': scale }] }, False)
        section.assessment_scheme.concepts_component().rubric = rubric
        db.session.commit()
        rubric_id, scale_id = rubric.id, scale.id
    row = task_row(2, 'Projects', 1, 20, breakdown='rn1')
    response = apply_assessment(configured, 1, row, rubric_fields(0, 'rn1',
        [{ 'name': 'Order', 'weight': 100, 'scale': f'l{scale_id}' }]), **WEIGHTS,
        **{ 'components-1-breakdown': f'r{rubric_id}' })
    assert response.status_code == 302, text(response)
    assert owners(Scale)[scale_id] == (None, 1)
    rubrics = { owner for item_id, owner in owners(Rubric).items() if item_id != 1 }
    assert rubrics == { (None, 1) } and len(owners(Rubric)) == 3

# Who changes it -----------------------------------------------------------------------------------

def test_professors_only_read(configured, people, log_events):
    """ The professors of a section with a coordinator see its assessment without anything that
    changes it, and no request of theirs does """
    assert apply_quizzes(configured, name='Common').status_code == 302
    before = scheme_ids(), len(log_events('assessment_apply'))
    configured.login(people['ann'])
    page = check_page(configured, '/section/1')
    tab = assessment_tab(page)
    assert re.search('and only they change the assessment of its sections: ask them', tab)
    assert 'Quizzes' in tab
    form = tab[tab.index('assessment_form'):tab.index('component_template')]
    assert len(re.findall('<fieldset', form)) == len(re.findall('<fieldset[^>]* disabled', form))
    for hidden in ('scheme_choice', 'content_copy</button></legend>', 'owner_note',
            'name=apply', 'data-confirm=Replace'):
        assert hidden not in tab.replace('"', ''), hidden
    assert apply_assessment(configured, 1).status_code == 403
    assert use_scheme(configured, 1, before[0][3]).status_code == 403
    assert configured.get('/section/1/assessment/name?name=New').status_code == 403
    assert (scheme_ids(), len(log_events('assessment_apply'))) == before
    # Their section of another course, which nobody coordinates
    assert 'name=apply' in assessment_tab(configured.get('/section/4')).replace('"', '')

def test_others_do_not_change_it(configured, people):
    """ Who neither teaches nor coordinates the section does not change its assessment """
    before = scheme_ids()
    for name in ('bob', 'student'):
        configured.login(people[name])
        assert apply_quizzes(configured).status_code == 403
        assert use_scheme(configured, 1, before[1]).status_code == 403
    assert scheme_ids() == before

def test_without_coordinator(configured, people):
    """ Without coordinator, the professors change the assessment of their section again: a copy of
    the one of the team, which the other sections keep """
    apply_quizzes(configured)
    team_scheme = scheme_ids()[0]
    support.add_team(app, 'CI-0112', None)
    configured.login(people['ann'])
    tab = assessment_tab(check_page(configured, '/section/1'))
    assert f'Read only: it is the scheme of the sections of CI-0112 in {YEAR}-I.' in tab
    response = apply_quizzes(configured, ref=f's{team_scheme}')
    assert 'This scheme is read only: copy it to change it.' in response.text
    assert apply_quizzes(configured, ref='n0').status_code == 302
    assert scheme_ids()[1:3] == [team_scheme] * 2 and scheme_ids()[0] != team_scheme
    assert owners()[scheme_ids()[0]] == (1, None)
    # The next coordinator makes them equal again
    support.add_team(app, 'CI-0112', people['bob'])
    configured.login(people['bob'])
    assert 'Section 001 still has its own assessment.' in \
        assessment_tab(check_page(configured, '/section/2'))
    assert apply_assessment(configured, 2).status_code == 302
    assert scheme_ids()[:3] == [team_scheme] * 3

# Grades -------------------------------------------------------------------------------------------

def test_sections_keep_their_grades(configured, people):
    """ An assessment that would lose the grades of the tasks of some sections is not applied to
    any, and tells which ones. The one of the section with the grades serves for all of them """
    components = { section_id: add_component(section_id) for section_id in (2, 3) }
    for section_id, component_id in components.items():
        grade_task(people['student'], section_id, component_id)
    before = scheme_ids(), owners()
    response = apply_quizzes(configured)
    assert response.status_code == 200
    assert 'Sections 002, 003 have grades in the component Quizzes, which they would lose with' \
        ' this assessment.' in html.unescape(response.text)
    assert (scheme_ids(), owners()) == before
    with app.app_context():
        db.session.delete(db.session.scalars(db.select(TaskGrade)
            .filter_by(component_id=components[3])).one())
        db.session.commit()
    row = task_row(2, 'Quizzes', 4, 20, component_id=components[2])
    # Without the graded component, neither
    response = apply_assessment(configured, 2)
    assert 'Section 002 has grades in the component Quizzes' in response.text
    assert apply_assessment(configured, 2, row, **WEIGHTS).status_code == 302
    assert scheme_ids()[:3] == [before[0][1]] * 3
    with app.app_context():
        assert db.session.scalars(db.select(TaskGrade)).one().component_id == components[2]
    # From another section, it cannot be removed either
    response = apply_assessment(configured, 1)
    assert 'Section 002 has grades in the component Quizzes' in response.text

def test_sections_keep_the_rubric_of_their_concepts(configured, people):
    """ A section that assessed concepts with a rubric does not take a scheme that assesses them
    with another one """
    with app.app_context():
        rubric = Rubric(owner_section_id=2, description='')
        rubric.update({ 'name': 'Own', 'description': '', 'criteria': [{ 'name': 'All',
            'description': '', 'weight': 100, 'scale': Scale.builtin() }] }, False)
        db.session.get(CourseSection, 2).assessment_scheme.concepts_component().rubric = rubric
        db.session.add(ConceptAssessment(user_id=people['student'].id, course='CI0112',
            section_code=f'{YEAR}a00002', concept_code='addition', created=now(), updated=now(),
            criterion_values=[3]))
        db.session.commit()
        rubric_id = rubric.id
    before = scheme_ids()
    response = apply_quizzes(configured)
    assert response.status_code == 200
    assert 'Section 002 has assessed concepts already with another rubric' in response.text
    assert scheme_ids() == before
    fields = { 'components-1-breakdown': f'r{rubric_id}' }
    assert apply_quizzes(configured, 2, **fields).status_code == 302
    assert scheme_ids()[:3] == [before[1]] * 3 and owners(Rubric)[rubric_id] == (None, 1)

@pytest.mark.usefixtures('configured')
def test_grades_wait_for_the_coordinator(people):
    """ A grade that a professor stores while the coordinator applies another scheme to the section
    waits, and is refused if its component is not in the new one, instead of being deleted """
    component_id = add_component(2)
    support.enroll(app, people['student'], 2)
    course_id = support.institution_course_id(app, 'CI-0112')
    professor, answers = app.test_client(), []
    professor.login(people['bob'])
    url = f'/section/2/student/{people["student"].id}/task/{component_id}/1'
    with app.app_context():
        lock_teams([course_id], PlanOffer.find(1))
        save = threading.Thread(target=lambda: answers.append(
            professor.post_json(url, { 'score': 90 })))
        save.start()
        save.join(0.5)
        assert save.is_alive()
        section = db.session.get(CourseSection, 2)
        section.assessment_scheme = db.session.get(CourseSection, 1).assessment_scheme
        db.session.commit()
        save.join(10)
    assert answers[0].status_code == 404
    with app.app_context():
        assert not db.session.scalars(db.select(TaskGrade)).all()

# Schemes with a name ------------------------------------------------------------------------------

@pytest.fixture(name='next_term')
def fixture_next_term(configured, people) -> int:
    """ The assessment of the team in the term I has a name, Common, and ann, logged in, coordinates
    the course in the term II, with a section of bob. Return the id of the section """
    assert apply_quizzes(configured, name='Common').status_code == 302
    support.add_offer(app, 1, year=YEAR, term='II', start_date=START, weeks=16)
    section_id = support.add_offered_section(app, 2, 'CI-0112', [people['bob']])
    support.add_team(app, 'CI-0112', people['ann'], term='II')
    configured.login(people['ann'])
    return section_id

def test_scheme_of_a_previous_team(configured, people, next_term):
    """ The coordinator of another term uses the scheme with a name of a previous team of the
    course, read only, or copies it. Then the first coordinator does not change it, since it grades
    sections that they do not configure """
    common = scheme_ids()[0]
    page = configured.get(f'/section/{next_term}?scheme={common}')
    tab = assessment_tab(page)
    assert 'Use the scheme Common in section 001?' in tab
    assert f'Read only: it is the scheme of the sections of CI-0112 in {YEAR}-I.' in tab
    assert use_scheme(configured, next_term, common).status_code == 302
    assert scheme_ids()[next_term - 1] == common and owners()[common] == (None, 1)
    configured.login(people['prof'])
    tab = assessment_tab(check_page(configured, '/section/1'))
    assert 'Read only: it also grades sections that you do not configure: CI0112, section 001.' \
        in tab
    response = apply_quizzes(configured, ref=f's{common}', name='Common')
    assert 'This scheme is read only: copy it to change it.' in response.text
    assert apply_quizzes(configured, ref='n0', name='New').status_code == 302
    assert scheme_ids()[next_term - 1] == common and len(set(scheme_ids()[:3])) == 1
    # Nobody else changes it now, but it still is of the first team
    assert owners()[common] == (None, 1) and owners()[scheme_ids()[0]] == (None, 1)

def test_apply_a_read_only_scheme(configured, people, next_term, log_events):
    """ The coordinator applies to all the sections the scheme of another team that only one of them
    uses, which stays of its team, without any field, since it is read only """
    other = support.add_offered_section(app, 2, 'CI-0112', [people['bob']], number=2)
    common = scheme_ids()[0]
    with app.app_context():
        db.session.get(CourseSection, next_term).assessment_scheme_id = common
        db.session.commit()
    count = len(log_events('assessment_apply'))
    response = configured.post(f'/section/{next_term}/assessment', data={ 'apply': 'Apply' })
    assert response.status_code == 302, text(response)
    assert scheme_ids()[next_term - 1] == scheme_ids()[other - 1] == common
    assert owners()[common] == (None, 1)
    # Only the assessment of the other section changed
    assert [event['data']['section_id'] for event in log_events('assessment_apply')[count:]] == \
        [other]

def test_schemes_of_other_courses(configured, people, next_term):
    """ The schemes of a team only serve in its course, and to who configures a section of it """
    assert next_term
    common = scheme_ids()[0]
    assert use_scheme(configured, 4, common).status_code == 400
    assert 'Common' not in assessment_tab(configured.get('/section/4'))
    assert f'scheme={common}' not in configured.get(f'/section/4?scheme={common}').text
    configured.login(people['bob'])
    assert 'Common' not in assessment_tab(configured.get(f'/section/{next_term}'))

def test_scheme_shared_with_a_colleague(client, people):
    """ Out of the teams, a professor does not change a scheme of their section that another one
    uses in a section that they do not teach either """
    support.add_team(app, 'CI-0112', None)
    shared = support.add_offered_section(app, 1, 'CI-0113', [people['ann'], people['bob']],
        number=2)
    client.login(people['bob'])
    weights = { 'components-0-weight': '0', 'components-1-weight': '0' }
    row = task_row(2, 'Labs', 2, 100)
    assert apply_assessment(client, shared, row, name='Labs', **weights).status_code == 302
    scheme_id = scheme_ids()[shared - 1]
    assert use_scheme(client, 2, scheme_id).status_code == 302
    # bob teaches both sections, and ann only the first one
    tab = assessment_tab(client.get(f'/section/{shared}'))
    assert 'Other sections use it, so its changes apply to them too: CI0112, section 002.' in tab
    client.login(people['ann'])
    tab = assessment_tab(check_page(client, f'/section/{shared}'))
    assert 'it also grades sections that you do not configure: CI0112, section 002.' in tab
    response = apply_assessment(client, shared, ref=f's{scheme_id}', **weights)
    assert 'This scheme is read only: copy it to change it.' in response.text
    assert names_of(2) == ['Labs']

# Sections of the team -----------------------------------------------------------------------------

def add_section_of_the_unit(client, people):
    """ Add the section 5 of CI-0112 in the page of the unit, as who heads it """
    course_id = support.institution_course_id(app, 'CI-0112')
    client.login(people['admin'])
    response = client.post(f'/admin/offers/1/courses/{course_id}/sections/new', data={
        'number': '005', 'virtuality': 'low', 'schedule': '', 'room': '', 'in_team': 'y',
        'professor_ids': [people['ann'].id] })
    assert response.status_code == 200, response.text

def test_new_section_takes_the_assessment(configured, people, admin):
    """ A section that the unit adds after the coordinator applied the assessment has it too """
    apply_quizzes(configured)
    before = owners()
    add_section_of_the_unit(configured, { **people, 'admin': admin })
    assert len(scheme_ids()) == 5 and scheme_ids()[-1] == scheme_ids()[0]
    # Its own one is not stored
    assert owners() == before

def test_deleted_sections_and_offers(configured, admin):
    """ The assessment of a team stays without the section where it was made, and is deleted with
    the offer that has all its sections """
    with app.app_context():
        for link in db.session.scalars(db.select(Enrollment)):
            db.session.delete(link)
        db.session.commit()
    apply_quizzes(configured, name='Common')
    common = scheme_ids()[0]
    configured.login(admin)
    assert configured.post('/section/1/delete').status_code == 302
    assert scheme_ids()[:2] == [common] * 2 and owners()[common] == (None, 1)
    assert configured.post('/admin/offers/1/delete').status_code == 302
    with app.app_context():
        assert not db.session.scalars(db.select(TeachingTeam)).all()
    assert not owners()
