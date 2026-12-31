""" The websites and the logos of the academic units: the pictures that the server takes, encoded
again whole and with their transparency, the images of the servers of MEDIA_HOSTS, the form that
sets, replaces, and removes them with their files, and the pages that show them. See "Logos of the
units" in design/readme.adoc """
import html
import io
import json
import os
import re

import pytest
from PIL import Image

import conftest
import support
from test_academic_units import send
from test_avatars import is_close, open_avatar, picture
from pictures import MAX_PICTURE_BYTES, MAX_PICTURE_SIDE, PICTURE_MAX_AGE, PictureError
from units.academic_unit import AcademicUnit
from units.unit_logo import LOGO_SIDE, is_logo_url, logo_src, logo_unit, make_logo

app = conftest.app
# The address of an image in a server of the MEDIA_HOSTS of the tests
LOGO_URL = 'https://www.media.invalid/img/ucr.svg'

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='unit_id')
def fixture_unit_id() -> int:
    """ The id of an institution """
    return support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR',
        institution_type='public')

def save(client, unit_id: int, content: bytes = None, **fields):
    """ Send the form of the institution, with the picture of the content as its logo """
    files = { 'logo': (io.BytesIO(content), 'logo.png') } if content is not None else {}
    return send(client, f'/unit/{unit_id}', **{ 'name': 'Universidad de Costa Rica',
        'acronym': 'UCR', **files, **fields })

def stored(unit_id: int) -> tuple:
    """ Return the address and the guid of the logo of the unit """
    with app.app_context():
        unit = AcademicUnit.find(unit_id)
        return unit.logo_url, unit.logo_guid

def logo_files(data_folder) -> list:
    """ Return the files of the logos of every unit, as '<unit id>/<file>', sorted """
    return sorted(str(path.relative_to(data_folder / 'unit'))
        for path in (data_folder / 'unit').glob('*/*'))

# Pictures -----------------------------------------------------------------------------------------

def logo_of(size: tuple, *boxes) -> Image.Image:
    """ Return the logo that the server makes from a transparent picture with red boxes """
    logo = Image.new('RGBA', size, (0, 0, 0, 0))
    for box in boxes:
        logo.paste((255, 0, 0, 255), box)
    file = io.BytesIO()
    logo.save(file, 'PNG')
    return open_avatar(make_logo(file.getvalue()))

def test_logos_keep_their_proportions_and_transparency():
    """ A logo is reduced whole, never cropped, and its background stays transparent """
    image = logo_of((1000, 250), (0, 0, 500, 250), (900, 0, 1000, 250))
    assert image.size == (LOGO_SIDE, LOGO_SIDE // 4) and image.mode == 'RGBA'
    assert is_close(image, (60, 60), (255, 0, 0, 255)) and image.getpixel((350, 60))[3] < 30

def test_logos_lose_their_transparent_margins():
    """ The transparent margins around a logo are removed, not the spaces inside it, and an empty
    picture stays as it is """
    image = logo_of((400, 200), (50, 60, 100, 90), (250, 60, 300, 90))
    assert image.size == (250, 30)
    assert is_close(image, (25, 15), (255, 0, 0, 255)) and image.getpixel((125, 15))[3] < 30
    assert logo_of((60, 20)).size == (60, 20)

def test_small_logos_are_not_enlarged():
    """ A logo smaller than the largest one keeps its size, whatever its format """
    for file_format in ('JPEG', 'PNG', 'WEBP', 'AVIF'):
        assert open_avatar(make_logo(picture(file_format, (60, 20)))).size == (60, 20)

def test_logos_have_no_metadata():
    """ The metadata of the picture is not in the logo """
    exif = Image.Exif()
    exif[0x010F] = 'Secret camera'
    content = make_logo(picture('PNG', exif=exif, icc_profile=b'secret profile'))
    assert b'ecret' not in content and not dict(open_avatar(content).getexif())

@pytest.mark.parametrize('content, reason', [(b'', 'invalid'), (b'<svg></svg>', 'invalid'),
    (picture(size=(MAX_PICTURE_SIDE + 1, 10)), 'too_big'),
    (picture() + bytes(MAX_PICTURE_BYTES), 'too_big')])
def test_invalid_logos(content, reason):
    """ Files that are not pictures and pictures that are too big are refused """
    with pytest.raises(PictureError, match=reason):
        make_logo(content)

@pytest.mark.parametrize('url, valid', [(LOGO_URL, True),
    ('https://a.b.media.invalid/logo?size=2', True), ('https://media.invalid/logo.png', False),
    ('http://www.media.invalid/logo.png', False), ('//www.media.invalid/logo.png', False),
    ('https://evil.com/logo.png', False), ('https://evil.com\\@www.media.invalid/', False),
    ('https://www.media.invalid:8443/logo.png', False), ('/img/logo.svg', False),
    ('https://ann@www.media.invalid/logo.png', False), ('javascript:alert(1)', False),
    ('data:image/png;base64,AAAA', False), ('https://www.media.invalid/a b.png', False),
    ('https://www.media.invalid/"onload="', False),
    ('https://www.media.invalid/' + 'x' * 255, False)])
def test_addresses_of_logos(url, valid):
    """ The address of a logo is the one of an image in a server of MEDIA_HOSTS, over https """
    with app.app_context():
        assert is_logo_url(url) == valid

# Form ---------------------------------------------------------------------------------------------

def test_send_a_logo(manager, unit_id, data_folder, log_events):
    """ A picture is stored in the folder of its unit, a new one replaces it, and the box of the
    form removes it, each time without files left behind """
    assert save(manager, unit_id, picture()).status_code == 302
    _, first = stored(unit_id)
    assert logo_files(data_folder) == [f'{unit_id}/{first}.avif']
    # The form without a new picture keeps the logo
    save(manager, unit_id, website='https://www.ucr.ac.cr')
    assert stored(unit_id) == (None, first)
    save(manager, unit_id, picture(color='blue'))
    _, second = stored(unit_id)
    assert second != first and logo_files(data_folder) == [f'{unit_id}/{second}.avif']
    assert 'remove_logo' in manager.get(f'/unit/{unit_id}').text
    save(manager, unit_id, remove_logo='y')
    assert stored(unit_id) == (None, None) and not logo_files(data_folder)
    assert [event['data']['changes'] for event in log_events('academic_unit')] == [
        { 'logo_guid': [None, first] }, { 'website': [None, 'https://www.ucr.ac.cr'] },
        { 'website': ['https://www.ucr.ac.cr', None], 'logo_guid': [first, second] },
        { 'logo_guid': [second, None] }]

def test_new_units_with_a_logo(manager, data_folder):
    """ A new unit gets the picture of its form """
    send(manager, '/admin/institutions/new', name='UNA', logo=(io.BytesIO(picture()), 'a.png'))
    assert logo_files(data_folder) == [f'1/{stored(1)[1]}.avif']

def test_address_of_a_logo(manager, unit_id, data_folder):
    """ The address of an image takes the place of a picture, and a picture the one of the address
    that the unit has. An empty address leaves no logo """
    save(manager, unit_id, picture())
    assert save(manager, unit_id, logo_url=LOGO_URL).status_code == 302
    assert stored(unit_id) == (LOGO_URL, None) and not logo_files(data_folder)
    save(manager, unit_id, picture(), logo_url=LOGO_URL)
    assert stored(unit_id)[0] is None and len(logo_files(data_folder)) == 1
    save(manager, unit_id, logo_url=LOGO_URL)
    save(manager, unit_id)
    assert stored(unit_id) == (None, None)

@pytest.mark.parametrize('content, fields, error', [
    (b'not a picture', {}, 'not a valid JPEG'),
    (picture(size=(MAX_PICTURE_SIDE + 1, 10)), {}, 'is too big'),
    (picture(), { 'logo_url': LOGO_URL }, 'not both'),
    (None, { 'logo_url': 'https://evil.com/logo.png' }, 'one of these servers: *.media.invalid'),
    (None, { 'website': 'http://www.ucr.ac.cr' }, 'starts with https://'),
    (None, { 'website': 'javascript:alert(1)' }, 'starts with https://'),
    (None, { 'website': 'https://ucr.ac.cr/' + 'x' * 200 }, 'longer than 200')])
def test_invalid_forms(manager, unit_id, content, fields, error):
    """ An error in the logo or in the website stores nothing, and the form tells it """
    response = save(manager, unit_id, content, **fields)
    assert response.status_code == 200 and error in html.unescape(response.text)
    assert stored(unit_id) == (None, None)

def test_logos_that_cannot_be_written(manager, unit_id, monkeypatch):
    """ A logo that the disk does not take changes nothing in the unit """
    def fail(*_args, **_kwargs):
        raise OSError('No space left on device')
    monkeypatch.setattr('units.unit_logo.open', fail, raising=False)
    response = save(manager, unit_id, picture(), name='Renamed')
    assert response.status_code == 200 and 'could not be saved' in response.text
    with app.app_context():
        assert AcademicUnit.find(unit_id).name == 'Universidad de Costa Rica'

def test_deleted_units_leave_no_files(manager, unit_id, data_folder):
    """ The files of a unit are deleted with it """
    save(manager, unit_id, picture())
    manager.post(f'/admin/units/{unit_id}/delete')
    assert not os.path.exists(data_folder / 'unit' / str(unit_id))

def test_servers_that_are_not_allowed(manager, unit_id, monkeypatch):
    """ Without MEDIA_HOSTS, the form offers no address, and one stored before is not shown """
    save(manager, unit_id, logo_url=LOGO_URL)
    monkeypatch.setitem(app.config, 'MEDIA_HOSTS', [])
    assert LOGO_URL not in manager.get('/institutions').text
    # The unit keeps its address while the form does not change it
    assert save(manager, unit_id, logo_url=LOGO_URL).status_code == 302
    assert stored(unit_id)[0] == LOGO_URL
    save(manager, unit_id)
    assert 'logo_url' not in manager.get(f'/unit/{unit_id}').text
    response = save(manager, unit_id, logo_url=LOGO_URL)
    assert 'No server of images is allowed' in response.text

# Pages --------------------------------------------------------------------------------------------

def test_who_gets_the_logos(manager, unit_id, student):
    """ Everybody gets a logo, also visitors, since the page of a unit is public """
    save(manager, unit_id, picture())
    url = f'/unit/logo/{stored(unit_id)[1]}.avif'
    for user in (student, None):
        manager.login(user) if user else manager.logout() # pylint: disable=expression-not-assigned
        response = manager.get(url)
        assert response.status_code == 200 and response.mimetype == 'image/avif'
        assert response.cache_control.max_age == PICTURE_MAX_AGE
        for wrong in ('0' * 32, 'x', '..%2f..'):
            assert manager.get(f'/unit/logo/{wrong}.avif').status_code == 404

@pytest.mark.usefixtures('database')
def test_units_have_the_nearest_logo(unit_id):
    """ A unit without logo has the one of the nearest unit that contains it and has one that the
    pages may show """
    faculty = support.add_unit(app, 'Ingeniería', unit_id, logo_url=LOGO_URL)
    school = support.add_unit(app, 'Computación', faculty,
        logo_url='https://old.example.com/logo.png')
    with app.app_context(), app.test_request_context():
        assert logo_unit(AcademicUnit.find(school)).id == faculty
        assert logo_src(AcademicUnit.find(school)) is None
        assert logo_unit(AcademicUnit.find(unit_id)) is None and logo_unit(None) is None

def test_header_of_a_course(site):
    """ The header of a course shows the unit that offers the section and its institution, with the
    nearest logo, each one with the website of its unit, for its students and its professor """
    client = site['client']
    client.login(site['admin'])
    save(client, 1, logo_url=LOGO_URL, website='https://www.ucr.ac.cr')
    for user, url in (('student', '/course/CI0112'),
            ('professor', f'/section/{site["section_id"]}')):
        client.login(site[user])
        header = client.get(url).text.partition('class=summary')[2].partition('</header>')[0]
        emblem = header.partition('class=emblem')[2].partition('</div>')[0]
        assert LOGO_URL in emblem and 'https://www.ucr.ac.cr' in emblem
        unit = header.partition('<dd class=academic_unit')[2].partition('</dd>')[0]
        assert 'Escuela de Computación</span>, <span' in unit
        assert '>Universidad de Costa Rica</a>' in unit and 'https://www.ucr.ac.cr' in unit

def test_header_of_a_course_without_picture(client, professor, course_repo, unit_id):
    """ A course without a picture of its own shows only the logo of its section, and the gavel in
    a section without logo """
    course = { **support.SAMPLE_CATALOG['progra1'] }
    del course['image']
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': course }) })
    unit = support.add_unit(app, 'Computación', unit_id, logo_url=LOGO_URL)
    client.login(professor)
    for number, (fields, images) in enumerate((({ 'unit_ids': [unit] }, [LOGO_URL]),
            ({ 'institution_id': unit_id }, ['/img/logo2.svg'])), 1):
        section_id = support.add_section(app, number=number, **fields)
        header = client.get(f'/section/{section_id}').text.partition('class=summary')[2]
        assert re.findall('<img[^>]* src="?([^" >]+)', header.partition('</header>')[0]) == images
