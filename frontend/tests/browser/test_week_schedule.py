""" The schedule of the week of an offer of courses, in a browser (#249): the course or section that
the user chooses in the table or the curriculum, with the pointer or the keyboard, the lessons that
its buttons show, the ones that clash, and the warnings about them, its changes with the sections,
and its place in wide pages and in a phone """
import pytest
from playwright.sync_api import Locator, Page, expect

import conftest
import support
from browser.helpers import log_in

app = conftest.app

@pytest.fixture(name='offer_url')
def fixture_offer_url() -> str:
    """ The offer of a study plan with CI-0112, whose sections are 1 and 2, its neighbors CI-0114,
    which are 3 and 4, and CI-0115, a corequisite too, which is 5, and CI-0113 without sections """
    unit_id = support.add_school(app)
    support.add_plan_courses(app, 1, [('CI-0114', 'Fundamentos', 4, 1),
        ('CI-0115', 'Ensamblador', 3, 1), ('OPT-', 'Optativa', 3, 2)])
    support.set_requisites(app, 1, { 'CI-0115': ('', 'CI-0112') })
    support.add_offer(app, 1)
    for code, number, schedule in (('CI-0112', 1, 'L 9-12'), ('CI-0112', 2, 'K 17-18:50'),
            ('CI-0114', 1, 'L 11-12:50, J 7-8:50'), ('CI-0114', 2, 'L 7-9:30'),
            ('CI-0115', 1, 'S 12-14')):
        support.add_offered_section(app, 1, code, (), schedule, number=number)
    return f'/unit/{unit_id}?offer=1#offered_courses'

def open_offer(page: Page, user, offer_url: str) -> Locator:
    """ Log the user in, open the offer, and return its schedule """
    log_in(page, user)
    page.goto(offer_url)
    schedule = page.locator('.week_schedule')
    expect(schedule.locator('.hint')).to_be_visible()
    return schedule

def shown(schedule: Locator) -> list:
    """ Return the lessons of the schedule in order, as (day, kind, name, whether it clashes) """
    return [tuple(lesson) for lesson in schedule.locator('.week_lesson').evaluate_all("""(items) =>
        items.map((item) => [Number(item.closest('.day').dataset.day), item.dataset.kind,
        item.querySelector('.name').textContent, item.matches('[data-clash]')])""")]

def test_choose_a_section(page: Page, admin, offer_url):
    """ The section of a row shows with its neighbors and corequisites, and the buttons hide them
    or show the other sections of the course, which the browser remembers """
    schedule = open_offer(page, admin, offer_url)
    assert shown(schedule) == []
    page.locator('#offered_section_1 .schedule').click()
    expect(page.locator('tr[data-chosen]')).to_have_attribute('id', 'offered_section_1')
    expect(schedule.locator('.chosen_name')).to_have_text('CI-0112 001')
    chosen, neighbors = (1, 'chosen', 'CI-0112 001', False), [(1, 'neighbors', 'CI-0114 002', True),
        (1, 'neighbors', 'CI-0114 001', True), (4, 'neighbors', 'CI-0114 001', False)]
    corequisite = (6, 'corequisites', 'CI-0115 001', False)
    assert shown(schedule) == [neighbors[0], chosen, *neighbors[1:], corequisite]
    # Every section of the neighbor is at the same time
    expect(schedule.locator('.clashes li')).to_have_text(
        ['Section 001 of CI-0112 clashes with every section of CI-0114.'])
    # A lesson that clashes is in another line, in the scale of the hours, and says it
    lessons = schedule.locator('.day[data-day="1"] .week_lesson')
    expect(lessons.nth(2)).to_have_attribute('title',
        '11:00-12:50 · CI-0114 001 · Clash · In person')
    boxes = [lesson.bounding_box() for lesson in lessons.all()]
    assert boxes[0]['y'] == boxes[2]['y'] > boxes[1]['y']
    assert boxes[1]['x'] < boxes[2]['x'] < boxes[1]['x'] + boxes[1]['width']
    # A neighbor that is a corequisite too shows as what the buttons show of it
    for part in ('Neighbor courses', 'Corequisites'):
        schedule.get_by_role('button', name=part).click()
    assert shown(schedule) == [chosen]
    expect(schedule.locator('.clashes li')).to_have_count(1)
    schedule.get_by_role('button', name='Same course').click()
    assert shown(schedule) == [chosen, (2, 'same', 'CI-0112 002', False)]
    page.reload()
    page.locator('#offered_section_1 .choose').click()
    assert shown(schedule) == [chosen, (2, 'same', 'CI-0112 002', False)]
    schedule.get_by_role('button', name='Neighbor courses').click()
    assert (6, 'neighbors', 'CI-0115 001', False) in shown(schedule)

def test_choose_a_course(page: Page, admin, offer_url):
    """ A course shows all its sections, and only clashes with what clashes with all of them. The
    tabs of the curriculum choose a section, and a slot changes nothing """
    schedule = open_offer(page, admin, offer_url)
    page.locator('.views button', has_text='Curriculum').click()
    course = page.locator('.course', has=page.get_by_text('CI-0112', exact=True))
    course.locator('.box:visible').click()
    expect(schedule.locator('.chosen_name')).to_have_text('CI-0112 Programación I')
    expect(schedule.get_by_role('button', name='Same course')).to_be_disabled()
    lessons = shown(schedule)
    assert [lesson[2] for lesson in lessons if lesson[1] == 'chosen'] == ['CI-0112 001',
        'CI-0112 002']
    assert not any(is_clash for *_, is_clash in lessons)
    expect(schedule.locator('.clashes li')).to_have_count(0)
    # The arrows move between the tabs
    course.get_by_role('tab', name='C', exact=True).click()
    page.keyboard.press('ArrowRight')
    expect(schedule.locator('.chosen_name')).to_have_text('CI-0112 001')
    expect(page.locator('.course[data-chosen]')).to_have_count(1)
    page.locator('.course', has=page.get_by_text('OPT-', exact=True)).locator('.box').click()
    expect(schedule.locator('.chosen_name')).to_have_text('CI-0112 001')
    # The table marks the same one
    page.locator('.views button', has_text='Table').click()
    expect(page.locator('tr[data-chosen]')).to_have_attribute('id', 'offered_section_1')

def test_follow_the_changes(page: Page, admin, offer_url):
    """ The schedule shows the section that the user adds or changes, and the course of the one that
    they delete, whose button works though the schedule grows under the pointer """
    schedule = open_offer(page, admin, offer_url)
    form, name = page.locator('.floating_form'), schedule.locator('.chosen_name')
    page.locator('.table_view tr', has_text='CI-0115').first \
        .locator('.actions .open_form').click()
    expect(name).to_have_text('CI-0115 Ensamblador')
    form.locator('[name="number"]').fill('2')
    page.keyboard.press('Enter')
    expect(name).to_have_text('CI-0115 002')
    expect(schedule.locator('.unscheduled')).to_have_text('Without schedule: CI-0115 002')
    page.locator('#offered_section_6 .open_form').click()
    form.locator('[name="schedule"]').fill('D 6-7')
    page.keyboard.press('Enter')
    expect(schedule.locator('[data-kind="chosen"]')).to_contain_text('6:00-7:00 CI-0115 002')
    expect(schedule.locator('.hour').first).to_have_text('6:00')
    expect(schedule.locator('.unscheduled')).to_be_hidden()
    page.on('dialog', lambda dialog: dialog.accept())
    page.locator('#offered_section_6 .delete_section').click()
    expect(name).to_have_text('CI-0115 Ensamblador')
    expect(schedule.locator('.hour').first).to_have_text('7:00')

def test_schedule_stays_in_the_window(page: Page, admin, offer_url):
    """ The schedule stays at the bottom of a wide window, below the row that the keyboard chooses,
    and its title folds it, which the browser remembers """
    page.set_viewport_size({ 'width': 1280, 'height': 700 })
    for number in range(3, 30):
        support.add_offered_section(app, 1, 'CI-0112', number=number)
    schedule = open_offer(page, admin, offer_url)
    page.locator('#offered_section_1 .choose').click()
    for _ in range(40):
        page.keyboard.press('Tab')
    row, box = page.locator('tr[data-chosen]').bounding_box(), schedule.bounding_box()
    assert row['y'] > 0 and row['y'] + row['height'] <= box['y'] + 1
    assert box['y'] + box['height'] <= 701
    title = schedule.get_by_role('button', name='Weekly schedule')
    title.click()
    expect(schedule.locator('.week')).to_be_hidden()
    page.reload()
    expect(title).to_have_attribute('aria-expanded', 'false')

def test_transpose_the_schedule(page: Page, admin, offer_url):
    """ The button of the corner puts the days in the columns and the hours in the rows, as the one
    of the tables of progress, keeps the focus, and the browser remembers it """
    schedule = open_offer(page, admin, offer_url)
    page.locator('#offered_section_1 .choose').click()
    lessons = schedule.locator('.week_lesson')
    before = shown(schedule)
    transpose = schedule.locator('.transpose')
    expect(transpose).to_have_attribute('title', 'Show the days in the columns')
    transpose.click()
    expect(transpose).to_be_focused()
    expect(transpose).to_have_attribute('title', 'Show the days in the rows')
    def check_places():
        """ The lessons of 7:00 and 9:00 on Monday, at once from 9:00 to 9:30, are side by side,
        in the scale of the hours, and the ones of Thursday are at their right """
        assert shown(schedule) == before
        first, second, _, thursday = [lesson.bounding_box() for lesson in lessons.all()[:4]]
        assert first['x'] >= second['x'] + second['width'] and first['y'] < second['y']
        assert thursday['x'] > first['x'] + first['width']
        assert abs(thursday['y'] - first['y']) < 1
        hours = schedule.locator('.hour')
        assert abs(hours.nth(2).bounding_box()['y'] - second['y']) < 2
    check_places()
    page.reload()
    page.locator('#offered_section_1 .choose').click()
    check_places()
    page.keyboard.press('Escape')
    transpose.press('Enter')
    expect(schedule).to_have_attribute('data-days', 'rows')
    assert lessons.nth(0).bounding_box()['x'] < lessons.nth(1).bounding_box()['x']

def test_schedule_in_a_phone(page: Page, student, offer_url):
    """ A narrow page lists the lessons of the days that have them. Who does not manage the unit
    sees no warnings """
    page.set_viewport_size({ 'width': 360, 'height': 700 })
    schedule = open_offer(page, student, offer_url)
    page.locator('#offered_section_1 .choose').click()
    expect(schedule.locator('.day:visible h5')).to_have_text(['Monday', 'Thursday', 'Saturday'])
    expect(schedule.locator('.week_lesson').first).to_contain_text('7:00-9:30 CI-0114 002')
    expect(schedule.locator('.clashes')).to_have_count(0)
    expect(schedule.locator('.transpose')).to_be_hidden()
    assert page.evaluate('document.documentElement.scrollWidth') <= 360
