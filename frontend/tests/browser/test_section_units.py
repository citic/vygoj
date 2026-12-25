""" The field of the academic units of a section in a browser (static/js/section/section-units.js):
the professor finds the units of the chosen institution while they write, adds them to a list, and
removes them """
import json
import re

import pytest
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from courses.course_section import CourseSection
from courses.section_unit import MAX_SECTION_UNITS
from db import db

app = conftest.app

NEW_SECTION = '/course/CI0112/section/new'
FIELD, OPTIONS = '#unit_ids', '.section_units [role="option"]:visible'
CHOSEN, SAVE = '.section_units .chosen .name', '#section_form input[type="submit"]'

@pytest.fixture(name='form')
def fixture_form(page: Page, professor, course_repo, units) -> Page:
    """ The form of a new section, with the units of the units fixture """
    assert course_repo and units
    log_in(page, professor)
    page.goto(NEW_SECTION)
    return page

def add(page: Page, text: str, name: str):
    """ Write the text in the field, and choose the only unit that it finds """
    page.fill(FIELD, text)
    expect(page.locator(OPTIONS)).to_contain_text([name])
    page.press(FIELD, 'Enter')

def test_choose_units(form: Page, units):
    """ The field is disabled without an institution. The first unit found is marked, so Enter adds
    it without sending the form, and a click adds any of them. A unit of the list is not offered
    again, and its button removes it. The next new section starts with the same units """
    field, chosen = form.locator(FIELD), form.locator(CHOSEN)
    expect(field).to_be_disabled()
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    expect(field).to_be_enabled()
    form.fill(FIELD, 'escuela')
    expect(form.locator(OPTIONS)).to_have_text(['Escuela de Física (EF) Facultad de Ciencias',
        'Escuela de Computación (ECCI) Facultad de Ingeniería',
        'Escuela de Eléctrica (EIE) Facultad de Ingeniería'])
    expect(form.locator(OPTIONS).first).to_have_attribute('aria-selected', 'true')
    form.press(FIELD, 'ArrowDown')
    form.press(FIELD, 'Enter')
    expect(chosen).to_have_text(['Escuela de Computación (ECCI)'])
    expect(field).to_have_value('')
    expect(field).to_be_focused()
    form.fill(FIELD, 'escuela')
    expect(form.locator(OPTIONS)).to_have_count(2)
    form.locator(OPTIONS, has_text='EIE').click()
    add(form, 'ciencias', 'Facultad de Ciencias (FC)')
    expect(chosen).to_have_text(['Escuela de Computación (ECCI)', 'Escuela de Eléctrica (EIE)',
        'Facultad de Ciencias (FC)'])
    form.click('.section_units button[aria-label="Remove Escuela de Computación (ECCI)"]')
    expect(chosen).to_have_count(2)
    expect(field).to_be_focused()
    form.fill('#start_date', '2026-08-10')
    form.click(SAVE)
    form.wait_for_url('**/#taught_courses')
    expect(form.locator('#taught_courses .sections td.campus')).to_have_text('EIE, FC, UCR')
    with app.app_context():
        section = db.session.scalars(db.select(CourseSection)).one()
        assert (section.institution_id, section.unit_ids) == (units['UCR'],
            [units['EIE'], units['FC']])
    form.goto(NEW_SECTION)
    expect(chosen).to_have_text(['Escuela de Eléctrica (EIE)', 'Facultad de Ciencias (FC)'])
    form.goto('/section/1#settings')
    expect(chosen).to_have_text(['Escuela de Eléctrica (EIE)', 'Facultad de Ciencias (FC)'])
    expect(form.locator('.section_units .remove')).to_have_count(2)

def test_units_of_each_institution(form: Page):
    """ Another institution empties the list, and the units come back with theirs """
    chosen = form.locator(CHOSEN)
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    add(form, 'ecci', 'Escuela de Computación (ECCI)')
    expect(chosen).to_have_count(1)
    form.select_option('#institution_id', label='Universidad Nacional (UNA)')
    expect(chosen).to_have_count(0)
    form.fill(FIELD, 'ecci')
    expect(form.locator('.section_units .state')).to_contain_text('No unit of the institution')
    form.select_option('#institution_id', '')
    expect(form.locator(FIELD)).to_be_disabled()
    expect(form.locator(FIELD)).to_have_value('')
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    expect(chosen).to_have_text(['Escuela de Computación (ECCI)'])

def test_text_that_is_not_a_unit(form: Page):
    """ The form is not sent with a text that was not chosen, and tells it, also after a search
    that failed """
    state = form.locator('.section_units .state')
    form.fill('#start_date', '2026-08-10')
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    expect(form.locator(SAVE)).to_be_enabled()
    form.fill(FIELD, 'escuela')
    expect(form.locator(OPTIONS)).to_have_count(3)
    expect(form.locator(SAVE)).to_be_disabled()
    form.press(FIELD, 'Escape')
    expect(form.locator(OPTIONS)).to_have_count(0)
    form.locator(FIELD).blur()
    expect(state).to_have_text('Choose a unit in the list, or empty the text')
    form.fill(FIELD, '')
    expect(state).to_have_text('')
    expect(form.locator(SAVE)).to_be_enabled()
    add(form, 'ecci', 'Escuela de Computación (ECCI)')
    form.fill(FIELD, 'ecci')
    expect(state).to_have_text('The unit is already in the list.')

def test_failed_search(form: Page):
    """ The field tells that the server did not answer """
    form.route('**/section/units?*', lambda route: route.fulfill(json={ 'units': 'none' }))
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    form.fill(FIELD, 'ecci')
    expect(form.locator('.section_units .state')).to_contain_text('could not be searched')

def test_most_units(form: Page, units):
    """ The field is disabled while the section has as many units as it may have """
    for number in range(MAX_SECTION_UNITS):
        support.add_unit(app, f'Program {number}', units['ECCI'])
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    for number in range(MAX_SECTION_UNITS):
        add(form, f'program {number}', f'Program {number}')
        expect(form.locator(CHOSEN)).to_have_count(number + 1)
    expect(form.locator(FIELD)).to_be_disabled()
    expect(form.locator('.section_units .state')).to_contain_text('at most 10 academic units')
    form.locator('.section_units .remove').first.click()
    expect(form.locator(FIELD)).to_be_enabled()

def test_remembered_units_are_not_trusted(form: Page, units):
    """ The names that the browser remembers are only texts, and what is not a unit is ignored,
    also the units of an institution that does not exist anymore """
    def remember(**values):
        form.evaluate("(values) => localStorage.setItem('section:values', values)",
            json.dumps(values))
        form.goto(NEW_SECTION)
    remember(institution_id=str(units['UCR']), units=[{ 'id': units['ECCI'],
        'name': '<img src=x>' }, { 'id': 'x', 'name': 'Bad' }, None, 5, { 'id': 1 }])
    expect(form.locator(CHOSEN)).to_have_text(['<img src=x>'])
    expect(form.locator('.section_units img')).to_have_count(0)
    remember(institution_id='999', units=[{ 'id': units['ECCI'], 'name': 'ECCI' }])
    expect(form.locator('#institution_id')).to_have_value('')
    expect(form.locator(CHOSEN)).to_have_count(0)
    remember(institution_id=str(units['UCR']), units='none')
    expect(form.locator(CHOSEN)).to_have_count(0)
    expect(form.locator(FIELD)).to_be_enabled()

def test_narrow_screen(form: Page):
    """ Units with long names do not widen the page of a phone """
    form.set_viewport_size({ 'width': 375, 'height': 700 })
    form.select_option('#institution_id', label='Universidad de Costa Rica (UCR)')
    for text, name in (('ecci', 'ECCI'), ('ingeniería', 'FI'), ('física', 'EF')):
        add(form, text, name)
    expect(form.locator(CHOSEN)).to_have_text([re.compile('ECCI'), re.compile('FI'),
        re.compile('EF')])
    assert form.evaluate('document.documentElement.scrollWidth') <= 375
