""" The form of a section of a course (courses/course_section.py): the one of a new section, or the
settings of one that exists, some of which nobody changes, the unit that offers the section decides,
or only who coordinates its course changes (courses/section_team.py). See "Sections" in
design/readme.adoc """
import datetime

import flask
import flask_wtf
import wtforms
from flask import current_app as app
from flask_babel import gettext, lazy_gettext, ngettext
from wtforms import validators

from courses.course_section import (DURATION_WEEKS, DURATIONS, INDEFINITE, MAX_COST, MAX_NUMBER,
    MAX_WEEKS, MAX_YEAR, MIN_NUMBER, MIN_WEEKS, MIN_YEAR, MODALITIES, NO_YEAR,
    SECTION_CODE_FIELDS, SECTION_FIELDS, TERMS, CourseSection, section_numbers)
from courses.offered_section import UNIT_FIELDS
from courses.section_repository import available_courses, repo_label
from courses.section_roster import has_student_work
from courses.section_team import SectionTeam
from courses.section_unit import MAX_SECTION_UNITS
from forms import CampusCodeField, IdsField, choices
from units.academic_unit import MAX_CAMPUS_LENGTH, AcademicUnit, institutions
from users import MAX_PASSWORD_LENGTH

# Numbers of the sections that the form of a new section offers at once, with up to 3 digits and
# separated by spaces, e.g. 003 005 006, and the most of them in a form
NUMBERS_PATTERN = r'\s*[0-9]{1,3}( +[0-9]{1,3})*\s*'
MAX_NUMBERS = 20
# Number of the section in the form of a section that exists
NUMBER_PATTERN = r'\s*[0-9]{1,3}\s*'
# Fields of the form that the unit decides in a section of its offers (UNIT_FIELDS)
OFFERED_FIELDS = tuple(name for name in SECTION_FIELDS if name in UNIT_FIELDS
    and name != 'currency')

class SectionNumbersField(wtforms.StringField):
    """ The numbers of the sections in a text field, with 3 digits, e.g. 001: a number field would
    drop the zeros at the left. The form of a new section takes several numbers to offer several
    sections at once, e.g. 003 005 006, and the one of a section that exists takes one """

    def _value(self) -> str:
        """ The text of the field: as the user wrote it, or the number of a section that exists
        with 3 digits """
        if self.raw_data:
            return self.raw_data[0]
        return f'{self.data:03d}' if isinstance(self.data, int) else self.data or ''

    def numbers(self) -> list:
        """ Return the numbers of the field, as integers """
        if isinstance(self.data, int):
            return [self.data]
        return [int(text) for text in (self.data or '').split()]

class UnitsField(IdsField):
    """ The ids of the academic units that offer a section, which section-units.js adds and
    removes """

    def units(self) -> list:
        """ Return the units of the ids, for the page, without the ones that do not exist, e.g.
        because an administrator deleted them """
        units = [AcademicUnit.find(unit_id) for unit_id in (self.data or ())[:MAX_SECTION_UNITS]]
        return [unit for unit in units if unit is not None]

def padded_numbers(numbers: list) -> str:
    """ Return the numbers of sections with 3 digits, separated by spaces, e.g. 003 005 """
    return ' '.join(f'{number:03d}' for number in numbers)

class SectionForm(flask_wtf.FlaskForm):
    """ The data of a section that its professor fills when they offer a course or edit the
    section. Sizes and ranges are the ones of the columns. The year and the campus code are
    optional (0 without them). The form has the stored password, which its professor sees and
    changes, and an empty field removes it, so the pages with the form are not stored (NO_STORE)
    """
    duration = wtforms.SelectField(lazy_gettext('Duration'),
        validators=[validators.InputRequired()], default='semester',
        choices=choices(DURATIONS.items()))
    weeks = wtforms.IntegerField(lazy_gettext('Weeks'),
        validators=[validators.Optional(), validators.NumberRange(MIN_WEEKS, MAX_WEEKS)])
    year = wtforms.IntegerField(lazy_gettext('Year'),
        validators=[validators.Optional(), validators.NumberRange(MIN_YEAR, MAX_YEAR)])
    term = wtforms.SelectField(lazy_gettext('Term'),
        choices=choices([('', lazy_gettext('No term')), *((term, term) for term in TERMS)]))
    start_date = wtforms.DateField(lazy_gettext('Start date'),
        validators=[validators.InputRequired()])
    end_date = wtforms.DateField(lazy_gettext('End date'), validators=[validators.Optional()])
    archive_date = wtforms.DateField(lazy_gettext('Archive date'),
        validators=[validators.Optional()])
    # The institution of the section, whose calendar section.js uses, and its units that offer it,
    # from the ones of the administrators and the heads of the units
    institution_id = wtforms.SelectField(lazy_gettext('Institution'), choices=[],
        coerce=lambda value: int(value) if value else None)
    unit_ids = UnitsField(lazy_gettext('Academic units'))
    # The example of the campus is a name, not translated
    campus = wtforms.StringField(lazy_gettext('Campus'),
        validators=[validators.Length(max=MAX_CAMPUS_LENGTH)],
        render_kw={'placeholder': 'Sede Rodrigo Facio'})
    campus_code = CampusCodeField(lazy_gettext('Campus code'))
    number = SectionNumbersField(lazy_gettext('Section numbers'), default='001',
        validators=[validators.InputRequired(), validators.Regexp(f'^{NUMBERS_PATTERN}$',
            message=lazy_gettext('Write numbers of up to 3 digits separated by spaces, e.g. 003'
                ' 005 006.'))],
        render_kw={'inputmode': 'numeric', 'pattern': NUMBERS_PATTERN,
            'maxlength': MAX_NUMBERS * 4})
    modality = wtforms.SelectField(lazy_gettext('Modality of study'),
        validators=[validators.InputRequired()], default='regular',
        choices=choices((value, names[1]) for value, names in MODALITIES.items()))
    self_enroll = wtforms.BooleanField(lazy_gettext('Self-enrollment'), default=True)
    # The database does not store null characters in texts
    password = wtforms.PasswordField(lazy_gettext('Enrollment password'),
        validators=[validators.Length(max=MAX_PASSWORD_LENGTH), validators.Regexp(r'[^\0]*\Z',
            message=lazy_gettext('The enrollment password is not valid.'))],
        widget=wtforms.widgets.PasswordInput(hide_value=False))
    manual_enroll = wtforms.BooleanField(lazy_gettext('Manual enrollment by the professor'))
    # The course of the repo that the section shows (RepoCourse), only in the form of a section that
    # exists (choose_repo())
    course_id = wtforms.SelectField(lazy_gettext('Repository'), choices=[],
        coerce=lambda value: int(value) if value else None)
    # Whether the other sections of the team with the same period change it too, only for who
    # coordinates the course (edit_team())
    share_period = wtforms.BooleanField(default=True)
    cost = wtforms.DecimalField(lazy_gettext('Cost'), places=2, default=0,
        validators=[validators.InputRequired(), validators.NumberRange(0, MAX_COST)])
    currency = wtforms.SelectField(lazy_gettext('Currency'), choices=[],
        validators=[validators.InputRequired()])
    save = wtforms.SubmitField(lazy_gettext('Save'))

    def __init__(self, *args, **kwargs):
        # False for the form shown beside the form of the assessment scheme that was sent
        # (formdata=None), which is not the one sent
        self.bound = kwargs.get('formdata', True) is not None
        super().__init__(*args, **kwargs)
        # The currencies are a setting of the server, read in the request
        self.currency.choices = choices((code, code) for code in app.config['SECTION_CURRENCIES'])
        self.institution_id.choices = choices([('', gettext('(No institution)')),
            *((str(unit.id), unit.full_name()) for unit in institutions())])
        # True in the form of a section that exists, which has one number
        self.single = False
        # Whether the study plans tell who enrolls by themselves in the section, which has neither
        # self-enrollment nor password (enrolls_by_plan)
        self.by_plan = False
        # The names of the fields that cannot change, and whether that is because the section has
        # students, whose solutions its code names
        self.fixed = set()
        self.locked = False
        # The team of the section (SectionTeam), and whether the user only sees the settings, but
        # for the password, because somebody else coordinates the course
        self.team = None
        self.read_only = False
        if not self.is_submitted():
            if self.year.data is None:
                self.year.data = datetime.date.today().year
            if self.weeks.data is None:
                self.weeks.data = DURATION_WEEKS.get(self.duration.data)

    def is_submitted(self) -> bool:
        """ Return whether this form was sent, not the form of the assessment scheme """
        return self.bound and super().is_submitted()

    @staticmethod
    def of_team(team: SectionTeam, sent: bool = True) -> 'SectionForm':
        """ Return the form of the section of the team, which exists, with its values, or the ones
        of the request if it was sent (not for the forms of the other tabs), and what the logged
        user may change in it: neither its code, if it has students, or work of the ones who were
        withdrawn, nor what its unit decides in an offer, nor the settings of a course that
        somebody else coordinates """
        section = team.section
        form = SectionForm(obj=section, **({} if sent else { 'formdata': None }))
        form.edit_one(has_student_work(section), offered=section.offer_id is not None)
        form.choose_repo(section, available_courses(section, team.user_id)
            if team.may_configure else [section.course] if section.course else [])
        form.edit_team(team)
        return form

    def edit_one(self, locked: bool, offered: bool = False):
        """ Make the form edit a section that exists, with one number. If it is locked (the
        section has students), the fields of the code of the section are read only, and if it is
        offered by a unit in one of its offers, the ones that the unit decides """
        self.single = True
        self.locked = locked
        self.number.label.text = gettext('Section number')
        self.number.render_kw = { **self.number.render_kw, 'pattern': NUMBER_PATTERN,
            'maxlength': 3 }
        self.fix(set(SECTION_CODE_FIELDS if locked else ()) | set(
            OFFERED_FIELDS if offered else ()))
        # A section without year shows an empty field
        if self.year.data == NO_YEAR and ('year' in self.fixed or not self.is_submitted()):
            self.year.data = None

    def edit_team(self, team: SectionTeam):
        """ Make the form edit the settings that the section shares with its team: all of them are
        read only for its professors if somebody else coordinates the course, but its password,
        which only they see, or the coordinator if the section has no professors. The coordinator
        chooses whether the sections with the same period change it too. Nobody changes the
        self-enrollment of a section whose students enroll by their study plans """
        self.team, self.read_only = team, not team.may_configure
        self.by_plan = team.section.enrolls_by_plan
        if self.by_plan:
            self.fix({ 'self_enroll' })
        if self.read_only:
            self.fix({ *SECTION_FIELDS, 'course_id' } - self.fixed)
        if not team.sees_password:
            del self.password
        same_period = team.in_same_period() if team.coordinates else []
        if same_period:
            self.share_period.label.text = ngettext('Also change the period of section %(numbers)s,'
                ' which has the same one', 'Also change the period of sections %(numbers)s, which'
                ' have the same one', len(same_period), numbers=section_numbers(same_period))
        else:
            del self.share_period

    def fix(self, names: set):
        """ Make the fields of the given names read only: they take the values of the section,
        whatever a request sends, also invalid ones (#179), so they are not validated, and
        store_in() keeps the values of the section too """
        self.fixed |= names
        for name in names:
            field = getattr(self, name)
            # The values of the section (the obj of the form), never the ones of the request nor
            # their errors: a text that is not a number would fail int() later
            field.data, field.raw_data, field.process_errors = field.object_data, [], []
            field.validators = []
            # The settings of the server may not have the value anymore, e.g. a currency
            field.validate_choice = False
            # A select and a checkbox have no read only state, so they are disabled (not sent)
            state = 'disabled' if isinstance(field, (wtforms.SelectField, wtforms.BooleanField)) \
                else 'readonly'
            field.render_kw = { **(field.render_kw or {}), state: True }
            # An example in an empty field that nobody fills would look like its value
            field.render_kw.pop('placeholder', None)

    def choose_repo(self, section: CourseSection, courses: list):
        """ Offer the given courses of repos (RepoCourse) for the section, and none if a unit offers
        it. A request without the field keeps the one of the section """
        self.course_id.choices = choices([
            *([('', gettext('(No repository)'))] if section.offer_id is not None else []),
            *((str(course.id), repo_label(section, course)) for course in courses)])

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them: the weeks of a section that is not
        indefinite, the numbers, the dates in order, and at least one method of enrollment that
        somebody attends. Who only changes the password does not answer for the other settings """
        valid = super().validate(extra_validators)
        if self.read_only:
            return valid
        if self.duration.data != INDEFINITE and self.weeks.data is None and not self.weeks.errors:
            self.weeks.errors.append(gettext('Write the weeks of the section.'))
            valid = False
        if not self.number.errors and not self.check_numbers():
            valid = False
        # Dates of other centuries are typing errors, and the calendar of the section has no years
        # to count its weeks
        for field in (self.start_date, self.end_date, self.archive_date):
            if field.data and not MIN_YEAR <= field.data.year <= MAX_YEAR:
                field.errors.append(gettext('Write a year from %(first)s to %(last)s.',
                    first=MIN_YEAR, last=MAX_YEAR))
                valid = False
        start, end = self.start_date.data, self.end_date.data
        if start and end and end < start:
            self.end_date.errors.append(gettext('The end date must not be before the start date.'))
            valid = False
        archive, last = self.archive_date.data, end or start
        # A section that was archived before its end (#97) keeps its date
        if archive and last and archive < last and archive != self.archive_date.object_data:
            self.archive_date.errors.append(
                gettext('The archive date must not be before the start and end dates.'))
            valid = False
        # Both are checked, so the page shows the errors of all the fields
        return all([self.check_units(), self.check_enrollment(), valid])

    def check_enrollment(self) -> bool:
        """ Check that the section has a method of enrollment, and not only the manual one if no
        section of its team has a professor who adds the students. Errors go to the field """
        if self.self_enroll.data or self.by_plan:
            return True
        if not self.manual_enroll.data:
            self.manual_enroll.errors.append(gettext('Choose at least one method of enrollment.'))
        elif self.team is not None and all(section.is_self_taught
                for section in self.team.sections):
            self.manual_enroll.errors.append(gettext('Without a professor, nobody adds the'
                ' students. Enable self-enrollment.'))
        return not self.manual_enroll.errors

    def check_units(self) -> bool:
        """ Check the units that offer the section: not repeated, at most MAX_SECTION_UNITS, and
        inside its institution, but not the institution itself. A section without institution has no
        units: the page disables their field. Errors go to the field """
        if self.institution_id.data is None:
            self.unit_ids.data = []
        unit_ids, errors = self.unit_ids.data or [], []
        if len(unit_ids) > MAX_SECTION_UNITS:
            errors.append(gettext('Choose at most %(max)d academic units.', max=MAX_SECTION_UNITS))
        elif len(set(unit_ids)) != len(unit_ids):
            errors.append(gettext('An academic unit is repeated.'))
        elif not self.institution_id.errors:
            units = self.unit_ids.units()
            if len(units) != len(unit_ids) or any(unit.parent_id is None
                    or unit.institution().id != self.institution_id.data for unit in units):
                errors.append(gettext('An academic unit was deleted, or it is not of the'
                    ' institution. Choose the units again.'))
        self.unit_ids.errors = errors
        return not errors

    def check_numbers(self) -> bool:
        """ Check the numbers of the sections: from 1 to 999, not repeated, at most MAX_NUMBERS,
        and only one in the form of a section that exists. Errors go to the field """
        numbers = self.number.numbers()
        if any(number < MIN_NUMBER or number > MAX_NUMBER for number in numbers):
            self.number.errors.append(gettext('Section numbers go from 001 to 999.'))
        elif len(set(numbers)) != len(numbers):
            self.number.errors.append(gettext('A section number is repeated.'))
        elif self.single and len(numbers) > 1:
            self.number.errors.append(gettext('Write one section number.'))
        elif len(numbers) > MAX_NUMBERS:
            self.number.errors.append(gettext('Write at most %(num)d section numbers.',
                num=MAX_NUMBERS))
        return not self.number.errors

    def sent_values(self) -> list:
        """ Return the names and values of the fields as the request sent them, for the hidden
        fields of the page that confirms them, which sends the form again """
        return [(field.name, value) for field in self
            if field.name not in ('csrf_token', 'save')
            for value in flask.request.form.getlist(field.name)]

    def store_in(self, section: CourseSection, number: int):
        """ Copy the valid fields to the section, with the given number, and its password, none if
        the field is empty, unless the form does not have it. The fixed fields keep the values of
        the section """
        values = { name: getattr(self, name).data for name in SECTION_FIELDS }
        values.update(year=self.year.data or NO_YEAR, campus_code=self.campus_code.code(),
            number=number)
        for name, value in values.items():
            if name not in self.fixed:
                setattr(section, name, value)
        if section.is_indefinite():
            section.weeks = None
        # A request without this field (not sent by browsers) leaves it empty
        section.campus = (section.campus or '').strip()
        if self.password is not None:
            section.password = self.password.data or None
