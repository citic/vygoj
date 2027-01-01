""" The dates of the materials of a course in its pages (src/courses/material_dates.py, #214): the
Deadline column of the contents, with the dates of the section of a student, or the weeks of the
plan of the course for its professor, who may choose a section, the dates of the problems and
pages, and the ones that change with the update of a section. The dates of the calendar are in
test_section_calendar.py """
import datetime
import json
import re

import pytest

import conftest
import support
from courses.course_section import CourseSection
from courses.material_dates import CourseDates, date_changes
from courses.material_points import MaterialValue
from courses.repo_course import parse_courses
from db import db

app = conftest.app

# Sections that finished, and that have not started, whatever the date of the tests
PAST = { 'start_date': datetime.date(2020, 3, 9), 'end_date': datetime.date(2020, 6, 27) }
FUTURE = { 'start_date': datetime.date(2090, 3, 13), 'end_date': datetime.date(2090, 7, 1),
    'number': 2 }
# A moment of the week 3 of a section that starts with the first term of 2027
START = datetime.date(2027, 3, 8)
NOW = datetime.datetime(2027, 3, 24, 12, tzinfo=datetime.timezone.utc)

@pytest.fixture(autouse=True)
def fixture_calendar_settings(monkeypatch):
    """ The settings of the calendars in Costa Rica """
    monkeypatch.setitem(app.config, 'TIME_ZONE', 'America/Costa_Rica')
    monkeypatch.setitem(app.config, 'FIRST_WEEKDAY', 'sunday')

@pytest.fixture(name='points')
def fixture_points(monkeypatch) -> dict:
    """ The points of the materials of the courses of course_of(), which have no repo, as {name:
    points}, 1 for the others, and None for a draft. The tests change them """
    points = { 'cursors': 0 }
    def course_values(_course, materials: list) -> dict:
        """ Return the values as courses.material_points does """
        return { item.name: MaterialValue(points.get(item.name, 1) or 0, 1,
            points.get(item.name, 1) is None) for item in materials }
    monkeypatch.setattr('courses.date_rules.course_values', course_values)
    return points

def catalog(dates: dict = None, **fields) -> dict:
    """ Return the catalog of the sample course with the given dates of its contents, as {name:
    {field: value}}, and the given fields of the course """
    entries = json.loads(json.dumps(support.SAMPLE_CATALOG))
    entries['progra1'].update(fields)
    unit = entries['progra1']['contents'][0]
    for entry in (unit, *unit['contents']):
        entry.update((dates or {}).get(entry.get('folder', 'cursors'), {}))
    return entries

# The unit opens in the week 3 and closes in the week 4, but its problem echo closes before
DATES = { 'intro': { 'start': 3, 'finish': 4 }, 'echo': { 'finish': '4 wed' } }

def course_of(dates: dict = None, **fields):
    """ Return the sample course with the dates (catalog()) """
    return parse_courses(catalog(dates, **fields), '/repo')[0]['CI0112']

def commit_dates(course_repo, dates: dict = None, **fields):
    """ Commit the sample course with the dates (catalog()), and pull it """
    course_repo.commit({ 'vygoj.json': json.dumps(catalog(dates, **fields)) })

def deadlines(response) -> list:
    """ Return the texts of the cells of the Deadline column of the rows of the contents, with the
    plan after the dates of the section if they have both """
    rows = response.text.partition('id="contents_rows"')[2] or response.text.partition(
        'id=contents_rows')[2]
    cells = re.findall(r'<td class="?deadline"?[^>]*>(.*?)</td>', rows.partition('<tfoot>')[0],
        re.DOTALL)
    return [' '.join(re.sub(r'<[^>]+>', ' ', cell).split()) for cell in cells]

def states(response) -> list:
    """ Return the states of the cells of the Deadline column """
    return re.findall(r'data-state="?(\w+)', response.text)

def versions(response) -> list:
    """ Return the course and its sections, which its professor may choose, as (label, chosen) """
    choice = response.text.partition('section_choice')[2].partition('</nav>')[0]
    return [(label, 'aria-current' in attributes)
        for attributes, label in re.findall(r'<a ([^>]*)>([^<]+)</a>', choice)]

# Dates to show ------------------------------------------------------------------------------------

@pytest.mark.usefixtures('points')
def test_plan_of_the_course():
    """ Without a section, the dates are the units of the plan, and the start only shows in the
    material that sets it """
    with app.test_request_context():
        course = course_of(DATES)
        dates = CourseDates(course, None)
        unit, echo, page = map(course.find_symbol, ('intro', 'echo', 'cursors'))
        assert [dates.shown(unit).start.text, dates.shown(unit).finish.text] == ['Week 3', 'Week 4']
        assert dates.shown(echo).finish.text == 'Week 4, Wed'
        assert dates.shown(page).finish.text == 'Week 4'
        assert dates.shown(unit).state is None and dates.shown(unit).finish.iso is None
        starts = [dates.shown(item).shows_start for item in (unit, echo, page)]
        assert starts == [True, False, False]
        assert dates.has_dates(course.contents)
        course = course_of({ 'sum': { 'finish': 26 } }, time_unit='day')
        dates = CourseDates(course, None)
        assert dates.shown(course.find_symbol('sum')).finish.text == 'Day 26'
        assert dates.shown(course.find_symbol('echo')) is None
        assert not CourseDates(course_of(), None).has_dates(course_of().contents)

@pytest.mark.usefixtures('points')
@pytest.mark.parametrize('finishes, plan', [
    ((None, None, None), 'Week 4'), ((3, 5, '4 wed'), 'Week 5'), ((3, 3, 2), 'Week 3'),
    # The whole week ends after its days, and the weeks start on Sunday
    (('5 mon', '5 sun', None), 'Week 5, Mon'), (('5 mon', 5, '5 sat'), 'Week 5')])
def test_plan_of_a_section_follows_its_last_activity(finishes, plan):
    """ The week of the plan of a section of the contents is the one of its last activity, the page
    without questions aside """
    with app.test_request_context():
        dates = { name: { 'finish': finish } for name, finish
            in zip(('sum', 'echo', 'picture'), finishes) if finish }
        course = course_of({ 'intro': { 'finish': 4 }, 'cursors': { 'finish': 9 }, **dates })
        shown = CourseDates(course, None).shown(course.find_symbol('intro'))
        assert shown.finish.text == plan

@pytest.mark.parametrize('fields, state, shows_start', [
    ({ 'start': 4, 'finish': 5 }, 'waiting', True),
    ({ 'start': 3, 'finish': 5 }, 'open', False),
    ({ 'start': 3 }, 'open', False),
    ({ 'finish': '3 thu' }, 'soon', False),
    ({ 'finish': '3 wed' }, 'soon', False),
    ({ 'finish': '3 tue' }, 'closed', False),
    ({ 'start': 1, 'finish': 2 }, 'closed', False)])
def test_states(fields, state, shows_start):
    """ A material waits for its start, is open, has its deadline near, or is closed after it """
    with app.test_request_context():
        course = course_of({ 'sum': fields })
        dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1))
        dates.now = NOW
        shown = dates.shown(course.find_symbol('sum'))
        assert (shown.state, shown.shows_start) == (state, shows_start)

def test_time_left():
    """ The date of a deadline is its last minute, and its time left ends when that minute does """
    with app.test_request_context():
        course = course_of({ 'sum': { 'start': 3, 'finish': '3 thu' } })
        dates = CourseDates(course, CourseSection(start_date=START, assessment_scheme_id=1))
        dates.now = NOW
        start, finish, *_ = dates.shown(course.find_symbol('sum'))
        assert finish.iso == '2027-03-25T23:59:00-06:00' and finish.seconds == 42 * 3600
        assert finish.text.replace('\u202f', ' ') == 'Thu, Mar 25, 11:59 PM'
        assert start.iso == '2027-03-21T00:00:00-06:00' and start.seconds == -78 * 3600

@pytest.mark.usefixtures('points')
def test_dates_that_change():
    """ The changes of the dates between two versions of a course list the material that changed,
    not the ones inside it that change with it, nor the section that follows its last activity,
    nor the ones that only one version has """
    section = CourseSection(start_date=START, assessment_scheme_id=1)
    def changes(dates: dict, **fields) -> list:
        return [(change.label, change.old and change.old.finish.text.partition(', 11')[0],
            change.new and change.new.finish.text.partition(', 11')[0])
            for change in date_changes(CourseDates(course_of(DATES), section),
                CourseDates(course_of(dates, **fields), section))]
    with app.test_request_context():
        assert not changes(DATES)
        later = { **DATES, 'intro': { 'start': 3, 'finish': 5 } }
        assert changes(later) == [('1 Introduction', 'Sat, Apr 3', 'Sat, Apr 10')]
        assert changes({ **DATES, 'sum': { 'finish': 5 }, 'echo': {} }) == [
            ('1.1 Sum of two numbers', 'Sat, Apr 3', 'Sat, Apr 10'),
            ('1.2 Echo', 'Wed, Mar 31', 'Sat, Apr 3')]
        # The unit closes when it did, with a problem of a later date, but the others change
        fixed = { **DATES, 'sum': { 'finish': 9 } }
        moved = { **fixed, 'intro': later['intro'] }
        assert [(change.label, change.new.finish.text.partition(', 11')[0]) for change
            in date_changes(CourseDates(course_of(fixed), section),
                CourseDates(course_of(moved), section))] == [
            ('1.3 Picture', 'Sat, Apr 10'), ('1.4 cursors', 'Sat, Apr 10')]
        assert changes({}) == [('1 Introduction', 'Sat, Apr 3', None),
            ('1.2 Echo', 'Wed, Mar 31', None)]
        # The unit of the course changes the dates of all of them
        assert [label for label, *_ in changes({ 'intro': DATES['intro'] }, time_unit='day')] == [
            '1 Introduction', '1.2 Echo']
        new_course = course_of(DATES)
        new_course.contents[0].contents[0].name = 'new_problem'
        assert not date_changes(CourseDates(course_of(DATES), section),
            CourseDates(new_course, section))
        section.start_date = None
        assert not changes(later)

# Contents of the course ---------------------------------------------------------------------------

def test_contents_of_a_student(client, professor, student, course_repo):
    """ A student sees the dates of their section, whatever section the URL says, without its plan
    nor the other sections, and with the button that switches them to the time left. A course
    without dates has no column """
    first = support.add_section(app)
    support.enroll(app, student, first)
    client.login(student)
    response = client.get('/course/CI0112')
    assert not deadlines(response) and not re.search(r'class="?deadline\b', response.text)
    assert professor
    commit_dates(course_repo, DATES)
    past = support.add_section(app, number=3, **PAST)
    support.add_section(app, **FUTURE)
    with app.app_context():
        section = CourseSection.find(first)
        section.commit = CourseSection.find(past).commit
        section.start_date = datetime.date(2090, 3, 13)
        db.session.commit()
    for url in ('/course/CI0112', f'/course/CI0112?section={past}'):
        response = client.get(url)
        assert deadlines(response) == ['Sat Apr-08 23:59 Opens: Sun Mar-26 00:00',
            'Sat Apr-08 23:59', 'Wed Apr-05 23:59', 'Sat Apr-08 23:59', 'Sat Apr-08 23:59'], url
        assert states(response) == ['waiting'] * 5
        assert 'section_choice' not in response.text and 'toggle_dates' in response.text
        assert re.search(r'data-dates="?section', response.text), url

def test_professor_chooses_a_section(client, professor, admin, course_repo):
    """ The professor and administrators see the weeks of the plan of the last version, or the
    version of the course of the section that they choose, with its dates and its plan. They are
    told if it is an earlier one, or if it has no dates """
    commit_dates(course_repo, DATES)
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    past = support.add_section(app, institution_id=unit_id, **PAST)
    support.add_section(app, **FUTURE)
    without_dates = support.add_section(app, number=3)
    commit_dates(course_repo, { 'intro': { 'finish': 6 } })
    client.login(professor)
    response = client.get('/course/CI0112')
    assert deadlines(response) == ['Week 6'] * 5 and not states(response)
    assert 'Section 001 · 2026-II · UCR' in response.text
    assert versions(response) == [('Course', True), ('001', False), ('002', False),
        ('003', False)]
    # The header opens the first section with dates
    assert 'Show the dates of section 001' in response.text
    assert 'an earlier version' not in response.text and 'toggle_dates' not in response.text
    # A section that the course does not have is ignored
    for value in ('999', '0', '-1', 'x', '99999999999999999999', ''):
        assert deadlines(client.get(f'/course/CI0112?section={value}')) == ['Week 6'] * 5, value
    response = client.get(f'/course/CI0112?section={past}')
    assert deadlines(response)[2] == 'Wed Apr-01 23:59 Week 4, Wed'
    assert states(response) == ['closed'] * 5 and 'toggle_dates' in response.text
    assert versions(response)[:2] == [('Course', False), ('001', True)]
    assert 'an earlier version' in response.text and f'/section/{past}' in response.text
    response = client.get(f'/course/CI0112?section={without_dates}')
    # The section shows the plan of its version of the course, after the button (its add icon)
    # that sets a deadline by hand, hidden until its professor switches to its dates
    assert deadlines(response)[0] == 'add Week 4 Opens: Week 3'
    assert 'has no start date' in response.text
    # Its professor may set its deadlines by hand, so they switch to its dates
    assert re.search(r'data-dates="?plan', response.text) and 'toggle_dates' in response.text
    client.logout()
    client.login(admin)
    response = client.get(f'/course/CI0112?section={past}')
    assert states(response) == ['closed'] * 5
    # Only the professor of the course opens the pages of its sections, but not only their letters
    assert 'an earlier version' in response.text
    assert set(re.findall(rf'/section/{past}\b[\w/]*', response.text)) == {
        f'/section/{past}/syllabus' }
    response = client.get(f'/course/CI0112?section={without_dates}')
    assert re.search(r'data-dates="?plan', response.text) and 'toggle_dates' not in response.text
    assert deadlines(response)[0] == 'Week 4 Opens: Week 3'

def test_sections_with_the_same_number(client, professor, course_repo):
    """ The sections are named after their numbers, and the ones with the same number after their
    codes, the newest ones first. The search of the URL stays in their links """
    commit_dates(course_repo, DATES)
    support.add_section(app, **PAST)
    support.add_section(app, **{ **PAST, 'year': 2027, 'term': 'I', 'campus_code': 11 })
    support.add_section(app, number=2)
    client.login(professor)
    response = client.get('/course/CI0112?q=echo')
    assert versions(response) == [('Course', True), ('2027a11001', False),
        ('2026b00001', False), ('002', False)]
    assert 'Show the dates of section 2027a11001' in response.text
    links = re.findall(r'href="?([^" >]*[?&;]section=[^" >]*)', response.text)
    assert len(links) == 4 and all('q=echo' in link for link in links)

def test_compact_dates_in_spanish(client, professor, student, course_repo):
    """ The contents of a course write the dates in the order of the language of the page """
    assert professor
    commit_dates(course_repo, DATES)
    support.enroll(app, student, support.add_section(app, **PAST))
    client.login(student)
    response = client.get('/course/CI0112', headers={ 'Accept-Language': 'es' })
    assert deadlines(response) == ['Sáb 04-Abr 23:59', 'Sáb 04-Abr 23:59', 'Mié 01-Abr 23:59',
        'Sáb 04-Abr 23:59', 'Sáb 04-Abr 23:59']

def test_sections_of_other_courses_are_not_chosen(client, professor, course_repo, make_repo,
        make_user):
    """ A professor cannot see a section of the course of another one through theirs """
    other = make_user('eve', roles=('professor',))
    entries = catalog(DATES)
    entries['progra1']['name'] = 'CI0999'
    make_repo(other, { **support.SAMPLE_FILES, 'vygoj.json': json.dumps(entries) })
    section_id = support.add_section(app, 'CI0999', campus='Another place', **PAST)
    commit_dates(course_repo, DATES)
    client.login(professor)
    response = client.get(f'/course/CI0112?section={section_id}')
    assert deadlines(response)[0] == 'Week 4 Opens: Week 3'
    assert 'Another place' not in response.text

# Problems and pages -------------------------------------------------------------------------------

@pytest.mark.parametrize('state', ['closed', 'waiting'])
def test_dates_of_problems_and_pages(client, professor, student, course_repo, state):
    """ The students of a section see its dates in the problems and pages, as their professor when
    they review them, but not in their own version of the course """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **{ 'closed': PAST, 'waiting': FUTURE }[state])
    support.enroll(app, student, section_id)
    client.login(student)
    for url in ('/problem/CI0112/sum', '/page/CI0112/cursors'):
        response = client.get(url)
        assert re.search(r'<dl class="?material_dates"?', response.text), url
        assert states(response) == [state] and re.search(r'<dt>Deadline\b(?!s)', response.text)
        assert ('<dt>Opens' in response.text) == (state == 'waiting')
    client.logout()
    client.login(professor)
    for url in ('/problem/CI0112/sum', '/page/CI0112/cursors'):
        assert 'material_dates' not in client.get(url).text
    for kind, name in (('problem', 'sum'), ('page', 'cursors')):
        response = client.get(f'/section/{section_id}/student/{student.id}/{kind}/{name}')
        assert states(response) == [state], kind

# Update of a section ------------------------------------------------------------------------------

def test_update_that_changes_dates(client, professor, course_repo, log_events):
    """ The professor confirms the update of a section that changes the dates of its contents, and
    sees which ones. An update that does not change them asks nothing """
    commit_dates(course_repo, DATES)
    section_id = support.add_section(app, **PAST)
    course_repo.commit({ 'intro/echo/problem.md': '# Echo\n' })
    client.login(professor)
    assert client.post(f'/section/{section_id}/update').status_code == 302
    commit_dates(course_repo, { **DATES, 'intro': { 'start': 3, 'finish': 5 } })
    response = client.post(f'/section/{section_id}/update', data={ 'return_to': 'section' })
    assert response.status_code == 200 and len(log_events('section_update')) == 1
    text = response.text.replace('\u202f', ' ')
    assert '1 Introduction' in text and 'Echo' not in text and '1.1' not in text
    assert text.index('Sat, Apr 4, 11:59 PM') < text.index('Sat, Apr 11, 11:59 PM')
    assert 'affect the answers' not in text
    response = client.post(f'/section/{section_id}/update', data={ 'confirm': '1' })
    assert response.status_code == 302 and len(log_events('section_update')) == 2
