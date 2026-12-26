""" The charts of the progress of a student in a browser: the colors and patterns of their areas,
the tooltips of the weeks over them, and the table of their numbers, also in a phone """
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from test_progress_charts import aged
from courses.concept_assessment import ConceptAssessment
from db import db

app = conftest.app
CHART = '#concepts .mastery'

def test_mastery_in_the_course_page(page: Page, student, course_repo): # pylint: disable=unused-argument
    """ The Concepts tab has the chart above the table. Its areas have the color of their level,
    and the numbers of a phone scroll in their own box, without widening the page """
    support.enroll(app, student, support.add_section(app, **support.TERM_SECTION))
    with app.app_context():
        record = aged(10, 3, 2, 1)
        db.session.add(ConceptAssessment(user_id=student.id, course=support.SAMPLE_COURSE,
            section_code=support.TERM_CODE, concept_code='addition', created=record.created,
            updated=record.updated, criterion_values=record.criterion_values))
        db.session.commit()
    page.set_viewport_size({ 'width': 390, 'height': 800 })
    page.emulate_media(color_scheme='light')
    log_in(page, student)
    page.goto(f'/course/{support.SAMPLE_COURSE}#concepts')
    expect(page.locator(f'{CHART} svg.area_chart')).to_be_visible()
    fills = page.locator(f'{CHART} .area_chart > path').evaluate_all(
        '(paths) => paths.map((path) => getComputedStyle(path).fill)')
    assert fills == ['rgb(0, 184, 148)', 'url("#mastery_pattern1")', 'rgb(106, 76, 226)',
        'url("#mastery_pattern2")', 'rgb(244, 114, 48)', 'url("#mastery_pattern3")']
    # The weeks are over the areas, so the pointer finds their tooltips everywhere
    last_week = page.locator(f'{CHART} .week').last
    last_week.locator('rect').hover()
    assert 'Total: 1 of 3 concepts' in last_week.locator('title').text_content()
    page.click(f'{CHART} summary')
    expect(page.locator(f'{CHART} table')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
