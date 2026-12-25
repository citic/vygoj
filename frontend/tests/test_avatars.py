""" The avatars of the users: the pictures that the server takes, encoded again without metadata,
the ones that it refuses, the photo of the preferences, set, replaced, and removed with its files,
who gets the avatars, the pages that show them, and the administrators, who remove them. See
"Avatars" in design/readme.adoc """
import io
import os
import re

import pytest
from PIL import Image

import conftest
import support
from test_courses import section_progress
from test_users import db_user, preferences
from avatars import AVATAR_SIZES, avatar_path, make_avatar
from pictures import MAX_PICTURE_BYTES, MAX_PICTURE_SIDE, PICTURE_MAX_AGE, PictureError

def picture(file_format: str = 'JPEG', size: tuple = (300, 200), color='red', mode: str = 'RGB',
        **options) -> bytes:
    """ Return the bytes of a picture of one color """
    file = io.BytesIO()
    Image.new(mode, size, color).save(file, file_format, **options)
    return file.getvalue()

def open_avatar(content: bytes) -> Image.Image:
    """ Return the avatar of the content, loaded, which must be in AVIF """
    image = Image.open(io.BytesIO(content), formats=['AVIF'])
    image.load()
    return image

def is_close(image: Image.Image, place: tuple, color: tuple) -> bool:
    """ Return whether the pixel of the image has about the color: AVIF loses some detail """
    return all(abs(value - expected) < 30 for value, expected in
        zip(image.getpixel(place), color))

def choose(client, user, content: bytes = None, **fields):
    """ Send the preferences of the logged user with the photo of the content """
    return preferences(client, user, avatar=(io.BytesIO(content or picture()), 'photo.jpg'),
        **fields)

def avatar_files(data_folder, username: str = 'ann') -> list:
    """ Return the names of the files of the avatars of the user, sorted """
    folder = data_folder / 'user' / username / 'avatar'
    return sorted(os.listdir(folder)) if folder.is_dir() else []

def url_of(username: str = 'ann', size: str = 'small') -> str:
    """ Return the URL of the avatar of the user """
    return f'/user/avatar/{db_user(username).avatar_guid}/{size}.avif'

# Pictures -----------------------------------------------------------------------------------------

@pytest.mark.parametrize('file_format', ['JPEG', 'PNG', 'WEBP', 'AVIF'])
def test_avatars_of_every_format(file_format):
    """ A picture of each format becomes a square of each size in AVIF """
    for size, content in make_avatar(picture(file_format)).items():
        image = open_avatar(content)
        assert image.size == (AVATAR_SIZES[size],) * 2
        assert is_close(image, (5, 5), (255, 0, 0))

def test_avatars_have_no_metadata():
    """ The metadata of the photo, e.g. the place where it was taken, is not in the avatar, but its
    orientation is applied: the top of the photo is at the right side of the sensor """
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = 'Secret camera'
    exif.get_ifd(0x8825)[2] = (9.0, 56.0, 15.0)
    photo = Image.new('RGB', (200, 200), 'blue')
    photo.paste('red', (0, 0, 100, 200))
    file = io.BytesIO()
    photo.save(file, 'JPEG', exif=exif, icc_profile=b'secret profile', comment=b'secret comment')
    assert b'Secret camera' in file.getvalue()
    for content in make_avatar(file.getvalue()).values():
        image = open_avatar(content)
        assert not dict(image.getexif()) and 'icc_profile' not in image.info
        assert b'ecret' not in content
        side = image.width
        assert is_close(image, (side // 2, side // 8), (255, 0, 0))
        assert is_close(image, (side // 2, side * 7 // 8), (0, 0, 255))

def test_avatars_take_the_center_of_the_picture():
    """ The avatar of a wide picture is its center square """
    photo = Image.new('RGB', (600, 200), 'blue')
    photo.paste('red', (200, 0, 400, 200))
    file = io.BytesIO()
    photo.save(file, 'PNG')
    image = open_avatar(make_avatar(file.getvalue())['small'])
    assert all(is_close(image, place, (255, 0, 0)) for place in ((6, 64), (64, 64), (121, 64)))

@pytest.mark.parametrize('mode, color', [('RGBA', (0, 0, 0, 0)), ('LA', (0, 0)), ('L', 255),
    ('1', 1), ('I;16', 65535)])
def test_avatars_of_every_mode(mode, color):
    """ Transparent pictures are over white, and pictures in gray are valid too """
    image = open_avatar(make_avatar(picture('PNG', color=color, mode=mode))['small'])
    assert is_close(image, (64, 64), (255, 255, 255))

def broken(content: bytes) -> bytes:
    """ Return the content cut at its middle """
    return content[:len(content) // 2]

@pytest.mark.parametrize('content, reason', [
    (b'', 'invalid'), (b'not a picture', 'invalid'), (b'<svg xmlns="..."/>', 'invalid'),
    (picture('GIF'), 'invalid'), (picture('BMP'), 'invalid'),
    (broken(picture('PNG')), 'invalid'), (broken(picture('AVIF')), 'invalid'),
    (picture(size=(MAX_PICTURE_SIDE + 1, 10)), 'too_big'),
    (picture('PNG', size=(20000, 20000), color=0, mode='1'), 'too_big'),
    (picture() + bytes(MAX_PICTURE_BYTES), 'too_big'),
])
def test_pictures_refused(content, reason):
    """ Files that are not pictures of the formats, broken ones, and too big ones are refused, also
    a small file with a huge picture, which is not decoded """
    with pytest.raises(PictureError, match=reason):
        make_avatar(content)

def test_largest_picture():
    """ A picture as large as the limit is valid """
    assert make_avatar(picture(size=(MAX_PICTURE_SIDE,) * 2))

# Preferences --------------------------------------------------------------------------------------

def test_choosing_a_photo(client, student, log_events, data_folder):
    """ The photo is stored in the folder of the user, the header shows it, and the log tells that
    it changed, not which one it is """
    client.login(student)
    assert '/user/avatar/' not in client.get('/user').text
    assert choose(client, student).status_code == 302
    guid = db_user('ann').avatar_guid
    assert re.fullmatch('[0-9a-f]{32}', guid)
    assert avatar_files(data_folder) == [f'{guid}-large.avif', f'{guid}-small.avif']
    assert f'/user/avatar/{guid}/small.avif' in client.get('/').text
    assert f'/user/avatar/{guid}/large.avif' in client.get('/user').text
    assert log_events('preferences')[-1]['data']['avatar'] == 'changed'
    assert guid not in str(log_events('preferences'))

def test_replacing_a_photo(client, student, data_folder):
    """ Another photo has another URL, and the files of the first one are deleted. A new photo wins
    over the box that removes the current one """
    client.login(student)
    choose(client, student)
    old_url = url_of()
    choose(client, student, picture(color='blue'), remove_avatar='y')
    assert url_of() != old_url and len(avatar_files(data_folder)) == len(AVATAR_SIZES)
    assert client.get(old_url).status_code == 404
    assert is_close(open_avatar(client.get(url_of()).data), (64, 64), (0, 0, 255))

def test_removing_a_photo(client, student, log_events, data_folder):
    """ The box removes the photo with its files. Without photo, it does nothing """
    client.login(student)
    assert 'remove_avatar' not in client.get('/user').text
    preferences(client, student, remove_avatar='y')
    assert 'avatar' not in log_events('preferences')[-1]['data']
    choose(client, student)
    assert 'remove_avatar' in client.get('/user').text
    preferences(client, student, remove_avatar='y')
    assert db_user('ann').avatar_guid is None and not avatar_files(data_folder)
    assert log_events('preferences')[-1]['data']['avatar'] == 'removed'
    assert '/user/avatar/' not in client.get('/').text

def test_preferences_keep_the_photo(client, student, data_folder):
    """ Saving the other preferences keeps the photo, also with the empty file field of a form """
    client.login(student)
    choose(client, student)
    url = url_of()
    preferences(client, student, fullname='Ann Li', avatar=(io.BytesIO(), ''))
    assert db_user('ann').fullname == 'Ann Li' and url_of() == url
    assert len(avatar_files(data_folder)) == len(AVATAR_SIZES)

@pytest.mark.parametrize('content, error', [(b'not a picture', 'is not a valid JPEG'),
    (picture(size=(MAX_PICTURE_SIDE + 1, 10)), 'is too big'),
    (picture() + bytes(MAX_PICTURE_BYTES), 'is too big')])
def test_invalid_photos(client, student, data_folder, content, error):
    """ An invalid photo shows its error, and nothing is saved """
    client.login(student)
    response = choose(client, student, content, fullname='Ann Li')
    assert response.status_code == 200 and error in response.text
    assert db_user('ann').avatar_guid is None and db_user('ann').fullname == 'Ann'
    assert not avatar_files(data_folder)

@pytest.mark.parametrize('fields', [{ 'fullname': ' ' }, { 'font': 'comic_sans' },
    { 'new_password': 'a new password', 'confirm_password': 'another one' }])
def test_photo_of_a_form_with_errors(client, student, data_folder, fields):
    """ A form with errors in other fields does not save the photo, and asks for it again """
    client.login(student)
    response = choose(client, student, **fields)
    assert response.status_code == 200 and 'Choose the photo again' in response.text
    assert db_user('ann').avatar_guid is None and not avatar_files(data_folder)

def test_photo_that_cannot_be_written(client, student, data_folder, monkeypatch):
    """ A disk that fails leaves the user as they were, also their password, with an error """
    client.login(student)
    choose(client, student)
    url = url_of()
    def fail(*_args):
        raise OSError('No space left on device')
    with monkeypatch.context() as patch:
        patch.setattr('avatars.open', fail, raising=False)
        response = choose(client, student, fullname='Ann Li', password=student.password,
            new_password='a new password', confirm_password='a new password')
    assert response.status_code == 200 and 'could not be saved' in response.text
    assert url_of() == url and db_user('ann').fullname == 'Ann'
    assert db_user('ann').password_hash == student.password_hash
    assert len(avatar_files(data_folder)) == len(AVATAR_SIZES)
    # The session goes on, since the password did not change
    assert client.get(url).status_code == 200

# Access -------------------------------------------------------------------------------------------

def test_who_gets_an_avatar(client, student, make_user):
    """ Every logged user gets an avatar by its URL, which only their browser may keep, and visitors
    get 404 """
    client.login(student)
    choose(client, student)
    url = url_of()
    client.login(make_user('bob'))
    response = client.get(url)
    assert response.status_code == 200 and response.mimetype == 'image/avif'
    assert response.cache_control.private and not response.cache_control.public
    assert response.cache_control.max_age == PICTURE_MAX_AGE
    client.logout()
    assert client.get(url).status_code == 404

@pytest.mark.parametrize('path', ['{guid}/huge', '{guid}/..%2Flarge', 'x/small', '%00/small',
    f'{"0" * 32}/small', '{guid}%00/small', '../{guid}/small', 'None/small'])
def test_unknown_avatars(client, student, path):
    """ Sizes and guids that do not exist answer 404 """
    client.login(student)
    choose(client, student)
    guid = db_user('ann').avatar_guid
    assert client.get(f'/user/avatar/{path.format(guid=guid)}.avif').status_code == 404

def test_avatar_without_file(client, student):
    """ An avatar whose file is missing answers 404, not an error of the server """
    client.login(student)
    choose(client, student)
    with conftest.app.app_context():
        os.remove(avatar_path('ann', db_user('ann').avatar_guid, 'small'))
    assert client.get(url_of()).status_code == 404

def test_sessions_take_the_new_photo(client, student):
    """ The other sessions of the user show the photo that they chose in this one """
    other = conftest.app.test_client()
    other.login(student)
    client.login(student)
    choose(client, student)
    assert url_of() in other.get('/').text

# Pages --------------------------------------------------------------------------------------------

def test_professors_see_the_photos_of_their_students(client, professor, student, make_user,
        course_repo):
    """ The tables of the page of a section have the avatars of the students who have one, and the
    page of a student shows theirs """
    assert course_repo
    section_id = support.add_section(conftest.app)
    bob = make_user('bob')
    for user in (student, bob):
        support.enroll(conftest.app, user, section_id)
    client.login(student)
    choose(client, student)
    client.login(professor)
    students = section_progress(client.get(f'/section/{section_id}'))['students']
    assert { row['username']: row.get('avatar') for row in students } == {
        'ann': url_of(), 'bob': None }
    page = f'/section/{section_id}/student/'
    assert url_of(size='large') in client.get(f'{page}{student.id}').text
    assert '/user/avatar/' not in client.get(f'{page}{bob.id}').text

def test_administrators_remove_photos(client, student, admin, log_events, data_folder):
    """ Administrators see the photos in the users page and in the form of a user, where they
    remove one that is not appropriate """
    client.login(admin)
    assert '/user/avatar/' not in client.get('/admin/users').text
    client.login(student)
    choose(client, student)
    client.login(admin)
    assert url_of() in client.get('/admin/users').text
    form = f'/admin/users/{student.id}'
    assert url_of(size='large') in client.get(form).text
    fields = { 'fullname': 'Ann', 'roles': 'student', 'status': 'active' }
    client.post(form, data=fields)
    assert db_user('ann').avatar_guid
    client.post(form, data={ **fields, 'remove_avatar': 'y' })
    assert db_user('ann').avatar_guid is None and not avatar_files(data_folder)
    assert log_events('user_update')[-1]['data'] == { 'username': 'ann',
        'changes': { 'avatar': [True, False] } }
    assert 'remove_avatar' not in client.get(form).text

def test_deleting_a_user_deletes_their_photo(client, student, admin, data_folder):
    """ The photo goes with the folder of the user """
    client.login(student)
    choose(client, student)
    client.login(admin)
    client.post(f'/admin/users/{student.id}/delete')
    assert not (data_folder / 'user' / 'ann').exists()
