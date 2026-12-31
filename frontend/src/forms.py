""" Helpers of the forms of the frontend (WTForms) """
import re
import unicodedata
import urllib.parse

import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from db import is_id

# The name of the host of a website, with a dot at least, also in other alphabets. Its last part
# starts with a letter, so it is not an address of the network
HOST_PATTERN = re.compile(r'([^\W_]([\w-]*\w)?\.)+[^\W\d_]([\w-]*\w)?')
# Code of a campus: up to 2 digits (MIN_CAMPUS_CODE to MAX_CAMPUS_CODE), or empty for 00
CAMPUS_CODE_PATTERN = r'\s*[0-9]{0,2}\s*'

class CampusCodeField(wtforms.StringField):
    """ The code of the campus of a section or academic unit in a text field, with 2 digits, e.g.
    01: a number field would drop the zero at the left. An empty field is the code 0 """

    def __init__(self, label: str, **kwargs):
        # Optional() first: a request without the field must not reach the Regexp with an integer
        super().__init__(label, validators=[validators.Optional(),
            validators.Regexp(f'^{CAMPUS_CODE_PATTERN}$',
                message=lazy_gettext('Write a code of up to 2 digits, e.g. 11.'))],
            render_kw={ 'inputmode': 'numeric', 'pattern': CAMPUS_CODE_PATTERN, 'maxlength': 2,
                'placeholder': '11' }, **kwargs)

    def _value(self) -> str:
        """ The text of the field: as the user wrote it, or the code of a section that exists with
        2 digits """
        if self.raw_data:
            return self.raw_data[0]
        return f'{self.data:02d}' if isinstance(self.data, int) else self.data or ''

    def code(self) -> int:
        """ Return the code of the field as an integer, 0 if it is empty """
        if isinstance(self.data, int):
            return self.data
        return int((self.data or '').strip() or 0)

class IdsField(wtforms.Field):
    """ The ids of several rows of the database, in the order that the user chose them: a hidden
    field for each one, which a script adds and removes (static/js/chosen-field.js) """
    data = ()

    def process_formdata(self, valuelist: list):
        """ Read the ids of the request, none if it has no field. A text that is not the id of a row
        is the id 0, which no row has """
        self.data = [int(value) if value.isdecimal() and is_id(int(value[:20])) else 0
            for value in valuelist]

def fix_field(field: wtforms.Field):
    """ Make a field of a form read only: it takes the value of the object or of the data that the
    form was made with, whatever a request sends, also invalid ones, so it is not validated """
    # Never the value of the request nor its errors: a text that is not a number would fail int()
    # later
    field.data, field.raw_data, field.process_errors = field.object_data, [], []
    field.validators = []
    # The value may not be an option anymore, e.g. a currency of the settings
    field.validate_choice = False
    # A select and a checkbox have no read only state, so they are disabled (not sent)
    state = 'disabled' if isinstance(field, (wtforms.SelectField, wtforms.BooleanField)) \
        else 'readonly'
    field.render_kw = { **(field.render_kw or {}), state: True }
    # An example in an empty field that nobody fills would look like its value
    field.render_kw.pop('placeholder', None)

def choices(options) -> list:
    """ Return the options of a SelectField, RadioField, or SelectMultipleField from tuples of
    (value, label), e.g. the items of a dictionary of names, or of (value, label, attributes of the
    element). WTForms 3.4 removes the options given as tuples, so they are SelectChoice, which
    WTForms has since 3.3 """
    return [wtforms.SelectChoice(*option) for option in options]

def strip(text: str | None) -> str | None:
    """ Return the text without spaces at its ends, a filter of the texts of forms """
    return text.strip() if isinstance(text, str) else text

def none_if_empty(text: str | None) -> str | None:
    """ Return the text, or None for an empty one, a filter of optional names """
    return text or None

def clean_line(text: str | None) -> str:
    """ Return the text in a line, without the spaces at its ends nor control characters (e.g. the
    null one, which the database does not store), a filter of the fields """
    return ' '.join(clean_text(text).split())

def clean_text(text: str | None) -> str:
    """ Return the text of several lines without the spaces at its ends nor other control
    characters, and with the ends of line of the server, a filter of the fields """
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ')
    return ''.join(char for char in text
        if char == '\n' or unicodedata.category(char) != 'Cc').strip()

def is_website(url: str) -> bool:
    """ True if the text is an https:// address that other people may open: of a host with a name,
    without a user, a port, spaces, nor backslashes, which browsers read as other addresses """
    if not url.startswith('https://') or re.search(r'[\s\\<>"]', url):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ''
    except ValueError:
        return False
    return parts.netloc.lower() == host and bool(HOST_PATTERN.fullmatch(host))

def check_website(_form, field):
    """ Validator of a field that only takes the address of a website (is_website()) """
    if field.data and not is_website(field.data):
        raise validators.ValidationError(gettext('Write an address that starts with https://'))
