""" The avatars of the users: the photo that each one may choose in their preferences, so professors
recognize their students. It is square, in AVIF, in two sizes, in the folder of the user:

    user/<username>/avatar/<avatar_guid>-large.avif    # 512x512, for the page of a student
    user/<username>/avatar/<avatar_guid>-small.avif    # 128x128, for tables and the header

The guid of the avatar (avatar_guid of users) changes with each photo, and it is its URL too, so
browsers keep an avatar without asking for it again, and nobody walks the ids of the users to
collect their photos. The pictures that browsers send are untrusted: they are bounded before they
are decoded, and encoded again, so an avatar has neither the metadata of its photo, e.g. the place
where it was taken, nor anything else hidden in its file. See "Avatars" in design/readme.adoc """
import io
import os
import re
import secrets

import flask
from PIL import Image, ImageOps

from repos.git_repo import AVATAR_FOLDER, user_folder

# Pixels of the side of each size of the avatars, twice the largest size of the pages at least, for
# the screens with two pixels per CSS pixel
AVATAR_SIZES = { 'large': 512, 'small': 128 }
# Formats of the pictures that the server reads, by their names in Pillow. The script of the
# preferences sends JPEG, whatever the format of the photo (static/js/user/avatar-editor.js)
PICTURE_FORMATS = ('JPEG', 'PNG', 'WEBP', 'AVIF')
# Bytes of a picture, and pixels of its longest side. The script of the preferences sends smaller
# ones. A decoded picture takes 4 bytes per pixel, 4 MiB at most
MAX_PICTURE_BYTES = 2**20
MAX_PICTURE_SIDE = 1024
# Quality of the avatars, from 0 to 100: a photo takes about 20 KiB (large) and 3 KiB (small)
AVATAR_QUALITY = 60
# The guid of an avatar, as store_avatar() makes it
GUID_PATTERN = re.compile(r'[0-9a-f]{32}')
# Seconds that browsers may keep an avatar without asking for it again
AVATAR_MAX_AGE = 24 * 60 * 60

class PictureError(ValueError):
    """ A picture that cannot be an avatar. Its message is the reason: too_big or invalid """

def make_avatar(data: bytes) -> dict:
    """ Return the avatar made from the bytes of a picture, as the AVIF file of each size ({size:
    bytes}): its center square, over white if it is transparent. Raise PictureError if the picture
    is too big or is not valid """
    if len(data) > MAX_PICTURE_BYTES:
        raise PictureError('too_big')
    try:
        # open() only reads the header, so a small file with a huge picture is not decoded
        with Image.open(io.BytesIO(data), formats=PICTURE_FORMATS) as picture:
            if max(picture.size) > MAX_PICTURE_SIDE:
                raise PictureError('too_big')
            # Cameras store the photo as their sensor sees it, and its rotation in the metadata
            layers = ImageOps.exif_transpose(picture).convert('RGBA')
    except (PictureError, Image.DecompressionBombError) as error:
        raise PictureError('too_big') from error
    # Broken files raise errors of many types (OSError, SyntaxError, RuntimeError...)
    except Exception as error: # pylint: disable=broad-exception-caught
        raise PictureError('invalid') from error
    # A new image has no metadata, which save() would write in the avatar
    photo = Image.new('RGB', layers.size, 'white')
    photo.paste(layers, mask=layers.getchannel('A'))
    return { size: encode_avatar(photo, side) for size, side in AVATAR_SIZES.items() }

def encode_avatar(photo: Image.Image, side: int) -> bytes:
    """ Return the center square of the photo in AVIF, with the given pixels per side. It uses one
    thread, so a request does not take every core of the server """
    file = io.BytesIO()
    square = ImageOps.fit(photo, (side, side), Image.Resampling.LANCZOS)
    square.save(file, 'AVIF', quality=AVATAR_QUALITY, max_threads=1)
    return file.getvalue()

def avatar_path(username: str, avatar_guid: str, size: str) -> str:
    """ Return the path of the avatar of the user in the given size """
    return os.path.join(user_folder(username), AVATAR_FOLDER, f'{avatar_guid}-{size}.avif')

def store_avatar(username: str, files: dict) -> str:
    """ Write the files of a new avatar of the user (make_avatar()) and return its guid, which the
    database does not have yet. Raise OSError if they cannot be written """
    avatar_guid = secrets.token_hex(16)
    os.makedirs(os.path.join(user_folder(username), AVATAR_FOLDER), exist_ok=True)
    try:
        for size, content in files.items():
            with open(avatar_path(username, avatar_guid, size), 'wb') as file:
                file.write(content)
    except OSError:
        delete_avatar(username, avatar_guid)
        raise
    return avatar_guid

def delete_avatar(username: str, avatar_guid: str | None):
    """ Delete the files of an avatar of the user that the database no longer has, if any. A file
    that cannot be deleted is logged, and it goes with the folder of the user """
    for size in AVATAR_SIZES if avatar_guid else ():
        try:
            os.remove(avatar_path(username, avatar_guid, size))
        except FileNotFoundError:
            pass
        except OSError:
            flask.current_app.logger.exception('could not delete an avatar of %s', username)

def avatar_url(avatar_guid: str | None, size: str) -> str | None:
    """ Return the URL of the avatar of the guid in the given size, or None without avatar """
    return avatar_guid and flask.url_for('get_avatar', avatar_guid=avatar_guid, size=size)

def send_avatar(username: str, avatar_guid: str, size: str, max_age: int = AVATAR_MAX_AGE):
    """ Send the avatar of the user in the given size, or answer 404 if its file is missing. Only
    the browser of the user who asked for it may keep it, never a proxy, for max_age seconds """
    folder, name = os.path.split(avatar_path(username, avatar_guid, size))
    response = flask.send_from_directory(folder, name, mimetype='image/avif',
        max_age=max_age)
    response.cache_control.public = None
    response.cache_control.private = True
    return response
