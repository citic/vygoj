""" The student who takes an indefinite section and the one of a term at once in a browser (#244):
the buttons that choose which one they see, in the card of the course and in its page """
import pytest
from playwright.sync_api import Page, expect

from browser.helpers import log_in
from support import TEST_INSTITUTION

@pytest.mark.parametrize('width', [1280, 375])
def test_choose_section(page: Page, student, both_sections, width):
    """ The student enters each section from the card of the course, whose header enters the one
    that they saw last, and from the buttons of the course page, in a wide page and in a phone """
    assert both_sections
    page.set_viewport_size({ 'width': width, 'height': 760 })
    log_in(page, student)
    card = page.locator('#enrolled_courses .course_item')
    expect(card.locator('.sections tbody tr')).to_have_count(2)
    shown = card.locator('.facts .statistics')
    expect(shown).to_have_text(f'Section 001 (2026-I), {TEST_INSTITUTION}')
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.get_by_role('button', name='Enter section 900').click()
    page.wait_for_url('**/course/CI0112')
    chosen = page.locator('.section_choice [aria-current="true"]')
    expect(chosen).to_have_text('900')
    page.goto('/')
    expect(shown).to_have_text(f'Section 900, {TEST_INSTITUTION}')
    card.locator('a.enter').click()
    page.wait_for_url('**/course/CI0112')
    expect(chosen).to_have_text('900')
    page.locator('.section_choice').get_by_role('button', name='001').click()
    expect(chosen).to_have_text('001')
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
