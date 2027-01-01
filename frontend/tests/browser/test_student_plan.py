""" The study plans of a student in their home page, in a browser (#256): the tabs of the plans and
of the times that they took a course, the arrows, the button that enters the course, the emphases,
the schedule of the week of each term, and the width of the page. The states of the courses, and the
terms of the schedule, are in tests/test_student_plan.py """
import datetime
import re

import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import log_in

app = conftest.app
TODAY = datetime.date.today()
DAY = datetime.timedelta(days=1)

@pytest.fixture(name='sections')
def fixture_sections(student, course_repo) -> list:
    """ The sections of CI-0112 where the student is: they failed the one of 2020, and take the one
    of the sample course now. It is a requisite of CI-0113 in the plan 1, which has the emphasis
    Redes, with CI-0114. They are in the plan 2 too """
    assert course_repo
    unit_id = support.add_school(app)
    support.add_plan_courses(app, 1, [('CI-0114', 'Redes de computadoras', 4, 3)])
    support.add_emphasis(app, 1, 'Redes', ('CI-0114',))
    support.set_requisites(app, 1, { 'CI-0113': ('CI-0112', '') })
    support.add_degree(app, unit_id, code='4208', title='Matemática',
        plans=[{ 'code': '09', 'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('MA-1001', 'Cálculo', 3, 1)])
    for plan_id in (1, 2):
        support.add_plan_student(app, plan_id, 'B1', 'Stu', user=student)
    past = support.add_offered_section(app, support.add_offer(app, 1, year=2020), 'CI-0112',
        start_date=datetime.date(2020, 3, 1), end_date=datetime.date(2020, 7, 1))
    current = support.add_section(app, year=TODAY.year, term='II', unit_ids=[unit_id],
        start_date=TODAY - DAY, end_date=TODAY + 60 * DAY)
    for section_id, grade in ((past, 45), (current, 20)):
        support.add_course_grade(app, student, section_id, grade)
    return [past, current]

def test_plan_of_a_student(page: Page, student, sections):
    """ The first plan is open, with the last time of each course, which the student enters, and the
    others in their tabs. The page remembers the tab of the plan """
    assert sections
    log_in(page, student)
    page.goto('/')
    plan = page.locator('#plan_1')
    expect(page.locator('#plan_1_tab')).to_have_attribute('aria-selected', 'true')
    course = plan.locator('.course', has_text='CI-0112').first
    expect(course.locator('[role="tab"]')).to_have_text(['20a', f'{TODAY.year % 100}b'])
    expect(course.locator('.box:visible')).to_have_attribute('data-state', 'current')
    expect(course.locator('.grade:visible')).to_have_text('20')
    expect(plan.locator('.arrows .line')).to_have_count(1)
    course.locator('[role="tab"]').first.click()
    expect(course.locator('.box:visible')).to_have_attribute('data-state', 'failed')
    expect(course.locator('.grade:visible')).to_have_text('45')
    expect(course.locator('.enter:visible')).to_have_count(0)
    # The tabs of a course do not change the one of the page
    expect(plan).to_be_visible()
    expect(page.locator('.course_lists .list_search').first).to_be_hidden()
    page.click('#plan_2_tab')
    expect(plan).to_be_hidden()
    expect(page.locator('#plan_2 .box')).to_have_attribute('data-state', 'ready')
    page.goto('/')
    expect(page.locator('#plan_2')).to_be_visible()
    page.click('#plan_1_tab')
    # The arrows are drawn once their plan shows
    expect(plan.locator('.arrows .line')).to_have_count(1)
    course.locator('.enter:visible').click()
    page.wait_for_url('**/course/CI0112')

def test_height_of_the_boxes(page: Page, student, sections):
    """ The rows have the same height with and without tabs, and the names of the plan of a hidden
    tab are shortened when it shows, above the state of the course """
    assert sections
    name = 'Seminario de Realidad Nacional de las comunidades rurales y costeras del país II'
    support.add_plan_courses(app, 2, [('SR-0002', name, 2, 1), ('MA-1002', 'Cálculo II', 12, 2)])
    log_in(page, student)
    page.set_viewport_size({ 'width': 1000, 'height': 800 })
    page.goto('/')
    rows = '(rows) => rows.map((row) => row.getBoundingClientRect().height)'
    heights = page.locator('#plan_1 .courses').evaluate_all(rows)
    page.click('#plan_2_tab')
    label = page.locator('#plan_2 .course_name', has_text='Seminario')
    expect(label).to_have_text(re.compile(r'^Seminario[^…]*….*\bII$'))
    heights += page.locator('#plan_2 .courses').evaluate_all(rows)
    assert len(heights) >= 4 and max(heights) - min(heights) < 1
    box, state = (page.locator('#plan_2 .course', has_text='SR-0002').locator(part).bounding_box()
        for part in ('.box', '.result'))
    assert state['y'] + state['height'] <= box['y'] + box['height']

def test_emphasis(page: Page, student, sections):
    """ The links of the emphases show their courses, in the same plan """
    assert sections
    log_in(page, student)
    page.goto('/')
    plan = page.locator('#plan_1')
    expect(plan.locator('.course')).to_have_count(2)
    plan.locator('.emphasis_choice >> text=Redes').click()
    expect(plan.locator('.course')).to_have_count(3)
    expect(plan.locator('.emphasis_choice [aria-current]')).to_have_text('Redes')
    expect(plan).to_be_visible()

# Schedule -----------------------------------------------------------------------------------------

@pytest.fixture(name='terms')
def fixture_terms(student) -> list:
    """ The names of the terms of the student in the plan 1: they failed CI-0112 and passed CI-0113
    in the first one, and take CI-0112 again with CI-0114, at once, and CI-0115, without lessons,
    in the second one. They did not take CI-0116 """
    support.add_school(app)
    support.add_plan_courses(app, 1, [('CI-0114', 'Estructuras', 4, 3),
        ('CI-0115', 'Ensamblador', 4, 3), ('CI-0116', 'Lenguajes', 4, 4)])
    support.add_plan_student(app, 1, 'B1', 'Stu', user=student)
    past, current = (support.add_offer(app, 1, year=year, term='I') for year in (2020, TODAY.year))
    for offer_id, code, schedule, grade in ((past, 'CI-0112', 'L-J 7-8:50', 30),
            (past, 'CI-0113', 'K 9-11:50', 80), (current, 'CI-0112', 'L 9-10:50', None),
            (current, 'CI-0114', 'L 10-11:50, V 6-7', None), (current, 'CI-0115', '', None)):
        dates = { 'start_date': datetime.date(2020, 3, 1), 'end_date': datetime.date(2020, 7, 1) } \
            if offer_id == past else { 'start_date': TODAY - DAY, 'end_date': TODAY + 60 * DAY }
        section_id = support.add_offered_section(app, offer_id, code, (), schedule, room='Lab 1',
            **dates)
        support.add_course_grade(app, student, section_id, grade)
    return ['2020-I', f'{TODAY.year}-I']

def open_schedule(page: Page, student) -> Locator:
    """ Log the student in, open their home page, and return the schedule of the plan 1 """
    log_in(page, student)
    page.goto('/')
    schedule = page.locator('#plan_1 .week_schedule')
    expect(schedule).to_be_visible()
    return schedule

def shown(schedule: Locator) -> list:
    """ Return the lessons of the schedule in order, as (day, state, name, whether it is of the
    chosen section) """
    return [tuple(lesson) for lesson in schedule.locator('.week_lesson').evaluate_all("""(items) =>
        items.map((item) => [Number(item.closest('.day').dataset.day), item.dataset.state,
        item.querySelector('.name').textContent, item.matches('[data-chosen]')])""")]

def test_schedule_of_the_current_term(page: Page, student, terms):
    """ The schedule starts with the lessons of the current term, below the plan, and names the
    sections without them. The lessons that are at once are in several lines """
    schedule = open_schedule(page, student)
    expect(schedule.locator('.chosen_name')).to_have_text(terms[1])
    assert shown(schedule) == [(1, 'current', 'CI-0112 001', False),
        (1, 'current', 'CI-0114 001', False), (5, 'current', 'CI-0114 001', False)]
    lessons = schedule.locator('.week_lesson')
    expect(lessons.first).to_have_attribute('title',
        '9:00-10:50 · CI-0112 001 · Lab 1 · In person · Course in progress')
    first, second = lessons.nth(0).bounding_box(), lessons.nth(1).bounding_box()
    assert first['y'] < second['y'] and first['x'] < second['x'] < first['x'] + first['width']
    expect(schedule.locator('.unscheduled')).to_have_text('Without schedule: CI-0115 001')
    expect(schedule.locator('.first_term')).to_be_hidden()
    expect(page.locator('#plan_1 .course[data-chosen]')).to_have_count(0)

def test_schedule_of_a_previous_term(page: Page, student, terms):
    """ The tab of a time that the student took a course, or its box, shows the lessons of its term,
    where its section stands out, and a button goes back. The other courses change nothing """
    schedule = open_schedule(page, student)
    name, back = schedule.locator('.chosen_name'), schedule.locator('.first_term')
    plan = page.locator('#plan_1')
    course = plan.locator('.course', has_text='CI-0112').first
    course.get_by_role('tab', name='20a').click()
    expect(name).to_have_text(f'{terms[0]} · CI-0112 001')
    past = [(1, 'failed', 'CI-0112 001', True), (2, 'passed', 'CI-0113 001', False),
        (4, 'failed', 'CI-0112 001', True)]
    assert shown(schedule) == past
    expect(schedule.locator('.unscheduled')).to_be_hidden()
    expect(plan.locator('.course[data-chosen]')).to_have_count(1)
    plan.locator('.course', has_text='CI-0116').locator('.box').click()
    assert shown(schedule) == past
    # The arrows move between the tabs of the course
    course.get_by_role('tab', name='20a').press('ArrowRight')
    expect(name).to_have_text(f'{terms[1]} · CI-0112 001')
    expect(back).to_be_hidden()
    plan.locator('.course', has_text='CI-0113').first.locator('.box').click()
    expect(name).to_have_text(f'{terms[0]} · CI-0113 001')
    expect(back).to_have_text(f'Back to {terms[1]}')
    # It is in the line of the title, over the days
    button, grid = back.bounding_box(), schedule.locator('.week_grid').bounding_box()
    assert button['y'] + button['height'] <= grid['y']
    back.click()
    expect(name).to_have_text(terms[1])
    expect(schedule.get_by_role('button', name='Weekly schedule')).to_be_focused()
    expect(plan.locator('.course[data-chosen]')).to_have_count(0)
    assert [lesson[2] for lesson in shown(schedule)] == ['CI-0112 001', 'CI-0114 001',
        'CI-0114 001']

def test_schedule_without_lessons(page: Page, student, sections):
    """ A term whose sections have no lessons only names them """
    assert sections
    schedule = open_schedule(page, student)
    expect(schedule.locator('.unscheduled')).to_contain_text('Without schedule: CI-0112 0')
    expect(schedule.locator('.week_grid')).to_be_hidden()

def test_schedule_stays_in_the_window(page: Page, student, terms):
    """ The schedule stays at the bottom of a wide window, below the box that the student presses.
    Its title folds it, and the button of its corner transposes it, which the browser remembers """
    assert terms
    page.set_viewport_size({ 'width': 1200, 'height': 700 })
    schedule = open_schedule(page, student)
    def check_place():
        """ The schedule ends where the window does, or above, and the chosen box above it """
        box = schedule.bounding_box()
        assert box['y'] + box['height'] <= 701
        chosen = page.locator('#plan_1 .course[data-chosen] .box:visible').bounding_box()
        assert chosen['y'] + chosen['height'] <= box['y'] + 1
    page.locator('#plan_1 .course', has_text='CI-0114').locator('.box').last.click()
    check_place()
    schedule.locator('.transpose').click()
    expect(schedule).to_have_attribute('data-days', 'columns')
    schedule.get_by_role('button', name='Weekly schedule').click()
    expect(schedule.locator('.week')).to_be_hidden()
    page.reload()
    expect(schedule).to_have_attribute('data-days', 'columns')
    expect(schedule.locator('.week')).to_be_hidden()

def test_schedule_in_a_phone(page: Page, student, terms):
    """ A narrow page lists the lessons of the days that have them """
    page.set_viewport_size({ 'width': 360, 'height': 700 })
    schedule = open_schedule(page, student)
    expect(schedule.locator('.chosen_name')).to_have_text(terms[1])
    expect(schedule.locator('.day:visible h5')).to_have_text(['Monday', 'Friday'])
    expect(schedule.locator('.week_lesson').first).to_contain_text('9:00-10:50 CI-0112 001')
    assert page.evaluate('document.documentElement.scrollWidth') <= 360

# Width --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('width', [360, 1200])
def test_width(page: Page, student, sections, width):
    """ The plan fits in the window of a phone, where the requisites are in the boxes instead of
    the arrows """
    assert sections
    log_in(page, student)
    page.set_viewport_size({ 'width': width, 'height': 700 })
    page.goto('/')
    needs = page.locator('#plan_1 .needs')
    expect(needs).to_be_visible(visible=width < 800)
    assert page.evaluate('document.documentElement.scrollWidth') <= width
