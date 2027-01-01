""" The dates of the assessment tasks of a section (#262, src/courses/task_dates.py): the form of
its professors in the Others tab of its page, where the students read them, beside their grades and
in the schedule of the letter, and what happens to them when the assessment of the section changes.
See "Dates of the tasks" in design/readme.adoc """
import datetime
import html
import re

import pytest
from sqlalchemy.exc import IntegrityError

import conftest
from test_courses import apply_assessment, task_row
from test_pages import check_page
from test_section_team import fixture_configured, fixture_coordinator, fixture_people
from test_syllabus import schedule
from test_team_assessment import WEIGHTS
from test_team_components import fixture_opened, take
from test_team_membership import change, components, fixture_graded, fixture_unit, rubric_of
from courses.course_section import CourseSection
from courses.section_work import delete_section
from courses.task_dates import TaskDates, TaskTimes
from db import db

app = conftest.app
FIXTURES = (fixture_people, fixture_coordinator, fixture_configured, fixture_graded, fixture_unit,
    fixture_opened)
# The dates of the first quiz, as its fields send them
QUIZ = { 'start': '2026-08-20T10:00', 'deadline': '2026-08-20T10:50' }

@pytest.fixture(autouse=True)
def fixture_time_zone(monkeypatch):
    """ The time zone of the sections, whatever the one of the computer """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')

def save(client, dates: dict, section_id: int = 1):
    """ Send the form of the dates of the tasks of the section, {(name of the component, number):
    {field: text}} """
    ids = components(section_id)
    return client.post(f'/section/{section_id}/task-dates', data={
        f'{field}-{ids[name]}.{number}': fields.get(field, '')
        for (name, number), fields in dates.items() for field in ('start', 'deadline') })

def stored(section_id: int = 1) -> dict:
    """ Return the dates of the tasks of the section, as {(component id, number): (start, deadline)}
    in the format of the fields """
    with app.app_context():
        return { key: tuple(moment and f'{moment:%Y-%m-%dT%H:%M}' for moment in times)
            for key, times in TaskDates.of_section(section_id).items() }

def others(client, path: str) -> str:
    """ Return the texts of the Others tab of the page, in a line """
    text = re.search('<section [^>]*id="?others"?.*', check_page(client, path).text, re.DOTALL)[0]
    return ' '.join(html.unescape(re.sub('<[^>]*>', ' ', text)).split())

# Form ---------------------------------------------------------------------------------------------

def test_save(graded, people, log_events):
    """ The professor writes when the tasks start and end, both optional. The dates are of the
    section, though its team shares the assessment """
    graded.login(people['ann'])
    ids = components(1)
    response = save(graded, { ('Quizzes', 1): QUIZ, ('Quizzes', 2): {},
        ('Labs', 2): { 'deadline': '2026-09-04T23:59' } })
    assert response.headers['Location'] == '/section/1#task_dates'
    quiz = (QUIZ['start'], QUIZ['deadline'])
    assert stored() == { (ids['Quizzes'], 1): quiz, (ids['Labs'], 2): (None, '2026-09-04T23:59') }
    assert stored(2) == {}
    page = graded.get('/section/1').text
    for text in (*quiz, '2026-09-04T23:59'):
        assert re.search(f'type="?datetime-local"?[^>]* value="?{text}"?', page), text
    # Only what changes is stored and logged. A task without fields keeps its dates
    save(graded, { ('Labs', 2): {} })
    save(graded, { ('Quizzes', 1): QUIZ })
    assert stored() == { (ids['Quizzes'], 1): quiz }
    first, second = log_events('task_dates')
    assert first['data'] == { 'section_id': 1, 'tasks': {
        f'{ids["Quizzes"]}.1': [[None, None], ['2026-08-20T10:00:00-06:00',
            '2026-08-20T10:50:00-06:00']],
        f'{ids["Labs"]}.2': [[None, None], [None, '2026-09-04T23:59:00-06:00']] } }
    assert second['data']['tasks'] == { f'{ids["Labs"]}.2': [[None, '2026-09-04T23:59:00-06:00'],
        [None, None]] }

@pytest.mark.parametrize('fields, error', [
    ({ 'start': '2026-08-20T10:00', 'deadline': '2026-08-20T10:00' }, 'must end after it starts'),
    ({ 'start': '2026-08-20' }, 'whole dates and times'),
    ({ 'deadline': 'x' * 999 }, 'whole dates and times'),
    ({ 'deadline': '1999-12-31T10:00' }, 'years from'), ({ 'start': '0001-01-01T00:00' }, 'years')])
def test_errors(graded, people, fields, error):
    """ The Others tab shows the error beside the task, with the texts that were sent, and nothing
    is stored """
    graded.login(people['ann'])
    response = save(graded, { ('Quizzes', 1): fields, ('Quizzes', 2): QUIZ })
    page = html.unescape(response.text)
    assert response.status_code == 200 and error in page and stored() == {}
    assert re.search('id="?others_tab"?[^>]*aria-selected="?true', page)
    assert f'value={next(iter(fields.values()))[:10]}' in page.replace('"', '')

def test_who_writes(graded, people):
    """ Each section has the dates that its professors write, also when somebody else coordinates
    the course, and nobody else writes them """
    for name, status in (('ann', 302), ('bob', 403), ('prof', 403), ('student', 403)):
        graded.login(people[name])
        assert save(graded, { ('Quizzes', 1): QUIZ }).status_code == status, name
    graded.login(people['ann'])
    # What is not a task of the section is not taken
    assert graded.post('/section/1/task-dates', data={ 'start-999.1': QUIZ['start'],
        'deadline-999.1': '', 'start-x': '1' }).status_code == 302
    assert graded.post('/section/99/task-dates').status_code == 404
    assert len(stored()) == 1

# Pages --------------------------------------------------------------------------------------------

def test_pages(graded, people):
    """ The dates are beside the grades of the student, for them and for their professor, only in
    the components that have some """
    graded.login(people['ann'])
    url = f'/section/1/student/{people["student"].id}'
    assert 'Task Deadline Score' not in others(graded, url)
    save(graded, { ('Quizzes', 1): QUIZ, ('Quizzes', 3): { 'start': '2026-08-27T10:00' } })
    for user, path in (('ann', url), ('student', '/course/CI0112'),
            ('ann', '/course/CI0112?section=1')):
        graded.login(people[user])
        text = ' '.join(others(graded, path).split('\u202f'))
        assert 'Task Deadline Score' in text, path
        assert '1 Thu, Aug 20, 10:50 AM Starts: Thu, Aug 20, 10:00 AM' in text, path
        assert '3 Starts: Thu, Aug 27, 10:00 AM' in text, path
        assert text.count('Deadline') == 1, path

def test_schedule_of_the_letter(graded, people):
    """ The schedule of the letter has the tasks: an entry for the ones of a day, and two for the
    ones that take several """
    graded.login(people['ann'])
    save(graded, { ('Quizzes', 1): QUIZ, ('Quizzes', 2): { 'start': '2026-08-21T00:00' },
        ('Labs', 1): { 'start': '2026-08-18T00:00', 'deadline': '2026-08-28T23:59' },
        ('Labs', 2): { 'deadline': '2026-09-04T18:00' } })
    entries = [week[-1] for week in schedule(graded, people['student'], 1) if week[-1]]
    assert entries == ['Tue, Aug 18: Labs 1 starts Thu, Aug 20 10:00-10:50: Quizzes 1'
        ' Fri, Aug 21: Quizzes 2', 'Fri, Aug 28: Labs 1', 'Fri, Sep 4 18:00: Labs 2']

def test_undated_components(graded, people):
    """ Who writes the letter knows which components have no dates """
    graded.login(people['ann'])
    save(graded, { ('Labs', 1): { 'deadline': '2026-08-28T23:59' } })
    graded.login(people['prof'])
    page = html.unescape(graded.get('/section/1').text)
    assert 'write in its Others tab: Quizzes.' in page

# Changes of the assessment ------------------------------------------------------------------------

def test_out_of_the_team(unit, people):
    """ The dates go with the section to its copy of the assessment, and come back with it, also the
    ones of the components without grades """
    dates = { ('Quizzes', 1): QUIZ, ('Labs', 1): QUIZ }
    for name, section_id in (('ann', 1), ('bob', 2)):
        unit.login(people[name])
        save(unit, dates, section_id)
    unit.login(people['admin'])
    shared, times = components(2), (QUIZ['start'], QUIZ['deadline'])
    assert change(unit).status_code == 200
    own = components(1)
    assert set(own.values()).isdisjoint(shared.values())
    assert stored() == { (own['Quizzes'], 1): times, (own['Labs'], 1): times }
    assert change(unit, in_team=True, return_to_team='1').status_code == 200
    for section_id in (1, 2):
        assert stored(section_id) == { (shared['Quizzes'], 1): times, (shared['Labs'], 1): times }

def test_own_breakdown(opened):
    """ The dates go to the own breakdown of a section, and back to the one of its team """
    save(opened, { ('Labs', 1): QUIZ })
    labs, times = components(1)['Labs'], (QUIZ['start'], QUIZ['deadline'])
    assert take(opened).status_code == 302
    (component_id, number), = stored()
    assert component_id != labs and number == 1
    assert 'Labs 1' in others(opened, '/section/1')
    assert take(opened, action='team').status_code == 302
    assert stored() == { (labs, 1): times }

def test_changes_of_the_components(graded, people):
    """ A component with fewer tasks keeps the dates of the others, which no page shows, and one
    that is removed loses them """
    ids = components(1)
    graded.login(people['ann'])
    save(graded, { ('Quizzes', 3): QUIZ })
    graded.login(people['prof'])
    labs = task_row(3, 'Labs', 2, 10, component_id=ids['Labs'], breakdown=f'r{rubric_of(1)}')
    for task_count, count in ((2, 1), (3, 1)):
        response = apply_assessment(graded, 1, task_row(2, 'Quizzes', task_count, 10,
            component_id=ids['Quizzes']), labs, **WEIGHTS)
        assert response.status_code == 302 and len(stored()) == count
        assert bool(schedule(graded, people['student'], 1)) is (task_count == 3)
        graded.login(people['prof'])
    exams = task_row(2, 'Exams', 2, 10)
    assert apply_assessment(graded, 1, exams, labs, **WEIGHTS).status_code == 302
    assert stored() == {}

def test_database(graded, people):
    """ The database refuses dates without sense, and deletes the ones of a deleted section """
    graded.login(people['ann'])
    save(graded, { ('Quizzes', 1): QUIZ })
    moment = datetime.datetime(2026, 8, 20, tzinfo=datetime.timezone.utc)
    component_id = components(1)['Quizzes']
    with app.app_context():
        for fields in ({ 'start': moment, 'deadline': moment }, {}):
            db.session.add(TaskDates(section_id=1, component_id=component_id, task_number=2,
                **fields))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()
        assert TaskDates.of_section(None) == {} and TaskTimes().view() == { 'start': None,
            'deadline': None }
        delete_section(db.session.get(CourseSection, 1))
        db.session.commit()
        assert not db.session.scalar(db.select(db.func.count()).select_from(TaskDates))
