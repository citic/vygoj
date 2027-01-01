""" The components of the assessment of a teaching team that each section may break down in its own
way (#255, src/courses/section_breakdown.py): who coordinates the course leaves them out of the team
with the box of their rows; the professors of a section take the breakdown of one for it, a copy
with the grades of its students, change it alone, and give it back, unless they would lose grades;
and what happens to it when the coordinator changes the assessment, or the section leaves the team.
See "Components out of the team" in design/readme.adoc """
import html
import re

import pytest

import conftest
import support
from test_courses import apply_assessment, task_row
from test_nested_schemes import breakdown
from test_pages import check_page
from test_section_team import fixture_configured, fixture_coordinator, fixture_people
from test_team_assessment import WEIGHTS, assessment_tab, owners, scheme_ids
from test_team_membership import (change, components, fixture_graded, fixture_unit, rubric_of,
    section_grades, task_rows)
from activity_log import log_folder, read_events
from courses.assessment_scheme import AssessmentScheme
from courses.course_section import CourseSection
from courses.grade_history import GradeHistory, rebuild
from courses.offered_section import SectionProfessor
from courses.rubric import Rubric
from courses.section_breakdown import SectionBreakdown, own_breakdowns, section_scheme
from courses.section_work import delete_section
from courses.task_grade import TaskGrade
from db import db

app = conftest.app
FIXTURES = fixture_people, fixture_coordinator, fixture_configured, fixture_graded, fixture_unit
OWN_TITLE = 'Scheme of Labs in section 001'

def team_rows(labs_in_team: str = '', **labs) -> tuple:
    """ Return the rows of the assessment of the team, quizzes and labs, with the labs out of the
    team by default """
    ids = components(2)
    return (task_row(2, 'Quizzes', 3, 10, component_id=ids['Quizzes']), task_row(3, **{
        'name': 'Labs', 'task_count': 2, 'weight': 10, 'component_id': ids['Labs'],
        'breakdown': f'r{rubric_of(2)}', 'in_team': labs_in_team, **labs }))

def apply_team(client, *rows, section_id: int = 2, **fields):
    """ Apply the assessment of the team, with the given rows or else with the labs out of it """
    return apply_assessment(client, section_id, *(rows or team_rows()), **{ **WEIGHTS, **fields })

@pytest.fixture(name='opened')
def fixture_opened(graded, people):
    """ A professor of the section 1, ann, logged in, once the coordinator left the labs out of the
    team. The labs of the sections 1 and 2 have grades """
    assert apply_team(graded).status_code == 302
    graded.login(people['ann'])
    return graded

@pytest.fixture(name='owned')
def fixture_owned(opened):
    """ The professor of the section 1 logged in, once the section has its own breakdown """
    assert take(opened).status_code == 302
    return opened

def take(client, section_id: int = 1, action: str = 'own', component_id: int = None):
    """ Take the breakdown of the labs for the section, or give it back (team) """
    component_id = component_id or components(2)['Labs']
    return client.post(f'/section/{section_id}/assessment/component/{component_id}/{action}')

def own_rows(section_id: int = 1) -> list:
    """ Return the values of the components of the own breakdown of the labs in the section, or
    none """
    with app.app_context():
        own = own_breakdowns(db.session.get(CourseSection, section_id))
        return [row for scheme in own.values() for row in scheme.values()['components']]

def own_ref(section_id: int = 1) -> str:
    """ Return the ref of the own breakdown of the labs in the section """
    with app.app_context():
        own, = own_breakdowns(db.session.get(CourseSection, section_id)).values()
        return f's{own.id}'

def apply_own(client, *rows, section_id: int = 1, **fields):
    """ Send the form of the assessment of the section as its professors do: only with its own
    breakdown, whose labs weigh 50%, with the given rows after them """
    labs, = (row for row in own_rows(section_id) if row['name'] == 'Labs')
    first = { 'component_id': labs['component_id'], 'name': 'Labs', 'task_count': 2, 'weight': 50,
        'breakdown': f'r{labs["rubric_id"]}' }
    return client.post(f'/section/{section_id}/assessment', data={
        **breakdown(0, own_ref(section_id), [first, *rows]), **fields, 'apply': 'Apply' })

REPORTS = { 'name': 'Reports', 'task_count': 1, 'weight': 50 }

def errors(response) -> str:
    """ Return the texts of the errors of a page with the form of the assessment """
    assert response.status_code == 200
    return ' '.join(re.findall(r'field_error"?>([^<]*)<', html.unescape(response.text)))

# The box of the coordinator -----------------------------------------------------------------------

def test_coordinator_leaves_a_component_out(graded, people, log_events):
    """ Nothing changes for the sections until their professors want: they see a button, and
    nothing that they may apply. The components of the sections without a team have no box """
    grades, rows, before = section_grades(), task_rows(), scheme_ids()
    assert 'components-3-in_team' in assessment_tab(check_page(graded, '/section/2'))
    assert apply_team(graded).status_code == 302
    assert (section_grades(), task_rows(), scheme_ids()) == (grades, rows, before)
    event = log_events('assessment_apply')[-1]['data']
    assert [row['in_team'] for row in event['before']['schemes'][0]['components']] == [True] * 4
    assert [row['in_team'] for row in event['after']['schemes'][0]['components']] == \
        [True] * 3 + [False]
    tab = assessment_tab(check_page(graded, '/section/2'))
    boxes = re.findall(r'<input[^>]*name="?components-[23]-in_team[^>]*>', tab)
    assert [' checked' in box for box in boxes] == [True, False]
    assert 'Change it in this section' not in tab and 'their own breakdown' not in tab
    graded.login(people['ann'])
    tab = assessment_tab(check_page(graded, '/section/1'))
    assert 'Labs (10%) is out of the team' in tab and 'Change it in this section' in tab
    assert 'but for the components that they left to each one' in tab
    assert 'Quizzes (' not in tab and 'name="apply"' not in tab and 'name=apply' not in tab
    assert graded.post('/section/1/assessment', data={ 'apply': 'Apply' }).status_code == 403
    assert 'in_team' not in assessment_tab(check_page(graded, '/section/4'))

def test_box_without_a_team(configured, people):
    """ A section that nobody coordinates, and a nested scheme, have no components out of a team,
    whatever the request sends """
    configured.login(people['ann'])
    row = task_row(2, 'Projects', '', 100, breakdown='n1', in_team='')
    nested = breakdown(0, 'n1', [{ 'name': 'First', 'task_count': 1, 'weight': 100,
        'in_team': '' }])
    assert apply_assessment(configured, 4, row, nested, **{ 'components-0-weight': '0',
        'components-1-weight': '0' }).status_code == 302
    with app.app_context():
        scheme = db.session.get(CourseSection, 4).assessment_scheme
        assert all(component.in_team for item, _ in scheme.walk() for component in item.components)

# Own breakdowns -----------------------------------------------------------------------------------

def test_take_the_breakdown(opened, people, log_events):
    """ The section gets a copy of the breakdown, of its own, with the grades of its students, which
    do not change. The other sections keep the one of the team """
    shared, grades, before = components(2), section_grades(), scheme_ids()
    response = take(opened)
    assert response.status_code == 302 and response.location.endswith('/section/1#assessment')
    assert ('success', 'Section 001 has its own breakdown of Labs now: change it below.') in \
        opened.flashes()
    row, = own_rows()
    assert (row['name'], row['weight'], row['task_count'], row['in_team']) == ('Labs', 100, 2, True)
    assert row['rubric_id'] != rubric_of(2) and scheme_ids() == before
    assert owners()[int(own_ref()[1:])] == (1, None) == owners(Rubric)[row['rubric_id']]
    assert task_rows() == sorted([(people['student'].id, 1, row['component_id'],
        task_rows()[0][3]), (people['sid'].id, 2, shared['Labs'], task_rows()[1][3])])
    assert task_rows(GradeHistory) == task_rows() and section_grades() == grades
    assert not own_rows(2)
    event = log_events('assessment_apply')[-1]['data']
    assert event['moved_components'] == [[shared['Labs'], row['component_id']]]
    assert 'team_code' not in event and len(event['after']['schemes']) == 2
    assert event['after']['schemes'][0]['components'][3]['kind'] == 'scheme'
    # Again, e.g. from another tab
    assert take(opened).status_code == 302 and own_rows() == [row]
    tab = assessment_tab(check_page(opened, '/section/1'))
    assert OWN_TITLE in tab and 'Use the one of the team' in tab and 'data-own-title' in tab
    assert re.search(r'<fieldset class="scheme components"[^>]* disabled', tab)
    assert f'data-ref={own_ref()}' in tab.replace('"', '')
    with app.app_context():
        rebuild(list(read_events(log_folder())))
    assert task_rows(GradeHistory) == task_rows()

def test_change_the_breakdown(owned, people, log_events):
    """ Its professors change only the breakdown of their section: what else they send is not
    taken. The component weighs the same in the grade """
    before, grades = scheme_ids(), section_grades()
    with app.app_context():
        shared = db.session.get(CourseSection, 2).assessment_scheme.values()
    assert apply_own(owned, REPORTS, **task_row(2, 'Exams', 1, 100), **{ 'ref': 'n0',
        'components-0-weight': '0', 'components-1-weight': '0' }).status_code == 302
    assert [(row['name'], row['weight']) for row in own_rows()] == [('Labs', 50), ('Reports', 50)]
    assert scheme_ids() == before
    with app.app_context():
        assert db.session.get(CourseSection, 2).assessment_scheme.values() == shared
        assert [component.key() for component in
            section_scheme(db.session.get(CourseSection, 1)).components] == \
            ['exercises', 'concepts', 'tasks2', 'tasks3']
    event = log_events('assessment_apply')[-1]
    assert event['data']['section_id'] == 1 and 'team_code' not in event['data']
    # The reports have no grade yet, so they count 0
    after = section_grades()
    assert after[people['sid'].id] == grades[people['sid'].id]
    lab = task_rows()[0][3]
    assert after[people['student'].id] == pytest.approx(grades[people['student'].id]
        - 0.10 * lab / 2 * 0.5, abs=0.02)

def test_errors_of_the_breakdown(owned):
    """ The rules of every scheme, and the grades that its students have """
    rows = own_rows()
    assert 'must sum 100%' in errors(apply_own(owned, { **REPORTS, 'weight': 40 }))
    response = owned.post('/section/1/assessment', data={ **breakdown(0, own_ref(),
        [{ **REPORTS, 'weight': 100 }]), 'apply': 'Apply' })
    assert 'The component Labs has grades: it cannot be removed.' in errors(response) \
        + html.unescape(response.text)
    assert own_rows() == rows

def test_pages_with_the_breakdown(owned, people):
    """ The professor grades the new tasks, and the students see them """
    assert apply_own(owned, REPORTS).status_code == 302
    reports = own_rows()[1]['component_id']
    url = f'/section/1/student/{people["student"].id}'
    response = owned.post(f'{url}/task/{reports}/1', json={ 'score': 90 })
    assert response.status_code == 200, response.text
    assert set(response.json['components']) == { str(reports), str(components(2)['Labs']) }
    # The task of the team is not one of the section anymore
    assert owned.post(f'{url}/task/{components(2)["Labs"]}/1', json={}).status_code == 404
    for path in ('/section/1', url):
        assert 'Reports' in check_page(owned, path).text
    owned.login(people['student'])
    page = check_page(owned, '/course/CI0112')
    assert 'Reports' in page.text
    owned.login(people['sid'])
    assert 'Reports' not in check_page(owned, '/course/CI0112').text

def test_nested_component(opened, people):
    """ The breakdown of a component of a scheme is a copy of that scheme, without its name """
    opened.login(people['prof'])
    ids = components(2)
    row = task_row(4, 'Projects', '', 10, breakdown='n1', in_team='')
    nested = breakdown(0, 'n1', [{ 'name': 'First', 'task_count': 1, 'weight': 40 },
        { 'name': 'Second', 'task_count': 1, 'weight': 60 }], 'Team projects')
    assert apply_team(opened, *team_rows(), row, nested,
        **{ 'components-1-weight': '40' }).status_code == 302
    assert 'Projects' not in ids
    opened.login(people['ann'])
    assert take(opened, component_id=components(2)['Projects']).status_code == 302
    assert [(row['name'], row['weight']) for row in own_rows()] == [('First', 40), ('Second', 60)]
    with app.app_context():
        names = [scheme.name for scheme in db.session.scalars(db.select(AssessmentScheme)
            .where(AssessmentScheme.nested).order_by(AssessmentScheme.id))]
        assert names == ['Team projects', None]

# Who changes them ---------------------------------------------------------------------------------

def test_only_its_professors(owned, people):
    """ Neither the professors of other sections, nor who coordinates the course, nor anybody in a
    component of the team """
    rows, ref = own_rows(), own_ref()
    assert take(owned, component_id=components(2)['Quizzes']).status_code == 404
    assert take(owned, component_id=99999).status_code == 404
    assert take(owned, 2).status_code == 403
    owned.login(people['bob'])
    for action in ('own', 'team'):
        assert take(owned, action=action).status_code == 403
    assert owned.post('/section/2/assessment', data={ **breakdown(0, ref, [REPORTS]),
        'apply': 'Apply' }).status_code == 403
    assert take(owned, 2).status_code == 302
    assert 'read only' in owned.post('/section/2/assessment', data=breakdown(0, ref,
        [{ **REPORTS, 'weight': 100 }])).text
    owned.login(people['prof'])
    assert take(owned).status_code == 403
    for section_id in (1, 2):
        response = apply_team(owned, *team_rows(), breakdown(0, ref, [{ **REPORTS,
            'weight': 100 }]), section_id=section_id)
        assert response.status_code == 200 and 'read only' in response.text
        # They see the one of the team, and who has another one
        tab = assessment_tab(check_page(owned, f'/section/{section_id}'))
        assert OWN_TITLE not in tab and 'own breakdown of Labs: 001, 002.' in tab
    assert own_rows() == rows
    owned.login(people['student'])
    assert take(owned).status_code == 403

def test_coordinator_who_teaches(owned, people):
    """ Who coordinates the course and teaches the section changes both at once: the scheme that the
    sections share, and the breakdown of theirs """
    with app.app_context():
        db.session.add(SectionProfessor(section_id=1, user_id=people['prof'].id, position=1))
        db.session.commit()
    owned.login(people['prof'])
    tab = assessment_tab(check_page(owned, '/section/1'))
    assert OWN_TITLE in tab and 'components-3-in_team' in tab
    labs, = own_rows()
    own = breakdown(0, own_ref(), [{ 'component_id': labs['component_id'], 'name': 'Labs',
        'task_count': 2, 'weight': 50, 'breakdown': f'r{labs["rubric_id"]}' },
        { 'name': 'Papers', 'weight': 50, 'breakdown': 'n1' }])
    nested = breakdown(1, 'n1', [{ 'name': 'Draft', 'task_count': 1, 'weight': 100 }])
    assert apply_team(owned, *team_rows(task_count=4), own, nested,
        section_id=1).status_code == 302
    assert [row['name'] for row in own_rows()] == ['Labs', 'Papers']
    new_id = own_rows()[1]['breakdown_id']
    assert owners()[new_id] == (1, None) == owners()[int(own_ref()[1:])]
    with app.app_context():
        shared = db.session.get(CourseSection, 2).assessment_scheme
        assert shared.components[3].task_count == 4 and shared.owner_team_id == 1

def test_share_the_breakdown(owned, people):
    """ The coordinator who teaches the section may give its breakdown to the team, and then it is
    not only of the section """
    with app.app_context():
        db.session.add(SectionProfessor(section_id=1, user_id=people['prof'].id, position=1))
        db.session.delete(db.session.scalar(db.select(TaskGrade).where(
            TaskGrade.user_id == people['sid'].id)))
        db.session.commit()
    owned.login(people['prof'])
    ref = own_ref()
    assert apply_team(owned, *team_rows(breakdown=ref, task_count=''),
        section_id=1).status_code == 302
    assert not own_rows() and owners()[int(ref[1:])] == (None, 1)
    with app.app_context():
        assert not db.session.scalars(db.select(SectionBreakdown)).all()

# Back to the team ---------------------------------------------------------------------------------

def test_give_back(owned, log_events):
    """ The grades go back to the component of the team, and the breakdown is deleted """
    assert apply_own(owned, REPORTS).status_code == 302
    ref, labs = int(own_ref()[1:]), components(2)['Labs']
    assert take(owned, action='team').status_code == 302
    assert ('success', 'Section 001 has the breakdown of the team for Labs again.') in \
        owned.flashes()
    assert not own_rows() and ref not in owners() and (1, None) not in owners(Rubric).values()
    assert [row[1:3] for row in task_rows()] == [(1, labs), (2, labs)]
    assert task_rows(GradeHistory) == task_rows()
    assert len(log_events('assessment_apply')[-1]['data']['after']['schemes']) == 1
    with app.app_context():
        rebuild(list(read_events(log_folder())))
    assert task_rows(GradeHistory) == task_rows()
    # Again, e.g. from another tab
    assert take(owned, action='team').status_code == 302 and not own_rows()

def test_give_back_would_lose_grades(owned, people):
    """ The team does not have the reports, whose grades the section keeps """
    assert apply_own(owned, REPORTS).status_code == 302
    reports = own_rows()[1]['component_id']
    assert owned.post(f'/section/1/student/{people["student"].id}/task/{reports}/1',
        json={ 'score': 90 }).status_code == 200
    rows = own_rows(), task_rows()
    assert take(owned, action='team').status_code == 302
    category, text = owned.flashes()[-1]
    assert category == 'error' and 'The component Reports has grades' in text
    assert (own_rows(), task_rows()) == rows

def test_coordinator_takes_it_back(owned, people):
    """ The coordinator puts the component in the team again, or removes it, only if no section
    loses the grades of its own breakdown """
    owned.login(people['prof'])
    rows = own_rows(), task_rows()
    for changed, weight, sections in ((team_rows('y'), '50', 'Section 001 has'),
            (team_rows()[:1], '60', 'Sections 001, 002 have')):
        text = errors(apply_team(owned, *changed, **{ 'components-1-weight': weight }))
        assert f'{sections} grades in the component Labs' in text
    assert (own_rows(), task_rows()) == rows
    with app.app_context():
        db.session.delete(db.session.scalar(db.select(TaskGrade).where(
            TaskGrade.user_id == people['student'].id)))
        db.session.commit()
    ref = int(own_ref()[1:])
    assert apply_team(owned, *team_rows('y')).status_code == 302
    assert not own_rows() and ref not in owners()

def test_coordinator_removes_it(opened, people):
    """ The breakdowns without grades of a component that the coordinator removes, or that another
    scheme does not have, are deleted """
    with app.app_context():
        db.session.execute(db.delete(TaskGrade))
        db.session.commit()
    assert take(opened).status_code == 302
    ref = int(own_ref()[1:])
    opened.login(people['prof'])
    assert apply_team(opened, *team_rows()[:1],
        **{ 'components-1-weight': '60' }).status_code == 302
    assert ref not in owners() and (1, None) not in owners(Rubric).values()
    with app.app_context():
        assert not db.session.scalars(db.select(SectionBreakdown)).all()

def test_coordinator_changes_the_others(owned, people):
    """ What the coordinator changes in a component out of the team is for the sections that did not
    break it down """
    rows = own_rows()
    owned.login(people['prof'])
    assert apply_team(owned, *team_rows(name='Practices', task_count=5,
        weight=20), **{ 'components-1-weight': '40' }).status_code == 302
    assert own_rows() == rows
    with app.app_context():
        own, shared = (section_scheme(db.session.get(CourseSection, section_id)).components[3]
            for section_id in (1, 2))
        # Its name and weight are of the team
        assert (own.name, own.weight, own.task_total()) == ('Practices', 20, 2)
        assert (shared.name, shared.weight, shared.task_total()) == ('Practices', 20, 5)

# The section and its team -------------------------------------------------------------------------

def test_leave_and_return_with_a_breakdown(unit, people):
    """ Out of the team, the breakdown is a part of the assessment of the section, and when it
    returns, it stays as its own one, with its grades """
    unit.login(people['prof'])
    assert apply_team(unit).status_code == 302
    unit.login(people['ann'])
    assert take(unit).status_code == 302 and apply_own(unit, REPORTS).status_code == 302
    rows, grades, own_rows_before = task_rows(), section_grades(), own_rows()
    unit.login(people['admin'])
    assert change(unit).status_code == 200
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        labs = section.assessment_scheme.components[3]
        assert not section.breakdowns and labs.in_team and labs.kind == 'scheme'
        assert labs.breakdown.owner_section_id == 1
    assert (task_rows(), section_grades()) == (rows, grades)
    assert change(unit, in_team=True, return_to_team='1').status_code == 200
    assert (own_rows(), task_rows(), section_grades()) == (own_rows_before, rows, grades)

def test_without_coordinator(owned, people):
    """ Once nobody coordinates the course, the professors go on changing their breakdown, and a
    copy of the scheme takes it """
    support.add_team(app, 'CI-0112', None)
    tab = assessment_tab(check_page(owned, '/section/1'))
    assert OWN_TITLE in tab and 'Use the one of the team' in tab
    assert apply_own(owned, REPORTS).status_code == 302
    ref = own_ref()
    response = apply_assessment(owned, 1, task_row(2, 'Labs', '', 20, breakdown=ref),
        **{ **WEIGHTS, 'ref': 'n0' })
    assert response.status_code == 302, errors(response)
    assert not own_rows()
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        assert section.assessment_scheme.owner_section_id == 1
        assert section.assessment_scheme.components[2].breakdown_id == int(ref[1:])
    assert people['student'].id in { row[0] for row in task_rows() }

@pytest.mark.usefixtures('owned')
def test_deleted_section():
    """ The breakdown of a section is deleted with it, and the assessment of the team stays """
    ref = int(own_ref()[1:])
    with app.app_context():
        db.session.execute(db.delete(TaskGrade))
        delete_section(db.session.get(CourseSection, 1))
        db.session.commit()
    assert ref not in owners() and (None, 1) in owners().values()
    assert (1, None) not in owners(Rubric).values()
