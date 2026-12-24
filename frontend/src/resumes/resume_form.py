""" The form of the résumé of a user (resumes/resume.py) in the Résumé tab of their preferences.
Its lists have a row per item, which static/js/user/resume-form.js adds and removes, and the rows
without any value are ignored. Everything is plain text, which the pages escape, and the websites
are https:// addresses """
import re
import unicodedata
import urllib.parse

import flask_wtf
import wtforms
from babel.dates import get_month_names
from flask_babel import get_locale, gettext, lazy_gettext, ngettext
from wtforms import validators

from forms import choices
from resumes.resume import FIELDS, SHOWN_COLUMNS, entry_order

# Most rows of each list, so a résumé does not take the disk nor the time of the server
MAX_CONTACTS = 5
MAX_ENTRIES = 20
MAX_PUBLICATIONS = 50
# Most characters of a phone, of a line (an email, a website, a title, an institution...), and of a
# text of several lines (the details of an entry, a reference...)
MAX_PHONE_LENGTH = 32
MAX_LINE_LENGTH = 200
MAX_TEXT_LENGTH = 2000
# Years of the dates of the entries
MIN_YEAR, MAX_YEAR = 1900, 2100
# A phone number as people write it, with its extension, e.g. +506 2511-0000 ext. 8000
PHONE_PATTERN = r'[+(]?[0-9][0-9 ().\-/]{2,}( *(ext\.?|x|#) *[0-9]{1,6})?\Z'
EMAIL_PATTERN = r'[^@\s]+@[^@\s]+\.[^@\s]+\Z'
# The name of the host of a website, with a dot at least, also in other alphabets. Its last part
# starts with a letter, so it is not an address of the network
HOST_PATTERN = re.compile(r'([^\W_]([\w-]*\w)?\.)+[^\W\d_]([\w-]*\w)?')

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

def month_choices() -> list:
    """ Return the options of a month, in the language of the user, without one at first """
    names = get_month_names('abbreviated', context='stand-alone', locale=get_locale())
    return choices([(0, '–'), *names.items()])

def line_field(label, *checks, length: int = MAX_LINE_LENGTH, **attributes) -> wtforms.StringField:
    """ Return a field of a line of text, with its other validators and its attributes """
    return wtforms.StringField(label, filters=[clean_line], render_kw=attributes,
        validators=[validators.Length(max=length), validators.Optional(), *checks])

def text_field(label, **attributes) -> wtforms.TextAreaField:
    """ Return a field of a text of several lines """
    # Browsers count each end of line as one character, as the filter leaves it
    return wtforms.TextAreaField(label, filters=[clean_text], validators=[
        validators.Length(max=MAX_TEXT_LENGTH)], render_kw=attributes)

def list_field(field, most: int) -> wtforms.FieldList:
    """ Return a list of the fields, with a row at least, which form-rows.js copies to add others,
    and one more than the most of them, so too many are an error instead of being lost """
    return wtforms.FieldList(field, min_entries=1, max_entries=most + 1)

class EntryForm(wtforms.Form):
    """ A row of a list of the résumé with dates: its start and its end, each one a year, and a
    month if the user remembers it """
    start_month = wtforms.SelectField(lazy_gettext('Start month'), coerce=int, default=0,
        choices=month_choices)
    start_year = wtforms.IntegerField(lazy_gettext('Start year'),
        validators=[validators.Optional()])
    end_month = wtforms.SelectField(lazy_gettext('End month'), coerce=int, default=0,
        choices=month_choices)
    end_year = wtforms.IntegerField(lazy_gettext('End year'), validators=[validators.Optional()])
    # The texts of the row, the required one first, and the error of a row without it
    TEXTS = ()
    REQUIRED = None

    def is_empty(self) -> bool:
        """ Return whether nobody wrote nor chose a value in the row, valid or not """
        texts = [getattr(self, name).data for name in self.TEXTS]
        years = [''.join(map(str, field.raw_data or [field.data or ''])).strip()
            for field in (self.start_year, self.end_year)]
        return not any((*texts, *years, self.start_month.data, self.end_month.data))

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields of a row that is not empty: its required text, its years, a year for
        each month, and that it does not end before it starts """
        if self.is_empty():
            return True
        super().validate(extra_validators)
        required = getattr(self, self.TEXTS[0])
        if not required.data:
            required.errors = [str(self.REQUIRED)]
        for year, month in ((self.start_year, self.start_month), (self.end_year, self.end_month)):
            if year.data is not None and not MIN_YEAR <= year.data <= MAX_YEAR:
                year.errors = [gettext('Write a year from %(first)s to %(last)s.', first=MIN_YEAR,
                    last=MAX_YEAR)]
            elif year.data is None and month.data and not year.errors:
                year.errors = [gettext('Write the year.')]
        if not self.errors and self.ends_before():
            self.end_year.errors = [gettext('The end must not be before the start.')]
        return not self.errors

    def ends_before(self) -> bool:
        """ Return whether the entry ends before it starts. Two dates in the same year are in order
        if one of them has no month """
        start, end = self.start_year.data, self.end_year.data
        if start is None or end is None or start != end:
            return start is not None and end is not None and end < start
        months = self.start_month.data, self.end_month.data
        return all(months) and months[1] < months[0]

    def values(self) -> dict:
        """ Return the valid entry as the content of the résumé has it, without empty values """
        return { name: field.data for name, field in self._fields.items() if field.data }

class EducationForm(EntryForm):
    """ A row of the formal education """
    title = line_field(lazy_gettext('Title'))
    institution = line_field(lazy_gettext('Institution'))
    details = text_field(lazy_gettext('Details'), rows=2)
    TEXTS = ('title', 'institution', 'details')
    REQUIRED = lazy_gettext('Write the title.')

class ExperienceForm(EntryForm):
    """ A row of the work experience """
    role = line_field(lazy_gettext('Role'))
    organization = line_field(lazy_gettext('Organization'))
    details = text_field(lazy_gettext('Details'), rows=2)
    TEXTS = ('role', 'organization', 'details')
    REQUIRED = lazy_gettext('Write the role.')

class ResumeForm(flask_wtf.FlaskForm):
    """ What the user writes in their résumé, with the names of FIELDS """
    phones = list_field(line_field(lazy_gettext('Phone'), validators.Regexp(PHONE_PATTERN,
        re.IGNORECASE, message=lazy_gettext('Write a phone number, e.g. +506 2511-0000')),
        length=MAX_PHONE_LENGTH, type='tel'), MAX_CONTACTS)
    emails = list_field(line_field(lazy_gettext('Email'), validators.Regexp(EMAIL_PATTERN,
        message=lazy_gettext('Write a valid email')), type='email'), MAX_CONTACTS)
    websites = list_field(line_field(lazy_gettext('Website'), check_website, type='url',
        placeholder='https://'), MAX_CONTACTS)
    address = text_field(lazy_gettext('Address'), rows=2)
    summary = text_field(lazy_gettext('Summary'), rows=4)
    education = list_field(wtforms.FormField(EducationForm), MAX_ENTRIES)
    experience = list_field(wtforms.FormField(ExperienceForm), MAX_ENTRIES)
    publications = list_field(text_field(lazy_gettext('Reference'), rows=2), MAX_PUBLICATIONS)
    others = text_field(lazy_gettext('Others'), rows=4)
    # The sections where the user was an assistant that the résumé shows, by the ids of their rows.
    # The controller applies only the ones of the user, so the others are not an error, e.g. one
    # that its professor removed meanwhile
    assistantships = wtforms.SelectMultipleField(lazy_gettext('Assistantships'), coerce=int,
        choices=[], validate_choice=False)
    # The lists of the form, with the most rows of each one
    LIMITS = { 'phones': MAX_CONTACTS, 'emails': MAX_CONTACTS, 'websites': MAX_CONTACTS,
        'education': MAX_ENTRIES, 'experience': MAX_ENTRIES, 'publications': MAX_PUBLICATIONS }

    @staticmethod
    def of_content(content: dict, shown_ids: list) -> 'ResumeForm':
        """ Return the form with the content of a résumé and the ids of the assistantships that it
        shows, not the form that a request sent """
        return ResumeForm(formdata=None, data={ **content, 'assistantships': shown_ids })

    def rows(self, name: str) -> list:
        """ Return the values of the rows of the list that are not empty, without repeated texts,
        and the entries with dates the newest first """
        entries = getattr(self, name).entries
        if name in ('education', 'experience'):
            return sorted((entry.form.values() for entry in entries
                if not entry.form.is_empty()), key=entry_order)
        return list(dict.fromkeys(entry.data for entry in entries if entry.data))

    def content(self) -> dict:
        """ Return the content of the résumé of the valid form, without empty fields """
        values = { name: self.rows(name) if name in self.LIMITS else getattr(self, name).data
            for name in FIELDS }
        return { name: value for name, value in values.items() if value }

    def validate(self, extra_validators=None) -> bool:
        """ Check the rows, and that they are not too many """
        valid = super().validate(extra_validators)
        for name, most in self.LIMITS.items():
            if len(self.rows(name)) > most:
                field = getattr(self, name)
                field.errors = [*field.errors, ngettext('Write at most %(num)d row.',
                    'Write at most %(num)d rows.', most)]
                valid = False
        return valid

class LinkForm(flask_wtf.FlaskForm):
    """ The public link of the résumé, below its form in the same tab: what its page shows, with
    the names of SHOWN_COLUMNS, and what the pressed button does with the link: save keeps it,
    change makes one, instead of the one that there was, if any, and disable removes it """
    shows_avatar = wtforms.BooleanField(lazy_gettext('Include my photo'))
    shows_contact = wtforms.BooleanField(lazy_gettext('Include my phones and address'))
    shows_record = wtforms.BooleanField(lazy_gettext('Include my academic record'))
    action = wtforms.StringField(validators=[validators.AnyOf(('save', 'change', 'disable'))])

    def shown(self) -> dict:
        """ Return the values of the boxes """
        return { name: getattr(self, name).data for name in SHOWN_COLUMNS }
