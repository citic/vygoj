""" The service courses of an academic unit in a browser (#252): the careers that have them, below
the curriculum of their plan, and their sections in the offers of those careers, which show them
without changing them """
import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in

app = conftest.app

@pytest.fixture(name='units')
def fixture_units(page: Page, admin) -> dict:
    """ The administrator logged in, ECCI, with the plan 1 of its service courses, and EAct, with
    the plan 2 of its career, which has one of them as an elective. Both offer their courses in the
    same term, the offers 1 and 2. Return the ids of the units """
    institution_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    units = { acronym: support.add_unit(app, name, institution_id, acronym=acronym)
        for acronym, name in (('ECCI', 'Escuela de Ciencias de la Computación e Informática'),
            ('EAct', 'Escuela de Ciencias Actuariales')) }
    support.add_service_courses(app, units['ECCI'], [('CI-0112', 'Programación I', 4, None),
        ('CI-0202', 'Principios de Informática', 4, 1)])
    support.add_degree(app, units['EAct'], code='2106', title='Ciencias Actuariales',
        plans=[{ 'code': '210602', 'start_year': 2020 }])
    support.add_plan_courses(app, 2, [('CA-0201', 'Principios actuariales', 4, 1),
        ('CI-0112', '', 4, None)])
    for plan_id in (1, 2):
        support.add_offer(app, plan_id)
    support.add_offered_section(app, 1, 'CI-0112', schedule='L 7-9')
    log_in(page, admin)
    return units

@pytest.mark.parametrize('width', [1280, 360])
def test_careers_of_the_service_courses(page: Page, units, width):
    """ The list below the curriculum follows its changes, and opens the plans of the careers """
    page.set_viewport_size({ 'width': width, 'height': 800 })
    page.goto(f'/unit/{units["ECCI"]}?plan=1#curriculum')
    rows = page.locator('.service_careers tbody tr')
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text('CI-0112 Programación I')
    assert page.evaluate('document.documentElement.scrollWidth') <= width
    support.add_plan_courses(app, 2, [('CI-0202', '', 4, 1)])
    # A change of the plan answers the list again
    page.locator('.course .box', has=page.get_by_text('CI-0112', exact=True)).click()
    page.fill('.curriculum .floating_form [name="credits"]', '5')
    page.click('.curriculum .floating_form [type="submit"]')
    expect(rows).to_have_count(2)
    page.click('.service_careers a >> nth=0')
    page.wait_for_url(f'**/unit/{units["EAct"]}?plan=2#curriculum')
    expect(page.locator('.curriculum .plan_term').first).to_be_visible()
    expect(page.locator('.service_careers')).to_have_count(0)

@pytest.mark.parametrize('width', [1280, 360])
def test_sections_of_another_unit(page: Page, units, width):
    """ The offer of a career shows the sections of another unit in its views and in the schedule,
    without the buttons that change them, and a link to the offer that has them """
    page.set_viewport_size({ 'width': width, 'height': 800 })
    page.goto(f'/unit/{units["EAct"]}?offer=2#offered_courses')
    table = page.locator('.table_view')
    section = table.locator('.offered_section')
    expect(section).to_have_count(1)
    expect(section.locator('.actions button')).to_have_count(0)
    # Only the course of the unit gets new sections
    expect(table.locator('.offered_course .open_form', has_text='add_circle')).to_have_count(1)
    section.locator('button.choose').click()
    expect(page.locator('.week_schedule .chosen_name')).to_contain_text('CI-0112')
    expect(page.locator('.week_schedule .day_lessons li')).to_have_count(1)
    assert page.evaluate('document.documentElement.scrollWidth') <= width
    page.click('.views [data-view="curriculum"]')
    tabs = page.locator('.curriculum_view .electives .course_tabs')
    tabs.get_by_role('tab', name='01').click()
    expect(tabs.locator('div.box[role="group"]:visible')).to_contain_text('CI-0112 001')
    expect(tabs.locator('.add_section')).to_have_count(0)
    page.click('.views [data-view="table"]')
    page.click('.offered_course .other_unit')
    page.wait_for_url(f'**/unit/{units["ECCI"]}?offer=1#offered_courses')
    expect(page.locator('.table_view .offered_section .actions .open_form')).to_have_count(1)
