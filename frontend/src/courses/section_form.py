""" The form of the settings of a section (courses/course_section.py), what its professors decide:
its period, modality of study, repo, methods of enrollment, and cost. Its unit decides the rest in
its offer (offers/offered_section_form.py), and some settings are only of who coordinates its course
(courses/section_team.py). See "Sections" in design/readme.adoc """
import flask
import flask_wtf
import wtforms
from flask import current_app as app
from flask_babel import gettext, lazy_gettext, ngettext
from wtforms import validators

from courses.course_section import (DURATION_WEEKS, DURATIONS, INDEFINITE, MAX_COST, MAX_WEEKS,
    MAX_YEAR, MIN_WEEKS, MIN_YEAR, MODALITIES, CourseSection, section_numbers)
from courses.section_repository import available_courses, repo_label
from courses.section_team import OWN_PERIOD_FIELDS, SHARED_FIELDS, SectionTeam
from forms import choices, fix_field
from users import MAX_PASSWORD_LENGTH

# The fields of a section that the form changes, but its repo and password
SETTINGS = (*OWN_PERIOD_FIELDS, *SHARED_FIELDS)

class SectionForm(flask_wtf.FlaskForm):
    """ The settings of a section. Sizes and ranges are the ones of the columns. The form has the
    stored password, which its professor sees and changes, and an empty field removes it, so the
    pages with the form are not stored (NO_STORE) """
    duration = wtforms.SelectField(lazy_gettext('Duration'),
        validators=[validators.InputRequired()], choices=choices(DURATIONS.items()))
    weeks = wtforms.IntegerField(lazy_gettext('Weeks'),
        validators=[validators.Optional(), validators.NumberRange(MIN_WEEKS, MAX_WEEKS)])
    start_date = wtforms.DateField(lazy_gettext('Start date'),
        validators=[validators.InputRequired()])
    end_date = wtforms.DateField(lazy_gettext('End date'), validators=[validators.Optional()])
    archive_date = wtforms.DateField(lazy_gettext('Archive date'),
        validators=[validators.Optional()])
    modality = wtforms.SelectField(lazy_gettext('Modality of study'),
        validators=[validators.InputRequired()],
        choices=choices((value, names[1]) for value, names in MODALITIES.items()))
    self_enroll = wtforms.BooleanField(lazy_gettext('Self-enrollment'))
    # The database does not store null characters in texts
    password = wtforms.PasswordField(lazy_gettext('Enrollment password'),
        validators=[validators.Length(max=MAX_PASSWORD_LENGTH), validators.Regexp(r'[^\0]*\Z',
            message=lazy_gettext('The enrollment password is not valid.'))],
        widget=wtforms.widgets.PasswordInput(hide_value=False))
    manual_enroll = wtforms.BooleanField(lazy_gettext('Manual enrollment by the professor'))
    # The course of the repo that the section shows (RepoCourse), if any
    course_id = wtforms.SelectField(lazy_gettext('Repository'), choices=[],
        coerce=lambda value: int(value) if value else None)
    # Whether the other sections of the team with the same period change it too, only for who
    # coordinates the course (edit_team())
    share_period = wtforms.BooleanField(default=True)
    cost = wtforms.DecimalField(lazy_gettext('Cost'), places=2,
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
        # Whether the study plans tell who enrolls by themselves in the section, which has neither
        # self-enrollment nor password (enrolls_by_plan)
        self.by_plan = False
        # The names of the fields that cannot change
        self.fixed = set()
        # The team of the section (SectionTeam), and whether the user only sees the settings, but
        # for the password, because somebody else coordinates the course
        self.team = None
        self.read_only = False
        if self.weeks.data is None and not self.is_submitted():
            self.weeks.data = DURATION_WEEKS.get(self.duration.data)

    def is_submitted(self) -> bool:
        """ Return whether this form was sent, not the form of the assessment scheme """
        return self.bound and super().is_submitted()

    @staticmethod
    def of_team(team: SectionTeam, sent: bool = True) -> 'SectionForm':
        """ Return the form of the section of the team with its values, or the ones of the request
        if it was sent (not for the forms of the other tabs), and what the logged user may change in
        it: not the settings of a course that somebody else coordinates """
        section = team.section
        form = SectionForm(obj=section, **({} if sent else { 'formdata': None }))
        form.choose_repo(section, available_courses(section, team.user_id)
            if team.may_configure else [section.course] if section.course else [])
        form.edit_team(team)
        return form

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
            self.fix({ *SETTINGS, 'course_id' } - self.fixed)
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
        """ Make the fields of the given names read only: they take the values of the section (the
        obj of the form), whatever a request sends (#179), and store_in() keeps them too """
        self.fixed |= names
        for name in names:
            fix_field(self[name])

    def choose_repo(self, section: CourseSection, courses: list):
        """ Offer the given courses of repos (RepoCourse) for the section, and none. A request
        without the field keeps the one of the section """
        self.course_id.choices = choices([('', gettext('(No repository)')),
            *((str(course.id), repo_label(section, course)) for course in courses)])

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them: the weeks of a section that is not
        indefinite, the dates in order, and at least one method of enrollment that somebody
        attends. Who only changes the password does not answer for the other settings """
        valid = super().validate(extra_validators)
        if self.read_only:
            return valid
        if self.duration.data != INDEFINITE and self.weeks.data is None and not self.weeks.errors:
            self.weeks.errors.append(gettext('Write the weeks of the section.'))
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
        return self.check_enrollment() and valid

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

    def sent_values(self) -> list:
        """ Return the names and values of the fields as the request sent them, for the hidden
        fields of the page that confirms them, which sends the form again """
        return [(field.name, value) for field in self
            if field.name not in ('csrf_token', 'save')
            for value in flask.request.form.getlist(field.name)]

    def store_in(self, section: CourseSection):
        """ Copy the valid fields to the section, and its password, none if the field is empty,
        unless the form does not have it. The fixed fields keep the values of the section """
        for name in SETTINGS:
            if name not in self.fixed:
                setattr(section, name, getattr(self, name).data)
        if section.is_indefinite():
            section.weeks = None
        if self.password is not None:
            section.password = self.password.data or None
