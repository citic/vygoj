""" The photo of the user in the preferences in a browser: the chosen file, reduced, moved, and
zoomed before it is sent, the files that are not pictures, and the photos in the header and in the
page of a section """
import io

import pytest
from PIL import Image
from playwright.sync_api import Page, expect

import conftest
import support
from browser.helpers import log_in, wait_for
from avatars import AVATAR_SIZES, avatar_path, make_avatar
from db import db
from users import User

app = conftest.app
RED, BLUE = (255, 0, 0), (0, 0, 255)

def photo_file(size: tuple = (6000, 4000), name: str = 'photo.png') -> dict:
    """ Return a photo as large as the ones of the phones, whose left half is red and whose right
    half is blue, as a file to choose """
    photo = Image.new('RGB', size, 'blue')
    photo.paste('red', (0, 0, size[0] // 2, size[1]))
    file = io.BytesIO()
    photo.save(file, 'PNG')
    return { 'name': name, 'mimeType': 'image/png', 'buffer': file.getvalue() }

def stored_photo(username: str) -> Image.Image | None:
    """ Return the large avatar of the user, or None if they have none """
    with app.app_context():
        guid = db.session.scalar(db.select(User.avatar_guid).filter_by(username=username))
        if not guid:
            return None
        with Image.open(avatar_path(username, guid, 'large')) as image:
            image.load()
            return image

def color_at(image: Image.Image, across: float) -> tuple:
    """ Return the color of the image at the part of its width, in its middle row: red, blue, or
    its pixel if it is none of them """
    pixel = image.getpixel((round(across * (image.width - 1)), image.height // 2))
    return next((color for color in (RED, BLUE)
        if all(abs(value - expected) < 40 for value, expected in zip(pixel, color))), pixel)

def choose(page: Page, file: dict):
    """ Choose the file in the preferences, and wait for its photo """
    page.goto('/user')
    page.set_input_files('#avatar', file)
    expect(page.locator('.photo canvas')).to_be_visible()

def save(page: Page):
    """ Save the preferences """
    page.click('#confirm_button')
    expect(page.locator('.flash_messages:not([hidden])')).to_contain_text('Preferences updated')

def is_loaded(selector: str) -> str:
    """ Return the expression that tells whether the browser decoded the image of the selector """
    return f'document.querySelector("{selector}")?.naturalWidth > 0'

def test_choosing_a_photo(page: Page, student):
    """ A photo larger than the requests that the server accepts is reduced to the center square
    that the page shows, and the header shows it after saving it """
    log_in(page, student)
    choose(page, photo_file())
    expect(page.locator('.photo span.avatar')).to_be_hidden()
    with page.expect_request(lambda request: request.method == 'POST') as sent:
        save(page)
    assert len(sent.value.post_data_buffer) < 2**20
    photo = stored_photo(student.username)
    assert photo.size == (AVATAR_SIZES['large'],) * 2
    assert color_at(photo, 0.25) == RED and color_at(photo, 0.75) == BLUE
    wait_for(page, is_loaded('.site_header img.avatar'))
    wait_for(page, is_loaded('.photo img.avatar'))

def test_moving_and_zooming_the_photo(page: Page, student):
    """ The photo moves when it is dragged or with the arrow keys, until its edge, and the zoom
    takes a part of it """
    log_in(page, student)
    choose(page, photo_file())
    canvas = page.locator('.photo canvas')
    box = canvas.bounding_box()
    center = (box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.mouse.move(*center)
    page.mouse.down()
    page.mouse.move(center[0] + 400, center[1], steps=4)
    page.mouse.up()
    save(page)
    # The square starts at the left edge of the photo: 3000 of its 4000 pixels are red
    photo = stored_photo(student.username)
    assert color_at(photo, 0.7) == RED and color_at(photo, 0.8) == BLUE
    choose(page, photo_file())
    page.locator('#avatar_zoom').fill('2')
    canvas.focus()
    for _ in range(18):
        page.keyboard.press('ArrowLeft')
    save(page)
    # 288 of the 512 pixels of the canvas, more than the red half
    assert color_at(stored_photo(student.username), 0.02) == BLUE

def test_removing_the_photo(page: Page, student):
    """ The box removes the photo, and choosing another one unchecks it """
    log_in(page, student)
    choose(page, photo_file((300, 300)))
    save(page)
    page.goto('/user')
    page.check('#remove_avatar')
    page.set_input_files('#avatar', photo_file((300, 300)))
    expect(page.locator('#remove_avatar')).not_to_be_checked()
    save(page)
    assert stored_photo(student.username)
    page.goto('/user')
    page.check('#remove_avatar')
    save(page)
    assert stored_photo(student.username) is None
    expect(page.locator('.site_header .user .icon')).to_be_visible()

def test_files_that_are_not_pictures(page: Page, student):
    """ A file that the browser cannot read is not sent, with an error, and the current photo shows
    again when the user chooses no file """
    log_in(page, student)
    page.goto('/user')
    page.set_input_files('#avatar', { 'name': 'photo.jpg', 'mimeType': 'image/jpeg',
        'buffer': b'not a picture' })
    expect(page.locator('.photo .field_error')).to_contain_text('cannot read this file')
    assert page.input_value('#avatar') == ''
    page.set_input_files('#avatar', photo_file((300, 300)))
    expect(page.locator('.photo canvas')).to_be_visible()
    expect(page.locator('.photo .field_error')).to_be_hidden()
    page.set_input_files('#avatar', [])
    expect(page.locator('.photo canvas')).to_be_hidden()
    expect(page.locator('.photo span.avatar')).to_be_visible()
    save(page)
    assert stored_photo(student.username) is None

@pytest.mark.usefixtures('course_repo')
@pytest.mark.parametrize('width', [375, 1200])
def test_photos_of_the_students(page: Page, professor, student, make_user, width):
    """ The table of a section shows the photos before the names of the students, or an icon for the
    ones without one, also when the students are in the columns, and the page of a student theirs,
    without a horizontal scroll bar """
    section_id = support.add_section(app)
    for user in (student, make_user('bob')):
        support.enroll(app, user, section_id)
    with app.app_context():
        User.set_avatar(student.username, make_avatar(photo_file((300, 300))['buffer']))
        db.session.commit()
    page.set_viewport_size({ 'width': width, 'height': 800 })
    log_in(page, professor)
    page.goto(f'/section/{section_id}')
    table = page.locator('table[data-kind="exercises"]')
    for rows in ('contents', 'students'):
        if table.get_attribute('data-rows') != rows:
            table.locator('.transpose').click()
        expect(table).to_have_attribute('data-rows', rows)
        expect(table.locator('th img.avatar')).to_have_count(1)
        expect(table.locator('th span.avatar')).to_have_count(1)
        table.locator('th img.avatar').scroll_into_view_if_needed()
        wait_for(page, is_loaded('table[data-kind=exercises] img.avatar'))
        assert page.evaluate('document.documentElement.scrollWidth') <= width
    # The names have room after the avatars, so none is cropped by default
    for label in table.locator('tbody th .label').all():
        assert label.evaluate('(element) => element.scrollWidth <= element.clientWidth')
    page.goto(f'/section/{section_id}/student/{student.id}')
    wait_for(page, is_loaded('.student_header > img.avatar'))
    expect(page.get_by_role('img', name=f'Photo of {student.fullname}')).to_be_visible()
    assert page.locator('.student_header').evaluate(
        '(element) => element.scrollWidth <= element.clientWidth')
    assert page.evaluate('document.documentElement.scrollWidth') <= width
