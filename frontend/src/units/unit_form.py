""" The form of an academic unit (units/unit_controller.py): its name, the type of an institution,
its code, the prefixes of its courses, its campus, the unit that contains it, the user who heads it,
its website, its logo, a picture sent with the form or the address of an image in a server of
MEDIA_HOSTS (units/unit_logo.py), the domains of the emails of an institution
(units/institution_domain.py), and whether it lets coordinators see grades """
import re

import flask
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from flask_wtf.file import FileField
from wtforms import validators

from forms import (CampusCodeField, check_website, choices, clean_line, fix_field,
    none_if_empty)
from pictures import MAX_PICTURE_BYTES, MAX_PICTURE_SIDE, PictureError
from units.academic_unit import (INSTITUTION_TYPES, MAX_ACRONYM_LENGTH, MAX_CAMPUS_LENGTH,
    MAX_LEVELS, MAX_LOGO_URL_LENGTH, MAX_NAME_LENGTH, MAX_PREFIX_LENGTH, MAX_PREFIXES,
    MAX_UNIT_CODE_LENGTH, MAX_UNITS, MAX_WEBSITE_LENGTH, MIN_PREFIX_LENGTH, AcademicUnit,
    code_units, has_same_name, prefix_units, unit_tree)
from units.head_search import find_head
from units.institution_domain import DomainsField
from units.unit_access import UnitAccess
from units.unit_logo import is_logo_url, make_logo
from users import MAX_USERNAME_LENGTH, User

# The fields of an institution that its head does not change (UnitAccess.manages())
IDENTITY_FIELDS = frozenset(('name', 'acronym', 'institution_type', 'head', 'email_domains'))
# The fields that the units inside an institution do not have
INSTITUTION_FIELDS = ('institution_type', 'email_domains', 'coordinators_see_grades')

def logo_url_error() -> str:
    """ Return why an address is not the one of a logo, with the servers that the administrator
    allows (is_logo_url()) """
    hosts = flask.current_app.config['MEDIA_HOSTS']
    if not hosts:
        return gettext('No server of images is allowed: send the picture, or name the server in'
            ' MEDIA_HOSTS of config.py.')
    return gettext('Write the address of an image that starts with https:// and is in one of these'
        ' servers: %(hosts)s', hosts=', '.join(hosts))

def institution_of(unit: AcademicUnit) -> AcademicUnit | None:
    """ Return the institution of the unit, which may be a new one that is not stored yet, or None
    for a new institution, which has no units """
    place = unit if unit.id else AcademicUnit.find(unit.parent_id)
    return place.institution() if place else None

class InstitutionTypeField(wtforms.SelectField):
    """ The type of an institution, required, without any chosen in a new one """

    def __init__(self, **kwargs):
        super().__init__(lazy_gettext('Type'), validators=[validators.InputRequired()],
            choices=choices([('', lazy_gettext('Choose one')), *INSTITUTION_TYPES.items()]),
            **kwargs)

class PrefixesField(wtforms.StringField):
    """ The prefixes of the codes of courses, a list in upper case, written with commas or spaces
    between them """
    # The list, or None if the request has no such field and the unit is new
    data = None

    def _value(self) -> str:
        return ', '.join(self.data or ())

    def process_formdata(self, valuelist: list):
        """ Take the prefixes of the text, each one once """
        if valuelist:
            self.data = list(dict.fromkeys(re.findall(r'[^\s,;]+', valuelist[0].upper())))

class InstitutionForm(flask_wtf.FlaskForm):
    """ What identifies an institution, which a professor also writes to ask for one
    (units/request_form.py). Sizes are the ones of the columns """
    name = wtforms.StringField(lazy_gettext('Name'), filters=[clean_line],
        validators=[validators.DataRequired(), validators.Length(max=MAX_NAME_LENGTH)])
    acronym = wtforms.StringField(lazy_gettext('Acronym'), filters=[clean_line, none_if_empty],
        validators=[validators.Optional(), validators.Length(max=MAX_ACRONYM_LENGTH)])
    institution_type = InstitutionTypeField()
    website = wtforms.StringField(lazy_gettext('Website'), filters=[clean_line, none_if_empty],
        validators=[validators.Optional(), validators.Length(max=MAX_WEBSITE_LENGTH),
            check_website])

    def check_name(self, unit: AcademicUnit):
        """ Add an error to the form if another unit in the place of the given one has the name """
        parent_id = self['parent_id'].data if 'parent_id' in self else unit.parent_id
        if has_same_name(self.name.data, parent_id, unit.id):
            self.name.errors.append(gettext('Another institution has this name.')
                if parent_id is None else gettext('Another unit has this name in the same place.'))

class UnitForm(InstitutionForm):
    """ The data of a unit. The form of a unit inside an institution does not have the fields that
    only the institutions have (remove_institution_fields()) """
    code = wtforms.StringField(lazy_gettext('Code'), filters=[clean_line, none_if_empty],
        validators=[validators.Optional(), validators.Length(max=MAX_UNIT_CODE_LENGTH)])
    course_prefixes = PrefixesField(lazy_gettext('Course prefixes'))
    # The example of the campus is a name, not translated
    campus = wtforms.StringField(lazy_gettext('Campus'), filters=[clean_line],
        validators=[validators.Length(max=MAX_CAMPUS_LENGTH)],
        render_kw={'placeholder': 'Sede Rodrigo Facio'})
    campus_code = CampusCodeField(lazy_gettext('Campus code'))
    # Where the unit is. Only in the form of a unit that exists and is not an institution
    parent_id = wtforms.SelectField(lazy_gettext('Inside'), coerce=int, choices=[])
    # The username or the email of a user, not a list: there may be thousands of them
    head = wtforms.StringField(lazy_gettext('Head'), filters=[clean_line],
        validators=[validators.Length(max=MAX_USERNAME_LENGTH)])
    # The logo: a new picture, the address of an image, or the box that removes the picture sent
    logo = FileField(lazy_gettext('Choose a picture'))
    logo_url = wtforms.StringField(lazy_gettext('Address of the logo'),
        filters=[clean_line, none_if_empty], validators=[validators.Optional(),
            validators.Length(max=MAX_LOGO_URL_LENGTH)])
    remove_logo = wtforms.BooleanField(lazy_gettext('Remove the logo'))
    email_domains = DomainsField()
    coordinators_see_grades = wtforms.BooleanField(lazy_gettext('Who coordinates a course may see'
        ' the grades of the sections that others teach'))
    save = wtforms.SubmitField(lazy_gettext('Save'))
    # The names of the fields that the user does not change
    fixed = frozenset()

    def remove_institution_fields(self):
        """ Take out the fields that the units inside an institution do not have """
        for name in INSTITUTION_FIELDS:
            del self[name]

    def fix_identity(self):
        """ Make read only what tells an institution from the others, and who heads it: only
        administrators change them, not its head """
        self.fixed = IDENTITY_FIELDS
        for name in self.fixed:
            fix_field(self[name])

    def check_room(self, parent: AcademicUnit | None) -> bool:
        """ Return whether the institution of the parent may have a new unit there, or else add
        the error to the form. A new institution always may """
        if parent is None:
            return True
        if len(parent.path()) >= MAX_LEVELS:
            self.name.errors.append(gettext('The units of an institution have at most %(levels)d'
                ' levels.', levels=MAX_LEVELS))
            return False
        if len(unit_tree(parent.institution())) >= MAX_UNITS:
            self.name.errors.append(gettext('An institution has at most %(count)d units.',
                count=MAX_UNITS))
            return False
        return True

    def validate_course_prefixes(self, field: PrefixesField):
        """ Check that each prefix has only letters, and that they are not too many. WTForms calls
        it """
        prefixes = field.data or []
        if len(prefixes) > MAX_PREFIXES:
            raise validators.ValidationError(gettext('A unit has at most %(count)d prefixes.',
                count=MAX_PREFIXES))
        if any(not prefix.isalpha() or not MIN_PREFIX_LENGTH <= len(prefix) <= MAX_PREFIX_LENGTH
                for prefix in prefixes):
            raise validators.ValidationError(gettext('Each prefix has from %(min)d to %(max)d'
                ' letters. Write a comma between them.', min=MIN_PREFIX_LENGTH,
                max=MAX_PREFIX_LENGTH))

    def check_prefixes(self, unit: AcademicUnit):
        """ Add an error to the form if another unit of the institution has any of the prefixes,
        since they tell the unit that teaches a course """
        institution = institution_of(unit)
        taken = prefix_units(institution) if institution else {}
        for prefix in self.course_prefixes.data or []:
            other = taken.get(prefix, unit)
            if other is not unit:
                self.course_prefixes.errors.append(gettext('The prefix %(prefix)s is the one of'
                    ' %(unit)s.', prefix=prefix, unit=other.full_name()))

    def check_code(self, unit: AcademicUnit):
        """ Add an error to the form if another unit of the institution has the code, without regard
        to case """
        institution, code = institution_of(unit), self.code.data
        other = code_units(institution).get(code.lower(), unit) if institution and code else unit
        if other is not unit:
            self.code.errors.append(gettext('The code %(code)s is the one of %(unit)s.', code=code,
                unit=other.full_name()))

    def chosen_head(self, unit: AcademicUnit, access: UnitAccess) -> User | None:
        """ Return the user of the head field, or None if it is empty or the user of the access may
        not choose them (find_head()). The head that the unit has stays, also while their account
        is suspended """
        text = self.head.data
        if unit.head and text == unit.head.username:
            return unit.head
        return find_head(text, access) if text else None

    def read_head(self, unit: AcademicUnit, access: UnitAccess) -> User | None:
        """ Return the user of the head field (chosen_head()), with an error in it if there is no
        such user """
        head = self.chosen_head(unit, access)
        if self.head.data and head is None:
            self.head.errors.append(gettext('No registered user has this username nor email. A'
                ' person without an account must log in to VygOJ first.'))
        return head

    def read_logo(self, unit: AcademicUnit) -> bytes | None:
        """ Return the logo made from the picture of the form (make_logo()), or None without
        picture, or with an error in its field if it is not valid. The address of the logo is
        checked too: the one that the unit has gives way to a new picture, but not a new one """
        is_new = self.logo_url.data is not None and self.logo_url.data != unit.logo_url
        if is_new and not is_logo_url(self.logo_url.data):
            self.logo_url.errors.append(logo_url_error())
        if not self.logo.data:
            return None
        if is_new:
            self.logo_url.errors.append(gettext('Choose a picture or write an address, not both.'))
            return None
        try:
            # A larger picture is not read whole
            return make_logo(self.logo.data.read(MAX_PICTURE_BYTES + 1))
        except PictureError as error:
            self.logo.errors.append(gettext('The picture is too big: up to 1 MiB and %(side)d '
                'pixels per side', side=MAX_PICTURE_SIDE) if str(error) == 'too_big'
                else gettext('The file is not a valid JPEG, PNG, WebP, or AVIF picture'))
            return None
