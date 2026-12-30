""" The study plans of a student in their home page, in a browser (#256): the tabs of the plans and
of the times that they took a course, the arrows, the button that enters the course, the emphases,
and the width of the page. The states of the courses are in tests/test_student_plan.py """
import datetime

import pytest
from playwright.sync_api import Page, expect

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
