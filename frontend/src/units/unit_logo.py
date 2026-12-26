""" The logos of the academic units: rectangles that the pages show whole, never cropped. The logo
of a unit is one of these, whose URL logo_src() gives alike to the pages:

- An image in a server that the administrator allows in MEDIA_HOSTS (config.py), e.g. in the
  website of the institution, by its address (logo_url). Browsers get it from that server.
- A picture that somebody sent in the form of the unit, encoded again (pictures.py), in a file
  that its guid names (logo_guid), a new one for each picture:

    unit/<unit id>/<logo_guid>.avif

A unit without logo has the one of the nearest unit that contains it (logo_unit()). See "Logos of
the units" in design/readme.adoc """
import os
import re
import secrets
import shutil

import flask
from PIL import Image

from content.media_urls import MediaUrls
from db import db
from pictures import GUID_PATTERN, PICTURE_MAX_AGE, encode_picture, open_picture
from units.academic_unit import MAX_LOGO_URL_LENGTH, AcademicUnit

# Folder of DATA_FOLDER with a folder for each unit that has files
UNITS_FOLDER = 'unit'
# Pixels of the longest side of a logo, twice the largest one of the pages at least, for the screens
# with two pixels per CSS pixel. The script of the form reduces larger ones to it
# (static/js/admin/logo-field.js)
LOGO_SIDE = 512
# Opacity, from 0 to 255, of the pixels that are part of a logo. The ones of its margins have less
MIN_LOGO_OPACITY = 16
# Characters that the address of a logo may not have: spaces, the ones of control, the backslash,
# which browsers read as a slash, and the ones that URLs write encoded
LOGO_URL_FORBIDDEN = re.compile(r'[\s\x00-\x1f\x7f\\<>"]')

def make_logo(data: bytes) -> bytes:
    """ Return the logo made from the bytes of a picture, in AVIF, with its proportions and its
    transparency, without its transparent margins, reduced to LOGO_SIDE. Raise PictureError if it
    is too big or is not valid """
    picture = trim_margins(open_picture(data))
    picture.thumbnail((LOGO_SIDE, LOGO_SIDE), Image.Resampling.LANCZOS)
    # A new image has no metadata
    logo = Image.new('RGBA', picture.size)
    logo.paste(picture)
    return encode_picture(logo)

def trim_margins(picture: Image.Image) -> Image.Image:
    """ Return the RGBA picture without the transparent margins around it, which would make the logo
    look smaller than the others in the same place. An empty picture stays as it is """
    visible = picture.getchannel('A').point(lambda opacity: 255 * (opacity >= MIN_LOGO_OPACITY))
    box = visible.getbbox()
    return picture.crop(box) if box else picture

def unit_folder(unit_id: int) -> str:
    """ Return the path of the folder of the unit in DATA_FOLDER """
    return os.path.join(flask.current_app.config['DATA_FOLDER'], UNITS_FOLDER, str(unit_id))

def store_logo(unit_id: int, content: bytes) -> str:
    """ Write the file of a new logo of the unit (make_logo()) and return its guid, which the
    database does not have yet. Raise OSError if it cannot be written """
    logo_guid = secrets.token_hex(16)
    os.makedirs(unit_folder(unit_id), exist_ok=True)
    try:
        with open(logo_path(unit_id, logo_guid), 'wb') as file:
            file.write(content)
    except OSError:
        delete_logo(unit_id, logo_guid)
        raise
    return logo_guid

def logo_path(unit_id: int, logo_guid: str) -> str:
    """ Return the path of the file of a logo of the unit """
    return os.path.join(unit_folder(unit_id), f'{logo_guid}.avif')

def delete_logo(unit_id: int, logo_guid: str | None):
    """ Delete the file of a logo of the unit that the database no longer has, if any. A file that
    cannot be deleted is logged """
    try:
        if logo_guid:
            os.remove(logo_path(unit_id, logo_guid))
    except FileNotFoundError:
        pass
    except OSError:
        flask.current_app.logger.exception('could not delete a logo of the unit %d', unit_id)

def delete_unit_folders(unit_ids):
    """ Delete the folders of the units, which the database no longer has. One that cannot be
    deleted is logged """
    for unit_id in unit_ids:
        try:
            shutil.rmtree(unit_folder(unit_id))
        except FileNotFoundError:
            pass
        except OSError:
            flask.current_app.logger.exception('could not delete the folder of the unit %d',
                unit_id)

def is_logo_url(url: str) -> bool:
    """ True if the text is the address of an image that the pages may show: of a server of
    MEDIA_HOSTS, the ones that the CSP allows """
    return (len(url) <= MAX_LOGO_URL_LENGTH and not LOGO_URL_FORBIDDEN.search(url)
        and MediaUrls(flask.current_app.config['MEDIA_HOSTS']).is_allowed(url))

def logo_src(unit: AcademicUnit | None) -> str | None:
    """ Return the URL of the image of the logo of the unit, or None if it has none, or if the
    administrator does not allow its server anymore. A global of the templates """
    if unit is None:
        return None
    if unit.logo_guid:
        return flask.url_for('get_unit_logo', logo_guid=unit.logo_guid)
    return unit.logo_url if unit.logo_url and is_logo_url(unit.logo_url) else None

def logo_unit(unit: AcademicUnit | None) -> AcademicUnit | None:
    """ Return the unit whose logo represents the given one: itself, or else the nearest one with
    a logo that contains it, or None. A global of the templates """
    path = unit.path() if unit else []
    return next((place for place in reversed(path) if logo_src(place)), None)

def send_logo(logo_guid: str):
    """ Send the logo of the guid to a logged user. Visitors get 404, as for a logo that does not
    exist """
    unit_id = None
    if flask.session.get('user') and GUID_PATTERN.fullmatch(logo_guid):
        unit_id = db.session.scalar(db.select(AcademicUnit.id).filter_by(logo_guid=logo_guid))
    if unit_id is None:
        flask.abort(404)
    response = flask.send_from_directory(unit_folder(unit_id), f'{logo_guid}.avif',
        mimetype='image/avif', max_age=PICTURE_MAX_AGE)
    # Only the browser that asked for it keeps it, never a proxy
    response.cache_control.public = None
    response.cache_control.private = True
    return response
