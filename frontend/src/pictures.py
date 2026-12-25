""" The pictures that browsers send: the avatars of the users (avatars.py) and the logos of the
academic units (units/unit_logo.py). They are untrusted: they are bounded before they are decoded,
and encoded again in AVIF, so the files that the server keeps have neither the metadata of the
picture nor anything else hidden in it. Never store the bytes that a browser sent """
import io
import re

from PIL import Image, ImageOps

# Formats of the pictures that the server reads, by their names in Pillow
PICTURE_FORMATS = ('JPEG', 'PNG', 'WEBP', 'AVIF')
# Bytes of a picture, and pixels of its longest side. The scripts of the pages send smaller ones.
# A decoded picture takes 4 bytes per pixel, 4 MiB at most
MAX_PICTURE_BYTES = 2**20
MAX_PICTURE_SIDE = 1024
# Quality of the stored pictures, from 0 to 100
PICTURE_QUALITY = 60
# The random guid of a stored picture (secrets.token_hex(16)), which names its files and its URL
GUID_PATTERN = re.compile(r'[0-9a-f]{32}')
# Seconds that browsers may keep a picture without asking for it again: a new one has a new URL
PICTURE_MAX_AGE = 24 * 60 * 60

class PictureError(ValueError):
    """ A picture that cannot be used. Its message is the reason: too_big or invalid """

def open_picture(data: bytes) -> Image.Image:
    """ Return the picture of the bytes that a browser sent, as RGBA, with the orientation of its
    metadata applied. Raise PictureError if it is too big or is not valid """
    if len(data) > MAX_PICTURE_BYTES:
        raise PictureError('too_big')
    try:
        # open() only reads the header, so a small file with a huge picture is not decoded
        with Image.open(io.BytesIO(data), formats=PICTURE_FORMATS) as picture:
            if max(picture.size) > MAX_PICTURE_SIDE:
                raise PictureError('too_big')
            # Cameras store the photo as their sensor sees it, and its rotation in the metadata
            return ImageOps.exif_transpose(picture).convert('RGBA')
    except (PictureError, Image.DecompressionBombError) as error:
        raise PictureError('too_big') from error
    # Broken files raise errors of many types (OSError, SyntaxError, RuntimeError...)
    except Exception as error: # pylint: disable=broad-exception-caught
        raise PictureError('invalid') from error

def encode_picture(picture: Image.Image) -> bytes:
    """ Return the picture in AVIF. It must be a new image, without metadata, which save() would
    write. It uses one thread, so a request does not take every core of the server """
    file = io.BytesIO()
    picture.save(file, 'AVIF', quality=PICTURE_QUALITY, max_threads=1)
    return file.getvalue()
