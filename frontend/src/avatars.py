""" The avatars of the users: the photo that each one may choose in their preferences, so professors
recognize their students. It is square, in AVIF, in two sizes, in the folder of the user:

    user/<username>/avatar/<avatar_guid>-large.avif    # 512x512, for the page of a student
    user/<username>/avatar/<avatar_guid>-small.avif    # 128x128, for tables and the header

The guid of the avatar (avatar_guid of users) changes with each photo, and it is its URL too, so
browsers keep an avatar without asking for it again, and nobody walks the ids of the users to
collect their photos. The pictures that browsers send are untrusted: they are encoded again
(pictures.py), so an avatar has neither the metadata of its photo, e.g. the place where it was
taken, nor anything else hidden in its file. See "Avatars" in design/readme.adoc """
import os
import secrets

import flask
from PIL import Image, ImageOps

from pictures import PICTURE_MAX_AGE, encode_picture, open_picture
from repos.git_repo import AVATAR_FOLDER, user_folder

# Pixels of the side of each size of the avatars, twice the largest size of the pages at least, for
# the screens with two pixels per CSS pixel. A photo takes about 20 KiB (large) and 3 KiB (small)
AVATAR_SIZES = { 'large': 512, 'small': 128 }

def make_avatar(data: bytes) -> dict:
    """ Return the avatar made from the bytes of a picture, as the AVIF file of each size ({size:
    bytes}): its center square, over white if it is transparent. Raise PictureError if the picture
    is too big or is not valid """
    layers = open_picture(data)
    # A new image has no metadata, which save() would write in the avatar
    photo = Image.new('RGB', layers.size, 'white')
    photo.paste(layers, mask=layers.getchannel('A'))
    return { size: encode_picture(ImageOps.fit(photo, (side, side), Image.Resampling.LANCZOS))
        for size, side in AVATAR_SIZES.items() }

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

def send_avatar(username: str, avatar_guid: str, size: str, max_age: int = PICTURE_MAX_AGE):
    """ Send the avatar of the user in the given size, or answer 404 if its file is missing. Only
    the browser of the user who asked for it may keep it, never a proxy, for max_age seconds """
    folder, name = os.path.split(avatar_path(username, avatar_guid, size))
    response = flask.send_from_directory(folder, name, mimetype='image/avif',
        max_age=max_age)
    response.cache_control.public = None
    response.cache_control.private = True
    return response
