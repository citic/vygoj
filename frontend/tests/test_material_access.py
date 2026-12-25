""" What the dates of the materials let the students of a section do
(src/courses/material_access.py, #214): the problems and pages that have not opened, the ones that
closed, read only or hidden, the runs, saves, and answers that the server rejects by the moment when
they arrive, and their events in the log. The dates themselves are in test_material_dates.py and
test_section_deadlines.py, and the pages in a browser in browser/test_material_access.py """
import datetime
import re

import pytest

import conftest
import support
from test_material_dates import DATES, FUTURE, NOW, START, commit_dates, course_of, states
from test_page_questions import (ANSWER_URL, QUIZ_URL, answer, fixture_quiz,
    needs_asciidoctor, question_html)
from test_problems import SOLUTION, age_runs, run, runs
from test_review import grades, review_url
from test_saves import save
import vyg
from courses.course_section import NO_SECTION_CODE, CourseSection
from courses.material_access import MaterialAccess
from courses.material_dates import CourseDates
from courses.section_deadline import SectionDeadline

app = conftest.app
SECTION_CODE = '2026b00001'
# The section of the page quiz with its student logged in
quiz_fixture = fixture_quiz

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

def close(section_id: int, material: str = 'intro', minutes: int = -10) -> str:
    """ Set by hand the deadline of the material in the section some minutes from now, by default
    in the past, and return it in ISO 8601, as the log has it """
    deadline = (vyg.TsvLog.now() + datetime.timedelta(minutes=minutes)).replace(second=0,
        microsecond=0)
    with app.app_context():
        SectionDeadline.store(section_id, { material: { 'start': None, 'deadline': deadline } })
    return deadline.astimezone(datetime.timezone(datetime.timedelta(hours=-6))).isoformat()

@pytest.fixture(name='section_id')
def fixture_section(client, student, course_repo) -> int:
    """ The id of a section of the sample course, with its student logged in """
    assert course_repo
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    client.login(student)
    return section_id

def notice(response) -> bool | None:
    """ Return whether the page shows the notice of its deadline, or None if it does not have it """
    tag = re.search(r'<ul[^>]*id="?closed_notice"?[^>]*>', response.text)
    return tag and 'hidden' not in tag[0]

def linked(response, name: str) -> bool:
    """ True if the page links the problem or page of the given name, also in a chosen section """
    return bool(re.search(rf'href="?/(problem|page)/CI0112/{name}[" >?]', response.text))

# Rules --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('fields, access', [
    ({}, 'solve'),
    ({ 'start': 3, 'finish': 5 }, 'solve'),
    ({ 'start': 4 }, 'none'),
    ({ 'start': 4, 'overdue_policy': 'hidden' }, 'none'),
    ({ 'finish': '3 wed' }, 'solve'),
    ({ 'finish': '3 tue' }, 'read'),
    ({ 'finish': 2, 'overdue_policy': 'disabled' }, 'read'),
    # The half of the points is pending, so it closes as disabled
    ({ 'finish': 2, 'overdue_policy': 'half' }, 'read'),
    ({ 'finish': 2, 'overdue_policy': 'hidden' }, 'none'),
    ({ 'finish': 3, 'overdue_policy': 'hidden' }, 'solve')])
def test_access_by_the_dates(fields, access):
    """ The students of a section solve a material from its start to its deadline, and then they
    read it, unless its policy hides it. The dates stop nobody else """
    section = CourseSection(start_date=START, assessment_scheme_id=1)
    with app.test_request_context():
        material = course_of({ 'sum': fields }).find_symbol('sum')
        student = MaterialAccess(material, section, SECTION_CODE, NOW)
        assert student.dates.access(material) == access
        assert student.read_only() == (access == 'read')
        assert student.closes() == ('finish' in fields)
        assert student.unopened() == ({ 'sum' } if access == 'none' else set())
        for other in (MaterialAccess(material, section, NO_SECTION_CODE, NOW),
                MaterialAccess(material, None, NO_SECTION_CODE, NOW)):
            other.check()
            assert not other.read_only() and not other.closes() and not other.unopened()

@pytest.mark.parametrize('left, state, urgency', [
    ({ 'days': 90 }, 'open', 1), ({ 'days': 14, 'minutes': 1 }, 'open', 1),
    ({ 'days': 14 }, 'open', 2), ({ 'days': 7, 'minutes': 1 }, 'open', 2),
    ({ 'days': 7 }, 'open', 3), ({ 'days': 4 }, 'open', 4),
    ({ 'days': 2, 'minutes': 1 }, 'open', 4),
    ({ 'days': 2 }, 'soon', 5), ({ 'minutes': 1 }, 'soon', 5), ({ 'minutes': 0 }, 'closed', None)])
def test_urgency(left, state, urgency):
    """ The nearer the deadline, the higher its urgency, until it passes """
    with app.test_request_context():
        course = course_of()
        dates = CourseDates(course, CourseSection(assessment_scheme_id=1), NOW)
        # A material closes a minute after its last one
        last_minute = NOW + datetime.timedelta(**left) - datetime.timedelta(minutes=1)
        dates.deadlines = { 'sum': last_minute }
        shown = dates.shown(course.find_symbol('sum'))
        assert (shown.state, shown.urgency) == (state, urgency)
        # The weeks of the plan of a course have none
        planned = course_of({ 'sum': { 'finish': 1 } })
        assert CourseDates(planned, None).shown(planned.find_symbol('sum')).urgency is None

# Problems -----------------------------------------------------------------------------------------

def test_closed_problem(client, section_id, student, backend, log_events):
    """ After the deadline, the student reads the problem, their solution, and its versions, but
    their runs and saves are rejected and logged: nothing is judged, committed, nor graded """
    assert run(client).status_code == 200 and notice(client.get('/problem/CI0112/sum')) is None
    age_runs()
    close(section_id, minutes=60)
    assert notice(client.get('/problem/CI0112/sum')) is False
    assert save(client, files={ 'solution.c': 'int main() {}\n' }).get_json() == { 'saved': True }
    versions = client.get('/problem/CI0112/sum/versions?language=C').get_json()
    before = grades()
    deadline = close(section_id)
    response = client.get('/problem/CI0112/sum')
    assert response.status_code == 200 and notice(response) and states(response) == ['closed']
    for send, event in ((run, 'run_rejected'), (save, 'save_rejected')):
        response = send(client, files={ 'solution.c': 'int main() { return 9; }\n' })
        assert response.status_code == 403
        assert response.get_json() == { 'error': 'The deadline has passed.' }
        row = log_events(event)[0]
        assert row['data'] == { 'language': 'C', 'reason': 'The deadline has passed.',
            'deadline': deadline }
        assert [row[cell] for cell in ('user', 'course', 'section_code', 'material', 'type')] == [
            student.username, 'CI0112', SECTION_CODE, 'sum', 'problem']
    # The same solution of the last run is not answered again either
    assert run(client).status_code == 403
    assert len(backend.submissions) == 1 and len(runs()) == 1 and grades() == before
    assert client.get('/problem/CI0112/sum/versions?language=C').get_json() == versions
    assert len(versions) == 2
    for path in (f'versions/{versions[0][0]}?language=C', 'tests', 'info'):
        assert client.get(f'/problem/CI0112/sum/{path}').status_code == 200, path
    # The professor moves the deadline
    close(section_id, 'sum', minutes=5)
    assert run(client).status_code == 200

def test_languages_of_the_log(client, section_id, log_events):
    """ The log of a rejected run keeps its language only if VygOJ has it, not any text """
    close(section_id)
    for language in ('x' * 5000, 'Python'):
        assert run(client, language=language).status_code == 403
    assert [row['data'].get('language') for row in log_events('run_rejected')] == [None, 'Python']

@pytest.mark.parametrize('seconds, status', [(-1, 200), (1, 403)])
@pytest.mark.usefixtures('backend')
def test_the_arrival_of_a_run_counts(client, section_id, monkeypatch, seconds, status):
    """ A run that arrives before the end of the last minute is on time, though the judge answers
    it later """
    closed = datetime.datetime.fromisoformat(close(section_id)) + datetime.timedelta(minutes=1)
    arrived = closed + datetime.timedelta(seconds=seconds)
    monkeypatch.setattr(vyg.TsvLog, 'now', staticmethod(lambda: arrived))
    assert run(client).status_code == status and save(client).status_code == status
    assert len(runs()) == (status == 200)

@pytest.mark.usefixtures('backend')
@pytest.mark.parametrize('waiting', [True, False])
def test_unopened_problem(client, student, course_repo, log_events, waiting):
    """ A problem that has not opened, or that closed and is hidden, shows only its dates, and none
    of its routes answers """
    commit_dates(course_repo, DATES if waiting else { 'intro': { 'overdue_policy': 'hidden' } })
    section_id = support.add_section(app, **(FUTURE if waiting else {}))
    support.enroll(app, student, section_id)
    client.login(student)
    if not waiting:
        close(section_id)
    reason = 'It has not opened yet.' if waiting else 'The deadline has passed.'
    for path in ('sum', 'sum/info', 'sum/tests', 'sum/versions?language=C',
            f'sum/versions/{"a" * 40}?language=C', 'picture/files/img/diagram.svg'):
        response = client.get(f'/problem/CI0112/{path}')
        assert response.status_code == 403 and reason in response.text, path
        assert 'two numbers.' not in response.text
        assert states(response) == ['waiting' if waiting else 'closed']
    for action in ('fetch_problem', 'lang_server'):
        response = client.post_json('/problem/CI0112/sum', { 'action': action, 'language': 'C' })
        assert response.status_code == 403 and response.get_json() == { 'error': reason }, action
    assert not log_events('run_rejected')
    assert run(client).status_code == save(client).status_code == 403 and not runs()
    row, = log_events('run_rejected')
    assert row['data']['reason'] == reason and ('start' in row['data']) == waiting
    assert log_events('save_rejected')

def test_links_to_unopened_materials(client, student, course_repo):
    """ The contents list the materials that have not opened, or that are hidden after their
    deadline, without link nor information, and the links of the others skip them """
    commit_dates(course_repo, { 'echo': { 'start': 1000 },
        'picture': { 'finish': 1, 'overdue_policy': 'hidden' }, 'sum': { 'finish': 1 } })
    section_id = support.add_section(app, start_date=datetime.date(2020, 3, 9))
    support.enroll(app, student, section_id)
    client.login(student)
    response = client.get('/course/CI0112')
    assert [linked(response, name) for name in ('sum', 'echo', 'picture', 'cursors')] == [
        True, False, False, True]
    assert '1.2 Echo' in response.text and '1.3 Picture' in response.text
    assert '/problem/CI0112/sum/info' in response.text and '/echo/info' not in response.text
    response = client.get('/problem/CI0112/sum')
    assert linked(response, 'cursors') and not linked(response, 'echo')
    assert 'data-urgency' not in response.text

# Pages with questions -----------------------------------------------------------------------------

@needs_asciidoctor
def test_closed_page(client, quiz, log_events):
    """ After the deadline, the questions of a page are read only, without the answers that the
    student did not find, and new answers are rejected and logged """
    assert answer(client, 'cursor_count', { 'cursor_count': 'One' }).status_code == 200
    before = grades()
    deadline = close(quiz)
    page = client.get(QUIZ_URL)
    html = question_html(page.text, 'cursor_count')
    assert page.status_code == 200 and notice(page)
    assert '<button' not in html and 'attempt' not in html and 'class="key"' not in html
    assert len(re.findall(r'<input[^>]*type="?radio', html)) == len(
        re.findall(r'<input[^>]*type="?radio[^>]*disabled', html))
    assert 'data-status="answer"' not in html and 'data-status=answer' not in html
    data = { 'question': 'cursor_count', 'answer:cursor_count': '2' }
    response = client.post(ANSWER_URL, data=data, headers={ 'Accept': 'application/json' })
    assert response.status_code == 403
    assert response.get_json() == { 'error': 'The deadline has passed.' }
    # Without scripts, the form goes back to the page
    response = client.post(ANSWER_URL, data={ **data, 'question': 'x' * 5000 })
    assert response.status_code == 303 and response.headers['Location'].endswith(QUIZ_URL)
    assert client.flashes() == [('warning', 'The deadline has passed.')]
    assert [row['data'] for row in log_events('answer_rejected')] == [
        { 'question': 'cursor_count', 'reason': 'The deadline has passed.', 'deadline': deadline },
        { 'reason': 'The deadline has passed.', 'deadline': deadline }]
    assert len(log_events('answer')) == 1 and grades() == before

def test_unopened_page(client, student, course_repo):
    """ A page that has not opened shows only its dates, nor its files """
    commit_dates(course_repo, { 'cursors': { 'start': 3 } })
    support.enroll(app, student, support.add_section(app, **FUTURE))
    client.login(student)
    for path in ('', '/files/cursor.svg'):
        response = client.get(f'/page/CI0112/cursors{path}')
        assert response.status_code == 403 and 'It has not opened yet.' in response.text
    assert client.get('/problem/CI0112/sum').status_code == 200

# Other users --------------------------------------------------------------------------------------

@pytest.fixture(name='closed_id', params=['disabled', 'hidden'])
def fixture_closed_section(request, student, course_repo) -> int:
    """ The id of a section with its student whose first unit closed years ago, with each policy """
    commit_dates(course_repo, { 'intro': { 'finish': 1, 'overdue_policy': request.param } })
    section_id = support.add_section(app, start_date=datetime.date(2020, 3, 9))
    support.enroll(app, student, section_id)
    return section_id

@pytest.mark.usefixtures('backend', 'closed_id')
def test_dates_stop_only_students(client, professor, admin):
    """ The professor and administrators run the problems whatever their dates """
    for user in (professor, admin):
        client.login(user)
        assert notice(client.get('/problem/CI0112/sum')) is None
        assert client.get('/page/CI0112/cursors').status_code == 200
        assert run(client).status_code == save(client).status_code == 200
        client.logout()

def test_dates_do_not_stop_reviews(client, professor, student, closed_id, backend):
    """ The professor reviews a student and runs their solution after the deadline, and the student
    goes on being stopped """
    client.login(professor)
    url = review_url(closed_id, student.id)
    response = client.get(url)
    assert response.status_code == 200 and notice(response) is None
    assert states(response) == ['closed']
    assert linked(client.get(f'/course/CI0112?section={closed_id}'), 'sum')
    assert client.post_json(url, { 'action': 'run', 'language': 'C',
        'files': SOLUTION }).status_code == 200
    assert client.get(review_url(closed_id, student.id, 'cursors', 'page')).status_code == 200
    count = len(backend.submissions)
    client.logout()
    client.login(student)
    assert run(client).status_code == 403 and len(backend.submissions) == count
