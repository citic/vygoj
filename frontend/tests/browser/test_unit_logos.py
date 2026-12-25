""" The logo of an academic unit in a browser: the chosen picture, reduced before it is sent, the
address of an image in a server that is allowed, and the logos in the pages, whole in a
rectangle """
import io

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

def logo_file(size: tuple) -> bytes:
    """ Return a picture whose left half is red and whose right half is transparent, in PNG """
    logo = Image.new('RGBA', size, (0, 0, 0, 0))
    logo.paste((255, 0, 0, 255), (0, 0, size[0] // 2, size[1]))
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
    page.goto(f'/admin/units/{unit_id}')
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
            assert logo.getpixel((LOGO_SIDE - 20, 60))[3] < 30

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
    section_id = support.add_section(app, unit_ids=[unit_id])
    log_in(page, admin)
    page.goto(f'/admin/units/{unit_id}')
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
    size = shown_size(page, '.summary .academic_unit .unit_logo')
    assert 1.5 < size['width'] / size['height'] < 2.5
    expect(page.locator('.summary .academic_unit a').first).to_have_attribute('href',
        'https://www.ucr.ac.cr')
