""" The careers that a section of an offer is reserved for, in a browser (#260): the field of its
form that finds them, the list below it with the buttons that take them away, and the button that
does not let the students of other careers enroll """
import datetime

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import check_forms_fit, log_in
from courses.course_section import CourseSection
from db import db
from degrees.degree import Degree

app = conftest.app
TODAY = datetime.date.today()

@pytest.fixture(name='offer_url')
def fixture_offer_url(database) -> str: # pylint: disable=unused-argument
    """ The offer of the service courses of a school, whose course CI-0202 is in two careers of
    another one, with an open section """
    unit_id = support.add_school(app)
    with app.app_context():
        institution_id = db.session.get(Degree, 1).institution_id
    other_id = support.add_unit(app, 'Escuela de Ingeniería', institution_id, acronym='EI')
    support.add_degree(app, unit_id, code='98', level='service', title='Servicio',
        plans=[{ 'code': '9801', 'start_year': 2017 }])
    support.add_plan_courses(app, 2, [('CI-0202', 'Informática', 4, 1)])
    for plan_id, (code, title) in enumerate((('EL', 'Ingeniería Eléctrica'),
            ('IC', 'Ingeniería Civil')), start=3):
        support.add_degree(app, other_id, code=code, title=title,
            plans=[{ 'code': f'{code}01', 'start_year': 2017 }])
        support.add_plan_courses(app, plan_id, [('CI-0202', 'Informática', 4, 1, unit_id)])
    offer_id = support.add_offer(app, 2, year=TODAY.year, term='I')
    support.add_offered_section(app, offer_id, 'CI-0202', start_date=TODAY,
        end_date=TODAY + datetime.timedelta(days=60))
    with app.app_context():
        db.session.get(CourseSection, 1).configured = True
        db.session.commit()
    return f'/unit/{unit_id}?offer={offer_id}#offered_courses'

def test_reserve_a_section(page: Page, admin, offer_url):
    """ The user finds a career, which goes below the text with a button that takes it away. The
    form opens with the ones of the section """
    log_in(page, admin)
    page.goto(offer_url)
    edit = page.locator('.offered_section .actions .open_form').first
    edit.click()
    form = page.locator('.floating_form')
    field = form.locator('.degrees_field')
    search, chosen = field.locator('input[type="text"]'), field.locator('.chosen li .name')
    search.fill('electrica')
    field.locator('[role="option"]', has_text='Ingeniería Eléctrica').click()
    expect(chosen).to_have_text(['EL Ingeniería Eléctrica'])
    expect(search).to_have_value('')
    search.fill('civil')
    expect(field.locator('[role="option"]')).to_contain_text('Ingeniería Civil')
    search.press('Enter')
    expect(chosen).to_have_text(['EL Ingeniería Eléctrica', 'IC Ingeniería Civil'])
    # The list is below the text
    assert field.locator('.chosen').bounding_box()['y'] > search.bounding_box()['y']
    remove = field.locator('.chosen .remove').first
    expect(remove).to_have_text('delete')
    remove.click()
    expect(chosen).to_have_text(['IC Ingeniería Civil'])
    form.locator('[type="submit"]').click()
    expect(form).to_have_count(0)
    expect(page.locator('.offered_section .reserved')).to_have_text(
        'Reserved for Ingeniería Civil')
    edit.click()
    expect(chosen).to_have_text(['IC Ingeniería Civil'])
    field.locator('.chosen .remove').click()
    form.locator('[type="submit"]').click()
    expect(page.locator('.offered_section .reserved')).to_have_count(0)

@pytest.mark.browser_errors
def test_text_without_a_career(page: Page, admin, offer_url):
    """ A text that finds no career tells it, and keeps the form from being sent """
    log_in(page, admin)
    page.goto(offer_url)
    page.locator('.offered_section .actions .open_form').first.click()
    field = page.locator('.floating_form .degrees_field')
    field.locator('input[type="text"]').fill('historia')
    expect(field.locator('output')).to_have_text(
        'No degree with the course in its study plan has this name or code.')
    page.locator('.floating_form [type="submit"]').click()
    expect(page.locator('.floating_form')).to_have_count(1)

@pytest.mark.parametrize('width', [1280, 360])
def test_form_fits(page: Page, admin, offer_url, width):
    """ The form of a section fits in the page with a career """
    with app.app_context():
        db.session.get(CourseSection, 1).reserved_degrees = [db.session.get(Degree, 3)]
        db.session.commit()
    page.set_viewport_size({ 'width': width, 'height': 800 })
    log_in(page, admin)
    page.goto(offer_url)
    check_forms_fit(page, page.locator('.section_list .offered_section .actions .open_form'), 1)

def test_students_of_other_careers(page: Page, student, offer_url):
    """ The button of a section that is reserved for other careers does nothing, and tells why """
    assert offer_url
    support.add_plan_student(app, 4, 'B1', 'Stu', user=student)
    with app.app_context():
        db.session.get(CourseSection, 1).reserved_degrees = [db.session.get(Degree, 3)]
        db.session.commit()
    log_in(page, student)
    page.goto('/#available_courses')
    button = page.locator('#available_courses .enroll button')
    expect(button).to_be_disabled()
    expect(button).to_have_attribute('title', 'Reserved for Ingeniería Eléctrica')
    expect(page.locator('#available_courses .reserved')).to_be_visible()
