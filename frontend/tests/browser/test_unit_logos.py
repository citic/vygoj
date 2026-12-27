""" The logo of an academic unit in a browser: the chosen picture, reduced before it is sent, the
address of an image in a server that is allowed, and the logos in the pages, whole in a
rectangle, and in a panel of the header of the courses """
import io

import pytest
from PIL import Image
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in
from db import db
from units.academic_unit import AcademicUnit
from units.unit_logo import LOGO_SIDE, logo_path

app = conftest.app
LOGO_URL = 'https://www.media.invalid/ucr.png'
UNIT_LOGO_URL = 'https://www.media.invalid/ecci.png'

def logo_file(size: tuple) -> bytes:
    """ Return a picture with its left half and its right edge red, and transparent between them,
    in PNG """
    logo = Image.new('RGBA', size, (0, 0, 0, 0))
    logo.paste((255, 0, 0, 255), (0, 0, size[0] // 2, size[1]))
    logo.paste((255, 0, 0, 255), (size[0] * 19 // 20, 0, size[0], size[1]))
    file = io.BytesIO()
    logo.save(file, 'PNG')
    return file.getvalue()

def shown_size(page: Page, selector: str) -> dict:
    """ Return the size that the image takes in the page once it loads """
    image = page.locator(selector)
    expect(image).to_be_visible()
    page.wait_for_function('image => image.naturalWidth > 0', arg=image.element_handle())
    return image.bounding_box()

def test_send_a_large_logo(page: Page, admin):
    """ A picture larger than the ones that the server accepts is reduced whole, with its
    transparency, before the form sends it, and the page of the institution shows it """
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}#settings')
    expect(page.locator('.logo .preview')).to_be_hidden()
    page.set_input_files('#logo', { 'name': 'logo.png', 'mimeType': 'image/png',
        'buffer': logo_file((4000, 1000)) })
    expect(page.locator('.logo canvas')).to_be_visible()
    page.fill('#website', 'https://www.ucr.ac.cr')
    page.click('#save')
    size = shown_size(page, '#units .unit_logo')
    # Whole, about four times wider than high, but for its margin
    assert 3 < size['width'] / size['height'] < 5
    expect(page.locator('#units a.website')).to_have_attribute('href', 'https://www.ucr.ac.cr')
    with app.app_context():
        guid = db.session.get(AcademicUnit, unit_id).logo_guid
        with Image.open(logo_path(unit_id, guid)) as logo:
            assert logo.size == (LOGO_SIDE, LOGO_SIDE // 4)
            assert logo.getpixel((LOGO_SIDE * 3 // 4, 60))[3] < 30

def test_files_that_are_not_pictures(page: Page, admin):
    """ A file that the browser cannot read as a picture is dropped, with an error """
    log_in(page, admin)
    page.goto('/admin/institutions/new')
    page.set_input_files('#logo', { 'name': 'logo.png', 'mimeType': 'image/png',
        'buffer': b'not a picture' })
    expect(page.locator('.logo .field_error:not([hidden])')).to_contain_text('cannot read')
    expect(page.locator('#logo')).to_have_value('')
    expect(page.locator('.logo canvas')).to_be_hidden()

def test_address_of_a_logo(page: Page, admin, professor, course_repo):
    """ The image of the address that the administrator writes is shown at once, and drops the
    chosen picture. The header of the course of a section shows it with the website of its unit """
    assert course_repo
    page.route(LOGO_URL, lambda route: route.fulfill(body=logo_file((300, 150)),
        content_type='image/png'))
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR',
        website='https://www.ucr.ac.cr')
    section_id = support.add_section(app, institution_id=unit_id)
    log_in(page, admin)
    page.goto(f'/unit/{unit_id}#settings')
    page.set_input_files('#logo', { 'name': 'logo.png', 'mimeType': 'image/png',
        'buffer': logo_file((30, 30)) })
    expect(page.locator('.logo canvas')).to_be_visible()
    page.fill('#logo_url', LOGO_URL)
    page.locator('#logo_url').blur()
    expect(page.locator('.logo img')).to_be_visible()
    expect(page.locator('.logo canvas')).to_be_hidden()
    expect(page.locator('#logo')).to_have_value('')
    page.click('#save')
    expect(page.locator('#units .unit_logo')).to_have_attribute('src', LOGO_URL)
    page.context.clear_cookies()
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    size = shown_size(page, '.summary .emblem .unit_logo')
    assert 1.5 < size['width'] / size['height'] < 2.5
    for place in ('emblem', 'academic_unit'):
        expect(page.locator(f'.summary .{place} a')).to_have_attribute('href',
            'https://www.ucr.ac.cr')

# Widths of the window, and how the header of a course shows the logos of the institution and of the
# unit in each one: side by side, one over the other, only the one of the unit, or none
LOGO_LAYOUTS = [(1440, 'row'), (1280, 'column'), (1000, 'column'), (800, 'unit'), (600, 'unit'),
    (375, 'none')]

@pytest.mark.parametrize('width, layout', LOGO_LAYOUTS)
def test_logos_in_the_header_of_a_course(page: Page, professor, course_repo, width, layout):
    """ The logos are in a panel at the start of the header, as high as it, or in a plate beside the
    picture of the course in small screens, never over its texts. The names of the units are left
    out where there is little room, but not for screen readers. The title and the data always have
    room, so the header is never higher than a third of a window """
    assert course_repo
    for url in (LOGO_URL, UNIT_LOGO_URL):
        page.route(url, lambda route: route.fulfill(body=logo_file((300, 100)),
            content_type='image/png'))
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR', logo_url=LOGO_URL)
    section_id = support.add_section(app, unit_ids=[support.add_unit(app, 'Escuela de Ciencias de'
        ' la Computación e Informática', unit_id, acronym='ECCI', logo_url=UNIT_LOGO_URL)])
    log_in(page, professor)
    page.set_viewport_size({ 'width': width, 'height': 760 })
    for url in (f'/course/CI0112?section={section_id}', f'/section/{section_id}'):
        page.goto(url)
        check_logos(page, layout)
        if layout != 'none':
            check_panel(page, is_panel=width > 720)
        names = page.locator('.summary .academic_unit')
        expect(names).to_have_text(
            'Escuela de Ciencias de la Computación e Informática, Universidad de Costa Rica')
        assert (names.bounding_box()['width'] > 1) == (width > 980), url
        if width > 720:
            assert page.locator('.summary').bounding_box()['height'] < 250, url
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), url

def check_logos(page: Page, layout: str):
    """ Check that the header shows the logos of the layout (LOGO_LAYOUTS), the one of the
    institution before the one of the unit, with their centers aligned """
    logos = [page.locator(f'.summary .{name}_logo .unit_logo') for name in ('institution', 'main')]
    expect(logos[0]).to_be_visible(visible=layout in ('row', 'column'))
    expect(logos[1]).to_be_visible(visible=layout != 'none')
    if layout in ('row', 'column'):
        for name in ('institution', 'main'):
            shown_size(page, f'.summary .{name}_logo .unit_logo')
        first, second = (logo.bounding_box() for logo in logos)
        along, across = (('x', 'width'), ('y', 'height'))[::1 if layout == 'row' else -1]
        assert first[along[0]] + first[along[1]] < second[along[0]]
        centers = [box[across[0]] + box[across[1]] / 2 for box in (first, second)]
        assert centers[0] == pytest.approx(centers[1], abs=1)

def check_panel(page: Page, is_panel: bool):
    """ Check that the panel of the logos is as high as the header, at its start, or that the plate
    of small screens is over the title """
    header, emblem, title, view = (page.locator(selector).bounding_box()
        for selector in ('.summary', '.summary .emblem', '.summary h2', '.summary .view'))
    if is_panel:
        assert (emblem['x'], emblem['y']) == (header['x'], header['y'])
        assert emblem['height'] == pytest.approx(header['height'], abs=1)
        assert emblem['x'] + emblem['width'] < min(title['x'], view['x'])
    else:
        assert emblem['y'] + emblem['height'] <= title['y']

def test_header_when_the_logos_do_not_load(page: Page, professor, course_repo):
    """ The header has no panel if its images do not load, and shows the names of the units also
    where there is little room """
    assert course_repo
    page.route(LOGO_URL, lambda route: route.fulfill(body='none', content_type='image/png'))
    unit_id = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR', logo_url=LOGO_URL)
    section_id = support.add_section(app, institution_id=unit_id)
    log_in(page, professor)
    page.set_viewport_size({ 'width': 800, 'height': 760 })
    page.goto(f'/section/{section_id}')
    expect(page.locator('.summary .emblem')).to_be_hidden()
    assert page.locator('.summary .academic_unit').bounding_box()['width'] > 1
